"""Multi-turn behaviour: context, slot memory, corrections, clarification, isolation."""
from conftest import Chat


def test_never_reasks_given_slots(chat):
    chat("Schedule a run")
    chat("HPLC-1 and M-01")
    r = chat("sample S-110")
    assert r["status"] == "CLARIFY"
    tail = r["reply"].split("still need")[1]
    assert "instrument" not in tail and "method" not in tail and "sample" not in tail
    assert "date" in tail and "time" in tail


def test_date_and_time_can_arrive_separately(chat):
    chat("Book HPLC-1 for M-01 on S-111")
    r = chat("tomorrow")
    assert r["status"] == "CLARIFY" and "time" in r["reply"].split("still need")[1]
    assert chat("at 3pm")["status"] == "PENDING_APPROVAL"


def test_pronoun_resolves_to_last_instrument_and_method(chat):
    chat("Is GC-1 calibrated?")
    assert "GC-1" in chat("Can it run M-03?")["reply"]
    # "book it" now means GC-1 + M-03 (both carried over); only sample/date/time are asked
    r = chat("book it")
    assert r["status"] == "CLARIFY" and "GC-1" in r["reply"] and "M-03" in r["reply"]
    assert "instrument" not in r["reply"].split("still need")[1]


def test_pronoun_without_context_asks_instead_of_guessing(chat):
    r = chat("Is it calibrated?")
    assert r["status"] == "CLARIFY" and "instrument" in r["reply"]


def test_correction_overrides_slot_and_requires_reconfirmation(chat, write_ok):
    assert chat("Book HPLC-1 for M-01 on S-120 tomorrow 10am")["status"] == "PENDING_APPROVAL"
    r = chat("make it 11am")
    assert r["status"] == "PENDING_APPROVAL" and "11:00" in r["reply"]
    assert chat("yes")["status"] == write_ok


def test_yes_does_not_book_until_all_checks_pass(chat):
    chat("Book HPLC-2 for M-01 on S-121 tomorrow 10am")        # blocked (expired)
    assert chat("yes")["status"] == "INFO"


def test_clarification_answered_by_number_and_ordinal(client):
    a, b = Chat(client, "a"), Chat(client, "b")
    a("Is HPLC calibrated?")
    assert "HPLC-2" in a("2")["reply"]
    b("Is HPLC calibrated?")
    assert "HPLC-1" in b("the first one")["reply"]


def test_unanswered_clarification_is_repeated(chat):
    assert chat("Is HPLC calibrated?")["status"] == "CLARIFY"
    r = chat("blah blah")
    assert r["status"] == "CLARIFY" and "HPLC-1" in r["reply"]
    assert chat("yes")["status"] == "CLARIFY"                  # yes cannot pick an instrument


def test_topic_switch_drops_old_task(chat):
    chat("Schedule a run")
    r = chat("Is GC-1 calibrated?")
    assert r["status"] == "INFO" and "GC-1" in r["reply"]


def test_deny_cancels_pending_write_and_nothing_is_booked(chat):
    chat("Book HPLC-1 for M-01 on S-122 tomorrow 10am")
    assert chat("no")["status"] == "INFO"
    assert chat("yes")["status"] == "INFO"                    # nothing left to confirm


def test_sessions_are_isolated(client):
    a, b = Chat(client, "alice"), Chat(client, "bob")
    a("Is GC-1 calibrated?")
    r = b("Can it run M-03?")                                 # bob never mentioned an instrument
    assert r["status"] == "CLARIFY"


def test_reset_clears_context(client):
    a = Chat(client, "r1")
    a("Is GC-1 calibrated?")
    client.post("/reset", json={"session_id": "r1"})
    assert a("Can it run M-03?")["status"] == "CLARIFY"


def test_log_calibration_slot_filling(chat):
    r = chat("Log a new calibration for UV-1")
    assert r["status"] == "CLARIFY" and "validity" in r["reply"]
    r = chat("90")                                            # bare number answers the question
    assert r["status"] == "PENDING_APPROVAL" and "90" in r["reply"]


def test_cancel_flow(chat, write_ok):
    chat("Book HPLC-1 for M-01 on S-123 tomorrow 10am"); chat("yes")
    r = chat("cancel R-001")
    assert r["status"] == "PENDING_APPROVAL"
    assert chat("yes")["status"] == write_ok
