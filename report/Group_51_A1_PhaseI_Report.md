# CalibGuard: Research-Laboratory Instrument-Calibration and Sample-Run Coordinator

BITS Pilani WILP | Conversational AI (S1-26_AIMLCZG521) | Assignment 1, Phase I: Conversational AI System Design and Core Implementation

**Group 51** (Appendix A topic: Research-laboratory instrument-calibration and sample-run coordinator; Python, Flask, JSON)

| Member | Registration / email | Role |
|---|---|---|
| VASU DEVAN S (coordinator) | 2025AA05328, 2025aa05328@wilp.bits-pilani.ac.in | Conversation layer: API, NLU, dialogue, responder, contracts, architecture |
| SHAMBULINGAPPA VEERAPPA BANDIVADA | 2025AA05708, 2025aa05708@wilp.bits-pilani.ac.in | Backend: JSON store, validator, action layer, synthetic data |
| SAKSHAM RAJ | 2025AA05062, 2025aa05062@wilp.bits-pilani.ac.in | Tests, metrics, quality checks, limitations |
| AKSHAYA BASAYYA HIREMATH | 2025AA05308, 2025aa05308@wilp.bits-pilani.ac.in | Audit log, calibration report, chat page, use cases, README, report |

- GitHub repository: https://github.com/vdj-vasudevan/convai-group51-calibguard (tag `assignment-1`)
- Demonstration video (12 min 58 s, all four members): https://drive.google.com/file/d/1bASav7LPRqq8ff0MEEkSFRxKrSsd5-jA/view?usp=sharing (Google Drive; see the note in Section 11)
- Report file name: Group_51_A1_PhaseI_Report.pdf

## Abstract

Research laboratories depend on instruments that must be calibrated before they can give trustworthy results. CalibGuard is a conversational assistant that lets lab staff book sample runs, check calibration and log new calibrations in plain English, and that blocks a run when the instrument's calibration is expired or missing, or when the instrument is not compatible with the required method. The system is a Python and Flask application with a rule-based natural-language layer, a slot-filling dialogue manager with per-session memory, and a JSON-backed rule engine. Every write is confirmed by the user and every reply carries one of seven honest statuses, so the assistant never claims an action succeeded unless the backend actually did it. Five use cases run end to end. The 225-test suite passes, covering 9 functional scenarios and 10 negative or edge tests documented here with their actual outputs. The work was divided among four members who each own real modules, listed with commit evidence in Section 10.

## 1. Approved problem and five use cases (D1)

**Title and domain.** CalibGuard, a calibration-aware sample-run coordinator for a research laboratory (analytical chemistry instruments: HPLC, GC, UV-Vis).

**Real-world problem.** Running samples on an instrument whose calibration has lapsed, or with a method the instrument cannot perform, wastes samples and instrument time and can invalidate results. The checks are usually manual, across spreadsheets and logbooks.

**Target users.** Laboratory analysts who book runs, and lab managers who track calibration status.

**Expected benefits.** Faster booking, no run on an out-of-calibration or unsuitable instrument, an audit trail of every change, and clear explanations when a request is refused.

**Boundaries.** One laboratory, four seeded instruments, four methods, synthetic data only, English only, no authentication, no real instrument control. No personal data or credentials are used.

### Five use cases

| ID | User input | Expected behaviour | Output | Success criteria |
|---|---|---|---|---|
| UC1 Book a run | "Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am", then "yes" | Validates instrument, method, calibration and availability; asks for confirmation; books | PENDING_APPROVAL, then SUCCESS with a run ID | Run saved in `runs.json`, audit entry written, "Done" only after backend SUCCESS |
| UC2 Blocked by expired calibration | "Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm" | Refuses, names the violated rule, suggests a valid instrument, keeps the other details | BLOCKED, then PENDING_APPROVAL and SUCCESS after "use HPLC-1 instead" | No booking on HPLC-2; reason `CALIBRATION_EXPIRED` shown |
| UC3 Multi-turn context | "Is GC-1 calibrated?" then "Can it run M-03?" | "it" resolves to GC-1 from the earlier turn | INFO, INFO | Second answer names GC-1 without the user repeating it |
| UC4 Missing information | "Schedule a run", "I want to use HPLC for M-01 with sample S-103", "HPLC-1", "tomorrow at 4pm", "yes" | Asks only for what is missing; asks which HPLC; never re-asks given slots | CLARIFY (x3), PENDING_APPROVAL, SUCCESS | Method and sample given once are never asked again |
| UC5 Log calibration | "Log a new calibration for UV-1, valid for 90 days", then "yes" | Confirms, records, instrument becomes bookable | PENDING_APPROVAL, then SUCCESS | New record in `calibrations.json`; UV-1 changes from NONE to VALID |

