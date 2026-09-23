# Fault injection qualification

- ok: `true`
- result_level: `E2E_PASS`
- failure_class: `None`
- run_id: `20260922T222553Z`
- offline_ok: `True`
- live_ok: `True`
- failure_reasons: `[]`

## Per-fault results

- `grand_network_failure`: ok=`True` mode=`offline_mock` detail=`{'status': 'DEGRADED', 'status_label': 'GRAND_STRATEGY_DEGRADED', 'kept_doctrine_id': 'grand-b72dcfac48b8', 'resumed': True, 'pauses': 2, 'resumes': 2}`
- `commander_network_failure`: ok=`True` mode=`offline_mock` detail=`{'label': 'commander_network_failure', 'fallback': 'CONSERVATIVE_CONTINUITY', 'failure_class': 'CONNECTION_ERROR', 'degraded': True, 'provider_success': False}`
- `grand_timeout`: ok=`True` mode=`offline_mock` detail=`{'fallback': 'BASELINE_GRAND_DOCTRINE', 'status': 'DEGRADED', 'resumed': True, 'bounded_pause': True}`
- `commander_timeout`: ok=`True` mode=`offline_mock` detail=`{'label': 'commander_timeout', 'fallback': 'CONSERVATIVE_CONTINUITY', 'failure_class': 'READ_TIMEOUT', 'degraded': True, 'provider_success': False}`
- `needle_inference_error`: ok=`True` mode=`offline_mock` detail=`{'runtime_label': 'HEURISTIC_FALLBACK', 'never_real_16l': True}`
- `needle_model_unavailable`: ok=`True` mode=`offline_mock` detail=`{'unavailable_label': 'UNAVAILABLE', 'heuristic_label': 'HEURISTIC_FALLBACK', 'never_real_16l_when_heuristic': True}`
- `rimapi_temporarily_unreachable`: ok=`True` mode=`offline_mock+live_probe` detail=`{'queue_state': 'UNREACHABLE', 'mutation_blocked': 'mutations blocked', 'probe_category': 'NETWORK_FAILURE', 'no_second_instance': True, 'pids_before': [728], 'pids_after': [728], 'blind_write_prevented': True}`
- `dashboard_stopped`: ok=`True` mode=`offline_process` detail=`{'live_before_stop': True, 'heartbeat_after_stop': True, 'no_second_instance': True, 'pids_before': [728], 'pids_after': [728], 'dashboard_independent_of_rimworld': True}`
- `schema_rejection`: ok=`True` mode=`offline_mock` detail=`{'classified': 'SCHEMA_REJECTED', 'commander': {'label': 'schema_rejection', 'fallback': 'CONSERVATIVE_CONTINUITY', 'failure_class': 'SCHEMA_REJECTED', 'degraded': True, 'provider_success': False}}`
- `http_429`: ok=`True` mode=`offline_mock` detail=`{'classified': 'RATE_LIMIT', 'commander': {'label': 'http_429', 'fallback': 'CONSERVATIVE_CONTINUITY', 'failure_class': 'RATE_LIMIT', 'degraded': True, 'provider_success': False}}`
- `stale_needle_result`: ok=`True` mode=`offline_mock` detail=`{'reason': 'STALE_NEEDLE_RESULT', 'proposals_discarded': True, 'timeline_reason': 'STALE_NEEDLE_RESULT'}`
- `timeline_rollback`: ok=`True` mode=`offline_mock` detail=`{'governing_doctrine': 'grand-early', 'invalidated_epochs': 1, 'active_alerts_after': 0, 'pending_after': 0, 'stale_needle': 'STALE_NEEDLE_RESULT', 'proposals_discarded': True, 'scheduler_future_due': 85000, 'scheduler_rebuilt_due': 20000}`
- `all_ai_unavailable_reflexes`: ok=`True` mode=`offline_mock` detail=`{'needle_label': 'UNAVAILABLE', 'reflex_callable': True, 'stand_down_count': 1, 'ai_unavailable': True}`

READY_FOR_GATE_9B remains false. Next: DLC (PENDING-12) or `python -m rimplayer qualify five-day` after DLC.
