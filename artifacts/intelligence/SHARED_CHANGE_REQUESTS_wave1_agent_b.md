# COLONY-INTELLIGENCE-01 / WAVE 1 Agent B (WORLD) — SHARED_CHANGE_REQUESTS
#
# Agent B did not edit observer/state/loop/ledger/dashboard/map_analyst/grand_strategy.
# Coordinator: apply when merging WAVE 1 intel (GET-only; never mutations).

## SCR-INTEL-B-001 — Observer / startup WORLD reads (GET only)

Stash the following into `ColonyState.raw_fast` or `raw_strategic` (or a dedicated
startup intel bag) so `WorldRawInputs.from_colony_state` can normalize them:

| Route | Cadence | Notes |
| --- | --- | --- |
| `GET /api/v1/version` | STARTUP_ONCE | rimworld/rimapi versions |
| `GET /api/v1/mods/list` | STARTUP_ONCE | DLC package_ids |
| `GET /api/v1/world/grid` | STARTUP_ONCE | compact summary only; do not re-poll every tick |
| `GET /api/v1/world/player/settlements` | STARTUP_ONCE | already polled in `poll_config` — also keep raw |
| `GET /api/v1/quests?map_id=` | STRATEGIC_POLL | bare `/quests` 404; require map_id |
| `GET /api/v1/factions` | STARTUP_ONCE | schema unknown — capture live sample first |
| `GET /api/v1/faction/relations` | STRATEGIC_POLL | GET only; never POST goodwill |
| `GET /api/v1/world/settlements` | STARTUP_ONCE | distinct from player/settlements |
| `GET /api/v1/world/sites` | STRATEGIC_POLL | |
| `GET /api/v1/world/caravans` | STRATEGIC_POLL | |
| `GET /api/v1/world/caravan/path` | on demand | only when cost fields verified |
| `GET /api/v1/traders/defs` | STRATEGIC_POLL | |

Do **not** poll unbounded `/map/plants`. Do **not** POST `/faction/goodwill`.

## SCR-INTEL-B-002 — Persist live WORLD probe artifacts

On first live read-only recon (WAVE 6), write samples under `artifacts/intelligence/`:

- `live_world_probe.json` — grid tile sample, player settlements, factions, relations, sites, quests containers + one nested quest row keys, caravans/path if any, traders/defs
- Capture datetime season/quadrum key names if present

Update capability matrix rows 5–11, 9 nested schema, TIME season from PARTIAL/NEEDS_PROBE → AVAILABLE only after samples exist.

## SCR-INTEL-B-003 — Architecture guard

Add `src/rimplayer/intelligence` to banned transport/ActionExecutor importers in
`tests/unit/test_architecture_guards.py` (intelligence must stay read-only;
collectors consume injected payloads / ColonyState only).

## SCR-INTEL-B-004 — Package `__init__` merge

Keep additive exports for `collect_world_dossier`, `WorldDossier`, `WorldRawInputs`
alongside sibling WAVE 1 agents. Prefer leaf imports during parallel merges.

## SCR-INTEL-B-005 — Deferred (not Agent B)

- Expansion / second-colony tile ranking (matrix #12 DEFERRED)
- Grand/Commander/Needle brief wiring (Agent K)
- Ledger `world_dossiers` / `quest_evaluations` tables (Agent J)
- Dashboard world/faction/quest panels (Agent L)
