#!/usr/bin/env python3
"""Runs CalibGuard's 5 demo use cases through the real HTTP layer (Flask test
client, so no server needs to be started) and prints readable transcripts.

    python scripts/demo_usecases.py

Uses the dev stub backend: reads are realistic, writes show up as SIMULATED.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.app import create_app  # noqa: E402
from src.dev_stub_backend import DevStubBackend  # noqa: E402

USE_CASES = [
    ("UC1  Book a run (every check passes)",
     ["Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am", "yes"]),
    ("UC2  Run blocked by an expired calibration",
     ["Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm", "use HPLC-1 instead", "yes"]),
    ("UC3  Multi-turn context: \"it\" means the last instrument",
     ["Is GC-1 calibrated?", "Can it run M-03?", "And can it run M-01?"]),
    ("UC4  Missing info and ambiguous instrument -> clarification",
     ["Schedule a run", "I want to use HPLC for M-01 with sample S-103", "HPLC-1", "tomorrow at 4pm", "yes"]),
    ("UC5  Log a new calibration",
     ["Log a new calibration for UV-1, valid for 90 days", "yes", "Is UV-1 calibrated?"]),
]


def main() -> int:
    client = create_app(backend=DevStubBackend()).test_client()
    for n, (title, messages) in enumerate(USE_CASES, start=1):
        print("=" * 78)
        print(title)
        print("=" * 78)
        sid = f"demo-uc{n}"
        for msg in messages:
            resp = client.post("/chat", json={"session_id": sid, "message": msg})
            body = resp.get_json()
            print(f"\nUSER : {msg}")
            reply = body["reply"].replace("\n", "\n       ")
            print(f"BOT  : [{body['status']}] {reply}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
