# Dashboard qualification

- ok: `false`
- result_level: `FAIL`
- failure_class: `TimeoutError`
- run_id: `None`
- attach_mode: `None`
- dashboard_never_calls_rimapi: `True`
- routes_ok: `True`
- live_fields_change: `None`
- personality_e2e: `None`
- cadence_e2e: `None`
- kill_dashboard_only: `None`
- restart_reconstructs: `None`
- heartbeat_paused_ai_review: `None`
- failure_reasons: `['TimeoutError: live_snapshot timed out after 180s last={"generated_at": "2026-09-22T21:02:54.240205Z", "run": {"run_id": "fa5c0b2e-681f-4b6c-a5cb-ef6eb1dc6933", "timeline_id": "5801ac9a-12d4-42c5-b28d-3ca8d2d069f1", "ai_mode": "hybrid", "storyteller": null, "difficulty": null, "world_seed": null, "starting_tile": null, "environment_classes": [], "started_at": "2026-09-22T20:59:52.844885+00:00", "game_day": null, "game_tick": null, "outcome": null, "ba']`

READY_FOR_GATE_9B remains false. Next: `python -m rimplayer qualify faults`.
