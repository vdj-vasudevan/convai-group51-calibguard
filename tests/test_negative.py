"""Negative, robustness and honesty tests. The app must never crash and never over-claim."""
from datetime import date, datetime

import pytest

from src.app import create_app
from src.contracts import ActionResult, ActionStatus, Violation, ViolationCode
from src.dev_stub_backend import DevStubBackend


# ---------------- HTTP layer ----------------
def _post(client, **kw):
    return client.post("/chat", **kw)


@pytest.mark.parametrize("kwargs,code", [
    ({"data": "not json", "content_type": "application/json"}, 400),
    ({"data": "[1,2,3]", "content_type": "application/json"}, 400),
    ({"json": {}}, 400),
    ({"json": {"session_id": "a"}}, 400),
    ({"json": {"session_id": "a", "message": ""}}, 400),
    ({"json": {"session_id": "a", "message": "   "}}, 400),
    ({"json": {"session_id": "a", "message": 123}}, 400),
    ({"json": {"session_id": "a", "message": "x" * 1001}}, 400),
    ({"json": {"session_id": "s" * 65, "message": "help"}}, 400),
    ({"json": {"session_id": 5, "message": "help"}}, 400),
])
def test_bad_chat_requests_return_json_400(client, kwargs, code):
    r = _post(client, **kwargs)
    assert r.status_code == code and r.is_json
    body = r.get_json()
    assert body["status"] == "FAILED" and body["reply"]


def test_missing_session_id_gets_one(client):
    r = _post(client, json={"message": "help"})
    assert r.status_code == 200 and r.get_json()["session_id"]


def test_unknown_route_and_wrong_method_are_json(client):
    assert client.get("/nope").is_json and client.get("/nope").status_code == 404
    r = client.get("/chat")
    assert r.status_code == 405 and r.is_json


def test_health_and_reset(client):
    assert client.get("/health").get_json()["status"] == "ok"
    assert client.post("/reset").get_json()["status"] == "INFO"
    assert client.post("/reset", json={"session_id": "ghost"}).status_code == 200


# ---------------- conversation-level negatives ----------------
@pytest.mark.parametrize("msg,fragment", [
    ("Is HPLC-9 calibrated?", "HPLC-9"),
    ("Can GC-1 run M-99?", "M-99"),
    ("status of R-999", "R-999"),
    ("cancel R-999", "R-999"),
])
def test_unknown_ids_are_clarified_not_crashed(chat, msg, fragment):
    r = chat(msg)
    assert r["status"] == "CLARIFY" and fragment in r["reply"]


def test_past_time_is_rejected(chat):
    r = chat("Book HPLC-1 for M-01 on S-130 on 2020-01-01 10:00")
    assert r["status"] == "CLARIFY" and "past" in r["reply"]


def test_incompatible_method_blocks_booking(chat):
    r = chat("Book GC-1 for M-01 on S-131 tomorrow 10am")
    assert r["status"] == "BLOCKED" and "METHOD_INCOMPATIBLE" in r["reply"]


def test_double_booking_is_blocked_on_real_backend(chat, backend_kind):
    if backend_kind == "stub":
        pass   # the stub also checks conflicts, so this runs for both
    chat("Book HPLC-1 for M-01 on S-132 tomorrow 10am"); chat("yes")
    r = chat("Book HPLC-1 for M-02 on S-133 tomorrow 11am")
    assert r["status"] == "BLOCKED" and "INSTRUMENT_BUSY" in r["reply"]


@pytest.mark.parametrize("days", ["0", "99999"])
def test_invalid_validity_days(chat, days):
    r = chat(f"Log a calibration for UV-1 valid for {days} days")
    assert r["status"] == "CLARIFY" and "between 1 and 3650" in r["reply"]


def test_future_calibration_date_rejected(chat):
    r = chat("Log a calibration for UV-1 done on 2099-01-01 valid for 90 days")
    assert r["status"] == "CLARIFY" and "future" in r["reply"]


def test_confirm_with_nothing_pending(chat):
    assert chat("yes")["status"] == "INFO" and chat("no")["status"] == "INFO"


def test_gibberish_and_injection_text(chat):
    for text in ["asdf qwerty", "'; DROP TABLE runs;--", "<script>alert(1)</script>", "😀😀😀", "a" * 900]:
        assert chat(text)["status"] in {"CLARIFY", "INFO"}


def test_cancel_twice_reports_failure_honestly(chat, backend_kind):
    chat("Book HPLC-1 for M-01 on S-134 tomorrow 10am"); chat("yes")
    chat("cancel R-001"); chat("yes")
    r = chat("cancel R-001"); r2 = chat("yes")
    if backend_kind == "real":
        assert r["status"] == "PENDING_APPROVAL" and r2["status"] == "FAILED"   # already cancelled
    else:
        assert r2["status"] in {"FAILED", "SIMULATED"}


# ---------------- honesty: reply status must follow the backend's status ----------------
class ScriptedBackend(DevStubBackend):
    """Stub whose writes return whatever ActionResult we script."""

    def __init__(self, result):
        super().__init__()
        self.result = result

    def book_run(self, *a, **k):
        return self.result


def _book(backend):
    c = create_app(backend=backend).test_client()
    sid = "h"
    for m in ["Book HPLC-1 for M-01 on S-140 tomorrow 10am", "yes"]:
        r = c.post("/chat", json={"session_id": sid, "message": m}).get_json()
    return r


@pytest.mark.parametrize("backend_status,reply_status", [
    (ActionStatus.SUCCESS, "SUCCESS"),
    (ActionStatus.SIMULATED, "SIMULATED"),
    (ActionStatus.FAILED, "FAILED"),
    (ActionStatus.PENDING_APPROVAL, "PENDING_APPROVAL"),
    (ActionStatus.BLOCKED, "BLOCKED"),
])
def test_reply_status_mirrors_backend_status(backend_status, reply_status):
    result = ActionResult(backend_status, "scripted", {"run_id": "R-777"},
                          [Violation(ViolationCode.INSTRUMENT_BUSY, "busy")] if backend_status == ActionStatus.BLOCKED else [])
    r = _book(ScriptedBackend(result))
    assert r["status"] == reply_status
    if backend_status != ActionStatus.SUCCESS:
        assert not r["reply"].startswith("Done")           # never claims success
        assert "booked." not in r["reply"].split("It would have")[0] or backend_status == ActionStatus.SIMULATED


def test_backend_exception_becomes_failed_reply_and_app_survives():
    class Boom(DevStubBackend):
        def book_run(self, *a, **k):
            raise RuntimeError("disk on fire")
    c = create_app(backend=Boom()).test_client()
    for m in ["Book HPLC-1 for M-01 on S-141 tomorrow 10am"]:
        c.post("/chat", json={"session_id": "b", "message": m})
    r = c.post("/chat", json={"session_id": "b", "message": "yes"})
    assert r.status_code == 200 and r.get_json()["status"] == "FAILED"
    assert c.get("/health").status_code == 200                    # still alive
    assert "Done" not in r.get_json()["reply"]


def test_read_failure_becomes_failed_reply():
    class BadRead(DevStubBackend):
        def get_calibrations(self, *a):
            raise OSError("cannot read")
    c = create_app(backend=BadRead()).test_client()
    r = c.post("/chat", json={"session_id": "b", "message": "Is GC-1 calibrated?"})
    assert r.status_code == 200 and r.get_json()["status"] == "FAILED"
