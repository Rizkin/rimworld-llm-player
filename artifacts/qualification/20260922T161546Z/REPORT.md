# Qualification REPORT

## EXECUTIVE SUMMARY

Offline qualification FAIL. See FAILURES.md. Do not start live phases or Gate 9B.

- run_id: `20260922T161546Z`
- created_at: `2026-09-22T16:15:46.783261+00:00`
- READY_FOR_GATE_9B: `false`
- stopped: `True`
- stop_reason: `AI_MODE=none blocks offline PASS`

## GATES

- `offline`: `FAIL`
- `cloud`: `NOT_RUN`
- `lifecycle`: `NOT_RUN`
- `dialogs`: `NOT_RUN`
- `actions`: `NOT_RUN`
- `combat`: `NOT_RUN`
- `hierarchy`: `NOT_RUN`
- `dashboard`: `NOT_RUN`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Environment isolation / provenance`: result=`FAIL` offline=`FAIL` e2e=`NOT_RUN` limitation=`none`
- `Offline:ruff`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Offline:mypy`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Offline:pytest`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Offline:npm_test`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Offline:npm_build`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Provider schema + HTTP classification`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `RimPlayerBridge compile`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`none`
- `Needle semantic registry (inventory)`: result=`OFFLINE_PASS` offline=`OFFLINE_PASS` e2e=`NOT_RUN` limitation=`not live exercised`
- `Live phase:cloud`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:lifecycle`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:dialogs`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:actions`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:combat`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:hierarchy`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:dashboard`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:faults`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`
- `Live phase:five-day`: result=`NOT_RUN` offline=`NOT_RUN` e2e=`NOT_RUN` limitation=`not started on this landing`

## FAILURES FOUND

- `Q-001` `environment.ai_mode`: none

## NEXT

Fix recorded failures separately, then `python -m rimplayer qualify offline --resume`.
