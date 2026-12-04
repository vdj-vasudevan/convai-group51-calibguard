"""responder.py - turns facts into replies and guarantees honest status labels.

Every reply has one of seven statuses (ReplyStatus). The key rule:

    Only `Responder.action_reply` can produce a SUCCESS reply, and it does so
    only when the backend's ActionResult.status is SUCCESS.

Everything else (questions, confirmations, reports) has its status hard-coded
here, so no code path can accidentally say "done" for a write that was only
simulated, blocked or failed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any, Dict, List, Optional

from .contracts import ActionResult, ActionStatus, Violation


class ReplyStatus(str, Enum):
    SUCCESS = "SUCCESS"
    SIMULATED = "SIMULATED"
    FAILED = "FAILED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    BLOCKED = "BLOCKED"
    CLARIFY = "CLARIFY"
    INFO = "INFO"


@dataclass
class Reply:
    text: str
    status: ReplyStatus

    def to_dict(self) -> Dict[str, str]:
        return {"reply": self.text, "status": self.status.value}


SLOT_LABELS = {
    "instrument_id": "instrument (e.g. HPLC-1)",
    "method_id": "method (e.g. M-01)",
    "sample_id": "sample ID (e.g. S-101)",
    "date": "date (e.g. tomorrow, 2026-12-05)",
    "time": "time (e.g. 10am, 14:00)",
    "valid_days": "validity in days (e.g. 90 days)",
    "run_id": "run ID (e.g. R-001)",
}

_ACTION_NAMES = {
    "schedule_run": ("book the run", "booked"),
    "log_calibration": ("log the calibration", "logged"),
    "cancel_run": ("cancel the run", "cancelled"),
}


def _inst(i: Optional[Dict[str, Any]], fallback: str = "") -> str:
    if not i:
        return fallback
    return f"{i['id']} ({i['name']})" if i.get("name") else i["id"]


def _start(slots: Dict[str, Any]) -> str:
    d = date.fromisoformat(slots["date"])
    return f"{d:%a} {d.isoformat()} {slots['time']}"


def _viol_lines(vs: List[Violation]) -> str:
    return "\n".join(f"  - [{v.code}] {v.message}" for v in vs)


class Responder:
    # ------------------------------------------------------------------ #
    # Static replies
    # ------------------------------------------------------------------ #
    def help(self) -> Reply:
        return Reply(
            "I'm CalibGuard. I coordinate instrument calibration and sample runs, and I block "
            "any run whose instrument calibration is expired or that doesn't fit the method.\n"
            "Try:\n"
            "  - \"Book HPLC-1 for M-01 on sample S-101 tomorrow 10am\"\n"
            "  - \"Is GC-1 calibrated?\"  then  \"Can it run M-03?\"\n"
            "  - \"What does M-03 require?\"  /  \"List instruments\"\n"
            "  - \"Log a new calibration for UV-1, valid 90 days\"\n"
            "  - \"Status of R-001\"  /  \"Cancel R-001\"\n"
            "Bookings, calibration logs and cancellations always ask you to confirm first.",
            ReplyStatus.INFO)

    def unknown(self) -> Reply:
        return Reply("Sorry, I didn't understand that. Say \"help\" to see what I can do, e.g. "
                     "\"Is GC-1 calibrated?\" or \"Book HPLC-1 for M-01 on S-101 tomorrow 10am\".",
                     ReplyStatus.CLARIFY)

    def nothing_to_confirm(self) -> Reply:
        return Reply("There is nothing waiting for confirmation right now.", ReplyStatus.INFO)

    def nothing_to_cancel(self) -> Reply:
        return Reply("Okay, nothing was pending and nothing changed. To cancel a booked run, say "
                     "\"cancel R-001\" (with the run ID).", ReplyStatus.INFO)

    def dropped(self, what: str) -> Reply:
        return Reply(f"Okay, I've dropped the {what}. Nothing was changed.", ReplyStatus.INFO)

    def noted(self, ids: List[str]) -> Reply:
        return Reply(f"Noted {', '.join(ids)}. What would you like to do: check calibration, check "
                     "compatibility with a method, or schedule a run?", ReplyStatus.CLARIFY)

    def backend_error(self, detail: str = "") -> Reply:
        return Reply("Something went wrong talking to the lab system, so I did not do anything. "
                     "Please try again in a moment." + (f" ({detail})" if detail else ""),
                     ReplyStatus.FAILED)

    # ------------------------------------------------------------------ #
    # Clarifications
    # ------------------------------------------------------------------ #
    def ask_missing(self, intent: str, filled: Dict[str, Any], missing: List[str],
                    carried: Optional[List[str]] = None) -> Reply:
        known = [f"{SLOT_LABELS[k].split(' (')[0]} {filled[k]}" for k in filled if k in SLOT_LABELS
                 and k not in ("date", "time")]
        if "date" in filled and "time" in filled:
            known.append(f"start {filled['date']} {filled['time']}")
        elif "date" in filled:
            known.append(f"date {filled['date']}")
        elif "time" in filled:
            known.append(f"time {filled['time']}")
        parts = []
        if known:
            parts.append("So far I have " + ", ".join(known) + ".")
        need = [SLOT_LABELS[m] for m in missing]
        parts.append("I still need the " + _join(need) + ".")
        return Reply(" ".join(parts), ReplyStatus.CLARIFY)

    def ask_instrument(self, family: str, options: List[str]) -> Reply:
        return Reply(f"Which {family} do you mean: {_join(options, 'or')}?", ReplyStatus.CLARIFY)

    def unknown_entity(self, kind: str, value: str, options: Optional[List[str]] = None) -> Reply:
        hint = f" Known {kind}s: {', '.join(options)}." if options else ""
        return Reply(f"I don't have {kind} {value} on record.{hint} Which one did you mean?",
                     ReplyStatus.CLARIFY)

    def bad_value(self, message: str) -> Reply:
        return Reply(message, ReplyStatus.CLARIFY)

    # ------------------------------------------------------------------ #
    # Read-only reports (INFO, or BLOCKED when a run would be refused)
    # ------------------------------------------------------------------ #
    def calibration_report(self, inst: Dict[str, Any], summary: Dict[str, Any]) -> Reply:
        name = _inst(inst)
        st = summary["state"]
        if st == "NONE":
            return Reply(f"{name} has no calibration on record, so runs on it will be blocked until a "
                         "calibration is logged.", ReplyStatus.INFO)
        if st == "EXPIRED":
            return Reply(f"{name} calibration EXPIRED on {summary['valid_until']} "
                         f"({-summary['days_left']} days ago). Runs on it are blocked until a new "
                         "calibration is logged.", ReplyStatus.INFO)
        soon = f" Only {summary['days_left']} days left." if summary["days_left"] <= 7 else ""
        return Reply(f"{name} is calibrated: last calibrated {summary['performed_on']}, valid until "
                     f"{summary['valid_until']} ({summary['days_left']} days left).{soon}", ReplyStatus.INFO)

    def compat_report(self, inst: Dict[str, Any], meth: Dict[str, Any], result: ActionResult,
                      summary: Dict[str, Any]) -> Reply:
        blocking = result.blocking_violations
        if blocking:
            return Reply(f"No. A run of {meth['id']} ({meth['name']}) on {inst['id']} would be BLOCKED:\n"
                         f"{_viol_lines(blocking)}", ReplyStatus.BLOCKED)
        text = (f"Yes. {inst['id']} is compatible with {meth['id']} ({meth['name']}) and its calibration "
                f"is valid until {summary['valid_until']}.")
        if result.warnings:
            text += "\nHeads-up:\n" + _viol_lines(result.warnings)
        text += f"\nSay \"book it\" if you want to schedule {meth['id']} on {inst['id']}."
        return Reply(text, ReplyStatus.INFO)

    def method_report(self, meth: Dict[str, Any], instruments: List[Dict[str, Any]]) -> Reply:
        text = (f"{meth['id']} ({meth['name']}) needs a {meth['instrument_type']} instrument. "
                f"{meth.get('description', '')}".rstrip())
        if instruments:
            text += "\nCompatible and currently calibrated: " + ", ".join(i["id"] for i in instruments) + "."
        else:
            text += "\nNo instrument is currently both compatible and calibrated for this method."
        return Reply(text, ReplyStatus.INFO)

    def instrument_list(self, rows: List[Dict[str, Any]]) -> Reply:
        lines = []
        for r in rows:
            s = r["summary"]
            cal = {"VALID": f"calibrated until {s.get('valid_until')}",
                   "EXPIRED": f"calibration EXPIRED {s.get('valid_until')}",
                   "NONE": "no calibration on record"}[s["state"]]
            lines.append(f"  - {r['instrument']['id']} ({r['instrument']['name']}, {r['instrument']['type']}): {cal}")
        return Reply("Instruments:\n" + "\n".join(lines), ReplyStatus.INFO)

    def run_report(self, run: Dict[str, Any]) -> Reply:
        return Reply(f"Run {run['run_id']}: {run['method_id']} on {run['instrument_id']} for sample "
                     f"{run['sample_id']}, starting {run['start'].replace('T', ' ')}. Status: {run['status']}.",
                     ReplyStatus.INFO)

    # ------------------------------------------------------------------ #
    # Booking flow
    # ------------------------------------------------------------------ #
    def blocked_validation(self, slots: Dict[str, Any], result: ActionResult,
                           alternatives: List[Dict[str, Any]]) -> Reply:
        text = (f"I can't schedule {slots['method_id']} on {slots['instrument_id']} for {slots['sample_id']} "
                f"at {_start(slots)}. It is BLOCKED:\n{_viol_lines(result.blocking_violations)}")
        if alternatives:
            names = ", ".join(i["id"] for i in alternatives)
            text += f"\nThese instruments pass all checks for {slots['method_id']}: {names}. Say e.g. " \
                    f"\"use {alternatives[0]['id']}\" to switch."
        else:
            text += "\nNo other instrument currently passes all checks for that method."
        return Reply(text, ReplyStatus.BLOCKED)

    def confirm_request(self, intent: str, slots: Dict[str, Any],
                        warnings: Optional[List[Violation]] = None,
                        extra: Optional[Dict[str, Any]] = None) -> Reply:
        extra = extra or {}
        if intent == "schedule_run":
            text = (f"All checks passed. I'm ready to book {slots['method_id']} on {slots['instrument_id']} "
                    f"for sample {slots['sample_id']} starting {_start(slots)}.")
            if warnings:
                text += "\nHeads-up:\n" + _viol_lines(warnings)
        elif intent == "log_calibration":
            d = " (date defaulted to today)" if extra.get("date_defaulted") else ""
            text = (f"I'm ready to record a calibration for {slots['instrument_id']}: performed "
                    f"{slots['date']}{d}, valid {slots['valid_days']} days (until {extra['valid_until']}).")
        else:  # cancel_run
            r = extra["run"]
            text = (f"I'm ready to cancel run {r['run_id']} ({r['method_id']} on {r['instrument_id']}, "
                    f"{r['start'].replace('T', ' ')}).")
        return Reply(text + "\nConfirm? (yes / no)", ReplyStatus.PENDING_APPROVAL)

    def action_reply(self, intent: str, slots: Dict[str, Any], result: ActionResult) -> Reply:
        """The ONLY place that can say something was done, and only for SUCCESS."""
        verb, past = _ACTION_NAMES[intent]
        what = self._what(intent, slots, result)
        status = result.status
        if status == ActionStatus.SUCCESS:
            return Reply(f"Done: {what} {past}.{self._run_id(result)}", ReplyStatus.SUCCESS)
        if status == ActionStatus.SIMULATED:
            return Reply(f"SIMULATED: I did NOT really {verb}. This is a dry run (nothing was saved). "
                         f"It would have {past} {what}.{self._run_id(result)}", ReplyStatus.SIMULATED)
        if status == ActionStatus.PENDING_APPROVAL:
            return Reply(f"Submitted but NOT yet {past}: {what} is waiting for approval.{self._run_id(result)}",
                         ReplyStatus.PENDING_APPROVAL)
        if status == ActionStatus.BLOCKED:
            return Reply(f"BLOCKED: I could not {verb}.\n{_viol_lines(result.blocking_violations) or result.message}",
                         ReplyStatus.BLOCKED)
        return Reply(f"FAILED: I could not {verb}. {result.message}".strip(), ReplyStatus.FAILED)

    @staticmethod
    def _run_id(result: ActionResult) -> str:
        rid = result.data.get("run_id")
        return f" Run ID: {rid}." if rid else ""

    @staticmethod
    def _what(intent: str, slots: Dict[str, Any], result: ActionResult) -> str:
        if intent == "schedule_run":
            return (f"{slots['method_id']} on {slots['instrument_id']} for sample {slots['sample_id']} "
                    f"at {_start(slots)}")
        if intent == "log_calibration":
            return f"calibration for {slots['instrument_id']} ({slots['valid_days']} days from {slots.get('date')})"
        return f"run {slots['run_id']}"


def _join(items: List[str], word: str = "and") -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {word} " + items[-1]
