"""dev_stub_backend.py - throw-away in-memory Backend used until Shambu's real
store/validator/actions land.

Reads and validation behave realistically (so the chat flows can be demoed),
but every WRITE returns SIMULATED: it updates this in-memory copy so follow-up
questions make sense, and clearly says nothing was persisted.

Seed data is relative to today so the demo never goes stale:
  HPLC-1  calibrated (valid)             GC-1  calibrated (valid)
  HPLC-2  calibration EXPIRED            UV-1  no calibration on record
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from .contracts import (ActionResult, ActionStatus, CalibrationRecord, Instrument, Method, Run,
                        Severity, Violation, ViolationCode)

RUN_HOURS = 2           # every run occupies the instrument for this long
EXPIRING_SOON_DAYS = 7  # WARN threshold


class DevStubBackend:
    def __init__(self, today: Optional[date] = None):
        self._today = today
        self.reset()

    # ----- helpers -------------------------------------------------------- #
    def _now_date(self) -> date:
        return self._today or date.today()

    def reset(self) -> None:
        t = self._now_date()
        self._instruments: Dict[str, Instrument] = {
            i["id"]: i for i in (
                {"id": "HPLC-1", "name": "HPLC System 1", "type": "HPLC", "location": "Lab A"},
                {"id": "HPLC-2", "name": "HPLC System 2", "type": "HPLC", "location": "Lab A"},
                {"id": "GC-1", "name": "Gas Chromatograph 1", "type": "GC", "location": "Lab B"},
                {"id": "UV-1", "name": "UV-Vis Spectrophotometer", "type": "UV", "location": "Lab C"},
            )}
        self._methods: Dict[str, Method] = {
            m["id"]: m for m in (
                {"id": "M-01", "name": "Assay by HPLC", "instrument_type": "HPLC",
                 "description": "Potency assay, C18 column", "duration_minutes": 120},
                {"id": "M-02", "name": "Impurity profile", "instrument_type": "HPLC",
                 "description": "Gradient impurity profiling", "duration_minutes": 120},
                {"id": "M-03", "name": "Residual solvents", "instrument_type": "GC",
                 "description": "Headspace GC-FID", "duration_minutes": 120},
                {"id": "M-04", "name": "UV absorbance", "instrument_type": "UV",
                 "description": "Single wavelength absorbance", "duration_minutes": 120},
            )}

        def rec(iid: str, days_ago: int, valid_days: int) -> CalibrationRecord:
            done = t - timedelta(days=days_ago)
            return {"instrument_id": iid, "performed_on": done.isoformat(),
                    "valid_until": (done + timedelta(days=valid_days)).isoformat(),
                    "valid_days": valid_days}

        self._calibrations: Dict[str, List[CalibrationRecord]] = {
            "HPLC-1": [rec("HPLC-1", 30, 90)],     # valid for ~60 more days
            "HPLC-2": [rec("HPLC-2", 120, 90)],    # expired ~30 days ago
            "GC-1": [rec("GC-1", 10, 180)],        # valid for ~170 more days
            "UV-1": [],                            # never calibrated
        }
        self._runs: Dict[str, Run] = {}
        self._run_counter = 0

    # ----- reads ---------------------------------------------------------- #
    def list_instruments(self) -> List[Instrument]:
        return [dict(i) for i in self._instruments.values()]

    def get_instrument(self, instrument_id: str) -> Optional[Instrument]:
        i = self._instruments.get(instrument_id)
        return dict(i) if i else None

    def get_calibrations(self, instrument_id: str) -> List[CalibrationRecord]:
        return [dict(r) for r in self._calibrations.get(instrument_id, [])]

    def get_method(self, method_id: str) -> Optional[Method]:
        m = self._methods.get(method_id)
        return dict(m) if m else None

    def get_run(self, run_id: str) -> Optional[Run]:
        r = self._runs.get(run_id)
        return dict(r) if r else None

    # ----- validation ----------------------------------------------------- #
    def validate_run(self, instrument_id: str, method_id: str,
                     start: Optional[datetime] = None) -> ActionResult:
        inst, meth = self._instruments.get(instrument_id), self._methods.get(method_id)
        out: List[Violation] = []
        if inst is None:
            out.append(Violation(ViolationCode.UNKNOWN_INSTRUMENT,
                                 f"Instrument {instrument_id} does not exist.", field="instrument_id"))
        if meth is None:
            out.append(Violation(ViolationCode.UNKNOWN_METHOD,
                                 f"Method {method_id} does not exist.", field="method_id"))
        if out:
            return ActionResult.blocked(out)

        if inst["type"] != meth["instrument_type"]:
            out.append(Violation(
                ViolationCode.METHOD_INCOMPATIBLE,
                f"{method_id} ({meth['name']}) needs a {meth['instrument_type']} instrument, "
                f"but {instrument_id} is a {inst['type']}.", field="method_id"))

        run_day = start.date() if start else self._now_date()
        recs = self._calibrations.get(instrument_id, [])
        if not recs:
            out.append(Violation(ViolationCode.CALIBRATION_MISSING,
                                 f"{instrument_id} has no calibration on record.", field="instrument_id"))
        else:
            latest = max(date.fromisoformat(r["valid_until"]) for r in recs)
            today = self._now_date()
            if latest < today:
                out.append(Violation(
                    ViolationCode.CALIBRATION_EXPIRED,
                    f"{instrument_id} calibration expired on {latest.isoformat()} "
                    f"({(today - latest).days} days ago).", field="instrument_id"))
            elif latest < run_day:
                out.append(Violation(
                    ViolationCode.CALIBRATION_EXPIRES_BEFORE_RUN,
                    f"{instrument_id} calibration expires on {latest.isoformat()}, "
                    f"before the requested run on {run_day.isoformat()}.", field="date"))
            elif (latest - run_day).days <= EXPIRING_SOON_DAYS:
                out.append(Violation(
                    ViolationCode.CALIBRATION_EXPIRING_SOON,
                    f"{instrument_id} calibration expires on {latest.isoformat()} "
                    f"({(latest - run_day).days} days after the run).",
                    severity=Severity.WARN, field="instrument_id"))

        if start is not None:
            end = start + timedelta(hours=RUN_HOURS)
            for r in self._runs.values():
                if r["instrument_id"] != instrument_id or r["status"] != "BOOKED":
                    continue
                rs = datetime.fromisoformat(r["start"])
                if start < rs + timedelta(hours=RUN_HOURS) and rs < end:
                    out.append(Violation(
                        ViolationCode.INSTRUMENT_BUSY,
                        f"{instrument_id} is already booked at {rs:%Y-%m-%d %H:%M} (run {r['run_id']}).",
                        field="time"))

        if any(v.blocking for v in out):
            return ActionResult.blocked(out)
        return ActionResult(ActionStatus.SUCCESS, "Run is allowed.", {}, out)

    def suggest_instruments(self, method_id: str,
                            start: Optional[datetime] = None) -> List[Instrument]:
        if method_id not in self._methods:
            return []
        return [dict(i) for i in self._instruments.values()
                if self.validate_run(i["id"], method_id, start).status == ActionStatus.SUCCESS]

    # ----- writes (always SIMULATED) -------------------------------------- #
    def book_run(self, instrument_id: str, method_id: str, sample_id: str,
                 start: datetime) -> ActionResult:
        check = self.validate_run(instrument_id, method_id, start)
        if check.status != ActionStatus.SUCCESS:
            return check  # re-validate at write time; never book a blocked run
        self._run_counter += 1
        run_id = f"R-{self._run_counter:03d}"
        run: Run = {"run_id": run_id, "instrument_id": instrument_id, "method_id": method_id,
                    "sample_id": sample_id, "start": start.strftime("%Y-%m-%dT%H:%M"),
                    "status": "BOOKED"}
        self._runs[run_id] = run
        return ActionResult.simulated("Stub backend: run recorded in memory only.",
                                      run_id=run_id, run=dict(run))

    def log_calibration(self, instrument_id: str, performed_on: date,
                        valid_days: int) -> ActionResult:
        if instrument_id not in self._instruments:
            return ActionResult.failed(f"Instrument {instrument_id} does not exist.")
        if not (1 <= valid_days <= 3650):
            return ActionResult.blocked([Violation(
                ViolationCode.INVALID_INPUT, "valid_days must be between 1 and 3650.",
                field="valid_days")])
        until = performed_on + timedelta(days=valid_days)
        record: CalibrationRecord = {"instrument_id": instrument_id,
                                     "performed_on": performed_on.isoformat(),
                                     "valid_until": until.isoformat(), "valid_days": valid_days}
        self._calibrations.setdefault(instrument_id, []).append(record)
        return ActionResult.simulated("Stub backend: calibration recorded in memory only.",
                                      calibration=dict(record))

    def cancel_run(self, run_id: str) -> ActionResult:
        run = self._runs.get(run_id)
        if run is None:
            return ActionResult.failed(f"Run {run_id} does not exist.")
        if run["status"] == "CANCELLED":
            return ActionResult.failed(f"Run {run_id} is already cancelled.")
        run["status"] = "CANCELLED"
        return ActionResult.simulated("Stub backend: cancellation applied in memory only.",
                                      run_id=run_id)
