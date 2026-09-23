# SCR-P50-01: Grand / Commander brief consumption

- **Author lane:** P50-01
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] Briefs carry `intelligence_snapshot_id` + `strategic_synthesis_id` (adapters already produce these)

## Files to touch (integrator-owned)
- `src/rimplayer/grand_strategy/` prompt builders / dossier consumers
- `src/rimplayer/planner/commander_client.py` and/or `src/rimplayer/strategy/epoch_manager.py`

## API / schema diff
- Call `grand_brief_for(snapshot_ref)` / `commander_brief_for(snapshot_ref)` (or `IntelligenceRuntime.grand_brief` / `.commander_brief`)
- Inject brief text + identity IDs into prompts; surface `degraded_domains` and refuse to invent when `freshness_ok` is False (`INTEL_STALE_FOR_PLANNER`)
- No ActionIntent from intelligence package

## Apply steps
1. Obtain latest `IntelligenceSnapshotRef` from runtime after `before_grand` / `before_commander`.
2. Pass `planner_tick=state.game_tick` into adapters.
3. Include snapshot/synthesis IDs in prompt metadata / logs only (not as mutation args).

## Tests after apply
- `pytest -q tests/intelligence/runtime/test_brief_adapters.py`
- Existing Grand/Commander offline prompt fingerprint tests if present

## Rollback
- Stop injecting briefs; planners fall back to prior dossier text

## Dependencies
- SCR-P50-01-loop-intelligence-hooks