### Planned Phase II extension

Following the Appendix A suggestion for Group 51: (1) retrieval-augmented answers over a laboratory-manual corpus with cited source passages (for example "what does method M-01 require?"), (2) an instrument API simulation replacing direct JSON reads, and (3) calibration reminders for instruments that expire soon. The `Backend` interface and the calibration-report logic already in Phase I are the extension points.

## 2. Requirements and objectives

**Functional requirements.** FR1 chat API (`POST /chat`, `GET /health`, `POST /reset`) with JSON errors; FR2 twelve intents with entity extraction; FR3 multi-turn state with slot filling, pronoun carry-over and clarification; FR4 confirmation before every write; FR5 validation rules (existence, type compatibility, calibration present, not expired, valid on the run date, not in the past, no double booking); FR6 seven reply statuses; FR7 audit log of every write; FR8 calibration report and a chat web page.

**Measurable objectives.**

| Objective | Target | Measured |
|---|---|---|
| Intent accuracy on labelled utterances | at least 95% | 84/84 (100%) |
| Entity-slot accuracy on gold entities | at least 95% | 34/34 (100%) |
| Use cases passing on both backends | 5 of 5 | 10/10 |
| Honesty: reply status mirrors backend status | 5 of 5 statuses | 5/5 |
| Response latency of `POST /chat` (in process) | p95 under 50 ms | p95 0.27 ms |
| Crashes or non-JSON errors on bad input | 0 | 0 in 10 negative tests |

**Non-functional.** Deterministic and explainable behaviour, reproducible setup with one `pip install`, synthetic data only, safe failure.

## 3. Architecture and data flow (D2)

<!-- DIAGRAM -->

Figure A. High-level architecture. The conversation layer and the backend meet only at the `Backend` Protocol. Mermaid high-level, component and sequence diagrams are in `docs/architecture.md`.

### User-to-response pipeline

| Stage | What happens | Module |
|---|---|---|
| 1 Input handling | JSON body validated (non-empty message, at most 1000 characters, `session_id` at most 64 characters); bad input returns HTTP 400 JSON | `routes.py` |
| 2 Preprocessing and NLU | Lower-casing and normalisation; ordered regex rules choose one of 12 intents; extractors pull instrument, method, sample, run, date, time, validity days and pronouns; matched spans are blanked so they cannot be matched twice | `nlu.py` |
| 3 State and context | Per-session `DialogueState` (current task, filled slots, open clarification, last instrument/method/run, awaiting-confirmation flag) loaded from an LRU session store | `dialogue.py` |
| 4 Application logic | Slot filling, pronoun resolution, ambiguity resolution ("HPLC" -> HPLC-1 or HPLC-2?), validation, confirmation gating | `dialogue.py` |
| 5 Backend | `validate_run`, `book_run`, `log_calibration`, `cancel_run` etc. via the `Backend` Protocol; the real backend re-validates at write time, writes atomically and appends to the audit log | `actions.py`, `validator.py`, `store.py`, `audit.py` |
| 6 Response generation | Template replies; the status is chosen only from the backend's `ActionResult`; only one function can emit SUCCESS | `responder.py` |
| 7 State persistence | Lab data in `data/*.json`; writes use a temp file and `os.replace`; conversation state in memory | `store.py`, `dialogue.py` |

### Dialogue state and context design

Each session keeps a `Task` (intent plus slots) and the last mentioned instrument, method and run. New values override old ones, so corrections such as "make it 11am" work and force a fresh confirmation. A pronoun fills only missing slots. A family name with several matches opens a clarification that the next message answers by name, number or "the first one". Any change of topic discards the half-filled task (listed as a limitation).

### Module interfaces

| Module | Interface |
|---|---|
| `contracts.py` | `ActionStatus` (SUCCESS, SIMULATED, FAILED, BLOCKED, PENDING_APPROVAL), `ActionResult`, `Violation`, and the `Backend` Protocol: `list_instruments`, `get_instrument`, `get_calibrations`, `get_method`, `validate_run`, `suggest_instruments`, `book_run`, `log_calibration`, `cancel_run`, `get_run` |
| `nlu.py` | `NLU.parse(text, now, hint_intent) -> NLUResult(intent, entities, rule)` |
| `dialogue.py` | `SessionStore.get/reset`, `DialogueManager.handle(state, text) -> Reply` |
| `responder.py` | `Reply(text, status)`, `Responder.action_reply(intent, slots, result)` |
| `app.py`, `routes.py` | `create_app(backend, backend_kind)`; `POST /chat`, `GET /health`, `POST /reset` |
| `report.py`, `audit.py` | `GET /`, `GET /calibration-report?days=&format=csv`, `GET /audit` |

