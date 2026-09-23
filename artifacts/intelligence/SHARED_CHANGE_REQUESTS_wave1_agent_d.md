# COLONY-INTELLIGENCE-01 / WAVE 1 Agent D (WILDLIFE) — SHARED_CHANGE_REQUESTS
#
# Agent D made no edits to shared runtime modules (observer/state/production/loop).
# Coordinator: optional follow-ups only.

## SCR-INTEL-D-001 — Shared animal cell helper (optional)
`production._pawn_cell` and `intelligence.collectors.wildlife.animal_cell` both decode
live `/map/animals` `{x,y:map,z:0}` vs colonist `{x,y:0,z}`. Optionally extract a
shared read-only helper under `rimplayer/spatial.py` (or similar) to avoid drift.
Do not import `production` into intelligence (intent emitter).

## SCR-INTEL-D-002 — Live probe animal detail fields
Owned-animal economy sex/age/training/pregnancy/bond/zone/health/tamed remain
null unless `/api/v1/map/animals` rows demonstrate them. Recommend one GET-only
live sample saved under `artifacts/intelligence/live_animals_probe.json` during
WAVE 6 qualify (no mutation). Do not invent DefNames or stats.

## SCR-INTEL-D-003 — animals.jsonl def_name
KB `entities/animals.jsonl` has `def_name: null` for all seven rows. Matching is
by `name`/`canonical_name` only. Corpus maintainers may add verified DefNames later;
intelligence must not invent them.

## SCR-INTEL-D-004 — Observer already polls animals
No Observer change required: strategic poll already includes `/api/v1/map/animals`
and `/api/v1/map/creatures/summary`. Persist is Agent J (WAVE 2).

## SCR-INTEL-D-005 — Coordinator merge of package `__init__` + `models/common.py`
Parallel WAVE 1 agents overwrite `intelligence/__init__.py`,
`collectors/__init__.py`, and `models/common.py`. Agent D restored a shared
`common.py` with `FieldProvenance`, `IntelModel`/`IntelligenceModel`,
`Provenanced*`, resource/economy bands so B/C/G/I imports resolve.
Wildlife package root imports leaf `collectors.wildlife` directly to survive
races. Coordinator should freeze one merged `__init__` exporting all agents.

## SCR-INTEL-D-006 — Do not have G AnimalsSystemSlice mutate wildlife
Agent G `ColonySystemsDossier.animals` may count owned animals; Agent D owns
`WildlifeDossier` / hunt / KB enrichment. Keep slices complementary — no
ActionIntent from either.
