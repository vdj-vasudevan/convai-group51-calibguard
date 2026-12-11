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
  audit.py report.py   audit log; chat page, /calibration-report and /audit
  dialogue.py          SessionStore, DialogueState, DialogueManager
  nlu.py               Rule/regex intent + entity extraction (12 intents)
  responder.py         Reply text and honest status labels
  contracts.py         Backend Protocol, ActionResult, Violation (the backend boundary)
  store.py             JSON files under data/, atomic writes, built-in synthetic seed
  validator.py         Blocks expired, missing, or incompatible runs; warns when calibration expires within 7 days
  actions.py           Real backend. create_backend() is what the app calls for CALIBGUARD_BACKEND=real
  dev_stub_backend.py  In-memory backend; writes are SIMULATED
scripts/
  demo_usecases.py     Runs 5 demo conversations and prints transcripts
  seed_data.py         Rewrites data/*.json from the built-in seed in store.py
  metrics.py           Intent/entity accuracy, scenario pass rate, honesty, latency
  build_report_pdf.py  Builds docs/final_report.pdf from docs/final_report.md
web/index.html         Chat page served at GET /
docs/
  architecture.md      Diagrams, request flow, design decisions
  use_cases.md         Five use-case transcripts
  quality_and_limitations.md  What is tested, results, known gaps
  metrics_results.md   Last run of scripts/metrics.py
  final_report.md      Written report (PDF alongside it)
tests/
  test_*.py            NLU, scenarios, multi-turn, negatives, backend contract
  data/                Labelled utterances and gold entities for metrics
pytest.ini             pytest: tests/ on the path, quiet by default
data/
  instruments.json     Instruments (id, name, type, location)
  methods.json         Methods (id, name, instrument_type, description, duration_minutes)
  calibrations.json    Calibration records (instrument_id, performed_on, valid_until, valid_days)
  runs.json            Booked and cancelled runs
```

The real backend is `store.py`, `validator.py`, and `actions.py`. It implements the `Backend` protocol in `contracts.py`. The default is still the dev stub; set `CALIBGUARD_BACKEND=real` to use the JSON store. Writes go through the validator again at save time, and a run is saved only when the result is `SUCCESS`.

## Prerequisites

Python 3.11 or newer, `pip`, and a terminal. No database, API key, model download or internet access is needed at run time. A `.env.example` lists the optional environment variables (there are no secrets).

## Dependency note

`requirements.txt` has only what the app and tests need (`flask>=3.0`, `pytest>=8.0`). Building the report PDF additionally needs `reportlab` (`pip install reportlab`); screenshots were captured with Playwright. Neither is needed to run or test the app. Results in the report were produced with Python 3.11.5, Flask 3.0.0, Werkzeug 3.1.8 and pytest 9.2.0.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python -m src.app            # http://127.0.0.1:5000/  (chat page, stub backend; on macOS use PORT=5001)
# or
flask --app src.app:create_app run
```

Real backend (reads and writes `data/*.json`):

```bash
CALIBGUARD_BACKEND=real python -m src.app
```

On Windows PowerShell:

```powershell
$env:CALIBGUARD_BACKEND = "real"; python -m src.app
```

`GET /health` then reports `"backend": "real"`. A confirmed booking returns status `SUCCESS` and is appended to `data/runs.json`.

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `CALIBGUARD_BACKEND` | `stub` | `stub` = in-memory dev backend (writes SIMULATED). `real` = imports `src/actions.py` and calls `create_backend()` |
| `CALIBGUARD_DATA_DIR` | `data` | Folder for the JSON files when the real backend is on |
| `CALIBGUARD_AUDIT_FILE` | `<data dir>/audit.jsonl` | Append-only JSONL written by the real backend after each write. A failed audit does not undo the booking |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `5000` | Port |
| `LOG_LEVEL` | `INFO` | Logging level |

## API

| Endpoint | Body | Response |
|---|---|---|
| `POST /chat` | `{"session_id": "abc", "message": "Is GC-1 calibrated?"}` | `{reply, status, session_id}` |
| `GET /health` | none | `{status: "ok", service, backend, sessions}` |
| `POST /reset` | `{"session_id": "abc"}` (omit to reset everything) | `{reply, status: "INFO", session_id}` |
| `GET /` | none | chat web page |
| `GET /calibration-report` | query `days` (default 30), `format=csv` optional | calibration state of every instrument |
| `GET /audit` | query `limit` (default 50), `action`, `status` | audit log of writes (real backend) |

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

Stub seed data: HPLC-1 and GC-1 are calibrated, HPLC-2 is expired, UV-1 has no calibration on record. The demo uses the stub, not the JSON files.

## Expected input and output

| You type | You get |
|---|---|
| `Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am` | `PENDING_APPROVAL` asking to confirm; after `yes`, `SUCCESS` with a run ID (`SIMULATED` on the stub) |
| `Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm` | `BLOCKED`, `CALIBRATION_EXPIRED`, with HPLC-1 suggested |
| `Is GC-1 calibrated?` then `Can it run M-03?` | `INFO` twice; "it" means GC-1 |
| `asdf qwerty` | `CLARIFY` with example phrases; no crash |

## Tests and metrics

After `pip install -r requirements.txt` (Flask and pytest):

```bash
pytest
python scripts/metrics.py
```

`pytest` runs the suite twice where it talks to a backend: once against the in-memory stub (`SIMULATED` writes) and once against `src/actions.py` (`SUCCESS` writes, JSON files in a temp dir). `python scripts/metrics.py` prints intent/entity accuracy, use-case pass rate, the honesty check, and latency, then writes `docs/metrics_results.md`.

See [docs/quality_and_limitations.md](docs/quality_and_limitations.md) for what each file covers.

## Lab data

With `CALIBGUARD_BACKEND=real`, the store keeps one JSON file per collection. If a file is missing, `Store` creates it from the built-in seed. To put that seed back (this overwrites the files):

```bash
python scripts/seed_data.py --dir data
```

The built-in seed is the demo set: HPLC-1, HPLC-2, GC-1 and UV-1; methods M-01 to M-04; HPLC-1 and GC-1 calibrated, HPLC-2 expired, UV-1 with no calibration; `runs.json` empty. Dates are relative to the day the seed runs. The JSON files are generated at first start and are git-ignored, so each machine starts from a clean seed.

Rules the validator applies, in order: the instrument and method must exist, the instrument type must match the method, a calibration must exist and still be valid on the run date, a calibration that expires within 7 days of the run is a warning only, the start must not be in the past, and the instrument must not already be booked across that method's duration.

## Evidence for the Phase I report

`python scripts/collect_evidence.py` runs the use cases and negative tests and writes `evidence/test_results.json` and `evidence/transcripts.md`. Screenshots are in `evidence/screenshots/`. `python scripts/build_phase1_report.py` builds `report/Group_51_A1_PhaseI_Report.pdf`. Individual contributions and commit IDs are in `CONTRIBUTIONS.md`; the video link is in `STREAM_LINK.txt`.

## Limitations

Rule-based NLU (no typo or paraphrase handling), compatibility by instrument type only, in-memory sessions without authentication, JSON storage for a single process, English only. Details in `docs/quality_and_limitations.md`.

## Docs

See [docs/architecture.md](docs/architecture.md) for the architecture, request flow and technology decisions, [docs/use_cases.md](docs/use_cases.md) for the five use cases, [docs/quality_and_limitations.md](docs/quality_and_limitations.md) for tests and known gaps, [docs/metrics_results.md](docs/metrics_results.md) for the latest metrics run, and [docs/final_report.pdf](docs/final_report.pdf) for the written report.

## Team (Group 51)

| Member | Registration No. | Part |
|---|---|---|
| VASU DEVAN S (coordinator) | 2025AA05328 | Flask API, NLU, dialogue manager, responder, contracts, architecture |
| SHAMBULINGAPPA VEERAPPA BANDIVADA | 2025AA05708 | JSON store, validator, actions, synthetic lab data |
| SAKSHAM RAJ | 2025AA05062 | Scenario, negative and multi-turn tests, metrics, quality checks, limitations |
| AKSHAYA BASAYYA HIREMATH | 2025AA05308 | Audit log, calibration report endpoint, chat web page, use cases, README, final report |
