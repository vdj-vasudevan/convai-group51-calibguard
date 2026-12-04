"""routes.py - the HTTP layer. Thin on purpose: validate input, call the dialogue
manager, return JSON. Every error path also returns JSON, never an HTML page."""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Tuple

from flask import Blueprint, Response, current_app, jsonify, request

from .responder import ReplyStatus

log = logging.getLogger("calibguard.routes")
bp = Blueprint("calibguard", __name__)

MAX_MESSAGE_CHARS = 1000
MAX_SESSION_ID_CHARS = 64


def _err(message: str, code: int, session_id: str = "") -> Tuple[Response, int]:
    """Same shape as a normal reply, plus an `error` field."""
    return jsonify({"reply": message, "status": ReplyStatus.FAILED.value,
                    "session_id": session_id, "error": message}), code


def _json_body() -> Dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.get("/health")
def health():
    ext = current_app.extensions["calibguard"]
    return jsonify({"status": "ok", "service": "calibguard", "backend": ext["backend_name"],
                    "sessions": len(ext["sessions"])})


@bp.post("/chat")
def chat():
    body = _json_body()
    if not body:
        return _err("Send a JSON body like {\"session_id\": \"abc\", \"message\": \"Is GC-1 calibrated?\"}.", 400)
    message = body.get("message")
    if not isinstance(message, str) or not message.strip():
        return _err("`message` must be a non-empty string.", 400, str(body.get("session_id") or ""))
    if len(message) > MAX_MESSAGE_CHARS:
        return _err(f"`message` is too long (max {MAX_MESSAGE_CHARS} characters).", 400)
    sid = body.get("session_id")
    if sid is None or sid == "":
        sid = uuid.uuid4().hex                      # new conversation; client should reuse this
    if not isinstance(sid, str) or len(sid) > MAX_SESSION_ID_CHARS:
        return _err(f"`session_id` must be a string of at most {MAX_SESSION_ID_CHARS} characters.", 400)

    ext = current_app.extensions["calibguard"]
    reply = ext["manager"].handle(ext["sessions"].get(sid), message)
    return jsonify({**reply.to_dict(), "session_id": sid})


@bp.post("/reset")
def reset():
    """With session_id: forget that conversation. Without: forget all conversations
    (and reset the backend if it supports reset(), e.g. the dev stub)."""
    ext = current_app.extensions["calibguard"]
    sid = _json_body().get("session_id")
    if sid:
        existed = ext["sessions"].reset(str(sid))
        text = "Conversation reset." if existed else "No conversation with that session_id; nothing to reset."
        return jsonify({"reply": text, "status": ReplyStatus.INFO.value, "session_id": str(sid)})
    n = ext["sessions"].reset_all()
    backend_reset = getattr(ext["backend"], "reset", None)
    if callable(backend_reset):
        backend_reset()
    return jsonify({"reply": f"Reset {n} conversation(s).", "status": ReplyStatus.INFO.value, "session_id": ""})
