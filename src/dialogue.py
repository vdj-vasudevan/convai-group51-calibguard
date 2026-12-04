"""dialogue.py - per-session conversation state and the dialogue manager.

DialogueState (one per session_id) remembers:
  task            the intent being worked on and the slots filled so far
  clarification   an open "which HPLC?" question, if any
  last_*          most recent instrument / method / sample / run (for "it", "that")

DialogueManager.handle(state, text) -> Reply does, in order:
  1. NLU parse            2. yes/no handling        3. answer an open clarification
  4. pick/continue task   5. fill slots (+ pronouns) 6. validate ids with the backend
  7. ask for what's missing  8. run the task; writes ask for confirmation first
"""
from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Deque, Dict, List, Optional

from .contracts import ActionStatus, Backend
from .nlu import NLU, NLUResult
from .responder import Reply, Responder, ReplyStatus

log = logging.getLogger("calibguard.dialogue")

REQUIRED: Dict[str, List[str]] = {
    "schedule_run": ["instrument_id", "method_id", "sample_id", "date", "time"],
    "check_calibration": ["instrument_id"],
    "check_compatibility": ["instrument_id", "method_id"],
    "method_requirements": ["method_id"],
    "log_calibration": ["instrument_id", "valid_days"],
    "cancel_run": ["run_id"],
    "run_status": ["run_id"],
    "list_instruments": [],
}
OPTIONAL: Dict[str, List[str]] = {          # accepted if given, never asked for
    "log_calibration": ["date"],
    "check_compatibility": ["date", "time"],
}
WRITE_INTENTS = {"schedule_run", "log_calibration", "cancel_run"}
SLOT_KEYS = ("instrument_id", "method_id", "sample_id", "run_id", "date", "time", "valid_days")
EXPIRING_SOON_DAYS = 7


@dataclass
class Task:
    intent: str
    slots: Dict[str, Any] = field(default_factory=dict)
    awaiting_confirm: bool = False


@dataclass
class DialogueState:
    session_id: str
    task: Optional[Task] = None
    clarification: Optional[Dict[str, Any]] = None   # {"slot","family","options"}
    asking: Optional[str] = None                      # slot we last asked for
    last_instrument: Optional[str] = None
    last_method: Optional[str] = None
    last_sample: Optional[str] = None
    last_run: Optional[str] = None
    turns: int = 0
    history: Deque = field(default_factory=lambda: deque(maxlen=50))
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"session_id": self.session_id, "turns": self.turns,
                "task": None if not self.task else {"intent": self.task.intent, "slots": self.task.slots,
                                                    "awaiting_confirm": self.task.awaiting_confirm},
                "clarification": self.clarification,
                "last": {"instrument": self.last_instrument, "method": self.last_method,
                         "sample": self.last_sample, "run": self.last_run}}


class SessionStore:
    """Thread-safe, size-bounded (LRU) map of session_id -> DialogueState."""

    def __init__(self, max_sessions: int = 1000):
        self._data: "OrderedDict[str, DialogueState]" = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_sessions

    def get(self, session_id: str) -> DialogueState:
        with self._lock:
            st = self._data.get(session_id)
            if st is None:
                st = self._data[session_id] = DialogueState(session_id)
                while len(self._data) > self._max:
                    self._data.popitem(last=False)
            self._data.move_to_end(session_id)
            return st

    def reset(self, session_id: str) -> bool:
        with self._lock:
            return self._data.pop(session_id, None) is not None

    def reset_all(self) -> int:
        with self._lock:
            n = len(self._data)
            self._data.clear()
            return n

    def __len__(self) -> int:
        return len(self._data)


