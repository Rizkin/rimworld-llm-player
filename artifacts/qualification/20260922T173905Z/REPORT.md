# Qualification REPORT

## EXECUTIVE SUMMARY

Dialogs FAIL. naming_ok=False bridge_ok=True offline_ok=True failure_class=PLANNER_WRITES.

- run_id: `20260922T173905Z`
- created_at: `2026-09-22T17:39:05.688886+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `False`
- stop_reason: `none`

## GATES

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `LIVE_EXERCISED`
- `lifecycle`: `LIVE_EXERCISED`
- `dialogs`: `FAIL`
- `actions`: `NOT_RUN`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:dialogs`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`naming=False bridge=True offline=True failure_class=PLANNER_WRITES`

## FAILURES FOUND

- `Q-001` `dialogs.naming_e2e`: ok=False naming=False bridge=True offline=True reason=naming_verification_failed failure_class=PLANNER_WRITES

## NEXT

Fix dialog naming/bridge/fail-closed issues, then `python -m rimplayer qualify dialogs`.
