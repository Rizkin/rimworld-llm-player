# Qualification REPORT

## EXECUTIVE SUMMARY

Combat PASS: natural threat wave1 draft → stand-down → wave2 re-draft. waves=[1, 2] stand_down=enemies keys_disjoint=True. READY_FOR_GATE_9B=false.

- run_id: `20260922T202704Z`
- created_at: `2026-09-22T20:27:04.648637+00:00`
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
- `combat`: `E2E_PASS`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:combat`: result=`E2E_PASS` offline=`OFFLINE_PASS` e2e=`E2E_PASS` limitation=`waves=[1, 2] stand_down=enemies`

## FAILURES FOUND

None.

## NEXT

python -m rimplayer qualify hierarchy
