# CalibGuard: Architecture

CalibGuard is a conversational coordinator for a research lab's instruments. Users book sample runs, check
calibration, and log new calibrations in plain English. **A run is blocked when the instrument's calibration is
expired or the instrument is incompatible with the method.**

This document covers the conversation layer (Member 1 / VasuDeven). The real backend (`store.py`,
`validator.py`, `actions.py`) is Shambu's and plugs in through `contracts.py`.

## 1. High-level architecture

```mermaid
flowchart LR
    U([User / chat client]) -- "POST /chat {session_id, message}" --> API

    subgraph Conv["Conversation layer (this doc)"]
        API["Flask API<br/>app.py + routes.py"]
        DM["Dialogue manager<br/>dialogue.py"]
        NLU["NLU (rules/regex)<br/>nlu.py"]
        RESP["Responder<br/>responder.py"]
        API --> DM
        DM --> NLU
        DM --> RESP
    end

    DM -- "Backend Protocol<br/>contracts.py" --> BE

    subgraph Back["Backend (Shambu)"]
        BE["actions.py"]
        VAL["validator.py"]
        ST["store.py"]
        BE --> VAL --> ST
        BE --> ST
    end

    ST --> DB[("JSON files")]
    STUB["dev_stub_backend.py<br/>(in-memory, writes SIMULATED)"] -. "swapped in until real backend lands" .-> DM
```

The only coupling between the two halves is the `Backend` Protocol and the `ActionResult` it returns.

## 2. Component diagram

```mermaid
flowchart TB
    subgraph app.py
        F["create_app()<br/>error handlers (JSON)"]
    end
    subgraph routes.py
        C["/chat"]
        H["/health"]
        R["/reset"]
    end
    subgraph dialogue.py
        SS["SessionStore<br/>(LRU, thread-safe)"]
        DS["DialogueState<br/>task, slots, clarification,<br/>last_instrument/method/run"]
        DMG["DialogueManager.handle()"]
        SS --> DS
    end
    subgraph nlu.py
        INT["Intent rules (12 intents)"]
        ENT["Entity extractors<br/>instrument, method, sample, run,<br/>date, time, validity days, pronoun"]
    end
    subgraph responder.py
        RP["Reply(text, status)"]
        AR["action_reply()<br/>only source of SUCCESS"]
    end
    subgraph contracts.py
        BP["Backend Protocol"]
        ARS["ActionStatus / ActionResult / Violation"]
    end

    F --> C & H & R
    C --> SS
    C --> DMG
    DMG --> INT & ENT
    DMG --> RP
    DMG --> BP
    BP --> ARS
    RP --> AR
    AR --> ARS
```

## 3. Request flow (`POST /chat`)

```mermaid
sequenceDiagram
    actor User
    participant API as routes.py /chat
    participant SS as SessionStore
    participant DM as DialogueManager
    participant NLU as nlu.py
    participant BE as Backend
    participant RS as Responder

    User->>API: {session_id, message}
    API->>API: validate JSON (400 + JSON error if bad)
    API->>SS: get(session_id)
    SS-->>API: DialogueState
    API->>DM: handle(state, message)
    DM->>NLU: parse(message, hint = current task)
    NLU-->>DM: intent + entities
    alt yes / no
        DM->>BE: book_run / log_calibration / cancel_run (only if awaiting confirmation)
        BE-->>DM: ActionResult(status)
        DM->>RS: action_reply(result)
        Note over RS: SUCCESS only if status == SUCCESS,<br/>SIMULATED says "NOT really done"
    else new request or slot answer
        DM->>DM: fill slots, resolve "it", resolve ambiguous HPLC
        DM->>BE: get_instrument / get_method / validate_run
        BE-->>DM: data / ActionResult
        alt slots missing or ambiguous
            DM->>RS: ask_missing / ask_instrument  (CLARIFY)
        else validation blocked
            DM->>RS: blocked_validation  (BLOCKED + alternatives)
        else write ready
            DM->>RS: confirm_request  (PENDING_APPROVAL)
        else read-only
            DM->>RS: report  (INFO)
        end
    end
    RS-->>DM: Reply(text, status)
    DM-->>API: Reply
    API-->>User: {reply, status, session_id}
```

Any exception inside `handle()` becomes a `FAILED` reply; the app never returns a stack trace or HTML.

## 4. Technology decisions

