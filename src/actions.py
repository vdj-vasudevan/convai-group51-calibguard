"""actions.py - the real Backend implementation (Member 2: Shambu).

Glues store.py (data) and validator.py (rules) into the `Backend` Protocol from
contracts.py. The chat layer calls this and reports exactly the status returned,
so the rule here is: only return SUCCESS when the data really was written.

    create_backend()  <- called by src/app.py when CALIBGUARD_BACKEND=real

Environment:
    CALIBGUARD_DATA_DIR    folder for the JSON files (default "data")
    CALIBGUARD_AUDIT_FILE  audit log path (default "<data dir>/audit.jsonl"); only used
                           if Member 4's src/audit.py exists

Audit hook: every write (book_run, log_calibration, cancel_run) calls
`audit(event_dict)` if one is configured. A failing audit never breaks the action.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional

from .contracts import ActionResult, ActionStatus, Instrument, Run, Violation, ViolationCode
from .store import Store, StoreError
from .validator import Validator

log = logging.getLogger("calibguard.actions")
Audit = Callable[[Dict[str, Any]], None]


class RealBackend:
    def __init__(self, store: Store, validator: Optional[Validator] = None,
                 audit: Optional[Audit] = None, clock: Callable[[], datetime] = datetime.now):
        self.store = store
        self.validator = validator or Validator(store, clock)
        self._audit_sink = audit
        self.clock = clock

    # ----- reads ---------------------------------------------------------- #
    def list_instruments(self) -> List[Instrument]:
        return self.store.instruments()

    def get_instrument(self, instrument_id: str) -> Optional[Instrument]:
        return self.store.instrument(instrument_id)

    def get_calibrations(self, instrument_id: str):
        return self.store.calibrations(instrument_id)

    def get_method(self, method_id: str):
        return self.store.method(method_id)

    def get_run(self, run_id: str) -> Optional[Run]:
        return self.store.run(run_id)

    # ----- validation (no side effects) ----------------------------------- #
    def validate_run(self, instrument_id: str, method_id: str,
                     start: Optional[datetime] = None) -> ActionResult:
        try:
            violations = self.validator.check(instrument_id, method_id, start)
        except StoreError as exc:
            return ActionResult.failed(f"Storage error: {exc}")
        if any(v.blocking for v in violations):
            return ActionResult.blocked(violations, "Run is not allowed.")
        return ActionResult(ActionStatus.SUCCESS, "Run is allowed.", {}, violations)

    def suggest_instruments(self, method_id: str, start: Optional[datetime] = None) -> List[Instrument]:
        if self.store.method(method_id) is None:
            return []
        return [i for i in self.store.instruments()
                if self.validate_run(i["id"], method_id, start).status == ActionStatus.SUCCESS]

    # ----- writes --------------------------------------------------------- #
    def book_run(self, instrument_id: str, method_id: str, sample_id: str, start: datetime) -> ActionResult:
        params = {"instrument_id": instrument_id, "method_id": method_id, "sample_id": sample_id,
                  "start": start.strftime("%Y-%m-%dT%H:%M")}
        try:
            # Re-validate at write time: the world may have changed since the user was asked.
            check = self.validate_run(instrument_id, method_id, start)
            if check.status != ActionStatus.SUCCESS:
                return self._done("book_run", params, check)
            run = self.store.add_run(instrument_id, method_id, sample_id, params["start"])
            result = ActionResult(ActionStatus.SUCCESS, f"Run {run['run_id']} booked.",
                                  {"run_id": run["run_id"], "run": run}, check.violations)
        except StoreError as exc:
            result = ActionResult.failed(f"Storage error, nothing was booked: {exc}")
        return self._done("book_run", params, result)

    def log_calibration(self, instrument_id: str, performed_on: date, valid_days: int) -> ActionResult:
        params = {"instrument_id": instrument_id, "performed_on": performed_on.isoformat(),
                  "valid_days": valid_days}
        try:
            if self.store.instrument(instrument_id) is None:
                result = ActionResult.blocked([Violation(ViolationCode.UNKNOWN_INSTRUMENT,
                                                         f"Instrument {instrument_id} does not exist.",
                                                         field="instrument_id")])
            elif not 1 <= valid_days <= 3650:
                result = ActionResult.blocked([Violation(ViolationCode.INVALID_INPUT,
                                                         "valid_days must be between 1 and 3650.",
                                                         field="valid_days")])
            elif performed_on > self.clock().date():
                result = ActionResult.blocked([Violation(ViolationCode.INVALID_INPUT,
                                                         "Calibration date cannot be in the future.",
                                                         field="date")])
            else:
                from datetime import timedelta
                rec = {"instrument_id": instrument_id, "performed_on": performed_on.isoformat(),
                       "valid_until": (performed_on + timedelta(days=valid_days)).isoformat(),
                       "valid_days": valid_days}
                self.store.add_calibration(rec)
                result = ActionResult(ActionStatus.SUCCESS, "Calibration recorded.", {"calibration": rec})
        except StoreError as exc:
            result = ActionResult.failed(f"Storage error, nothing was recorded: {exc}")
        return self._done("log_calibration", params, result)

    def cancel_run(self, run_id: str) -> ActionResult:
        params = {"run_id": run_id}
        try:
            run = self.store.run(run_id)
            if run is None:
                result = ActionResult.failed(f"Run {run_id} does not exist.")
            elif run["status"] != "BOOKED":
                result = ActionResult.failed(f"Run {run_id} is already {run['status'].lower()}.")
            else:
                self.store.update_run(run_id, status="CANCELLED")
                result = ActionResult(ActionStatus.SUCCESS, f"Run {run_id} cancelled.", {"run_id": run_id})
        except StoreError as exc:
            result = ActionResult.failed(f"Storage error, nothing was cancelled: {exc}")
        return self._done("cancel_run", params, result)

    # ----- audit ---------------------------------------------------------- #
    def _done(self, action: str, params: Dict[str, Any], result: ActionResult) -> ActionResult:
        if self._audit_sink:
            try:
                self._audit_sink({"action": action, "params": params, "status": result.status.value,
                                  "message": result.message,
                                  "violations": [v.to_dict() for v in result.violations]})
            except Exception:  # auditing must never break the real action
                log.exception("audit sink failed")
        return result


def create_backend(data_dir: Optional[str] = None, audit: Optional[Audit] = None) -> RealBackend:
    """Factory used by src/app.py (CALIBGUARD_BACKEND=real)."""
    data_dir = data_dir or os.environ.get("CALIBGUARD_DATA_DIR", "data")
    if audit is None:
        try:                                    # Member 4's audit log, if it has been pushed
            from .audit import AuditLog
            audit = AuditLog(os.environ.get("CALIBGUARD_AUDIT_FILE", os.path.join(data_dir, "audit.jsonl"))).record
        except ImportError:
            audit = None
    return RealBackend(Store(data_dir), audit=audit)
