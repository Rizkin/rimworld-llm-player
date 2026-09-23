# Qualification REPORT

## EXECUTIVE SUMMARY

Dialogs FAIL. naming_ok=False bridge_ok=True offline_ok=True failure_class=NAMING_NOT_OBSERVED.

- run_id: `20260922T173539Z`
- created_at: `2026-09-22T17:35:39.192619+00:00`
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

- `Live phase:dialogs`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`naming=False bridge=True offline=True failure_class=NAMING_NOT_OBSERVED`

## FAILURES FOUND

- `Q-001` `dialogs.naming_e2e`: ok=False naming=False bridge=True offline=True reason=naming_dialog_not_observed failure_class=NAMING_NOT_OBSERVED

## NEXT

Fix dialog naming/bridge/fail-closed issues, then `python -m rimplayer qualify dialogs`.
