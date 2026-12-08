#!/usr/bin/env python3
"""Regenerate the synthetic lab data (dates relative to today).

    python scripts/seed_data.py            # writes ./data/*.json  (overwrites!)
    python scripts/seed_data.py --dir /tmp/labdata
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.store import Store  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dir", default="data")
    args = p.parse_args()
    Store(args.dir).reset()
    print(f"Seeded synthetic lab data into {args.dir}/ (instruments, methods, calibrations, runs).")


if __name__ == "__main__":
    main()
