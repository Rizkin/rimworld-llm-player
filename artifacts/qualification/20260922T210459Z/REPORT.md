# Qualification REPORT

## EXECUTIVE SUMMARY

Dashboard FAIL. checks={'dashboard_never_calls_rimapi': True, 'openapi_config_only': True, 'routes_ok': True, 'live_fields_change': True, 'initial_grand': True, 'personality_e2e': False, 'cadence_e2e': False, 'kill_dashboard_only': False, 'restart_reconstructs': True, 'heartbeat_paused_ai_review': True} failure_class=PERSONALITY_E2E_FAIL reasons=['PERSONALITY_E2E_FAIL', 'CADENCE_E2E_FAIL', 'KILL_DASHBOARD_ONLY_FAIL'].

- run_id: `20260922T210459Z`
- created_at: `2026-09-22T21:04:59.025202+00:00`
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
- `dashboard`: `FAIL`
- `faults`: `NOT_RUN`
- `five-day`: `NOT_RUN`

## LIVE FEATURE MATRIX

- `Live phase:dashboard`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`failure_class=PERSONALITY_E2E_FAIL reasons=['PERSONALITY_E2E_FAIL', 'CADENCE_E2E_FAIL', 'KILL_DASHBOARD_ONLY_FAIL']`

## FAILURES FOUND

- `Q-001` `Live phase:dashboard`: PERSONALITY_E2E_FAIL

## NEXT

Fix dashboard personality/cadence/heartbeat issues, then `python -m rimplayer qualify dashboard`.
