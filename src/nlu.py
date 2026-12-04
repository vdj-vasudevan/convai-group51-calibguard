"""nlu.py - rule/regex natural-language understanding (no ML, fully deterministic).

parse(text) -> NLUResult(intent, entities)

Entities returned (only the ones found):
  instrument_id      "HPLC-2"      from "HPLC-2", "hplc 2", "hplc2"
  instrument_ids     ["HPLC-1", "HPLC-2"]  every full id mentioned
  instrument_family  "HPLC"        a family with no number -> ambiguous, dialogue clarifies
  method_id          "M-03"        from "M-03", "m3", "method 3"
  sample_id          "S-101"
  run_id             "R-001"
  date               "2026-12-04"  ISO date  (tomorrow, next monday, 5 Dec, 2026-12-05 ...)
  time               "10:00"       24h      (10am, 2:30 pm, 14:00, at 9, noon)
  valid_days         90
  pronoun            True          "it / that / this / same" -> resolve from context
  bare_number        2             the whole message was just a number (answer to a question)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

INTENTS = (
    "schedule_run", "check_calibration", "check_compatibility", "method_requirements",
    "list_instruments", "log_calibration", "cancel_run", "run_status", "help",
    "confirm", "deny", "unknown",
)

DEFAULT_FAMILIES = ("HPLC", "LCMS", "GC", "UV", "NMR", "FTIR", "PCR")

_MONTH_RE = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
             r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_CONFIRM_WORDS = {"yes", "y", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed",
                  "proceed", "approve", "approved", "correct", "affirmative", "go", "do", "sounds",
                  "looks", "absolutely", "definitely"}
_DENY_WORDS = {"no", "n", "nope", "nah", "negative", "stop", "abort", "reject", "nevermind",
               "dont", "don't", "never", "not", "forget"}
_FILLER = {"please", "go", "ahead", "it", "do", "thanks", "thank", "you", "confirm", "proceed",
           "now", "that", "is", "right", "good", "mind", "this", "sure", "and", "book", "thats", "that's"}


@dataclass
class NLUResult:
    intent: str
    entities: Dict[str, Any] = field(default_factory=dict)
    text: str = ""
    rule: str = ""          # which rule fired, handy when explaining in the demo

    def to_dict(self) -> Dict[str, Any]:
        return {"intent": self.intent, "entities": self.entities, "rule": self.rule}


class _Text:
    """Text whose matched spans are blanked, so later patterns can't match them again."""

    def __init__(self, s: str):
        self.s = s

    def take(self, pattern: str, flags: int = re.I):
        m = re.search(pattern, self.s, flags)
        if m:
            self._blank(m)
        return m

    def take_all(self, pattern: str, flags: int = re.I):
        ms = list(re.finditer(pattern, self.s, flags))
        for m in ms:
            self._blank(m)
        return ms

    def _blank(self, m) -> None:
        self.s = self.s[:m.start()] + " " * (m.end() - m.start()) + self.s[m.end():]


def _safe_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _hm(h: int, mi: int = 0, mer: Optional[str] = None) -> Optional[str]:
    if mer:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if mer.lower().startswith("p") else 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


