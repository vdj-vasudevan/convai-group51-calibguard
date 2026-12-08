"""report.py - extra HTTP endpoints (Member 4: Akshay).

    GET /                      the chat web page (web/index.html)
    GET /calibration-report    calibration status of every instrument (JSON, or ?format=csv)
    GET /audit                 recent audit-log entries (?limit=50&action=book_run&status=BLOCKED)

Registered automatically by src/app.py when this file exists. Works with any
Backend (stub or real) because it only uses the Backend Protocol.
"""
from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request, send_from_directory

from .audit import AuditLog
from .dialogue import calibration_summary

bp = Blueprint("report", __name__)
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DEFAULT_SOON_DAYS = 30


def _int_arg(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.args.get(name, default))))
    except (TypeError, ValueError):
        return default


def build_report(backend, today: date, soon_days: int = DEFAULT_SOON_DAYS) -> dict:
    """Pure function (easy to test): one row per instrument + counts per state."""
    rows = []
    for inst in backend.list_instruments():
        s = calibration_summary(backend.get_calibrations(inst["id"]), today)
        state = s["state"]
        if state == "VALID" and s["days_left"] <= soon_days:
            state = "EXPIRING_SOON"
        rows.append({"instrument_id": inst["id"], "name": inst.get("name", ""), "type": inst.get("type", ""),
                     "state": state, "last_calibrated": s.get("performed_on"),
                     "valid_until": s.get("valid_until"), "days_left": s.get("days_left")})
    counts = {k: sum(1 for r in rows if r["state"] == k) for k in ("VALID", "EXPIRING_SOON", "EXPIRED", "NONE")}
    return {"generated_on": today.isoformat(), "expiring_soon_days": soon_days,
            "total": len(rows), "counts": counts, "instruments": rows}


@bp.get("/")
def chat_page():
    return send_from_directory(WEB_DIR, "index.html")


@bp.get("/calibration-report")
def calibration_report():
    ext = current_app.extensions["calibguard"]
    report = build_report(ext["backend"], date.today(), _int_arg("days", DEFAULT_SOON_DAYS, 1, 365))
    if request.args.get("format") == "csv":
        buf = io.StringIO()
        cols = ["instrument_id", "name", "type", "state", "last_calibrated", "valid_until", "days_left"]
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        w.writerows(report["instruments"])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=calibration_report.csv"})
    return jsonify(report)


@bp.get("/audit")
def audit():
    log = AuditLog()
    entries = log.read(_int_arg("limit", 50, 1, 500), request.args.get("action"), request.args.get("status"))
    note = "" if log.path.exists() else "No audit log yet. It is written by the real backend (CALIBGUARD_BACKEND=real)."
    return jsonify({"count": len(entries), "entries": entries, "note": note})
