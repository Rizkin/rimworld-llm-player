# Qualification REPORT

## EXECUTIVE SUMMARY

Actions FAIL. required_fail=['set_forbidden'] idempotency_ok=True failure_class=ACTION_FAIL.

- run_id: `20260922T175425Z`
- created_at: `2026-09-22T17:54:25.081583+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `False`
- stop_reason: `none`

## GATES

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `LIVE_EXERCISED`
- `lifecycle`: `LIVE_EXERCISED`
- `dialogs`: `E2E_PASS`
- `actions`: `FAIL`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:actions`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`required_fail=['set_forbidden'] idempotency=True failure_class=ACTION_FAIL`

## FAILURES FOUND

- `Q-001` `Live phase:actions`: ACTION_FAIL

## NEXT

Fix safe-action verification issues, then `python -m rimplayer qualify actions`.
