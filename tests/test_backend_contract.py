"""Backend rules, checked through the Backend Protocol on the stub AND the real backend."""
from datetime import date, datetime, timedelta

import pytest

from src.contracts import ActionStatus, Backend, ViolationCode


def tomorrow(hour=10):
    return datetime.combine(date.today() + timedelta(days=1), datetime.min.time()).replace(hour=hour)


def codes(result):
    return {v.code for v in result.violations}


def test_implements_protocol(backend):
    assert isinstance(backend, Backend)


def test_reads(backend):
    ids = {i["id"] for i in backend.list_instruments()}
    assert {"HPLC-1", "HPLC-2", "GC-1", "UV-1"} <= ids
    assert backend.get_instrument("GC-1")["type"] == "GC"
    assert backend.get_instrument("NOPE-1") is None
    assert backend.get_method("M-03")["instrument_type"] == "GC"
    assert backend.get_method("M-99") is None
    assert backend.get_run("R-999") is None
    assert backend.get_calibrations("UV-1") == []


def test_valid_run_is_allowed(backend):
    r = backend.validate_run("HPLC-1", "M-01", tomorrow())
    assert r.status == ActionStatus.SUCCESS and not r.blocking_violations


def test_expired_calibration_blocks(backend):
    r = backend.validate_run("HPLC-2", "M-01", tomorrow())
    assert r.status == ActionStatus.BLOCKED and ViolationCode.CALIBRATION_EXPIRED in codes(r)


def test_missing_calibration_blocks(backend):
    assert ViolationCode.CALIBRATION_MISSING in codes(backend.validate_run("UV-1", "M-04", tomorrow()))


def test_incompatible_method_blocks(backend):
    assert ViolationCode.METHOD_INCOMPATIBLE in codes(backend.validate_run("GC-1", "M-01", tomorrow()))


def test_unknown_ids_block(backend):
    assert ViolationCode.UNKNOWN_INSTRUMENT in codes(backend.validate_run("X-1", "M-01", tomorrow()))
    assert ViolationCode.UNKNOWN_METHOD in codes(backend.validate_run("HPLC-1", "M-99", tomorrow()))


def test_calibration_expiring_before_run_blocks(backend):
    far = datetime.now() + timedelta(days=100)       # HPLC-1 is valid ~60 more days
    r = backend.validate_run("HPLC-1", "M-01", far)
    assert r.status == ActionStatus.BLOCKED and ViolationCode.CALIBRATION_EXPIRES_BEFORE_RUN in codes(r)


def test_suggest_instruments_only_returns_valid_ones(backend):
    assert [i["id"] for i in backend.suggest_instruments("M-01", tomorrow())] == ["HPLC-1"]
    assert backend.suggest_instruments("M-99") == []


def test_write_status_is_honest(backend, backend_kind):
    r = backend.book_run("HPLC-1", "M-01", "S-900", tomorrow())
    assert r.status == (ActionStatus.SIMULATED if backend_kind == "stub" else ActionStatus.SUCCESS)
    run = backend.get_run(r.data["run_id"])
    assert run["status"] == "BOOKED" and run["sample_id"] == "S-900"


def test_book_run_revalidates_at_write_time(backend):
    r = backend.book_run("HPLC-2", "M-01", "S-901", tomorrow())       # caller skipped validate_run
    assert r.status == ActionStatus.BLOCKED


def test_overlap_is_blocked_adjacent_is_allowed(backend):
    assert backend.book_run("HPLC-1", "M-01", "S-902", tomorrow(10)).status != ActionStatus.BLOCKED
    assert backend.validate_run("HPLC-1", "M-02", tomorrow(11)).status == ActionStatus.BLOCKED   # overlaps
    assert backend.validate_run("HPLC-1", "M-02", tomorrow(12)).status == ActionStatus.SUCCESS   # back-to-back


def test_cancel_frees_the_slot(backend):
    rid = backend.book_run("HPLC-1", "M-01", "S-903", tomorrow(10)).data["run_id"]
    assert backend.cancel_run(rid).status in (ActionStatus.SUCCESS, ActionStatus.SIMULATED)
    assert backend.get_run(rid)["status"] == "CANCELLED"
    assert backend.validate_run("HPLC-1", "M-02", tomorrow(11)).status == ActionStatus.SUCCESS
    assert backend.cancel_run(rid).status == ActionStatus.FAILED       # already cancelled
    assert backend.cancel_run("R-999").status == ActionStatus.FAILED


def test_log_calibration_unblocks_instrument(backend):
    assert backend.validate_run("UV-1", "M-04", tomorrow()).status == ActionStatus.BLOCKED
    r = backend.log_calibration("UV-1", date.today(), 90)
    assert r.status in (ActionStatus.SUCCESS, ActionStatus.SIMULATED)
    assert backend.validate_run("UV-1", "M-04", tomorrow()).status == ActionStatus.SUCCESS


@pytest.mark.parametrize("days", [0, -5, 3651])
def test_log_calibration_rejects_bad_days(backend, days):
    assert backend.log_calibration("UV-1", date.today(), days).status == ActionStatus.BLOCKED


def test_log_calibration_unknown_instrument(backend):
    assert backend.log_calibration("X-9", date.today(), 90).status in (ActionStatus.FAILED, ActionStatus.BLOCKED)


# ---------------- real-backend-only: persistence and storage failures ----------------
@pytest.fixture
def real_dir(tmp_path):
    pytest.importorskip("src.actions", reason="real backend not pushed yet")
    return tmp_path / "data"


def test_real_data_survives_restart(real_dir):
    from src.actions import create_backend
    b1 = create_backend(data_dir=str(real_dir))
    rid = b1.book_run("HPLC-1", "M-01", "S-950", tomorrow()).data["run_id"]
    b2 = create_backend(data_dir=str(real_dir))                      # "restart": new objects, same files
    assert b2.get_run(rid)["sample_id"] == "S-950"
    assert b2.book_run("HPLC-1", "M-02", "S-951", tomorrow(14)).data["run_id"] != rid   # ids keep counting


def test_real_corrupt_json_gives_failed_not_crash(real_dir):
    from src.actions import create_backend
    b = create_backend(data_dir=str(real_dir))
    (real_dir / "runs.json").write_text("{ this is not json")
    r = b.book_run("HPLC-1", "M-01", "S-960", tomorrow())
    assert r.status == ActionStatus.FAILED
    assert b.validate_run("HPLC-1", "M-01", tomorrow()).status == ActionStatus.FAILED
