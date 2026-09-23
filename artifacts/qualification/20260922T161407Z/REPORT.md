# Qualification REPORT

## EXECUTIVE SUMMARY

Environment certification FAIL (see FAILURES.md).

- run_id: `20260922T161407Z`
- created_at: `2026-09-22T16:14:07.345936+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `True`
- stop_reason: `environment certification failed`

## GATES

- `offline`: `FAIL`
- `cloud`: `NOT_RUN`
- `lifecycle`: `NOT_RUN`
- `dialogs`: `NOT_RUN`
- `actions`: `NOT_RUN`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Environment isolation / provenance`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`none`

## FAILURES FOUND

- `Q-001` `environment.ai_mode`: none

## NEXT

Fix configuration, then `python -m rimplayer qualify offline`.
