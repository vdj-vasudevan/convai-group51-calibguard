#!/usr/bin/env python3
"""Quality metrics for CalibGuard (Member 3: Raj).

    python scripts/metrics.py            # prints a report and writes docs/metrics_results.md

Measures:
  1. Intent accuracy          tests/data/utterances.json (labelled)
  2. Entity extraction        tests/data/entities.json   (gold slots, clock pinned to 2026-12-03)
  3. Scenario pass rate       the 5 use cases, on the stub and (if present) the real backend
  4. Honesty check            reply status must mirror the backend status (5 backend statuses)
  5. Latency                  p50/p95/max of POST /chat over many turns
"""
import json
import os
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.app import create_app  # noqa: E402
from src.contracts import ActionResult, ActionStatus, Violation, ViolationCode  # noqa: E402
from src.dev_stub_backend import DevStubBackend  # noqa: E402
from src.nlu import NLU  # noqa: E402

NOW = datetime(2026, 12, 3, 9, 0)
DATA = os.path.join(ROOT, "tests", "data")


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def intent_metrics():
    nlu, rows = NLU(), load("utterances.json")
    per, wrong = defaultdict(lambda: [0, 0]), []
    for r in rows:
        got = nlu.parse(r["text"], now=NOW).intent
        per[r["intent"]][1] += 1
        if got == r["intent"]:
            per[r["intent"]][0] += 1
        else:
            wrong.append((r["text"], r["intent"], got))
    ok = sum(v[0] for v in per.values())
    return {"total": len(rows), "correct": ok, "per_intent": dict(per), "wrong": wrong}


def entity_metrics():
    nlu, rows = NLU(), load("entities.json")
    slots_ok = slots_total = full = 0
    wrong = []
    for r in rows:
        got = nlu.parse(r["text"], now=NOW).entities
        bad = {k: (v, got.get(k)) for k, v in r["entities"].items() if got.get(k) != v}
        slots_total += len(r["entities"])
        slots_ok += len(r["entities"]) - len(bad)
        full += not bad
        if bad:
            wrong.append((r["text"], bad))
    return {"utterances": len(rows), "full_match": full, "slots_total": slots_total,
            "slots_correct": slots_ok, "wrong": wrong}


SCENARIOS = {
    "UC1 book OK": [("Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am", "PENDING_APPROVAL"), ("yes", "WRITE")],
    "UC2 blocked (expired calibration)": [("Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm", "BLOCKED")],
    "UC3 multi-turn pronoun": [("Is GC-1 calibrated?", "INFO"), ("Can it run M-03?", "INFO")],
    "UC4 missing info + ambiguity": [("Schedule a run", "CLARIFY"), ("I want to use HPLC for M-01 with sample S-103", "CLARIFY"),
                                     ("HPLC-1", "CLARIFY"), ("tomorrow at 4pm", "PENDING_APPROVAL"), ("yes", "WRITE")],
    "UC5 log calibration": [("Log a new calibration for UV-1, valid for 90 days", "PENDING_APPROVAL"), ("yes", "WRITE")],
}


def backends():
    out = [("stub", lambda: DevStubBackend(), "SIMULATED")]
    try:
        from src.actions import create_backend
        out.append(("real", lambda: create_backend(data_dir=tempfile.mkdtemp()), "SUCCESS"))
    except ImportError:
        pass
    return out


def scenario_metrics():
    res = {}
    for name, make, write_status in backends():
        for uc, steps in SCENARIOS.items():
            c = create_app(backend=make()).test_client()
            good = True
            for msg, want in steps:
                got = c.post("/chat", json={"session_id": uc, "message": msg}).get_json()["status"]
                good &= got == (write_status if want == "WRITE" else want)
            res[(name, uc)] = good
    return res


