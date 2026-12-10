# CalibGuard: A Conversational Coordinator for Instrument Calibration and Sample Runs

BITS WILP, Conversational AI, Assignment 1 Phase I, Group 51

Team: VasuDeven, Shambu, Raj, Akshay

## 1. Introduction

Research labs depend on instruments (HPLC, GC, UV-Vis) that must be calibrated before they can produce trustworthy results. Booking a sample run on an instrument whose calibration has expired, or on an instrument that cannot run the chosen method, wastes samples and time and can invalidate results. CalibGuard is a chat assistant that lets lab staff book runs, check calibration status and log new calibrations in plain English, and that **blocks a run when the calibration is expired or the instrument is incompatible with the method**.

Two design goals shaped everything else. First, the assistant must be a reliable conversational partner: it must cope with missing information, ambiguity ("HPLC" could be HPLC-1 or HPLC-2) and follow-ups ("Can it run M-03?"). Second, it must be honest: it must never tell the user something was done unless the system really did it.

## 2. Scope and use cases

CalibGuard understands twelve intents: schedule a run, check calibration, check compatibility, method requirements, list instruments, log a calibration, cancel a run, run status, help, confirm, deny and unknown. Five use cases are demonstrated end to end:

- **UC1 Book a run:** one sentence with instrument, method, sample and time; validated, confirmed, booked.
- **UC2 Blocked by expired calibration:** the run is refused with the exact rule, and a valid alternative is offered.
- **UC3 Multi-turn:** "Is GC-1 calibrated?" followed by "Can it run M-03?" ("it" is GC-1).
- **UC4 Missing information:** the assistant asks only for what is missing and resolves the ambiguous "HPLC".
- **UC5 Log a new calibration:** a confirmed write that immediately changes what the instrument may do.

Transcripts are in `docs/use_cases.md`.

## 3. System architecture

The system has two halves joined by a single interface. The conversation layer (Flask API, NLU, dialogue manager, responder) turns messages into actions and replies. The backend (store, validator, actions) owns lab data and rules. They meet at the `Backend` Protocol in `contracts.py`, which is why a stub backend could be used until the real one existed.

<!-- DIAGRAM -->

A request to `POST /chat` is validated, the session's state is loaded, the NLU produces an intent and entities, and the dialogue manager decides what to do: fill slots, resolve pronouns, ask a clarifying question, run a read-only query, or prepare a write. Writes always stop for a yes/no confirmation first. The responder formats the reply and chooses its status. Detailed diagrams (high-level, component and sequence) are in `docs/architecture.md`.

| Decision | Choice | Reason |
|---|---|---|
| Web framework | Python and Flask | Course stack, easy to test with the test client |
| NLU | Regex rules and entity extractors | Lab IDs are highly structured; deterministic and explainable |
| Dialogue | Frame and slot filling with per-session state | Supports never re-asking, corrections, pronouns, confirmation |
| Backend coupling | typing.Protocol | Stub and real backend are independent and swappable |
| Storage | JSON files with atomic writes | Matches the brief; no database to run |

## 4. Conversation design

**NLU.** Ordered regular-expression rules detect the intent. Entity extraction handles instrument IDs in several spellings (HPLC-2, "hplc 2", hplc2), methods (M-03), samples (S-101), runs (R-001), dates and times ("tomorrow 10am", "2026-12-05 14:00", "next monday 9:30") and validity days. Matched text is blanked out so later rules cannot match it again (an ISO date's digits are never mistaken for a run ID).

**Dialogue.** Each session has a state holding the current task, its filled slots, any open clarification and the last instrument, method and run. New values override old ones, which makes corrections natural ("make it 11am"); any change forces a fresh confirmation. Pronouns fill only missing slots, from context. A family name with several matches opens a clarification, answered by a name, a number or "the first one".

**Honest replies.** Every reply carries one of seven statuses: SUCCESS, SIMULATED, FAILED, PENDING_APPROVAL, BLOCKED, CLARIFY, INFO. Only one function in the responder can produce SUCCESS, and only when the backend returned SUCCESS. A simulated write is reported as "I did NOT really book the run". Backend exceptions become FAILED replies.

## 5. Backend

**Data model.** Four JSON collections: instruments, methods, calibrations and runs. Synthetic seed data is dated relative to today, so it never goes stale: HPLC-1 and GC-1 are calibrated, HPLC-2 is expired, UV-1 has never been calibrated.

**Validator.** A run is refused when the instrument or method is unknown, the instrument type does not match the method, there is no calibration, the calibration has expired, the calibration expires before the run date, the start is in the past, or the instrument is already booked. A calibration expiring within seven days of the run is allowed with a warning.

**Actions.** The real backend re-validates at write time (the world may have changed since the user was asked), writes atomically, and records every write in an append-only audit log.

## 6. Interfaces

Besides `POST /chat`, `GET /health` and `POST /reset`, the app serves a chat web page, a calibration report (`GET /calibration-report`, JSON or CSV, classifying each instrument as valid, expiring soon, expired or never calibrated) and an audit endpoint (`GET /audit`). Errors are always JSON.

## 7. Testing and evaluation

The test suite has 225 tests: NLU unit tests, the five scenarios, multi-turn behaviour, negative and robustness cases, and backend rule tests run against both the stub and the real backend. A dedicated test scripts a backend to return each of the five action statuses and checks that the reply status always matches and that "Done" appears only for SUCCESS.

| Metric | Result |
|---|---|
| Intent accuracy (84 labelled utterances) | 84/84 |
| Entity slot accuracy (34 gold slots) | 34/34 |
| Use cases passing (stub and real backend) | 10/10 |
| Honesty check (reply status mirrors backend status) | 5/5 |
| POST /chat latency, in process (p50 / p95) | 0.23 ms / 0.29 ms |

These numbers are optimistic: the labelled utterances were written by the team that wrote the rules, so they show internal consistency rather than performance on unseen users. See `docs/metrics_results.md`.

## 8. Limitations and future work

- Rule-based NLU does not handle typos or free paraphrase, and recognises instruments only by known family prefixes.
- A bare hour such as "at 3" is read as 24-hour 03:00; only the first of several samples or instruments in one message is used.
- Switching topic mid-task discards the half-filled task.
- Compatibility is by instrument type only; there are no working hours, operators or maintenance windows.
- Sessions are in memory and unauthenticated; the JSON store is safe across threads but not across processes.
- Future work: an ML or hybrid NLU trained on collected utterances, spelling correction, user authentication, a database backend and richer scheduling rules.

## 9. Team contributions

| Member | Share | Contribution |
|---|---|---|
| VasuDeven | 25% | Flask /chat API, NLU, dialogue manager, responder, contracts, architecture, coordination |
| Shambu | 25% | JSON data model and store, validator, action layer, synthetic lab data |
| Raj | 25% | Scenario, negative and multi-turn tests, metrics, quality checks, screenshots, limitations |
| Akshay | 25% | Audit log, calibration report endpoint, chat web page, use cases, README, this report |
