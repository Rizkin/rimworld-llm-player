# SCR-P50-02-dlc-remove-insectoid-anomaly-proxy

## ID / title
SCR-P50-02-dlc-remove-insectoid-anomaly-proxy â€” stop treating map insectoids as Anomaly engagement

## Status`nAPPLIED (p50/integration)`n`n## Author lane
P50-02 STRATEGIC-QUALITY

## Contract impact
- `AnomalyDossier.insectoid_count` retained for schema compatibility but collectors leave it null
- `insectoid_availability` default / collector value â†’ `NOT_EXPOSED` (was PARTIAL when count observed)
- Semantic bands (`installed` / `observed_engagement` / `progression` / `UNKNOWN`) published by `intelligence/analyzers/dlc.py`
- No change to `ColonyState` / loop / Observer

## Files to touch (already applied in P50-02 worktree; integrator merge)
- `src/rimplayer/intelligence/collectors/dlc.py`
- `src/rimplayer/intelligence/models/dlc.py` (comments + availability default)
- `src/rimplayer/intelligence/analyzers/dlc.py` (new)
- `tests/unit/test_intelligence_dlc.py`

## API / schema diff
Additive analyzer API only. Model field retained; semantic meaning of insectoid proxy removed.

## Apply steps
1. Merge P50-02 branch analyzers + collector DLC changes
2. Run `pytest tests/unit/test_intelligence_dlc.py tests/intelligence/quality -q`

## Tests
- `tests/unit/test_intelligence_dlc.py`
- `tests/intelligence/quality/test_strategic_quality.py::test_dlc_semantics_no_insectoid_anomaly_proxy`

## Rollback
Restore prior collector `_anomaly_dossier(insectoid_count=...)` wiring; keep analyzer optional.

## Dependencies
None
