# Qualification REPORT

## EXECUTIVE SUMMARY

DLC PASS: Royalty/Ideology/Biotech/Anomaly observation+planning compatibility at honest levels {'royalty': 'OFFLINE_PASS', 'ideology': 'OFFLINE_PASS', 'biotech': 'OFFLINE_PASS', 'anomaly': 'OFFLINE_PASS'}. offline_ok=True live_ok=False. No E2E without natural target. READY_FOR_GATE_9B=false.

- run_id: `20260922T223618Z`
- created_at: `2026-09-22T22:36:18.867259+00:00`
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
- `dlc`: `OFFLINE_PASS`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `DLC:royalty`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:ideology`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:biotech`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `DLC:anomaly`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`offline fixtures; no natural E2E target`
- `Live phase:dlc`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`offline_ok=True live_ok=False royalty=OFFLINE_PASS ideology=OFFLINE_PASS biotech=OFFLINE_PASS anomaly=OFFLINE_PASS`

## FAILURES FOUND

None.

## NEXT

python -m rimplayer qualify five-day