| Decision | Choice | Why |
|---|---|---|
| Language / web framework | Python 3 + Flask (app factory) | Course stack; tiny, easy to test with `app.test_client()` and to explain. |
| NLU | Hand-written regex rules + entity extractors | Deterministic and explainable; lab IDs (`HPLC-2`, `M-03`, `S-101`) are highly structured, so ML adds risk without benefit. No training data needed. |
| Dialogue management | Frame/slot filling with an explicit `Task` and per-session `DialogueState` | Directly supports "never re-ask", corrections, pronouns and confirmation; easy to trace turn by turn. |
| Session storage | In-memory LRU (`SessionStore`, 1000 sessions) | Sufficient for a coursework demo; swap for Redis if it ever needs to survive restarts. |
| Backend coupling | `typing.Protocol` (`Backend`) | Shambu and the stub can implement it independently with no shared base class. |
| Result honesty | `ActionStatus` enum + `ActionResult`; reply status chosen in `Responder` only | Prevents ever claiming success for a simulated, blocked or failed write. |
| Persistence | JSON files (backend side) | Matches the project brief; chat layer holds no lab data. |
| Errors | Flask error handlers return JSON; `handle()` catches everything | "App never crashes" requirement. |
| Dates/times | Parsed to ISO strings in NLU, relative to an injectable clock | Deterministic tests and demos (`DialogueManager(clock=...)`). |

## 5. Reply statuses

| Status | Meaning | Produced when |
|---|---|---|
| `SUCCESS` | Backend really did it | `ActionResult.status == SUCCESS` (only via `action_reply`) |
| `SIMULATED` | Dry run, nothing saved | Backend returned `SIMULATED` (the dev stub always does for writes) |
| `FAILED` | Tried and failed / internal error | Backend `FAILED`, bad request, or caught exception |
| `PENDING_APPROVAL` | Waiting for the user (or an approver) | Confirmation prompt before any write; backend `PENDING_APPROVAL` |
| `BLOCKED` | A rule forbids it | Validation or write returned violations; "would be blocked" answers |
| `CLARIFY` | Need more input | Missing slots, ambiguous `HPLC`, unknown id, did not understand |
| `INFO` | Read-only answer | Calibration status, requirements, instrument list, run status, help |

## 6. Module interfaces

### `contracts.py`
```python
class ActionStatus(str, Enum): SUCCESS, SIMULATED, FAILED, BLOCKED, PENDING_APPROVAL
@dataclass Violation(code, message, severity=BLOCK|WARN, field=None)
@dataclass ActionResult(status, message="", data={}, violations=[])

class Backend(Protocol):
    list_instruments() -> list[Instrument]
    get_instrument(instrument_id) -> Instrument | None
    get_calibrations(instrument_id) -> list[CalibrationRecord]
    get_method(method_id) -> Method | None
    validate_run(instrument_id, method_id, start: datetime | None = None) -> ActionResult
    suggest_instruments(method_id, start: datetime | None = None) -> list[Instrument]
    book_run(instrument_id, method_id, sample_id, start: datetime) -> ActionResult   # data["run_id"]
    log_calibration(instrument_id, performed_on: date, valid_days: int) -> ActionResult
    cancel_run(run_id) -> ActionResult
    get_run(run_id) -> Run | None
```
Records are plain dicts with ISO date strings (`Instrument`, `CalibrationRecord`, `Method`, `Run` TypedDicts
document the keys). Violation codes live in `ViolationCode` (e.g. `CALIBRATION_EXPIRED`, `METHOD_INCOMPATIBLE`).

### `nlu.py`
```python
NLU(families=("HPLC","GC","UV",...)).parse(text, now=None, hint_intent=None) -> NLUResult(intent, entities, text, rule)
```
Intents: `schedule_run, check_calibration, check_compatibility, method_requirements, list_instruments,
log_calibration, cancel_run, run_status, help, confirm, deny, unknown`.

### `dialogue.py`
```python
SessionStore.get(session_id) -> DialogueState ; .reset(session_id) ; .reset_all()
DialogueManager(backend, nlu=None, responder=None, clock=datetime.now).handle(state, text) -> Reply
```
Required slots per intent are in `REQUIRED` (e.g. `schedule_run` needs instrument, method, sample, date, time).
Writes (`schedule_run`, `log_calibration`, `cancel_run`) always pass through a confirmation turn.

### `responder.py`
```python
Reply(text, status: ReplyStatus).to_dict() -> {"reply", "status"}
Responder.action_reply(intent, slots, result: ActionResult) -> Reply   # the only SUCCESS source
```

### `app.py` / `routes.py`
```
create_app(backend=None, backend_kind=None) -> Flask
POST /chat   {session_id?, message}  ->  {reply, status, session_id}
GET  /health                         ->  {status: "ok", backend, sessions}
POST /reset  {session_id?}           ->  {reply, status: "INFO", session_id}   # no id = reset everything
```
Backend choice: env `CALIBGUARD_BACKEND=stub` (default) or `real`; `real` imports `src/actions.py` and calls
`create_backend()`. Errors: JSON `{reply, status: "FAILED", session_id, error}` with HTTP 400/404/405/500.

