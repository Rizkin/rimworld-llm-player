# Qualification REPORT

## EXECUTIVE SUMMARY

Combat FAIL. wave1=False stand_down=False wave2=False failure_class=BRIDGE_HEALTH reason=stale_pid. NOT_TESTABLE means no second natural threat within the bound — not a fake PASS.

- run_id: `20260923T034809Z`
- created_at: `2026-09-23T03:48:09.219078+00:00`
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
- `combat`: `FAIL`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `dlc`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:cloud`: result=`LIVE_EXERCISED` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Live phase:lifecycle`: result=`LIVE_EXERCISED` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Live phase:dialogs`: result=`E2E_PASS` offline=`OFFLINE_PASS` e2e=`E2E_PASS` limitation=`none`
- `Live phase:actions`: result=`E2E_PASS` offline=`OFFLINE_PASS` e2e=`E2E_PASS` limitation=`optional_not_testable=['equipment', 'medical', 'bills']`
- `Live phase:combat`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`failure_class=BRIDGE_HEALTH reason=stale_pid`

## FAILURES FOUND

- `Q-001` `Live phase:combat`: BRIDGE_HEALTH

## NEXT

Fix combat policy/isolation issues, then `python -m rimplayer qualify combat`.
