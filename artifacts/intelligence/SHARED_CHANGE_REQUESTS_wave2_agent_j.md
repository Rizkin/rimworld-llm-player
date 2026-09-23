# COLONY-INTELLIGENCE-01 / WAVE 2 Agent J — SHARED_CHANGE_REQUESTS
#
# Agent J implemented intelligence-local SQLite (`intelligence/store.py`).
# Did NOT edit observer/state/loop/ledger/dashboard/map_analyst/grand_strategy.
# Coordinator: apply shared wiring when merging WAVE 2 persistence.

## SCR-INTEL-J-001 — Package merge surface (applied additively by Agent J)
`models/__init__.py` now co-exports WAVE 1 (local_map/resources/wildlife/world/…)
+ WAVE 2 F (human_capital) + H (construction/defense/calendar) + J (persistence).
`analyzers/__init__.py` keeps F/C/B exports and optionally `analyze_construction`.
Prefer leaf imports during parallel merges. Re-apply if a sibling agent overwrites.

## SCR-INTEL-J-002 — Ledger additive tables (do NOT apply in Agent J)
When coordinator wants a single controller DB, mirror Agent J tables into `ledger.py`
SCHEMA (JSON summaries OK; never cell grids):

- `intelligence_snapshots`
- `pawn_dossiers`
- `capability_snapshots`
- `strategic_deltas`
- `strategic_synthesis`
- `map_candidate_regions` (UNIQUE map_fingerprint + candidate_id)
- `world_dossiers`
- `quest_evaluations`
- `construction_projects`
- `pawn_development_plans`

Until then, `IntelligenceStore(path)` is the source of truth for intel history
(default path suggestion: `runtime/intelligence/intelligence.db` via settings).

## SCR-INTEL-J-003 — Observer / GameLoop wiring (do NOT apply in Agent J)
1. Construct one `IntelligenceRefreshManager` + `IntelligenceStore` per run.
2. After observer poll: `plan, deltas, sig = mgr.observe_and_plan(state, map_fingerprint=…, boundary=…)`.
3. Recompute only `plan.domains`; honor `terrain_reread_allowed` (prefer WorldCache; never `/map/plants`).
4. Persist dossier summaries + `persist_delta_batch(deltas)`; `mgr.commit(plan, sig)`.
5. Pass `store.latest_wealth()` into `collect_economy(..., previous_wealth=…)` for WealthDossier.delta.
6. On COMMANDER / GRAND boundaries, pass `boundary=RefreshTrigger.COMMANDER_BOUNDARY|GRAND_BOUNDARY`.
7. FULL_STARTUP once after Playing; survival/fast observer never waits on intel recon.

## SCR-INTEL-J-004 — Failure classes
Log/store failures with `INTEL_*` codes from `intelligence/diagnostics.py`
(OBSERVABILITY-01 pattern). Optional: register in failures catalog later.

## SCR-INTEL-J-005 — Dashboard / qualify (WAVE 4 / 6)
Surface freshness + recent strategic deltas; never full grids.
Live qualify asserts 0 RIMAPI mutations from intel path.

## SCR-INTEL-J-006 — Equipment change event
EQUIPMENT_CHANGE trigger exists in refresh mapping but live equipment fields are
often UNKNOWN (Agent E). Wire when inventory probe lands — do not invent equipment.