### Technology decision table

| Decision | Choice | Reason and trade-off |
|---|---|---|
| Language and framework | Python 3.11, Flask 3.0 (app factory) | Course stack; small enough to explain; testable with `app.test_client()` |
| NLU | Hand-written regex rules | Lab identifiers (HPLC-2, M-03, S-101, R-001) are highly structured, so rules are deterministic and explainable and need no training data. Trade-off: paraphrases and typos are not understood |
| Dialogue management | Frame and slot filling | Directly supports no re-asking, corrections, pronouns and confirmation; every turn can be traced |
| Backend coupling | `typing.Protocol` | The stub and the real backend are independent and swappable |
| Storage | JSON files, atomic writes | Matches the approved stack; no database to run. Trade-off: single process only |
| Honesty | Status enum chosen in one place | Impossible to report success for a simulated, blocked or failed write |

## 4. Design choices

**Why no LLM or pre-trained model.** The domain is small and structured and the main risk is a wrong or invented booking. Rules give deterministic behaviour that can be tested exhaustively. No pre-trained model, built-in NLP API or hosted chatbot is used, so no model identifier, quantisation setting or inference framework applies. This choice is revisited in Phase II.

**Why two backends.** A dev stub (in-memory, writes return SIMULATED) let the conversation layer be built and tested while the real backend was written. Both are kept: the stub documents the simulated-execution status, the real backend returns SUCCESS.

**Why confirm every write.** Booking and calibration logging change shared lab state, so the assistant always shows what it will do and waits for yes or no (PENDING_APPROVAL).

**Why re-validate at write time.** The world can change between the question and the answer (another user books the slot). The real backend checks again inside `book_run` and refuses a blocked run even if the chat layer slipped.

## 5. Source-code implementation and screenshots (D3)

**Run (macOS or Linux; on macOS use another port because 5000 is taken by AirPlay):**

```text
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/seed_data.py
PORT=5001 CALIBGUARD_BACKEND=real python -m src.app     # open http://127.0.0.1:5001/
python scripts/demo_usecases.py                          # five use cases, stub backend, no server needed
```

| File | Role |
|---|---|
| `src/app.py`, `src/routes.py` | App factory, backend selection, JSON error handlers, chat/health/reset endpoints |
| `src/nlu.py` | 12 intents, entity extractors, date and time parser |
| `src/dialogue.py` | Session store, dialogue state, slot filling, confirmation, clarification |
| `src/responder.py` | Reply wording and status |
| `src/contracts.py`, `src/dev_stub_backend.py` | Backend interface and in-memory stub |
| `src/store.py`, `src/validator.py`, `src/actions.py` | JSON store, business rules, real backend |
| `src/audit.py`, `src/report.py`, `web/index.html` | Audit log, calibration report, chat page |
| `scripts/*.py`, `tests/` | Demo, seed, metrics, evidence collection, 225 tests |

![Figure 1. UC1: booking passes all checks; PENDING_APPROVAL then SUCCESS (real backend).](evidence/screenshots/01_uc1_book_ok.png)

![Figure 2. UC2: BLOCKED by expired calibration, alternative offered, details kept, then booked.](evidence/screenshots/02_uc2_blocked_expired.png)

![Figure 3. UC3: multi-turn, "it" resolved to GC-1.](evidence/screenshots/03_uc3_multiturn.png)

![Figure 4. UC4: clarification of an ambiguous instrument and missing time; nothing re-asked.](evidence/screenshots/04_uc4_clarification.png)

![Figure 5. UC5: new calibration logged; the status panel shows UV-1 as VALID afterwards.](evidence/screenshots/05_uc5_log_calibration.png)

![Figure 6. Calibration report endpoint, GET /calibration-report.](evidence/screenshots/08_calibration_report.png)

![Figure 7. Audit log of writes, GET /audit.](evidence/screenshots/09_audit_log.png)

![Figure 8. Stub backend: the same booking is reported SIMULATED, never SUCCESS.](evidence/screenshots/11_stub_simulated.png)

## 6. Conversation transcripts

Actual outputs, produced by `python scripts/collect_evidence.py` against a fresh real backend. Dates are relative to the run date.

<!-- TRANSCRIPTS -->

## 7. Test cases and results (D4)

### Evaluation metrics and justification

