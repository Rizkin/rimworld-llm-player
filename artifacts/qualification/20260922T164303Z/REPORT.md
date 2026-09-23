# Qualification REPORT

## EXECUTIVE SUMMARY

Cloud providers FAIL. grand=False commander=True failure_class=TIMEOUT. Fallback doctrine is not PASS.

- run_id: `20260922T164303Z`
- created_at: `2026-09-22T16:43:03.412504+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `False`
- stop_reason: `none`

## GATES

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `FAIL`
- `lifecycle`: `NOT_RUN`
- `dialogs`: `NOT_RUN`
- `actions`: `NOT_RUN`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:cloud`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`failure_class=TIMEOUT`

## FAILURES FOUND

- `Q-001` `cloud.providers`: grand=False commander=True failure_class=TIMEOUT

## NEXT

Fix provider/schema issues, then `python -m rimplayer qualify cloud --resume`.