class NLU:
    def __init__(self, families=DEFAULT_FAMILIES):
        fam = "|".join(sorted(families, key=len, reverse=True))
        self._inst_re = rf"\b({fam})(?:[\s\-_#]*(\d{{1,2}}))?\b"

    # ------------------------------------------------------------------ #
    def parse(self, text: str, now: Optional[datetime] = None,
              hint_intent: Optional[str] = None) -> NLUResult:
        """hint_intent: the intent of the task currently in progress (helps read
        replies like '90 days' that mean nothing on their own)."""
        text = (text or "").strip()
        now = now or datetime.now()
        lower = text.lower()
        ent = self._entities(text, now, hint_intent, lower)
        intent, rule = self._intent(lower, ent)
        return NLUResult(intent, ent, text, rule)

    # ------------------------------------------------------------------ #
    # Entities
    # ------------------------------------------------------------------ #
    def _entities(self, text: str, now: datetime, hint: Optional[str], lower: str) -> Dict[str, Any]:
        t = _Text(text)
        ent: Dict[str, Any] = {}

        # ISO dates first so their digits are never mistaken for ids/times.
        iso = t.take(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:T(?=\d))?")
        d: Optional[date] = _safe_date(*(int(x) for x in iso.groups())) if iso else None

        for mm in t.take_all(self._inst_re):
            fam, num = mm.group(1).upper(), mm.group(2)
            if num:
                ent.setdefault("instrument_ids", []).append(f"{fam}-{int(num)}")
            else:
                ent.setdefault("instrument_family", fam)
        if "instrument_ids" in ent:
            ent["instrument_id"] = ent["instrument_ids"][0]
            ent.pop("instrument_family", None)

        m = t.take(r"\bM[\-_]?(\d{1,3})\b") or t.take(r"\bmethod\s*#?\s*(?:M[\-_]?)?(\d{1,3})\b")
        if m:
            ent["method_id"] = f"M-{int(m.group(1)):02d}"
        m = t.take(r"\bS[\-_]?(\d{2,5})\b") or t.take(r"\bsample\s*#?\s*(?:S[\-_]?)?(\d{2,5})\b")
        if m:
            ent["sample_id"] = f"S-{int(m.group(1)):03d}"
        m = t.take(r"\bR[\-_]?(\d{1,5})\b") or t.take(r"\b(?:run|booking)\s*#?\s*(?:R[\-_]?)?(\d{2,5})\b")
        if m:
            ent["run_id"] = f"R-{int(m.group(1)):03d}"

        # Validity days ("valid for 90 days", "90-day validity", "good for 6 months" not supported).
        m = (t.take(r"\b(?:valid(?:ity)?|good)\s*(?:for|of|:)?\s*(\d{1,6})\s*(?:days?|d)\b")
             or t.take(r"\b(\d{1,6})[\s\-]*(?:days?|d)[\s\-]*(?:of\s+)?(?:validity|valid)\b"))
        if m:
            ent["valid_days"] = int(m.group(1))

        # Dates / times
        if d is None:
            d = self._named_date(t, now)
        if d is None:
            d = self._relative_date(t, now)
        if d is not None:
            ent["date"] = d.isoformat()
        tm = self._time(t)
        if tm:
            ent["time"] = tm

        # Loose "90 days" only when we are logging a calibration (not "in 3 days").
        rest = t.s
        if "valid_days" not in ent and (hint == "log_calibration" or re.search(r"calibrat", lower)):
            m = t.take(r"(?<!\bin\s)\b(\d{1,6})\s*(?:days?|d)\b")
            if m:
                ent["valid_days"] = int(m.group(1))

        if re.search(r"\b(it|that|this|same|them|those)\b", t.s, re.I):
            ent["pronoun"] = True
        m = re.fullmatch(r"\W*(?:no\.?|number|option|#)?\s*(\d{1,4})\W*", t.s, re.I)
        if m and not ent:
            ent["bare_number"] = int(m.group(1))
        elif m and set(ent) <= {"pronoun"}:
            ent["bare_number"] = int(m.group(1))
        ent["_rest"] = re.sub(r"\s+", " ", t.s).strip()   # text left after entities (used for yes/no)
        return ent

    def _named_date(self, t: _Text, now: datetime) -> Optional[date]:
        m = t.take(rf"\b(\d{{1,2}})[/.](\d{{1,2}})[/.](\d{{4}})\b")          # 05/12/2026 day-first
        if m:
            return _safe_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = t.take(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_RE})\b\.?(?:,?\s+(\d{{4}}))?")
        if m:
            return self._with_year(int(m.group(1)), m.group(2), m.group(3), now)
        m = t.take(rf"\b({_MONTH_RE})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?")
        if m:
            return self._with_year(int(m.group(2)), m.group(1), m.group(3), now)
        return None

    @staticmethod
    def _with_year(day: int, mon: str, year: Optional[str], now: datetime) -> Optional[date]:
        month = _MONTHS[mon[:3].lower()]
        if year:
            return _safe_date(int(year), month, day)
        d = _safe_date(now.year, month, day)
        if d and d < now.date():
            d = _safe_date(now.year + 1, month, day)
        return d

    @staticmethod
    def _relative_date(t: _Text, now: datetime) -> Optional[date]:
        today = now.date()
        if t.take(r"\bday after tomorrow\b"):
            return today + timedelta(days=2)
        if t.take(r"\btomorrow\b"):
            return today + timedelta(days=1)
        if t.take(r"\b(?:today|tonight)\b"):
            return today
        if t.take(r"\byesterday\b"):
            return today - timedelta(days=1)
        m = t.take(r"\bin\s+(\d{1,3})\s+(day|week)s?\b")
        if m:
            return today + timedelta(days=int(m.group(1)) * (7 if m.group(2).lower() == "week" else 1))
        m = t.take(rf"\b(?:(?:next|this|on)\s+)?({'|'.join(_WEEKDAYS)})\b")
        if m:
            delta = (_WEEKDAYS.index(m.group(1).lower()) - today.weekday()) % 7 or 7
            return today + timedelta(days=delta)
        return None

    @staticmethod
    def _time(t: _Text) -> Optional[str]:
        m = t.take(r"\b(\d{1,2}):(\d{2})(?::\d{2})?\s*(am|pm)?\b")
        if m:
            return _hm(int(m.group(1)), int(m.group(2)), m.group(3))
        m = t.take(r"\b(\d{1,2})\s*(am|pm)\b")
        if m:
            return _hm(int(m.group(1)), 0, m.group(2))
        if t.take(r"\bnoon\b"):
            return "12:00"
        if t.take(r"\bmidnight\b"):
            return "00:00"
        m = t.take(r"\bat\s+(\d{1,2})\b(?!\s*(?:days?|weeks?))")
        if m:
            return _hm(int(m.group(1)))
        return None

    # ------------------------------------------------------------------ #
    # Intent
    # ------------------------------------------------------------------ #
    def _intent(self, lower: str, ent: Dict[str, Any]):
        has_entity = any(k in ent for k in ("instrument_id", "instrument_family", "method_id", "sample_id",
                                           "run_id", "date", "time", "valid_days"))
        tokens = re.findall(r"[a-z']+", ent.get("_rest", "").lower())
        if tokens and len(tokens) <= 4 and not has_entity:
            if tokens[0] in _DENY_WORDS and all(w in _DENY_WORDS | _FILLER for w in tokens):
                return "deny", "deny-words"
            if tokens[0] in _CONFIRM_WORDS and all(w in _CONFIRM_WORDS | _FILLER for w in tokens):
                return "confirm", "confirm-words"
        if re.fullmatch(r"\W*(cancel|forget)\s+(that|it|this)\W*", lower) or re.fullmatch(r"\W*cancel\W*", lower):
            return "deny", "cancel-that"

        def has(p: str) -> bool:
            return re.search(p, lower) is not None

        if has(r"\b(help|what can you do|what do you do|capabilities|how does this work|commands|instructions)\b") \
                or has(r"^\W*(hi|hello|hey|hola|good (morning|afternoon|evening))\b"):
            return "help", "help"
        if has(r"\bcancel\b|\bunbook\b|\b(delete|remove|drop)\b.*\b(run|booking|reservation)\b"):
            return "cancel_run", "cancel"
        if (has(r"\b(log|record|register|enter|submit|add|save|mark)\b[^.?!]*\bcalibrat")
                or has(r"\bcalibrat\w*\b[^.?!]*\b(done|completed|performed|finished|logged)\b")
                or has(r"\b(i|we|just|have|has|was|were)\s+(?:just\s+)?(?:re-?)?calibrated\b")
                or has(r"\bnew calibration\b|\bre-?calibrat(?:ion|ed)\b")):
            return "log_calibration", "log-calibration"
        if (has(r"\b(schedule|book|reserve|arrange|allocate|queue)\b")
                or has(r"\b(want|need|like|have|going|plan)\s+to\s+(run|start)\b")
                or has(r"^\W*(please\s+)?(run|start)\b") or has(r"\b(set up|plan)\s+(a\s+)?run\b")):
            return "schedule_run", "schedule"
        if "method_id" in ent and has(r"\b(which|what)\b[^.?!]*\binstruments?\b"):
            return "method_requirements", "which-instruments-for-method"
        if (has(r"\b(compatible|compatibility|suitable|supports?|works? with|good for|fit for)\b")
                or has(r"\b(can|could|does|would)\b[^.?!]*\b(run|do|handle|perform|execute|use|process)\b")
                or has(r"^\W*(will|is|do)\b.*\b(run|do|handle|perform|execute|use|process)\b")):
            return "check_compatibility", "compatibility"
        if "method_id" in ent and (has(r"\b(requirements?|requires?|required|needs?|needed)\b")
                                   or has(r"\binstruments?\b") or has(r"\bwhat\s+(is|about|does)\b")
                                   or has(r"\b(tell me about|describe|details|info)\b")):
            return "method_requirements", "method-requirements"
        if has(r"\b(requirements?|requires?)\b") and "method_id" in ent:
            return "method_requirements", "method-requirements"
        if has(r"calibrat|\bexpir|\bvalid(ity)?\b|\bdue\b|in date|up to date|\bcertif"):
            return "check_calibration", "check-calibration"
        if "run_id" in ent and has(r"\b(status|progress|state|where|what happened|update|how is)\b"):
            return "run_status", "run-status"
        if has(r"\b(status|progress)\b") and has(r"\b(run|booking|reservation)\b"):
            return "run_status", "run-status"
        if has(r"\b(instruments?|equipment|machines?|devices?)\b") and \
                has(r"\b(list|show|available|all|which|what|have)\b"):
            return "list_instruments", "list-instruments"
        if "method_id" in ent and "sample_id" in ent:
            return "schedule_run", "method-and-sample"
        if set(ent) - {"_rest", "pronoun"} == {"run_id"}:
            return "run_status", "run-id-only"
        return "unknown", "no-rule"
