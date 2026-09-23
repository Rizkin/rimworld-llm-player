# COLONY-INTELLIGENCE-01 — WAVE 1 Agent B report

## AGENT
B — WORLD intelligence

## DOMAINS
WORLD (GameContext, WorldDossier, factions, settlements, quests, trade/caravan readiness)

## OBSERVABLE fields
- `ColonyState`: day, storyteller, difficulty (+source), world_seed (+source), starting_tile, map_id, game_tick, environment classes, weather (via climate reuse)
- Live-proven (when injected): `/api/v1/version`, `/api/v1/mods/list` (DLC package_ids), `/api/v1/world/grid` tiles `{id,biome,temperature,rainfall,hilliness}`, `/api/v1/world/tile`, `/api/v1/world/player/settlements` (tile_id, faction.is_player), `/api/v1/quests?map_id=` containers `{active_quests,historical_quests}`, `/api/v1/datetime` (day; season key if present)
- Quest nested fields only when keys present on rows (id/title/status/expiry/rewards/requirements/faction) — never invented

## DERIVED fields
- Land tile counts from grid + `is_land_tile`
- Tile `environment_classes` via `tile_classes`
- Faction posture from observed relation/goodwill (B101–B105) — no mutation
- Nearby settlement **listing** without distance ranking
- Nearest friendly/hostile/trade **only when travel_costs dict provided** (B013/B019)
- QuestEvaluation qualitative bands (B023/B201–B208); Grand quest posture string (B025); Commander opportunity labels (B026)
- Caravan readiness status from observed caravan/path payloads without inventing path cost

## UNAVAILABLE / NEEDS_PROBE / NOT_EXPOSED / DEFERRED
- Scenario DefName — NEEDS_PROBE
- Factions / diplomacy goodwill schema — NEEDS_PROBE (routes exist, no live sample)
- `/world/settlements`, `/world/sites`, traders/defs, caravans/path — NEEDS_PROBE
- Roads/rivers — NOT_EXPOSED (not invented from names)
- Expansion candidates — DEFERRED (matrix #12)
- Quest rewards/expiry nested schema — UNKNOWN until probe (container PARTIAL)
- Season — PARTIAL (datetime polled; key names unconfirmed)
- Travel accessibility / nearest_* ranking without cost — NEEDS_PROBE
- Trade export candidates — empty (survival reserves protected; Agent G surplus later)

## LIVE_PROBES_REQUIRED
GET-only: factions, faction/relations, world/settlements, world/sites, quests nested row schema, traders/defs, world/caravans, world/caravan/path cost fields, datetime season keys, version/mods on observer startup bag. See SHARED_CHANGE_REQUESTS_wave1_agent_b.md.

## MODELS / ANALYZERS
- Models: `GameContext`, `WorldTileSummary`, `WorldGeographySummary`, `SettlementRef`, `FactionDossier`, `QuestDossier`, `QuestEvaluation`, `NearbySettlementSummary`, `TradeSummary`, `CaravanReadiness`, `WorldDossier`
- Collectors: `WorldRawInputs`, `collect_game_context`, `collect_geography`, `collect_settlements`, `collect_factions`, `collect_quests`, `collect_world_dossier`
- Analyzers: `faction_posture_from_observed`, `derive_nearby_settlements`, `evaluate_quest(s)`, `grand_quest_posture`, `assess_caravan_readiness`

## FILES_CHANGED
- `src/rimplayer/intelligence/models/world.py` (new)
- `src/rimplayer/intelligence/collectors/world.py` (new)
- `src/rimplayer/intelligence/analyzers/world.py` (new)
- `src/rimplayer/intelligence/models/common.py` (shared merge: provenance/bands + ProvenanceKind alias)
- `src/rimplayer/intelligence/models/__init__.py` (WORLD exports merged)
- `src/rimplayer/intelligence/collectors/__init__.py` (WORLD + sibling merge)
- `src/rimplayer/intelligence/analyzers/__init__.py` (WORLD + topology/resources merge)
- `src/rimplayer/intelligence/__init__.py` (WORLD root exports; lean during parallel merge)
- `tests/unit/intelligence/test_world.py` (new)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_b.md` (new)

## SHARED_CHANGE_REQUESTS
`artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_b.md` (SCR-INTEL-B-001…005)

## TESTS
`tests/unit/intelligence/test_world.py` — game context, quests no invented rewards, quest eval no auto-accept, nearby without/with travel cost, faction posture, caravan NEEDS_PROBE, degraded flags, grid+quests assemble, extra=forbid, no transport/executor imports

## FOCUSED_TEST_RESULT
`pytest tests/unit/intelligence/test_world.py -q` → **11 passed**

## PERFORMANCE
Pure in-memory normalize/derive; no RIMAPI calls from collectors; full grid not re-emitted (counts + current tile only)

## READY_FOR_MERGE
YES (WORLD leaf modules). Coordinate package `__init__` / `common.py` with sibling WAVE 1 agents. Do not wire Observer until SCR-INTEL-B-001 applied by coordinator.

## REMAINING_GAPS
- Observer does not yet poll WORLD routes into raw_* → dossiers degrade with NEEDS_PROBE flags by design
- Nested quest/faction schemas unverified live
- No travel ranking without exposed costs
- Expansion DEFERRED; roads/rivers NOT_EXPOSED
- Combat pressure always UNKNOWN (combat FROZEN)
