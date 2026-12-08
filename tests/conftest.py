"""Shared fixtures (Member 3: Raj).

Most tests run twice, once against the dev stub backend and once against the real
backend (Shambu's src/actions.py). If the real backend has not been pushed yet,
the "real" runs are skipped automatically, not failed.

Honesty rule under test: a write is reported SUCCESS only when the backend says so.
So the expected status after a confirmed booking depends on the backend:
    stub -> SIMULATED        real -> SUCCESS
"""
from datetime import date, datetime

import pytest

from src.app import create_app
from src.dev_stub_backend import DevStubBackend

WRITE_OK = {"stub": "SIMULATED", "real": "SUCCESS"}
FIXED_NOW = datetime(2026, 12, 3, 9, 0)          # a Thursday; used by clock-injected tests


def make_backend(kind, tmp_path):
    if kind == "stub":
        return DevStubBackend()
    actions = pytest.importorskip("src.actions", reason="real backend not pushed yet")
    return actions.create_backend(data_dir=str(tmp_path / "data"))


@pytest.fixture(params=["stub", "real"])
def backend_kind(request):
    return request.param


@pytest.fixture
def backend(backend_kind, tmp_path):
    return make_backend(backend_kind, tmp_path)


@pytest.fixture
def client(backend):
    return create_app(backend=backend).test_client()


@pytest.fixture
def write_ok(backend_kind):
    return WRITE_OK[backend_kind]


class Chat:
    """Tiny helper: one conversation = one session_id."""

    def __init__(self, client, sid="s1"):
        self.client, self.sid = client, sid

    def __call__(self, message):
        r = self.client.post("/chat", json={"session_id": self.sid, "message": message})
        assert r.status_code == 200, r.get_data(as_text=True)
        body = r.get_json()
        assert set(body) >= {"reply", "status", "session_id"}
        assert body["session_id"] == self.sid
        return body


@pytest.fixture
def chat(client):
    return Chat(client)


@pytest.fixture
def fixed_manager():
    """Deterministic dialogue manager: stub data and clock both pinned to FIXED_NOW."""
    from src.dialogue import DialogueManager, DialogueState
    mgr = DialogueManager(DevStubBackend(today=FIXED_NOW.date()), clock=lambda: FIXED_NOW)
    return mgr, DialogueState("fixed")
