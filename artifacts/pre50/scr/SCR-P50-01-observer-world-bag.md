# SCR-P50-01: Observer WorldObservation bag

- **Author lane:** P50-01
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] `ColonyState.world` reserved slot (P50_SHARED_CONTRACTS) — attach `WorldObservation`

## Files to touch (integrator-owned)
- `src/rimplayer/observer.py`
- `src/rimplayer/state.py` (additive `world: WorldObservation | None = None` only)

## API / schema diff
- After strategic poll / world GETs, build or update `WorldObservation` via `WorldCollector.collect(state, cache=…, raw=WorldRawInputs.from_colony_state(…))`
- Assign `state.world = observation` (or nested under strategic bag if field not yet applied)
- Never invent factions/quests; UNKNOWN on missing
- Never treat `/faction/relations` or `/world/caravan/path` as available

## Apply steps
1. Add optional `world` field on `ColonyState` if not present.
2. In Observer strategic path, call `WorldCollector` (or accept observation from `IntelligenceRuntime`).
3. Keep payloads in `raw_strategic` / `raw_fast` for collectors; no mutations.

## Tests after apply
- `pytest -q tests/intelligence/runtime/test_world_observation.py`
- Observer unit test with injected payloads (offline)

## Rollback
- Stop assigning `state.world`; field may remain unused

## Dependencies
- None (can land before loop hooks)
