"""validator.py - the business rules (Member 2: Shambu).

This is the heart of CalibGuard: decide whether a run may happen.

    Validator(store).check(instrument_id, method_id, start) -> list[Violation]

Rules, in order:
  1. instrument and method must exist                      UNKNOWN_INSTRUMENT / UNKNOWN_METHOD
  2. instrument type must match the method's type          METHOD_INCOMPATIBLE
  3. calibration must exist                                CALIBRATION_MISSING
  4. calibration must not be expired today                 CALIBRATION_EXPIRED
  5. calibration must still be valid ON the run date       CALIBRATION_EXPIRES_BEFORE_RUN
  6. calibration expiring within 7 days of the run         CALIBRATION_EXPIRING_SOON (WARN only)
  7. run must not start in the past                        INVALID_INPUT
  8. instrument must not already be booked at that time    INSTRUMENT_BUSY

Any BLOCK-severity violation means the run is refused. Pure logic: it reads the
store but never writes.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from .contracts import Severity, Violation, ViolationCode
from .store import Store

EXPIRING_SOON_DAYS = 7
DEFAULT_RUN_MINUTES = 120


def latest_calibration(records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The record that stays valid the longest."""
    return max(records, key=lambda r: r["valid_until"]) if records else None


class Validator:
    def __init__(self, store: Store, clock: Callable[[], datetime] = datetime.now):
        self.store = store
        self.clock = clock

    def check(self, instrument_id: str, method_id: str,
              start: Optional[datetime] = None) -> List[Violation]:
        out: List[Violation] = []
        inst = self.store.instrument(instrument_id)
        meth = self.store.method(method_id)
        if inst is None:
            out.append(Violation(ViolationCode.UNKNOWN_INSTRUMENT,
                                 f"Instrument {instrument_id} does not exist.", field="instrument_id"))
        if meth is None:
            out.append(Violation(ViolationCode.UNKNOWN_METHOD,
                                 f"Method {method_id} does not exist.", field="method_id"))
        if out:
            return out

        now = self.clock()
        today = now.date()
        run_day = start.date() if start else today

        if inst["type"] != meth["instrument_type"]:
            out.append(Violation(
                ViolationCode.METHOD_INCOMPATIBLE,
                f"{method_id} ({meth['name']}) needs a {meth['instrument_type']} instrument, "
                f"but {instrument_id} is a {inst['type']}.", field="method_id"))

        out.extend(self._calibration(instrument_id, today, run_day))

        if start is not None:
            if start < now:
                out.append(Violation(ViolationCode.INVALID_INPUT,
                                     f"Start time {start:%Y-%m-%d %H:%M} is in the past.", field="time"))
            out.extend(self._conflicts(instrument_id, meth, start))
        return out

    # ------------------------------------------------------------------ #
    def _calibration(self, instrument_id: str, today: date, run_day: date) -> List[Violation]:
        latest = latest_calibration(self.store.calibrations(instrument_id))
        if latest is None:
            return [Violation(ViolationCode.CALIBRATION_MISSING,
                              f"{instrument_id} has no calibration on record.", field="instrument_id")]
        until = date.fromisoformat(latest["valid_until"])
        if until < today:
            return [Violation(ViolationCode.CALIBRATION_EXPIRED,
                              f"{instrument_id} calibration expired on {until.isoformat()} "
                              f"({(today - until).days} days ago).", field="instrument_id")]
        if until < run_day:
            return [Violation(ViolationCode.CALIBRATION_EXPIRES_BEFORE_RUN,
                              f"{instrument_id} calibration expires on {until.isoformat()}, before the "
                              f"requested run on {run_day.isoformat()}.", field="date")]
        if (until - run_day).days <= EXPIRING_SOON_DAYS:
            return [Violation(ViolationCode.CALIBRATION_EXPIRING_SOON,
                              f"{instrument_id} calibration expires on {until.isoformat()} "
                              f"({(until - run_day).days} days after the run).",
                              severity=Severity.WARN, field="instrument_id")]
        return []

    def _conflicts(self, instrument_id: str, method: Dict[str, Any], start: datetime) -> List[Violation]:
        out: List[Violation] = []
        end = start + timedelta(minutes=method.get("duration_minutes", DEFAULT_RUN_MINUTES))
        for r in self.store.runs():
            if r["instrument_id"] != instrument_id or r["status"] != "BOOKED":
                continue
            other = self.store.method(r["method_id"]) or {}
            rs = datetime.fromisoformat(r["start"])
            re_ = rs + timedelta(minutes=other.get("duration_minutes", DEFAULT_RUN_MINUTES))
            if start < re_ and rs < end:
                out.append(Violation(
                    ViolationCode.INSTRUMENT_BUSY,
                    f"{instrument_id} is already booked {rs:%Y-%m-%d %H:%M}-{re_:%H:%M} (run {r['run_id']}).",
                    field="time"))
        return out
