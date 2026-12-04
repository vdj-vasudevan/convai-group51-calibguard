# CalibGuard

A chatbot that books lab sample runs and **blocks them when the instrument's calibration is expired or the instrument is incompatible with the method.**

BITS WILP Conversational AI, Group 51 (study purpose only).

## What it does

Talk to it in plain English:

- Book a run: "Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am"
- Check calibration: "Is GC-1 calibrated?"
- Check compatibility: "Can it run M-03?"
- Look up method requirements, list instruments, check or cancel a run
- Log a new calibration: "Log a new calibration for UV-1, valid for 90 days"

It keeps context across turns ("it" means the last instrument), asks for missing details, asks which instrument you mean when you say just "HPLC", and always asks for confirmation before any write.

## Project layout

```
src/
  app.py               Flask app factory, JSON error handlers, backend selection
  routes.py            /chat, /health, /reset
  dialogue.py          SessionStore, DialogueState, DialogueManager
  nlu.py               Rule/regex intent + entity extraction (12 intents)
  responder.py         Reply text and honest status labels
  contracts.py         Backend Protocol, ActionResult, Violation (the backend boundary)
  dev_stub_backend.py  In-memory backend; writes are SIMULATED
scripts/
  demo_usecases.py     Runs 5 demo conversations and prints transcripts
docs/
  architecture.md      Diagrams, request flow, design decisions
```

The real backend (`store.py`, `validator.py`, `actions.py`) plugs in through `contracts.py`. Until it lands, the dev stub is used.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python -m src.app            # http://127.0.0.1:5000
# or
flask --app src.app:create_app run
```

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `CALIBGUARD_BACKEND` | `stub` | `stub` = in-memory dev backend (writes SIMULATED). `real` = imports `src/actions.py` and calls `create_backend()` |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `5000` | Port |
| `LOG_LEVEL` | `INFO` | Logging level |

## API

| Endpoint | Body | Response |
|---|---|---|
| `POST /chat` | `{"session_id": "abc", "message": "Is GC-1 calibrated?"}` | `{reply, status, session_id}` |
| `GET /health` | none | `{status: "ok", service, backend, sessions}` |
| `POST /reset` | `{"session_id": "abc"}` (omit to reset everything) | `{reply, status: "INFO", session_id}` |

`session_id` is optional on the first message; the server generates one, and the client should reuse it. Messages are limited to 1000 characters. Errors come back as JSON with HTTP 400/404/405/500, never HTML.

```bash
curl -s localhost:5000/chat -H 'Content-Type: application/json' \
  -d '{"session_id":"demo","message":"Is GC-1 calibrated?"}'
```

### Reply statuses

| Status | Meaning |
|---|---|
| `SUCCESS` | Backend really did it |
| `SIMULATED` | Dry run, nothing saved |
| `FAILED` | Tried and failed, or internal error |
| `PENDING_APPROVAL` | Waiting for the user's confirmation or an approver |
| `BLOCKED` | A rule forbids it (expired calibration, incompatible method) |
| `CLARIFY` | More input needed |
| `INFO` | Read-only answer |

Only a backend `SUCCESS` can produce a `SUCCESS` reply, so the bot never claims a simulated, blocked or failed write was done.

## Demo

```bash
python scripts/demo_usecases.py
```

Runs five use cases through the HTTP layer (no server needed): a successful booking, a run blocked by expired calibration, multi-turn context, clarification of a missing or ambiguous instrument, and logging a calibration.

Stub seed data: HPLC-1 and GC-1 are calibrated, HPLC-2 is expired, UV-1 has no calibration on record.

## Docs

See [docs/architecture.md](docs/architecture.md) for the architecture, request flow and technology decisions.
