"""The five project use cases end-to-end through POST /chat, on both backends."""
import pytest


def test_uc1_book_ok(chat, write_ok):
    r = chat("Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am")
    assert r["status"] == "PENDING_APPROVAL"                     # asks before writing
    assert "HPLC-1" in r["reply"] and "S-101" in r["reply"]
    r = chat("yes")
    assert r["status"] == write_ok
    assert "R-001" in r["reply"]
    if write_ok == "SIMULATED":
        assert "NOT really" in r["reply"]                        # honest about the dry run
    else:
        assert r["reply"].startswith("Done")


def test_uc2_blocked_by_expired_calibration(chat):
    r = chat("Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm")
    assert r["status"] == "BLOCKED"
    assert "CALIBRATION_EXPIRED" in r["reply"] and "HPLC-2" in r["reply"]
    assert "HPLC-1" in r["reply"]                               # offers a valid alternative
    assert chat("yes")["status"] == "INFO"                      # nothing pending, so nothing booked


def test_uc2_recover_with_alternative(chat, write_ok):
    chat("Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm")
    r = chat("use HPLC-1 instead")
    assert r["status"] == "PENDING_APPROVAL" and "HPLC-1" in r["reply"] and "S-102" in r["reply"]
    assert chat("yes")["status"] == write_ok


def test_uc3_multi_turn_pronoun(chat):
    r = chat("Is GC-1 calibrated?")
    assert r["status"] == "INFO" and "GC-1" in r["reply"] and "calibrated" in r["reply"]
    r = chat("Can it run M-03?")
    assert r["status"] == "INFO" and r["reply"].startswith("Yes") and "GC-1" in r["reply"]


def test_uc3_incompatible_method_is_blocked(chat):
    chat("Is GC-1 calibrated?")
    r = chat("Can it run M-01?")
    assert r["status"] == "BLOCKED" and "METHOD_INCOMPATIBLE" in r["reply"]


def test_uc4_missing_info_then_clarify_then_book(chat, write_ok):
    r = chat("Schedule a run")
    assert r["status"] == "CLARIFY" and "instrument" in r["reply"] and "sample" in r["reply"]
    r = chat("I want to use HPLC for M-01 with sample S-103")
    assert r["status"] == "CLARIFY" and "HPLC-1" in r["reply"] and "HPLC-2" in r["reply"]   # ambiguity
    r = chat("HPLC-1")
    assert r["status"] == "CLARIFY" and "date" in r["reply"] and "sample" not in r["reply"].split("still need")[1]
    r = chat("tomorrow at 4pm")
    assert r["status"] == "PENDING_APPROVAL"
    assert chat("yes")["status"] == write_ok


def test_uc5_log_calibration(chat, write_ok):
    r = chat("Log a new calibration for UV-1, valid for 90 days")
    assert r["status"] == "PENDING_APPROVAL" and "90" in r["reply"]
    assert chat("yes")["status"] == write_ok
    assert "calibrated" in chat("Is UV-1 calibrated?")["reply"]  # the write is visible afterwards


def test_uc5_blocked_before_and_unblocked_after_calibration(chat, write_ok):
    assert chat("Book UV-1 for M-04 on S-300 tomorrow 10am")["status"] == "BLOCKED"   # never calibrated
    chat("Log a calibration for UV-1 valid for 90 days"); chat("yes")
    assert chat("Book UV-1 for M-04 on S-300 tomorrow 10am")["status"] == "PENDING_APPROVAL"


def test_other_intents(chat):
    assert chat("help")["status"] == "INFO"
    assert "HPLC-1" in chat("list instruments")["reply"]
    assert "GC" in chat("What does M-03 require?")["reply"]
