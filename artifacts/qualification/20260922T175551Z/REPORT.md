# Qualification REPORT

## EXECUTIVE SUMMARY

Actions PASS: required safe mutations verified with fresh state; idempotency_ok=True not_testable=['equipment', 'medical', 'bills']. READY_FOR_GATE_9B=false.

- run_id: `20260922T175551Z`
- created_at: `2026-09-22T17:55:51.117547+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `False`
- stop_reason: `none`

## GATES

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `LIVE_EXERCISED`
- `lifecycle`: `LIVE_EXERCISED`
- `dialogs`: `E2E_PASS`
- `actions`: `E2E_PASS`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:actions`: result=`E2E_PASS` offline=`OFFLINE_PASS` e2e=`E2E_PASS` limitation=`optional_not_testable=['equipment', 'medical', 'bills']`

## FAILURES FOUND

None.

## NEXT

python -m rimplayer qualify combat
