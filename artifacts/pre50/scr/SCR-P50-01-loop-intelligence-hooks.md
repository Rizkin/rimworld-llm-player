# SCR-P50-01: Loop IntelligenceRuntime hooks

- **Author lane:** P50-01
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] Listed interfaces in docs/P50_SHARED_CONTRACTS.md: `WorldObservation` attach; `intelligence_snapshot_id` wiring
- Integrator wires facade only; no contract shape change beyond reserved slots

## Files to touch (integrator-owned)
- `src/rimplayer/loop.py`

## API / schema diff
- Construct `IntelligenceRuntime(store, run_id=…, timeline_id=…)` once per run
- Call hooks (few lines):
  - after first stable Playing polls → `runtime.on_startup_playing(state, …)`
  - after `poll_strategic` → `runtime.on_strategic_poll(state, …)`
  - before `_epoch_review` / Commander boundary → `runtime.before_commander(state, …)`
  - before `_grand_boundary` → `runtime.before_grand(state, …)`
- On save rollback / timeline branch → `runtime.invalidate_rollback(after_tick=…)`

## Apply steps
1. Import `IntelligenceRuntime`, `IntelligenceStore`, optional `WorldRawInputs` / `WorldCollector`.
2. Open intel DB path from Settings (see SCR-P50-01-settings-intel-db).
3. Invoke hooks with current `ColonyState`, `WorldCache`, map fingerprint.
4. Do not call RIMAPI from intelligence; collectors stay GET-injection / Observer bags only.

## Tests after apply
- `pytest -q tests/intelligence/runtime`
- Pairwise: loop smoke offline with fake state (no live RIMAPI)

## Rollback
- Remove hook calls; leave store/runtime modules in place (read-only unused)

## Dependencies
- SCR-P50-01-observer-world-bag
- SCR-P50-01-settings-intel-db
