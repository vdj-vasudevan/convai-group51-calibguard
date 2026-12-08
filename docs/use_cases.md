# Use cases

Five scenarios CalibGuard supports, with real transcripts from the **real backend** (run `python scripts/demo_usecases.py` for the stub-backend version, where writes show as `SIMULATED`). Dates are relative to the day the transcript was captured.

## UC1 - Book a run (every check passes)

The user gives everything in one sentence. CalibGuard validates (compatible, calibrated, instrument free), then asks for confirmation before writing. After 'yes' the status shows what the backend really did: SUCCESS on the real backend, SIMULATED on the dev stub.

Statuses: PENDING_APPROVAL then SUCCESS.

```text
USER: Book HPLC-1 for method M-01 on sample S-101 tomorrow 10am
BOT : [PENDING_APPROVAL] All checks passed. I'm ready to book M-01 on HPLC-1 for sample S-101 starting Fri 2026-12-04 10:00.
       Confirm? (yes / no)

USER: yes
BOT : [SUCCESS] Done: M-01 on HPLC-1 for sample S-101 at Fri 2026-12-04 10:00 booked. Run ID: R-001.
```

## UC2 - Run blocked by an expired calibration

HPLC-2's calibration has expired, so the run is BLOCKED with the exact rule that failed. CalibGuard suggests an instrument that passes. The user switches and the remaining details (method, sample, time) are kept.

Statuses: BLOCKED, then PENDING_APPROVAL, then SUCCESS.

```text
USER: Schedule M-01 on HPLC-2 for sample S-102 tomorrow 2pm
BOT : [BLOCKED] I can't schedule M-01 on HPLC-2 for S-102 at Fri 2026-12-04 14:00. It is BLOCKED:
         - [CALIBRATION_EXPIRED] HPLC-2 calibration expired on 2026-11-03 (30 days ago).
       These instruments pass all checks for M-01: HPLC-1. Say e.g. "use HPLC-1" to switch.

USER: use HPLC-1 instead
BOT : [PENDING_APPROVAL] All checks passed. I'm ready to book M-01 on HPLC-1 for sample S-102 starting Fri 2026-12-04 14:00.
       Confirm? (yes / no)

USER: yes
BOT : [SUCCESS] Done: M-01 on HPLC-1 for sample S-102 at Fri 2026-12-04 14:00 booked. Run ID: R-002.
```

## UC3 - Multi-turn: 'it' means the last instrument

'It' is resolved from the previous turn. The last question shows the second core rule: GC-1 is calibrated but incompatible with an HPLC method.

Statuses: INFO, INFO, BLOCKED.

```text
USER: Is GC-1 calibrated?
BOT : [INFO] GC-1 (Gas Chromatograph 1) is calibrated: last calibrated 2026-11-23, valid until 2027-05-22 (170 days left).

USER: Can it run M-03?
BOT : [INFO] Yes. GC-1 is compatible with M-03 (Residual solvents) and its calibration is valid until 2027-05-22.
       Say "book it" if you want to schedule M-03 on GC-1.

USER: And can it run M-01?
BOT : [BLOCKED] No. A run of M-01 (Assay by HPLC) on GC-1 would be BLOCKED:
         - [METHOD_INCOMPATIBLE] M-01 (Assay by HPLC) needs a HPLC instrument, but GC-1 is a GC.
```

## UC4 - Missing information and an ambiguous instrument

The user starts with no details. CalibGuard asks for what is missing, asks which HPLC is meant (HPLC-1 or HPLC-2), never re-asks for details already given, then confirms.

Statuses: CLARIFY x3, PENDING_APPROVAL, SUCCESS.

```text
USER: Schedule a run
BOT : [CLARIFY] I still need the instrument (e.g. HPLC-1), method (e.g. M-01), sample ID (e.g. S-101), date (e.g. tomorrow, 2026-12-05) and time (e.g. 10am, 14:00).

USER: I want to use HPLC for M-01 with sample S-103
BOT : [CLARIFY] Which HPLC do you mean: HPLC-1 or HPLC-2?

USER: HPLC-1
BOT : [CLARIFY] So far I have method M-01, sample ID S-103, instrument HPLC-1. I still need the date (e.g. tomorrow, 2026-12-05) and time (e.g. 10am, 14:00).

USER: tomorrow at 4pm
BOT : [PENDING_APPROVAL] All checks passed. I'm ready to book M-01 on HPLC-1 for sample S-103 starting Fri 2026-12-04 16:00.
       Confirm? (yes / no)

USER: yes
BOT : [SUCCESS] Done: M-01 on HPLC-1 for sample S-103 at Fri 2026-12-04 16:00 booked. Run ID: R-003.
```

## UC5 - Log a new calibration

A calibration write also needs confirmation. The date defaults to today and CalibGuard says so. Afterwards the instrument shows as calibrated.

Statuses: PENDING_APPROVAL, SUCCESS, INFO.

```text
USER: Log a new calibration for UV-1, valid for 90 days
BOT : [PENDING_APPROVAL] I'm ready to record a calibration for UV-1: performed 2026-12-03 (date defaulted to today), valid 90 days (until 2027-03-03).
       Confirm? (yes / no)

USER: yes
BOT : [SUCCESS] Done: calibration for UV-1 (90 days from 2026-12-03) logged.

USER: Is UV-1 calibrated?
BOT : [INFO] UV-1 (UV-Vis Spectrophotometer) is calibrated: last calibrated 2026-12-03, valid until 2027-03-03 (90 days left).
```