| Metric | Why it fits this application | How measured |
|---|---|---|
| Intent accuracy | Wrong intent means wrong action | `scripts/metrics.py` on 84 labelled utterances (12 intents) |
| Entity-slot accuracy | A wrong instrument, method or date books the wrong run | 34 gold slots in 14 utterances, clock pinned to 2026-12-03 |
| Use-case pass rate | End-to-end behaviour | 5 use cases on the stub and the real backend |
| Honesty rate | Core safety property: SUCCESS only when the backend succeeded | A scripted backend returns each of the five statuses; the reply status must match and "Done" appears only for SUCCESS |
| Latency (p50, p95) | The assistant must feel instant | 300 in-process `POST /chat` calls |

| Metric | Result |
|---|---|
| Intent accuracy | 84/84 = 100% |
| Entity-slot accuracy | 34/34 = 100% (14/14 utterances fully correct) |
| Use-case pass rate | 10/10 (5 on stub, 5 on real) |
| Honesty check | 5/5 |
| Latency, n=300 | p50 0.23 ms, p95 0.27 ms, max 0.82 ms |
| Automated tests | 225 passed (`pytest`) |

These accuracy numbers are optimistic. The labelled utterances were written by the same team that wrote the rules, so 100% shows internal consistency, not performance on unseen users. An independent test set is future work.

### Functional tests: expected and actual

<!-- TESTS -->

Tests T01 to T09 are scenario and multi-turn tests (including the required multi-turn test T04/T05 where earlier information is reused without being repeated). N01 to N10 are negative or edge tests: invalid input, incomplete information, a failed backend operation (N05, where no success is claimed), a declined confirmation, a double booking, a past date and malformed requests. All behaved as expected and none crashed the application.

![Figure 9. Negative test: unknown instrument and unintelligible input handled gracefully with clarification.](evidence/screenshots/07_neg_unknown_and_gibberish.png)

![Figure 10. Negative test: an incompatible instrument and method is BLOCKED with METHOD_INCOMPATIBLE.](evidence/screenshots/06_neg_incompatible.png)

### Test run log

```text
$ pytest
........................................................................ [ 32%]
........................................................................ [ 64%]
........................................................................ [ 96%]
.........                                                                [100%]
225 passed

$ python scripts/collect_evidence.py
19 of 19 functional and negative cases PASS
```

### Dependency note

`requirements.txt` lists only what the application and tests need: `flask>=3.0` and `pytest>=8.0`. The report PDF is built with `reportlab` (`pip install reportlab`) and the screenshots were captured with Playwright; neither is needed to run, test or demo the application. The versions used for the results in this report are given below. There are no secrets; `.env.example` lists the optional environment variables.

### Reproducibility

Python 3.11.5, Flask 3.0.0, Werkzeug 3.1.8, pytest 9.2.0 (`pytest>=8.0` in `requirements.txt`), reportlab 4.4.9 (report only). Operating system macOS (Darwin 25.6.0). Seed data is dated relative to the day it is created, and the clock is injectable (`DialogueManager(clock=...)`) so date-dependent tests are deterministic. Latency is the median and 95th percentile of 300 repeated calls on one machine. Steps: `pip install -r requirements.txt`, `pytest`, `python scripts/metrics.py`, `python scripts/collect_evidence.py`. No model, GPU or API key is needed.

## 8. Limitations and known defects

- Rule-based NLU does not handle typos or free paraphrase and recognises instruments only by known family prefixes (HPLC, LCMS, GC, UV, NMR, FTIR, PCR).
- A bare hour such as "tomorrow at 3" is read as 24-hour 03:00; users should say 3pm. Only the first of several samples or instruments in one message is used.
- Changing topic mid-task drops the half-filled task.
- Compatibility is by instrument type only; there are no operators, working hours or maintenance windows.
- Sessions are in memory, lost on restart and not authenticated. The JSON store is safe across threads but not across processes.
- Accuracy metrics come from a team-written labelled set and are optimistic.
- A bookings audit entry is written only for writes that reach the backend; many blocked requests are stopped earlier by the dialogue layer.
- Testing and screenshots were produced on the developers' machines.

## 9. Challenges and resolutions

- ISO dates such as 2026-12-05 contained digits that matched the run-ID pattern; matched spans are now blanked before later rules run.
- Questions such as "Which instruments can run M-01?" were first read as a compatibility check; a dedicated rule now maps them to method requirements.
- A booking could in principle slip past the chat layer's check; the backend re-validates inside `book_run`.
- Reply honesty was easy to break accidentally; a single function now produces SUCCESS and a test enforces it.

## 10. Individual contribution matrix (D5)