def calibration_summary(records: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Collapse calibration records into VALID / EXPIRED / NONE for the latest one."""
    if not records:
        return {"state": "NONE"}
    latest = max(records, key=lambda r: r["valid_until"])
    until = date.fromisoformat(latest["valid_until"])
    left = (until - today).days
    return {"state": "VALID" if left >= 0 else "EXPIRED", "valid_until": latest["valid_until"],
            "performed_on": latest["performed_on"], "days_left": left}


class DialogueManager:
    def __init__(self, backend: Backend, nlu: Optional[NLU] = None,
                 responder: Optional[Responder] = None,
                 clock: Callable[[], datetime] = datetime.now):
        self.backend = backend
        self.nlu = nlu or NLU()
        self.responder = responder or Responder()
        self.clock = clock

    # ================================================================== #
    def handle(self, state: DialogueState, text: str) -> Reply:
        with state.lock:
            state.turns += 1
            try:
                now = self.clock()
                hint = state.task.intent if state.task else None
                nlu = self.nlu.parse(text, now=now, hint_intent=hint)
                reply = self._dispatch(state, nlu, now)
            except Exception as exc:  # never let a bug or backend error crash the chat
                log.exception("dialogue error in session %s", state.session_id)
                reply = self.responder.backend_error(type(exc).__name__)
            state.history.append((text, reply.text, reply.status.value))
            return reply

    # ------------------------------------------------------------------ #
    def _dispatch(self, state: DialogueState, nlu: NLUResult, now: datetime) -> Reply:
        R, ent, intent = self.responder, nlu.entities, nlu.intent

        if intent == "help":
            return R.help()
        if intent == "confirm":
            return self._on_confirm(state)
        if intent == "deny":
            return self._on_deny(state)

        # An open "which HPLC?" question takes priority over everything else.
        if state.clarification:
            picked = self._answer_clarification(state, nlu)
            if picked:
                state.task.slots["instrument_id"] = picked   # type: ignore[union-attr]
                state.clarification = None
                intent = state.task.intent                   # type: ignore[union-attr]
            elif intent in REQUIRED and intent != "unknown":
                state.clarification = None                   # user changed topic
            else:
                c = state.clarification
                return R.ask_instrument(c["family"], c["options"])

        # Which task are we on?
        if intent in REQUIRED:
            eff = intent
        elif state.task and any(k in ent for k in SLOT_KEYS + ("instrument_family", "bare_number")):
            eff = state.task.intent                           # continuation of the current task
        elif intent == "cancel_run" and state.task:
            return self._on_deny(state)
        else:
            ids = ent.get("instrument_ids") or ([] if "instrument_family" not in ent else [ent["instrument_family"]])
            if ids or "method_id" in ent:
                self._remember(state, ent)
                return R.noted(ids + ([ent["method_id"]] if "method_id" in ent else []))
            return R.unknown()

        if state.task is None or state.task.intent != eff:
            state.task = Task(eff)   # pronouns resolve from last_* in _fill; nothing else carries over
        task = state.task
        self._fill(state, task, ent)

        # Validate ids against the backend; ambiguous family -> clarification.
        problem = self._validate_slots(state, task, ent)
        if problem:
            return problem
        self._remember(state, task.slots)

        # Cross-field checks
        if task.intent == "schedule_run" and "date" in task.slots and "time" in task.slots:
            if self._start(task) < now:
                for k in ("date", "time"):
                    task.slots.pop(k, None)
                state.asking = "date"
                return R.bad_value("That date/time is in the past. Which future date and time should I use?")
        if task.intent == "log_calibration":
            v = task.slots.get("valid_days")
            if v is not None and not 1 <= v <= 3650:
                task.slots.pop("valid_days")
                return R.bad_value("Validity must be between 1 and 3650 days. How many days is it valid for?")
            if "date" in task.slots and date.fromisoformat(task.slots["date"]) > now.date():
                task.slots.pop("date")
                return R.bad_value("A calibration can't have been performed in the future. Which date was it done?")

        missing = [s for s in REQUIRED[task.intent] if s not in task.slots]
        if missing:
            state.asking = missing[0] if "valid_days" not in missing else "valid_days"
            return R.ask_missing(task.intent, task.slots, missing)
        state.asking = None
        return self._run_task(state, task, now)

    # ------------------------------------------------------------------ #
    # Slot filling
    # ------------------------------------------------------------------ #
    def _fill(self, state: DialogueState, task: Task, ent: Dict[str, Any]) -> None:
        allowed = set(REQUIRED[task.intent]) | set(OPTIONAL.get(task.intent, []))
        changed = False
        for k in SLOT_KEYS:
            if k in ent and k in allowed and task.slots.get(k) != ent[k]:
                task.slots[k] = ent[k]       # a new value overrides the old one (user corrections)
                changed = True
        # A bare number answers whatever we just asked (e.g. "90" for validity).
        if "bare_number" in ent and state.asking == "valid_days" and "valid_days" in allowed:
            task.slots["valid_days"] = ent["bare_number"]
            changed = True
        # Pronouns ("it", "that") fill only what is still missing, from conversation context.
        if ent.get("pronoun"):
            for slot, last in (("instrument_id", state.last_instrument), ("method_id", state.last_method),
                               ("run_id", state.last_run)):
                if slot in allowed and slot not in task.slots and last:
                    task.slots[slot] = last
                    changed = True
        if changed:
            task.awaiting_confirm = False    # anything changed -> must re-confirm

    def _validate_slots(self, state: DialogueState, task: Task, ent: Dict[str, Any]) -> Optional[Reply]:
        R, b = self.responder, self.backend
        fam = ent.get("instrument_family")
        if fam and "instrument_id" in REQUIRED[task.intent] and "instrument_id" not in ent:
            cands = [i["id"] for i in b.list_instruments()
                     if i["id"].upper().startswith(fam + "-") or i.get("type", "").upper() == fam]
            if len(cands) == 1:
                task.slots["instrument_id"] = cands[0]
            elif len(cands) > 1:
                state.clarification = {"slot": "instrument_id", "family": fam, "options": cands}
                task.slots.pop("instrument_id", None)
                self._remember(state, {k: v for k, v in task.slots.items()})
                return R.ask_instrument(fam, cands)
            else:
                return R.unknown_entity("instrument", fam, [i["id"] for i in b.list_instruments()])
        iid = task.slots.get("instrument_id")
        if iid and b.get_instrument(iid) is None:
            task.slots.pop("instrument_id")
            return R.unknown_entity("instrument", iid, [i["id"] for i in b.list_instruments()])
        mid = task.slots.get("method_id")
        if mid and b.get_method(mid) is None:
            task.slots.pop("method_id")
            return R.unknown_entity("method", mid)
        rid = task.slots.get("run_id")
        if rid and b.get_run(rid) is None:
            task.slots.pop("run_id")
            return R.unknown_entity("run", rid)
        return None

    def _remember(self, state: DialogueState, src: Dict[str, Any]) -> None:
        ids = src.get("instrument_ids")
        state.last_instrument = src.get("instrument_id") or (ids[0] if ids else state.last_instrument)
        state.last_method = src.get("method_id") or state.last_method
        state.last_sample = src.get("sample_id") or state.last_sample
        state.last_run = src.get("run_id") or state.last_run

    def _answer_clarification(self, state: DialogueState, nlu: NLUResult) -> Optional[str]:
        c, ent = state.clarification, nlu.entities
        opts: List[str] = c["options"]  # type: ignore[index]
        if ent.get("instrument_id"):
            return ent["instrument_id"]
        if "bare_number" in ent:
            cand = f"{c['family']}-{ent['bare_number']}"  # type: ignore[index]
            if cand in opts:
                return cand
        m = re.search(r"\b(first|1st|second|2nd|third|3rd)\b", nlu.text.lower())
        if m:
            idx = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}[m.group(1)]
            if idx < len(opts):
                return opts[idx]
        return None

    # ------------------------------------------------------------------ #
    # Confirm / deny
    # ------------------------------------------------------------------ #
    def _on_confirm(self, state: DialogueState) -> Reply:
        if state.clarification:
            c = state.clarification
            return self.responder.ask_instrument(c["family"], c["options"])
        task = state.task
        if not task or not task.awaiting_confirm:
            return self.responder.nothing_to_confirm()
        return self._execute(state, task)

    def _on_deny(self, state: DialogueState) -> Reply:
        task = state.task
        if not task:
            return self.responder.nothing_to_cancel()
        state.task, state.clarification, state.asking = None, None, None
        names = {"schedule_run": "booking", "log_calibration": "calibration entry",
                 "cancel_run": "cancellation"}
        return self.responder.dropped(names.get(task.intent, "request"))

    # ------------------------------------------------------------------ #
    # Running tasks
    # ------------------------------------------------------------------ #
    @staticmethod
    def _start(task: Task) -> datetime:
        return datetime.fromisoformat(f"{task.slots['date']}T{task.slots['time']}")

    def _run_task(self, state: DialogueState, task: Task, now: datetime) -> Reply:
        R, b, s = self.responder, self.backend, task.slots
        today = now.date()
        it = task.intent

        if it == "check_calibration":
            state.task = None
            return R.calibration_report(b.get_instrument(s["instrument_id"]),
                                        calibration_summary(b.get_calibrations(s["instrument_id"]), today))
        if it == "check_compatibility":
            start = self._start(task) if "date" in s and "time" in s else None
            res = b.validate_run(s["instrument_id"], s["method_id"], start)
            state.task = None
            return R.compat_report(b.get_instrument(s["instrument_id"]), b.get_method(s["method_id"]), res,
                                   calibration_summary(b.get_calibrations(s["instrument_id"]), today))
        if it == "method_requirements":
            state.task = None
            return R.method_report(b.get_method(s["method_id"]), b.suggest_instruments(s["method_id"], None))
        if it == "list_instruments":
            state.task = None
            rows = [{"instrument": i, "summary": calibration_summary(b.get_calibrations(i["id"]), today)}
                    for i in b.list_instruments()]
            return R.instrument_list(rows)
        if it == "run_status":
            state.task = None
            return R.run_report(b.get_run(s["run_id"]))

        # ---- write intents: validate, then ask for confirmation ----
        extra: Dict[str, Any] = {}
        warnings = None
        if it == "schedule_run":
            res = b.validate_run(s["instrument_id"], s["method_id"], self._start(task))
            if res.status != ActionStatus.SUCCESS or res.blocking_violations:
                alts = [i for i in b.suggest_instruments(s["method_id"], self._start(task))
                        if i["id"] != s["instrument_id"]]
                return R.blocked_validation(s, res, alts)    # task stays open so "use HPLC-1" works
            warnings = res.warnings
        elif it == "log_calibration":
            extra["date_defaulted"] = "date" not in s
            s.setdefault("date", today.isoformat())
            extra["valid_until"] = (date.fromisoformat(s["date"]) + timedelta(days=s["valid_days"])).isoformat()
        elif it == "cancel_run":
            extra["run"] = b.get_run(s["run_id"])
        task.awaiting_confirm = True
        return R.confirm_request(it, s, warnings, extra)

    def _execute(self, state: DialogueState, task: Task) -> Reply:
        b, s, it = self.backend, task.slots, task.intent
        if it == "schedule_run":
            result = b.book_run(s["instrument_id"], s["method_id"], s["sample_id"], self._start(task))
        elif it == "log_calibration":
            result = b.log_calibration(s["instrument_id"], date.fromisoformat(s["date"]), s["valid_days"])
        else:
            result = b.cancel_run(s["run_id"])

        task.awaiting_confirm = False
        if result.status == ActionStatus.BLOCKED:
            pass                                   # keep the task so the user can adjust and retry
        else:
            state.task = None
            rid = result.data.get("run_id")
            if rid:
                state.last_run = rid
        return self.responder.action_reply(it, s, result)
