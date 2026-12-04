"""app.py - Flask application factory.

    flask --app src.app:create_app run        (or)        python -m src.app

Backend selection (env CALIBGUARD_BACKEND):
    stub  (default)  in-memory dev stub, writes are SIMULATED
    real             src/actions.py must expose create_backend() -> Backend (Shambu's work)
"""
from __future__ import annotations

import importlib
import logging
import os
from typing import Optional

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from .contracts import Backend
from .dialogue import DialogueManager, SessionStore
from .responder import ReplyStatus
from .routes import bp

log = logging.getLogger("calibguard")


def load_backend(kind: Optional[str] = None) -> "tuple[Backend, str]":
    kind = (kind or os.environ.get("CALIBGUARD_BACKEND", "stub")).lower()
    if kind == "real":
        module = importlib.import_module(".actions", package=__package__)
        return module.create_backend(), "real"
    from .dev_stub_backend import DevStubBackend
    return DevStubBackend(), "stub"


def _register_optional(app: Flask) -> None:
    """Add Member 4's extras (chat page, /calibration-report, /audit) once src/report.py exists."""
    try:
        from .report import bp as report_bp
    except ModuleNotFoundError as exc:
        if exc.name != f"{__package__}.report":
            raise                      # a real import problem inside report.py: don't hide it
        return
    app.register_blueprint(report_bp)


def create_app(backend: Optional[Backend] = None, backend_kind: Optional[str] = None) -> Flask:
    """Build the app. Pass `backend` directly in tests; otherwise it is chosen from env."""
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    app = Flask(__name__)
    if backend is None:
        backend, name = load_backend(backend_kind)
    else:
        name = type(backend).__name__
    app.extensions["calibguard"] = {
        "backend": backend, "backend_name": name,
        "sessions": SessionStore(), "manager": DialogueManager(backend),
    }
    app.register_blueprint(bp)
    _register_optional(app)

    def _json_error(status: int, message: str):
        return jsonify({"reply": message, "status": ReplyStatus.FAILED.value,
                        "session_id": "", "error": message}), status

    @app.errorhandler(HTTPException)
    def _http_error(e: HTTPException):
        return _json_error(e.code or 500, e.description or e.name)

    @app.errorhandler(Exception)
    def _unhandled(e: Exception):
        log.exception("unhandled error")
        return _json_error(500, "Internal error. Nothing was changed; please try again.")

    return app


if __name__ == "__main__":
    create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")))