| Member | Registration No. | Technical contribution | Video timestamp | Demonstrated component | Repository evidence |
|---|---|---|---|---|---|
| VASU DEVAN S | 2025AA05328 | Flask API, NLU, dialogue manager, responder, contracts, dev stub, demo script, architecture | 00:00 to 04:20 and 10:49 to 12:58 | Startup, `/chat`, five use cases, NLU and dialogue code | Commits 42fa0dd, 876efb0; `src/app.py`, `routes.py`, `nlu.py`, `dialogue.py`, `responder.py`, `contracts.py`, `dev_stub_backend.py`, `docs/architecture.md` |
| SHAMBULINGAPPA VEERAPPA BANDIVADA | 2025AA05708 | JSON store, validator rules, action layer, synthetic seed data | 04:21 to 05:25 | Blocked and successful bookings, rule table, data files | Commit 136eafe; `src/store.py`, `validator.py`, `actions.py`, `scripts/seed_data.py`, `data/` |
| SAKSHAM RAJ | 2025AA05062 | Scenario, multi-turn and negative tests, metrics, quality checks, limitations | 09:31 to 10:48 | `pytest`, `metrics.py`, negative cases | Commit 29f8b39; `tests/`, `scripts/metrics.py`, `docs/quality_and_limitations.md`, `docs/metrics_results.md` |
| AKSHAYA BASAYYA HIREMATH | 2025AA05308 | Audit log, calibration report, chat web page, use cases, README, report | 05:26 to 09:30 | Chat page, `/calibration-report`, `/audit` | Commit beac8f4; `src/audit.py`, `src/report.py`, `web/index.html`, `README.md`, `docs/use_cases.md`, `docs/final_report.md` |

## 11. Links and submission evidence

- GitHub: https://github.com/vdj-vasudevan/convai-group51-calibguard, tag `assignment-1`
- Video: https://drive.google.com/file/d/1bASav7LPRqq8ff0MEEkSFRxKrSsd5-jA/view?usp=sharing
- Note on Microsoft Stream: we could not use Microsoft Stream because of an access issue, so the recording is shared through the Google Drive link above instead. Time-coded contributions are in Section 10 (total length 12:58).
- Evidence: `evidence/screenshots/`, `evidence/transcripts.md`, `evidence/test_results.json`
- Initial commits per member: Vasu 42fa0ddb7892aa5078c3d6623fd91d3ec23cf226; Shambu 136eafea5d2b6a24952156e9662aae48d7006611; Saksham 29f8b39d5bcbb1af0c849f0bb992daefb900e71f; Akshaya beac8f4903fb5f4ae193c317d1885ffd2106f7f2

## 12. AI assistance disclosure and declaration

AI assistance (Claude, Anthropic, used through Claude Code) was used for code review help, test creation and documentation creation (including this report). All code and tests were reviewed and run by the members, and each member can explain and reproduce their own module. No complete third-party repository was copied. All data is synthetic and no credentials or personal data are stored.

We declare that the identified contributions are accurate, code and evaluation evidence are authentic, AI assistance is disclosed, and every member can explain and reproduce their own work.

| Member | Registration No. | Owned source files / tasks | Commit IDs / evidence | Signature / date |
|---|---|---|---|---|
| VASU DEVAN S | 2025AA05328 | Conversation layer (Section 10) | 42fa0dd, 876efb0 | VASU DEVAN S, 2026-12-11 |
| SHAMBULINGAPPA VEERAPPA BANDIVADA | 2025AA05708 | Backend (Section 10) | 136eafe | SHAMBULINGAPPA VEERAPPA BANDIVADA, 2026-12-11 |
| SAKSHAM RAJ | 2025AA05062 | Tests and metrics (Section 10) | 29f8b39 | SAKSHAM RAJ, 2026-12-11 |
| AKSHAYA BASAYYA HIREMATH | 2025AA05308 | Audit, report, UI, docs (Section 10) | beac8f4 | AKSHAYA BASAYYA HIREMATH, 2026-12-11 |

## 13. References

1. Flask documentation, Pallets Projects. https://flask.palletsprojects.com/
2. Python documentation: `typing.Protocol` (PEP 544), `re`, `datetime`, `os.replace`. https://docs.python.org/3/
3. pytest documentation. https://docs.pytest.org/
4. D. Jurafsky and J. H. Martin, Speech and Language Processing (3rd ed. draft), chapter on chatbots and dialogue systems (frame-based dialogue and slot filling). https://web.stanford.edu/~jurafsky/slp3/
5. BITS Pilani WILP, Conversational AI (S1-26_AIMLCZG521), course handout and Assignment 1 Phase I brief.
