# Qualification REPORT

## EXECUTIVE SUMMARY

Dashboard FAIL. checks={'dashboard_never_calls_rimapi': True, 'openapi_config_only': True, 'routes_ok': True} failure_class=TimeoutError reasons=['TimeoutError: live_snapshot timed out after 180s last={"generated_at": "2026-09-22T21:02:54.240205Z", "run": {"run_id": "fa5c0b2e-681f-4b6c-a5cb-ef6eb1dc6933", "timeline_id": "5801ac9a-12d4-42c5-b28d-3ca8d2d069f1", "ai_mode": "hybrid", "storyteller": null, "difficulty": null, "world_seed": null, "starting_tile": null, "environment_classes": [], "started_at": "2026-09-22T20:59:52.844885+00:00", "game_day": null, "game_tick": null, "outcome": null, "ba'].

- run_id: `20260922T205948Z`
- created_at: `2026-09-22T20:59:48.559804+00:00`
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

- `Live phase:dashboard`: result=`FAIL` offline=`OFFLINE_PASS` e2e=`FAIL` limitation=`failure_class=TimeoutError reasons=['TimeoutError: live_snapshot timed out after 180s last={"generated_at": "2026-09-22T21:02:54.240205Z", "run": {"run_id": "fa5c0b2e-681f-4b6c-a5cb-ef6eb1dc6933", "timeline_id": "5801ac9a-12d4-42c5-b28d-3ca8d2d069f1", "ai_mode": "hybrid", "storyteller": null, "difficulty": null, "world_seed": null, "starting_tile": null, "environment_classes": [], "started_at": "2026-09-22T20:59:52.844885+00:00", "game_day": null, "game_tick": null, "outcome": null, "ba']`

## FAILURES FOUND

- `Q-001` `Live phase:dashboard`: TimeoutError

## NEXT

Fix dashboard personality/cadence/heartbeat issues, then `python -m rimplayer qualify dashboard`.
