#!/usr/bin/env python3
"""Runs the Phase I functional tests (use cases, multi-turn, negative/edge) against a fresh
real backend and writes the actual outputs to evidence/test_results.json and
evidence/transcripts.md. The Phase I report is built from these files.

    python scripts/collect_evidence.py
"""
import json
import os
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.actions import create_backend  # noqa: E402
from src.app import create_app  # noqa: E402
from src.dev_stub_backend import DevStubBackend  # noqa: E402

BOOK = "Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am"


class CrashingBackend(DevStubBackend):
    """Simulates an unavailable tool: every write raises."""
    def book_run(self, *a, **k):
        raise RuntimeError("backend unavailable")


def real_app():
    d = tempfile.mkdtemp(prefix="calibguard_ev_")
    return create_app(backend=create_backend(data_dir=d))


# (id, kind, title, app factory, messages, expected statuses, expected text in replies)
CASES = [
    ("T01", "scenario", "UC1 book a run, all checks pass", real_app,
     [BOOK, "yes"], ["PENDING_APPROVAL", "SUCCESS"], ["Run ID: R-001"]),
    ("T02", "scenario", "UC2 blocked by expired calibration", real_app,
     ["Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm"], ["BLOCKED"], ["CALIBRATION_EXPIRED"]),
    ("T03", "scenario", "UC2 recover: switch instrument, details kept", real_app,
     ["Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm", "use HPLC-1 instead", "yes"],
     ["BLOCKED", "PENDING_APPROVAL", "SUCCESS"], ["HPLC-1", "S-102"]),
    ("T04", "multi-turn", "UC3 pronoun 'it' resolves to GC-1", real_app,
     ["Is GC-1 calibrated?", "Can it run M-03?"], ["INFO", "INFO"], ["GC-1 is compatible with M-03"]),
    ("T05", "multi-turn", "UC4 ambiguity and missing slots, nothing re-asked", real_app,
     ["Schedule a run", "I want to use HPLC for M-01 with sample S-103", "HPLC-1", "tomorrow at 4pm", "yes"],
     ["CLARIFY", "CLARIFY", "CLARIFY", "PENDING_APPROVAL", "SUCCESS"], ["Which HPLC do you mean", "S-103"]),
    ("T06", "scenario", "UC5 log a new calibration", real_app,
     ["Log a new calibration for UV-1, valid for 90 days", "yes"], ["PENDING_APPROVAL", "SUCCESS"], ["UV-1"]),
    ("T07", "scenario", "Incompatible instrument and method", real_app,
     ["Book GC-1 for M-01 on sample S-104 tomorrow 11am"], ["BLOCKED"], ["METHOD_INCOMPATIBLE"]),
    ("T08", "scenario", "Instrument never calibrated", real_app,
     ["Book UV-1 for M-04 on sample S-105 tomorrow 9am"], ["BLOCKED"], ["CALIBRATION_MISSING"]),
    ("T09", "scenario", "Stub backend: write is SIMULATED, not SUCCESS", lambda: create_app(backend=DevStubBackend()),
     [BOOK, "yes"], ["PENDING_APPROVAL", "SIMULATED"], ["did NOT really book"]),
    ("N01", "negative", "Unknown instrument HPLC-9", real_app,
     ["Book HPLC-9 for M-01 on sample S-104 tomorrow 11am"], ["CLARIFY"], ["HPLC-9"]),
    ("N02", "negative", "Gibberish input", real_app, ["asdf qwerty zzz"], ["CLARIFY"], ["didn't understand"]),
    ("N03", "negative", "User declines at confirmation: nothing is booked", real_app,
     [BOOK, "no"], ["PENDING_APPROVAL", "INFO"], ["Nothing was changed"]),
    ("N04", "negative", "Double booking the same slot", real_app,
     [BOOK, "yes", "Book HPLC-1 for method M-01 on sample S-102 tomorrow 10am"], ["PENDING_APPROVAL", "SUCCESS", "BLOCKED"],
     ["INSTRUMENT_BUSY"]),
    ("N05", "negative", "Backend unavailable: no false success", lambda: create_app(backend=CrashingBackend()),
     [BOOK, "yes"], ["PENDING_APPROVAL", "FAILED"], []),
    ("N06", "negative", "Run date in the past", real_app,
     ["Book HPLC-1 for method M-01 on sample S-101 on 2020-01-01 10:00"], ["CLARIFY"], ["in the past"]),
]


def run_case(case):
    cid, kind, title, factory, msgs, exp_status, exp_text = case
    client = factory().test_client()
    turns = []
    for m in msgs:
        r = client.post("/chat", json={"session_id": cid, "message": m})
        j = r.get_json()
        turns.append({"user": m, "status": j["status"], "reply": j["reply"], "http": r.status_code})
    got = [t["status"] for t in turns]
    blob = " ".join(t["reply"] for t in turns)
    ok = got == exp_status and all(s.lower() in blob.lower() for s in exp_text)
    if cid == "N05":
        ok = ok and "done" not in turns[-1]["reply"].lower()
    return {"id": cid, "type": kind, "title": title, "expected": exp_status, "actual": got,
            "result": "PASS" if ok else "FAIL", "turns": turns}


def http_cases():
    c = real_app().test_client()
    out = []

    def rec(cid, title, expect, resp, extra_ok=True):
        j = resp.get_json(silent=True) or {}
        ok = resp.status_code == expect and bool(j) and j.get("status") == "FAILED" and extra_ok
        out.append({"id": cid, "type": "negative", "title": title, "expected": [f"HTTP {expect} JSON FAILED"],
                    "actual": [f"HTTP {resp.status_code} JSON {j.get('status')}"],
                    "result": "PASS" if ok else "FAIL",
                    "turns": [{"user": title, "status": j.get("status"), "reply": j.get("reply", ""),
                               "http": resp.status_code}]})
    rec("N07", "Empty message", 400, c.post("/chat", json={"session_id": "x", "message": ""}))
    rec("N08", "Malformed body (not JSON)", 400, c.post("/chat", data="bad", content_type="text/plain"))
    rec("N09", "Message over 1000 characters", 400, c.post("/chat", json={"session_id": "x", "message": "a" * 1001}))
    rec("N10", "Unknown URL returns JSON, not HTML", 404, c.get("/nope"))
    return out


def main():
    results = [run_case(c) for c in CASES] + http_cases()
    os.makedirs(os.path.join(ROOT, "evidence"), exist_ok=True)
    with open(os.path.join(ROOT, "evidence", "test_results.json"), "w") as f:
        json.dump({"generated": datetime.now().isoformat(timespec="minutes"), "results": results}, f, indent=2)
    lines = [f"# Transcripts and test results (generated {datetime.now():%Y-%m-%d %H:%M})\n"]
    for r in results:
        lines.append(f"## {r['id']} {r['title']}  [{r['result']}]\n")
        lines.append("```text")
        for t in r["turns"]:
            lines.append(f"USER: {t['user']}")
            lines.append(f"BOT : [{t['status']}] {t['reply']}")
        lines.append("```\n")
    with open(os.path.join(ROOT, "evidence", "transcripts.md"), "w") as f:
        f.write("\n".join(lines))
    for r in results:
        print(r["result"], r["id"], r["title"], r["actual"])
    return 0 if all(r["result"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
