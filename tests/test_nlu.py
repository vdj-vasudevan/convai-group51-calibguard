"""NLU unit tests: intents and entity extraction (no backend needed)."""
from datetime import datetime

import pytest

from src.nlu import NLU

NOW = datetime(2026, 12, 3, 9, 0)   # Thursday
nlu = NLU()


def parse(text, hint=None):
    return nlu.parse(text, now=NOW, hint_intent=hint)


@pytest.mark.parametrize("text,intent", [
    ("Book HPLC-1 for M-01 on S-101 tomorrow 10am", "schedule_run"),
    ("Schedule a run", "schedule_run"),
    ("I want to run M-02 on HPLC-1", "schedule_run"),
    ("reserve GC-1 for sample S-200", "schedule_run"),
    ("Is GC-1 calibrated?", "check_calibration"),
    ("When does HPLC-2 calibration expire?", "check_calibration"),
    ("Is UV-1 still valid?", "check_calibration"),
    ("Can it run M-03?", "check_compatibility"),
    ("Is GC-1 compatible with M-01?", "check_compatibility"),
    ("Can HPLC-1 handle M-02", "check_compatibility"),
    ("What does M-03 require?", "method_requirements"),
    ("Which instruments can run M-01?", "method_requirements"),
    ("List instruments", "list_instruments"),
    ("show all instruments", "list_instruments"),
    ("Log a new calibration for UV-1, valid for 90 days", "log_calibration"),
    ("I just calibrated GC-1", "log_calibration"),
    ("Record calibration done for HPLC-1 today", "log_calibration"),
    ("Cancel run R-001", "cancel_run"),
    ("cancel R-002", "cancel_run"),
    ("Status of R-001", "run_status"),
    ("what's the status of run R-003", "run_status"),
    ("help", "help"),
    ("hello", "help"),
    ("yes", "confirm"), ("Yes please", "confirm"), ("go ahead", "confirm"), ("ok", "confirm"),
    ("no", "deny"), ("nope", "deny"), ("never mind", "deny"), ("cancel that", "deny"),
    ("asdf qwerty", "unknown"),
    ("what is the weather", "unknown"),
])
def test_intents(text, intent):
    assert parse(text).intent == intent


@pytest.mark.parametrize("text,expected", [
    ("HPLC-2", "HPLC-2"), ("hplc 2", "HPLC-2"), ("HPLC2", "HPLC-2"), ("gc-1", "GC-1"), ("Gc 1", "GC-1"),
    ("use UV-1 please", "UV-1"),
])
def test_instrument_id_variants(text, expected):
    assert parse(text).entities["instrument_id"] == expected


def test_bare_family_is_not_an_id():
    e = parse("use HPLC").entities
    assert e["instrument_family"] == "HPLC" and "instrument_id" not in e


@pytest.mark.parametrize("text,key,value", [
    ("run M-03", "method_id", "M-03"), ("run m3", "method_id", "M-03"), ("method 12", "method_id", "M-12"),
    ("sample S-101", "sample_id", "S-101"), ("for sample 205", "sample_id", "S-205"),
    ("cancel R-001", "run_id", "R-001"), ("status of run 7x", None, None),
])
def test_id_entities(text, key, value):
    e = parse(text).entities
    if key:
        assert e[key] == value


@pytest.mark.parametrize("text,date,time", [
    ("tomorrow 10am", "2026-12-04", "10:00"),
    ("tomorrow at 2:30 pm", "2026-12-04", "14:30"),
    ("2026-12-05 14:00", "2026-12-05", "14:00"),
    ("2026-12-05T08:15", "2026-12-05", "08:15"),
    ("today at 5pm", "2026-12-03", "17:00"),
    ("day after tomorrow 9am", "2026-12-05", "09:00"),
    ("next monday 9:30", "2026-12-07", "09:30"),
    ("on friday", "2026-12-04", None),
    ("in 3 days", "2026-12-06", None),
    ("in 2 weeks at 11am", "2026-12-17", "11:00"),
    ("5 Dec 2026 at 3pm", "2026-12-05", "15:00"),
    ("December 20", "2026-12-20", None),
    ("1 Jan", "2027-01-01", None),            # already past this year -> next year
    ("12pm", None, "12:00"), ("12am", None, "00:00"), ("noon", None, "12:00"),
    ("at 9:30 pm", None, "21:30"),
])
def test_date_time(text, date, time):
    e = parse(text).entities
    assert e.get("date") == date
    assert e.get("time") == time


@pytest.mark.parametrize("text", ["2026-13-45", "31 Feb 2026", "25:99", "13pm"])
def test_invalid_dates_and_times_are_ignored(text):
    e = parse(text).entities
    assert "date" not in e and "time" not in e


@pytest.mark.parametrize("text,days", [
    ("valid for 90 days", 90), ("90 day validity", 90), ("valid 30 days", 30), ("good for 180 days", 180),
])
def test_valid_days(text, days):
    assert parse(text).entities["valid_days"] == days


def test_bare_days_only_with_log_context():
    assert parse("90 days", hint="log_calibration").entities["valid_days"] == 90
    assert "valid_days" not in parse("in 3 days").entities           # that is a date, not validity


def test_pronoun_and_bare_number():
    assert parse("Can it run M-03?").entities["pronoun"] is True
    assert parse("2").entities["bare_number"] == 2


def test_yes_no_with_content_is_not_confirmation():
    r = parse("No, use HPLC-1")
    assert r.intent not in ("deny", "confirm") and r.entities["instrument_id"] == "HPLC-1"


@pytest.mark.parametrize("text", ["", "   ", "\n", "!!!", "x" * 5000, "😀 HPLC-1 ✓", "'; DROP TABLE runs;--"])
def test_weird_input_never_raises(text):
    r = parse(text)
    assert r.intent in __import__("src.nlu", fromlist=["INTENTS"]).INTENTS
