"""audit.py - append-only audit log of every write (Member 4: Akshay).

One JSON object per line (JSONL) so the file can be tailed, grepped or loaded
into a spreadsheet. Shambu's actions.py calls AuditLog.record() after every
book_run / log_calibration / cancel_run call that reaches it, whatever the outcome
(SUCCESS, BLOCKED, FAILED...). Note: the dialogue layer pre-validates and stops most
blocked bookings before they reach book_run, so those never appear here.

Event example:
    {"ts": "2026-12-03T10:15:02", "action": "book_run",
     "params": {"instrument_id": "HPLC-2", ...}, "status": "BLOCKED",
     "message": "Run is not allowed.", "violations": [{"code": "CALIBRATION_EXPIRED", ...}]}
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

log = logging.getLogger("calibguard.audit")


def default_path() -> str:
    """Same location actions.create_backend() uses, so the API reads what actions writes."""
    return os.environ.get("CALIBGUARD_AUDIT_FILE") or os.path.join(
        os.environ.get("CALIBGUARD_DATA_DIR", "data"), "audit.jsonl")


class AuditLog:
    def __init__(self, path: Union[str, Path, None] = None):
        self.path = Path(path or default_path())
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event: Dict[str, Any]) -> None:
        """Append one event (a timestamp is added if missing). Never edits old lines."""
        entry = {"ts": datetime.now().isoformat(timespec="seconds"), **event}
        line = json.dumps(entry, default=str)
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read(self, limit: int = 50, action: Optional[str] = None,
             status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Newest first. Skips unreadable lines instead of failing."""
        if not self.path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        with self._lock, open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    log.warning("skipping corrupt audit line")
        if action:
            rows = [r for r in rows if r.get("action") == action]
        if status:
            rows = [r for r in rows if r.get("status") == status.upper()]
        return rows[::-1][:max(1, limit)]
