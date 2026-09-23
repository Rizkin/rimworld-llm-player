# Qualification REPORT

## EXECUTIVE SUMMARY

Combat FAIL. wave1=False stand_down=False wave2=False failure_class=PLANNER_WRITES reason=tick_stalled. NOT_TESTABLE means no second natural threat within the bound — not a fake PASS.

- run_id: `20260922T182139Z`
- created_at: `2026-09-22T18:21:39.708198+00:00`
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
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:combat`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`failure_class=PLANNER_WRITES reason=tick_stalled`

## FAILURES FOUND

- `Q-001` `Live phase:combat`: PLANNER_WRITES

## NEXT

Fix combat policy/isolation issues, then `python -m rimplayer qualify combat`.
