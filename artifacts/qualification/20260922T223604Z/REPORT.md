# Qualification REPORT

## EXECUTIVE SUMMARY

DLC FAIL. levels={} failure_class=AttributeError reasons=["AttributeError: 'Settings' object has no attribute 'rimapi_base_url'"].

- run_id: `20260922T223604Z`
- created_at: `2026-09-22T22:36:04.912095+00:00`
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
- `hierarchy`: `E2E_PASS`
- `dashboard`: `E2E_PASS`
- `faults`: `E2E_PASS`
- `dlc`: `FAIL`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `DLC:royalty`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:ideology`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:biotech`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:anomaly`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `Live phase:dlc`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`failure_class=AttributeError reasons=["AttributeError: 'Settings' object has no attribute 'rimapi_base_url'"]`

## FAILURES FOUND

- `Q-001` `Live phase:dlc`: AttributeError

## NEXT

Fix DLC compatibility failures, then `python -m rimplayer qualify dlc`.
