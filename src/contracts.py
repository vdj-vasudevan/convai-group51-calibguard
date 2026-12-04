"""contracts.py - the agreement between the conversation layer and the backend.

The chat side (nlu / dialogue / responder) only ever talks to a `Backend`.
Shambu's real backend (store.py, validator.py, actions.py) and our
dev_stub_backend.py both implement this Protocol, so they are swappable.

Data crossing the boundary is plain JSON-friendly dicts (TypedDicts below) with
dates as ISO strings, because the real storage is JSON files.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, TypedDict, runtime_checkable


# --------------------------------------------------------------------------- #
# Status and result types
# --------------------------------------------------------------------------- #
class ActionStatus(str, Enum):
    """Outcome of a backend call. The chat layer may only say "done" for SUCCESS."""

    SUCCESS = "SUCCESS"                    # the backend really performed it
    SIMULATED = "SIMULATED"                # dry run / stub: nothing was persisted
    FAILED = "FAILED"                      # tried and could not (error, not found)
    BLOCKED = "BLOCKED"                    # a business rule forbids it (see violations)
    PENDING_APPROVAL = "PENDING_APPROVAL"  # accepted but waiting for a human approver


class Severity(str, Enum):
    BLOCK = "BLOCK"   # stops the run
    WARN = "WARN"     # allowed, but the user should know


class ViolationCode:
    """Stable machine-readable codes so the responder can phrase them well."""

    UNKNOWN_INSTRUMENT = "UNKNOWN_INSTRUMENT"
    UNKNOWN_METHOD = "UNKNOWN_METHOD"
    METHOD_INCOMPATIBLE = "METHOD_INCOMPATIBLE"
    CALIBRATION_MISSING = "CALIBRATION_MISSING"
    CALIBRATION_EXPIRED = "CALIBRATION_EXPIRED"
    CALIBRATION_EXPIRES_BEFORE_RUN = "CALIBRATION_EXPIRES_BEFORE_RUN"
    CALIBRATION_EXPIRING_SOON = "CALIBRATION_EXPIRING_SOON"   # WARN only
    INSTRUMENT_BUSY = "INSTRUMENT_BUSY"
    INVALID_INPUT = "INVALID_INPUT"


@dataclass(frozen=True)
class Violation:
    """One broken (or borderline) rule found while validating a run."""

    code: str
    message: str
    severity: Severity = Severity.BLOCK
    field: Optional[str] = None   # which input it relates to, e.g. "instrument_id"

    @property
    def blocking(self) -> bool:
        return self.severity == Severity.BLOCK

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message,
                "severity": self.severity.value, "field": self.field}


@dataclass
class ActionResult:
    """What every backend action/validation returns."""

    status: ActionStatus
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    violations: List[Violation] = field(default_factory=list)

    @property
    def blocking_violations(self) -> List[Violation]:
        return [v for v in self.violations if v.blocking]

    @property
    def warnings(self) -> List[Violation]:
        return [v for v in self.violations if not v.blocking]

    # Convenience constructors keep backend code short and consistent.
    @classmethod
    def success(cls, message: str = "", **data: Any) -> "ActionResult":
        return cls(ActionStatus.SUCCESS, message, dict(data))

    @classmethod
    def simulated(cls, message: str = "", **data: Any) -> "ActionResult":
        return cls(ActionStatus.SIMULATED, message, dict(data))

    @classmethod
    def failed(cls, message: str, **data: Any) -> "ActionResult":
        return cls(ActionStatus.FAILED, message, dict(data))

    @classmethod
    def blocked(cls, violations: List[Violation], message: str = "") -> "ActionResult":
        return cls(ActionStatus.BLOCKED, message, {}, list(violations))


# --------------------------------------------------------------------------- #
# Record shapes (plain dicts; keys documented here, dates are ISO strings)
# --------------------------------------------------------------------------- #
class Instrument(TypedDict, total=False):
    id: str            # "HPLC-1"
    name: str          # "HPLC System 1"
    type: str          # "HPLC" (matched against Method.instrument_type)
    location: str


class CalibrationRecord(TypedDict, total=False):
    instrument_id: str
    performed_on: str  # "2026-11-03"
    valid_until: str   # "2027-02-01"
    valid_days: int


class Method(TypedDict, total=False):
    id: str                 # "M-01"
    name: str               # "Assay by HPLC"
    instrument_type: str    # "HPLC"
    description: str
    duration_minutes: int


class Run(TypedDict, total=False):
    run_id: str             # "R-001"
    instrument_id: str
    method_id: str
    sample_id: str          # "S-101"
    start: str              # "2026-12-04T10:00"
    status: str             # "BOOKED" | "CANCELLED" | ...


# --------------------------------------------------------------------------- #
# Backend protocol
# --------------------------------------------------------------------------- #
@runtime_checkable
class Backend(Protocol):
    """Everything the chat layer needs from the real system.

    Reads return data (or None when not found). Writes and validation return an
    ActionResult whose status the responder reports honestly.
    """

    def list_instruments(self) -> List[Instrument]: ...

    def get_instrument(self, instrument_id: str) -> Optional[Instrument]: ...

    def get_calibrations(self, instrument_id: str) -> List[CalibrationRecord]: ...

    def get_method(self, method_id: str) -> Optional[Method]: ...

    def validate_run(self, instrument_id: str, method_id: str,
                     start: Optional[datetime] = None) -> ActionResult:
        """Dry check, no side effects. SUCCESS if allowed (may carry WARN
        violations); BLOCKED with violations if not. start=None checks
        compatibility and calibration as of today."""
        ...

    def suggest_instruments(self, method_id: str,
                            start: Optional[datetime] = None) -> List[Instrument]:
        """Instruments that are compatible with the method and pass validation."""
        ...

    def book_run(self, instrument_id: str, method_id: str, sample_id: str,
                 start: datetime) -> ActionResult:
        """Write. data must contain "run_id" on SUCCESS/SIMULATED/PENDING_APPROVAL."""
        ...

    def log_calibration(self, instrument_id: str, performed_on: date,
                        valid_days: int) -> ActionResult:
        """Write. Records a new calibration for the instrument."""
        ...

    def cancel_run(self, run_id: str) -> ActionResult:
        """Write. Cancels a booked run."""
        ...

    def get_run(self, run_id: str) -> Optional[Run]: ...