def honesty_metrics():
    class Scripted(DevStubBackend):
        def __init__(self, result):
            super().__init__()
            self.result = result

        def book_run(self, *a, **k):
            return self.result

    ok, rows = 0, []
    for st in ActionStatus:
        viol = [Violation(ViolationCode.INSTRUMENT_BUSY, "busy")] if st == ActionStatus.BLOCKED else []
        c = create_app(backend=Scripted(ActionResult(st, "scripted", {"run_id": "R-777"}, viol))).test_client()
        for m in ("Book HPLC-1 for M-01 on S-1000 tomorrow 10am", "yes"):
            r = c.post("/chat", json={"session_id": "h", "message": m}).get_json()
        claims_done = r["reply"].startswith("Done")
        good = r["status"] == st.value and (claims_done == (st == ActionStatus.SUCCESS))
        ok += good
        rows.append((st.value, r["status"], claims_done, good))
    return {"ok": ok, "total": len(rows), "rows": rows}


def latency_metrics(n=300):
    c = create_app(backend=DevStubBackend()).test_client()
    msgs = ["Is GC-1 calibrated?", "Can it run M-03?", "List instruments", "What does M-01 require?", "help",
            "Is HPLC calibrated?", "2", "Book HPLC-1 for M-01 on S-1 tomorrow 10am", "no"]
    times = []
    for i in range(n):
        t = time.perf_counter()
        c.post("/chat", json={"session_id": f"lat{i % 20}", "message": msgs[i % len(msgs)]})
        times.append((time.perf_counter() - t) * 1000)
    times.sort()
    return {"n": n, "p50": statistics.median(times), "p95": times[int(n * 0.95) - 1], "max": times[-1]}


def render(i, e, s, h, lat):
    L = ["# Metrics results", "", f"Generated by `python scripts/metrics.py` on {datetime.now():%Y-%m-%d %H:%M}.", ""]
    L += ["## Intent accuracy", "", f"**{i['correct']}/{i['total']} = {100 * i['correct'] / i['total']:.1f}%** "
          f"on {i['total']} labelled utterances.", "", "| Intent | Correct | Total |", "|---|---|---|"]
    L += [f"| {k} | {v[0]} | {v[1]} |" for k, v in sorted(i["per_intent"].items())]
    if i["wrong"]:
        L += ["", "Misclassified:", ""] + [f"- \"{t}\": expected `{w}`, got `{g}`" for t, w, g in i["wrong"]]
    L += ["", "## Entity extraction", "",
          f"Slot accuracy **{e['slots_correct']}/{e['slots_total']} = {100 * e['slots_correct'] / e['slots_total']:.1f}%**; "
          f"{e['full_match']}/{e['utterances']} utterances fully correct (clock pinned to 2026-12-03)."]
    if e["wrong"]:
        L += ["", "Mistakes:", ""] + [f"- \"{t}\": (expected, got) {b}" for t, b in e["wrong"]]
    L += ["", "## Scenario pass rate", "", "| Backend | Use case | Result |", "|---|---|---|"]
    L += [f"| {b} | {u} | {'PASS' if ok else 'FAIL'} |" for (b, u), ok in s.items()]
    L += ["", "## Honesty check (reply status mirrors backend status)", "",
          f"**{h['ok']}/{h['total']}**", "", "| Backend returned | Reply status | Said \"Done\" | OK |", "|---|---|---|---|"]
    L += [f"| {a} | {b} | {c} | {'yes' if d else 'NO'} |" for a, b, c, d in h["rows"]]
    L += ["", "## Latency (POST /chat, stub backend, in-process)", "",
          f"n={lat['n']}: p50 {lat['p50']:.2f} ms, p95 {lat['p95']:.2f} ms, max {lat['max']:.2f} ms.", ""]
    return "\n".join(L)


def main():
    i, e, s, h, lat = intent_metrics(), entity_metrics(), scenario_metrics(), honesty_metrics(), latency_metrics()
    text = render(i, e, s, h, lat)
    print(text)
    out = os.path.join(ROOT, "docs", "metrics_results.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"\nWritten to {os.path.relpath(out, ROOT)}")
    failed = (i["correct"] < i["total"] or e["slots_correct"] < e["slots_total"]
              or not all(s.values()) or h["ok"] != h["total"])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
