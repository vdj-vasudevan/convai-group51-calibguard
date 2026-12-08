"""store.py - JSON-file persistence and synthetic lab data (Member 2: Shambu).

One JSON file per collection inside `data_dir`:
    instruments.json  methods.json  calibrations.json  runs.json

Design notes (good to explain in the video):
  * Writes are atomic: write to a temp file, then os.replace() it over the real
    one, so a crash can never leave a half-written JSON file.
  * A re-entrant lock makes read-modify-write cycles (e.g. "next run id") safe
    when Flask serves requests on several threads.
  * Missing files are created from the synthetic seed. Seed dates are RELATIVE
    to today, so demos never go stale ("calibrated 30 days ago, valid 90 days").
  * Records use the shapes documented in contracts.py (ISO date strings).
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

COLLECTIONS = ("instruments", "methods", "calibrations", "runs")


class StoreError(Exception):
    """Storage problem (corrupt JSON, unwritable disk). Actions turn it into FAILED."""


def seed_data(today: Optional[date] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Synthetic lab data. Mirrors the dev stub so demos behave the same."""
    t = today or date.today()

    def cal(iid: str, days_ago: int, valid_days: int) -> Dict[str, Any]:
        done = t - timedelta(days=days_ago)
        return {"instrument_id": iid, "performed_on": done.isoformat(),
                "valid_until": (done + timedelta(days=valid_days)).isoformat(), "valid_days": valid_days}

    return {
        "instruments": [
            {"id": "HPLC-1", "name": "HPLC System 1", "type": "HPLC", "location": "Lab A"},
            {"id": "HPLC-2", "name": "HPLC System 2", "type": "HPLC", "location": "Lab A"},
            {"id": "GC-1", "name": "Gas Chromatograph 1", "type": "GC", "location": "Lab B"},
            {"id": "UV-1", "name": "UV-Vis Spectrophotometer", "type": "UV", "location": "Lab C"},
        ],
        "methods": [
            {"id": "M-01", "name": "Assay by HPLC", "instrument_type": "HPLC",
             "description": "Potency assay, C18 column", "duration_minutes": 120},
            {"id": "M-02", "name": "Impurity profile", "instrument_type": "HPLC",
             "description": "Gradient impurity profiling", "duration_minutes": 120},
            {"id": "M-03", "name": "Residual solvents", "instrument_type": "GC",
             "description": "Headspace GC-FID", "duration_minutes": 120},
            {"id": "M-04", "name": "UV absorbance", "instrument_type": "UV",
             "description": "Single wavelength absorbance", "duration_minutes": 120},
        ],
        "calibrations": [
            cal("HPLC-1", 30, 90),    # valid ~60 more days
            cal("HPLC-2", 120, 90),   # EXPIRED ~30 days ago
            cal("GC-1", 10, 180),     # valid ~170 more days
            # UV-1: deliberately no calibration on record
        ],
        "runs": [],
    }


class Store:
    def __init__(self, data_dir: Union[str, Path] = "data", today: Optional[date] = None):
        self.dir = Path(data_dir)
        self._today = today
        self._lock = threading.RLock()
        self.dir.mkdir(parents=True, exist_ok=True)
        seed = seed_data(self._today)
        with self._lock:
            for name in COLLECTIONS:
                if not self._path(name).exists():
                    self._write(name, seed[name])

    # ----- low level ------------------------------------------------------ #
    def _path(self, name: str) -> Path:
        return self.dir / f"{name}.json"

    def _read(self, name: str) -> List[Dict[str, Any]]:
        try:
            with self._lock, open(self._path(name), "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return []
        except (json.JSONDecodeError, OSError) as exc:
            raise StoreError(f"cannot read {name}.json: {exc}") from exc
        if not isinstance(data, list):
            raise StoreError(f"{name}.json must contain a JSON list")
        return data

    def _write(self, name: str, rows: List[Dict[str, Any]]) -> None:
        try:
            with self._lock:
                fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=f".{name}.", suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(rows, f, indent=2)
                os.replace(tmp, self._path(name))
        except OSError as exc:
            raise StoreError(f"cannot write {name}.json: {exc}") from exc

    # ----- instruments / methods ------------------------------------------ #
    def instruments(self) -> List[Dict[str, Any]]:
        return self._read("instruments")

    def instrument(self, instrument_id: str) -> Optional[Dict[str, Any]]:
        return next((i for i in self.instruments() if i["id"] == instrument_id), None)

    def methods(self) -> List[Dict[str, Any]]:
        return self._read("methods")

    def method(self, method_id: str) -> Optional[Dict[str, Any]]:
        return next((m for m in self.methods() if m["id"] == method_id), None)

    # ----- calibrations --------------------------------------------------- #
    def calibrations(self, instrument_id: str) -> List[Dict[str, Any]]:
        return [c for c in self._read("calibrations") if c["instrument_id"] == instrument_id]

    def add_calibration(self, record: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            rows = self._read("calibrations")
            rows.append(record)
            self._write("calibrations", rows)
        return record

    # ----- runs ----------------------------------------------------------- #
    def runs(self) -> List[Dict[str, Any]]:
        return self._read("runs")

    def run(self, run_id: str) -> Optional[Dict[str, Any]]:
        return next((r for r in self.runs() if r["run_id"] == run_id), None)

    def add_run(self, instrument_id: str, method_id: str, sample_id: str, start_iso: str) -> Dict[str, Any]:
        with self._lock:
            rows = self._read("runs")
            nxt = 1 + max([int(r["run_id"].split("-")[1]) for r in rows] or [0])
            run = {"run_id": f"R-{nxt:03d}", "instrument_id": instrument_id, "method_id": method_id,
                   "sample_id": sample_id, "start": start_iso, "status": "BOOKED"}
            rows.append(run)
            self._write("runs", rows)
        return run

    def update_run(self, run_id: str, **changes: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            rows = self._read("runs")
            for r in rows:
                if r["run_id"] == run_id:
                    r.update(changes)
                    self._write("runs", rows)
                    return r
        return None

    # ----- maintenance ---------------------------------------------------- #
    def reset(self) -> None:
        """Replace every file with fresh seed data (used by scripts/seed_data.py and tests)."""
        seed = seed_data(self._today)
        with self._lock:
            for name in COLLECTIONS:
                self._write(name, seed[name])
