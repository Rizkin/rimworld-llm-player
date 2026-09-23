# Information capability matrix

Generated: `2026-09-23T16:40:53.840901+00:00`
Project: COLONY-INTELLIGENCE-01 / WAVE 0 Agent A
Concepts classified: **155/155**

## Evidence bases

- `artifacts/rimapi_live/endpoints.json` (105 GET routes)
- `artifacts/capabilities/observation_catalog.json`
- `artifacts/probes/colonists_detailed_v2.json`, `capabilities_readonly.json`
- `artifacts/rimapi_live/colonist_schema.json`, `events_endpoints_probe.json`
- `CAPABILITY_MATRIX.md`, `IMPLEMENTATION_STATUS.md` live facts
- Observer / WorldCache / farm / state / production / grand_strategy code paths

## Rules

- Classification never inferred from endpoint names alone.
- Unknown fields stay `UNKNOWN`/`null` — no fake healthy defaults.
- No mutating probes. High-value unknowns → `NEEDS_LIVE_PROBE`.
- Combat remains FROZEN. Intelligence is read-only.

## Summary counts

### By status

| Status | Count |
| --- | ---: |
| `AVAILABLE` | 27 |
| `DEFERRED` | 47 |
| `NEEDS_PROBE` | 22 |
| `NOT_EXPOSED` | 15 |
| `PARTIAL` | 44 |

### By source

| Source | Count |
| --- | ---: |
| `DERIVED_PYTHON` | 71 |
| `NEEDS_LIVE_PROBE` | 22 |
| `NOT_EXPOSED` | 15 |
| `OBSERVED_RIMAPI` | 44 |
| `RESEARCH_KB` | 3 |

## Matrix

| # | Domain | Field | Imp | Source | Endpoint | Raw path | Live? | Der | KB | Refresh | G | C | N | D | Hist | Status | Notes |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | WORLD | Game/scenario rules | P0 | `OBSERVED_RIMAPI` | GET /api/v1/version; GET /api/v1/mods/list; GET /api/v1/game/state | version.*; mods/list[]; game/state.{storyteller,program_state,colony_wealth} | YES |  |  | `STARTUP_ONCE` | Y | Y |  | Y | Y | `PARTIAL` | Live mods/list + version + game/state storyteller observed (capabilities_readonly). Scenario name/rules DefName not observed in polled payloads — leave UNKNOWN until probed. Difficulty present on ColonyState when set by lifecycle, not always on game/state. |
| 2 | WORLD | World geography | P0 | `OBSERVED_RIMAPI` | GET /api/v1/world/grid | world/grid[]/{tiles}[:].{biome,temperature,rainfall,hilliness,id} | YES |  |  | `STARTUP_ONCE` | Y | Y |  | Y |  | `AVAILABLE` | tile_select.py documents live grid fields biome/temperature/rainfall/hilliness; used for Day0/benchmark tile pick. Do not invent roads/rivers from names alone. |
| 3 | WORLD | Current settlement tile | P0 | `OBSERVED_RIMAPI` | GET /api/v1/world/player/settlements; GET /api/v1/world/tile | world/player/settlements[].tile_id; world/tile?id= | YES |  |  | `STARTUP_ONCE` | Y | Y |  | Y | Y | `AVAILABLE` | Observer poll_config hits player/settlements; WorldCache fetches /world/tile (+details fallback). starting_tile on ColonyState. |
| 4 | WORLD | Regional climate | P0 | `OBSERVED_RIMAPI` | GET /api/v1/world/grid; GET /api/v1/world/tile; GET /api/v1/map/weather | tile.temperature/rainfall/biome; weather.temperature | YES | Y |  | `STATIC_PER_MAP` | Y | Y | Y | Y |  | `AVAILABLE` | Climate class derived via classify_environment from observed temp/rain; outdoor temp from /map/weather. |
| 5 | WORLD | Factions | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/factions; GET /api/v1/faction; GET /api/v1/faction/player; GET /api/v1/faction/def | UNKNOWN until probe | NO |  |  | `STARTUP_ONCE` | Y | Y |  | Y | Y | `NEEDS_PROBE` | Routes listed in endpoints dump + observation_catalog. No saved live payload fields in repo — do not infer schema from names. GET-only probe required. |
| 6 | WORLD | Diplomacy/goodwill | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/faction/relations; GET /api/v1/faction/relation-with | UNKNOWN until probe | NO |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | GET routes exist. POST /faction/goodwill and /faction/change/goodwill are ADMIN_FORBIDDEN — intelligence must never mutate. Read payload unverified. |
| 7 | WORLD | Faction settlements | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/world/settlements | UNKNOWN until probe | NO |  |  | `STARTUP_ONCE` | Y | Y |  | Y |  | `NEEDS_PROBE` | Endpoint in dump. Distinct from observed /world/player/settlements. Field set unknown. |
| 8 | WORLD | World sites | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/world/sites | UNKNOWN until probe | NO |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | Endpoint listed; no live sample artifact. |
| 9 | WORLD | Quests | P1 | `OBSERVED_RIMAPI` | GET /api/v1/quests?map_id= | data.{active_quests,historical_quests} | PARTIAL |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `PARTIAL` | Live fact (IMPLEMENTATION_STATUS/CHECKLIST): bare /quests 404; ?map_id=0 returns {active_quests,historical_quests}. Nested quest field schema not dumped — probe for title/expiry/rewards before claiming AVAILABLE. |
| 10 | WORLD | Trade destinations | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/traders/defs; GET /api/v1/world/settlements | UNKNOWN until probe | NO | Y |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` | traders/defs in dump (TradeController). Settlement tradeability not verified. No travel cost invention. |
| 11 | WORLD | Caravan routes | P2 | `NEEDS_LIVE_PROBE` | GET /api/v1/world/caravans; GET /api/v1/world/caravan/path | UNKNOWN until probe | NO |  |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` | Endpoints exist. No live path-cost sample. B013: no guessed travel math. |
| 12 | WORLD | Expansion / second-colony candidates | P2 | `DERIVED_PYTHON` | GET /api/v1/world/grid (+ settlements when probed) | derived from grid climate ranks | N/A | Y |  | `GRAND_REFRESH` | Y |  |  |  |  | `DEFERRED` | Can rank tiles from observed grid; second-colony strategy is P2. Mark UNKNOWN if settlements/sites missing. |
| 13 | LOCAL_MAP | Map dimensions | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/terrain; GET /api/v1/maps | terrain.{width/map_width,height/map_height} | YES |  |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `AVAILABLE` | WorldCache.dimensions from live terrain payload. |
| 14 | LOCAL_MAP | Terrain topology | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/terrain | terrain.{palette,grid,width,height} | YES |  |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `AVAILABLE` | RLE palette+grid decoded by farm.decode_terrain_grid. Never re-poll /map/plants for topology. |
| 15 | LOCAL_MAP | Walkability | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain (+ def/all terrain_defs) | derived: non-water/marsh/ice cells approx | PARTIAL | Y |  | `STATIC_PER_MAP` | Y | Y | Y |  |  | `PARTIAL` | No explicit walkable bit observed. farm._blocking_terrain uses water/ice/marsh tokens only — not full pathfinding. UNKNOWN where def fertility/pathCost absent. |
| 16 | LOCAL_MAP | Buildability | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain; POST /api/v1/builder/check-zone (mutation — not for intel poll) | derived approx from terrain | NO | Y |  | `STATIC_PER_MAP` | Y | Y |  |  |  | `PARTIAL` | Intelligence must not call zone_validate repeatedly. Derive coarse buildable regions from terrain; leave UNKNOWN if roof/support rules not exposed. |
| 17 | LOCAL_MAP | Fertility | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/terrain; GET /api/v1/def/all | terrain.fertility OR terrain_defs[].fertility via palette | YES | Y |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `PARTIAL` | WorldCache reads terrain.fertility when present; else fertility looked up from def/all. map_analyst averages values. |
| 18 | LOCAL_MAP | Water/marsh | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain | terrain.water/water_grid OR palette tokens | YES | Y |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `AVAILABLE` | WorldCache.water from terrain; blocking tokens include water/marsh. |
| 19 | LOCAL_MAP | Mountains/rock | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/terrain; GET /api/v1/map/ore | terrain.rock/mountain; ore payload | PARTIAL | Y |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `PARTIAL` | WorldCache.mountains from terrain rock/mountain keys. /map/ore fetched but ore schema not artifacted — NEEDS_PROBE for deposit labels. |
| 20 | LOCAL_MAP | Roof topology | P1 | `OBSERVED_RIMAPI` | GET /api/v1/map/rooms; GET /api/v1/map/fog-grid | rooms[].open_roof_count; fog-grid UNKNOWN | PARTIAL |  |  | `COMMANDER_REFRESH` |  | Y | Y | Y |  | `PARTIAL` | Room open_roof_count observed in temperature fixtures/live DTO notes. Full per-cell roof grid not observed. fog-grid listed but unprobed. |
| 21 | LOCAL_MAP | Existing enclosed areas | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/rooms | rooms[] (cells_count, temperature, open_roof_count…) | YES |  |  | `COMMANDER_REFRESH` | Y | Y | Y | Y |  | `AVAILABLE` | Observer strategic poll; temperature_safety documents live rooms DTO. |
| 22 | LOCAL_MAP | Natural chokepoints | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain | derived candidate regions (not raid path) | N/A | Y |  | `STATIC_PER_MAP` | Y | Y |  |  |  | `DEFERRED` | C015 candidates from topology; C017 forbids claiming exact raid paths. Analyzer not built in WAVE 0. |
| 23 | LOCAL_MAP | Attack approaches | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain | derived corridors / UNKNOWN | N/A | Y |  | `STATIC_PER_MAP` | Y | Y |  |  |  | `DEFERRED` | Broad approach corridors only; never exact raid prediction. |
| 24 | LOCAL_MAP | Edge/caravan access | P1 | `DERIVED_PYTHON` | GET /api/v1/map/terrain; GET /api/v1/maps | derived map-edge walkable approx | N/A | Y |  | `STATIC_PER_MAP` | Y | Y |  |  |  | `PARTIAL` | Coarse edge access can be derived; caravan entry cells not separately exposed. |
| 25 | LOCAL_MAP | Base-site candidates | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain (+ fertility/ore/water) | derived BaseSiteCandidate IDs | N/A | Y |  | `STATIC_PER_MAP` | Y | Y |  | Y | Y | `DEFERRED` | Schema planned; WAVE 0 does not implement analyzer. Planners get candidate IDs only once built. |
| 26 | MAP_RESOURCES | Steel | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/map/things; GET /api/v1/map/ore | resources.steel/critical_resources; things[def_name=Steel] | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y | Y | `PARTIAL` | Stored steel via resources/things observed in live food/start runs. Mineable steel deposits need /map/ore field confirmation. |
| 27 | MAP_RESOURCES | Components / compact machinery | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/map/things | resources.components; things Component* | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `PARTIAL` | Grand dossier aliases components/advanced_components. Compact machinery DefName presence = UNKNOWN until things sample confirms. |
| 28 | MAP_RESOURCES | Other mineable resources | P0 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/ore | UNKNOWN until probe | NO |  |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `NEEDS_PROBE` | WorldCache fetches /map/ore but no schema artifact. Do not invent ore DefNames. |
| 29 | MAP_RESOURCES | Wood | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/map/things | resources.wood; things WoodLog | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `AVAILABLE` | Observed via resources/things in Day0/survival runs. Standing trees are /map/plants — do not unbounded poll. |
| 30 | MAP_RESOURCES | Stone/chunks | P1 | `OBSERVED_RIMAPI` | GET /api/v1/map/things; GET /api/v1/resources/summary | things Chunk*; resources.stone | PARTIAL | Y |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Thing rows expose def_name/stack; category banding is derived. Leave UNKNOWN if summary omits stone. |
| 31 | MAP_RESOURCES | Wild food | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/things; GET /api/v1/map/plants (bounded/avoid) | things Food*; plants harvestable | PARTIAL | Y |  | `STRATEGIC_POLL` |  | Y | Y | Y |  | `PARTIAL` | Accessible nutrition from things is live-proven. Full plants dump is deliberately avoided (C003). |
| 32 | MAP_RESOURCES | Healroot | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/things; GET /api/v1/map/plants | def_name Plant_Healroot / RawHealroot UNKNOWN until seen | NO |  | Y | `STRATEGIC_POLL` |  | Y |  | Y |  | `NEEDS_PROBE` | No artifacted healroot rows. KB may describe use once DefName observed. |
| 33 | MAP_RESOURCES | Fertile farmland | P0 | `DERIVED_PYTHON` | GET /api/v1/map/terrain; GET /api/v1/map/farm/summary | derived growable cells; farm/summary | YES | Y |  | `STATIC_PER_MAP` | Y | Y |  | Y |  | `AVAILABLE` | farm.cell_growable + farm/summary polled strategically. |
| 34 | MAP_RESOURCES | Geothermal vents | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/things; GET /api/v1/map/buildings | SteamGeyser / geothermal UNKNOWN until observed | NO | Y | Y | `STATIC_PER_MAP` | Y | Y |  | Y |  | `NEEDS_PROBE` | map_analysis.geothermal_count exists but needs verified thing/building DefNames. power.py knows GeothermalGenerator building only. |
| 35 | MAP_RESOURCES | Water-power opportunities | P2 | `DERIVED_PYTHON` | GET /api/v1/map/terrain | derived water adjacency + KB watermill | N/A | Y | Y | `STATIC_PER_MAP` | Y |  |  |  |  | `DEFERRED` | No dedicated RIMAPI field. Opportunity = derived + KB; never invent river flow. |
| 36 | MAP_RESOURCES | Special DLC resources | P2 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/things; GET /api/v1/resources/summary | UNKNOWN DLC DefNames until observed | NO |  | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` | Do not guess Anomaly/Biotech resource DefNames. KB cards only after DefName seen. |
| 37 | WILDLIFE | Wild animals | P1 | `OBSERVED_RIMAPI` | GET /api/v1/map/animals | animals[] position/def/faction flags | YES |  |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `AVAILABLE` | Observer strategic poll. Live position axis quirk documented in production._pawn_cell. |
| 38 | WILDLIFE | Safe hunt candidates | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals | derived: not manhunter/predator/hostile + KB | PARTIAL | Y | Y | `STRATEGIC_POLL` |  | Y | Y |  |  | `PARTIAL` | production._is_dangerous_animal uses live flags; SAFE/CAUTION/DANGEROUS/UNKNOWN needs KB enrichment. Intel does not designate. |
| 39 | WILDLIFE | Dangerous hunt candidates | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals | derived + KB | PARTIAL | Y | Y | `STRATEGIC_POLL` |  | Y | Y |  |  | `PARTIAL` | Same as 38 with dangerous class. |
| 40 | WILDLIFE | Predator risk | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals; GET /api/v1/map/creatures/summary | animals.predator/manhunter; creatures/summary | PARTIAL | Y | Y | `FAST_STATE` |  | Y | Y | Y |  | `PARTIAL` | Flags when present; else UNKNOWN. creatures/summary enemies/insectoids observed live. |
| 41 | WILDLIFE | Taming opportunities | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals | derived + RESEARCH_KB | N/A | Y | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `DEFERRED` | Requires KB taming chance; no auto-tame intent from intel. |
| 42 | WILDLIFE | Caravan-animal opportunities | P2 | `RESEARCH_KB` | GET /api/v1/map/animals | KB pack-animal traits after species known | N/A | Y | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `DEFERRED` | Species from animals; utility from KB only. |
| 43 | WILDLIFE | Livestock opportunities | P2 | `DERIVED_PYTHON` | GET /api/v1/map/animals | derived owned/wild + KB | N/A | Y | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `DEFERRED` |  |
| 44 | WILDLIFE | Animal product opportunities | P2 | `RESEARCH_KB` | GET /api/v1/map/animals | KB products by species | N/A |  | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `DEFERRED` | FACT vs STRATEGY separation required. |
| 45 | WILDLIFE | Owned-animal economy | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals | animals with player faction | PARTIAL | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Faction string used to exclude owned from hunt. Sex/age/training/pregnancy fields = UNKNOWN until payload demonstrates them. |
| 46 | PAWNS | Pawn identity | P0 | `OBSERVED_RIMAPI` | GET /api/v1/colonists; GET /api/v2/colonists/detailed | pawn.{id,name,gender} | YES |  |  | `FAST_STATE` | Y | Y | Y | Y | Y | `AVAILABLE` | colonist_schema + probes/colonists_detailed_v2.json. |
| 47 | PAWNS | Age | P0 | `OBSERVED_RIMAPI` | GET /api/v1/colonists; GET /api/v2/colonists/detailed | pawn.age | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `AVAILABLE` | Observed numeric age on fast + detailed rows. |
| 48 | PAWNS | Backstories | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/colonists/detailed; GET /api/v1/colonist/detailed; GET /api/v1/pawns/details | UNKNOWN — absent from v2 detailes wrap | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NEEDS_PROBE` | v2 detailed probe has no backstory keys. Bare /pawns/details 404 without query (colonist_schema). Probe documented query only. |
| 49 | PAWNS | Skills | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | detailes.work_info.skills[] | YES |  |  | `STRATEGIC_POLL` | Y | Y | Y | Y | Y | `AVAILABLE` | Full skill rows with level/passion/disabled flags in live probe. |
| 50 | PAWNS | Passions | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | work_info.skills[].passion | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `AVAILABLE` | passion int observed (0/1/2). |
| 51 | PAWNS | Traits | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | work_info.traits[] | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `AVAILABLE` | name/label/disabled_work_tags observed. |
| 52 | PAWNS | Incapabilities | P0 | `DERIVED_PYTHON` | GET /api/v2/colonists/detailed | skills.disabled_work_tags; work_priorities.is_totally_disabled | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `PARTIAL` | No separate incapabilities array in probe; derive from disabled flags. Explicit incapable_of list = UNKNOWN if absent. |
| 53 | PAWNS | Health | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | detailes.medical_info.{health,is_downed,hediffs,moving,consciousness} | YES |  |  | `STRATEGIC_POLL` | Y | Y | Y | Y | Y | `AVAILABLE` | medical_info observed; note consciousness/moving may be 0.0 even when active — do not invent healthy defaults. |
| 54 | PAWNS | Body-part status | P1 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | hediffs[].{part_label,part_def_name} | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Parts appear via hediffs only — not a full body-part efficiency map. Missing parts = UNKNOWN. |
| 55 | PAWNS | Chronic conditions | P0 | `DERIVED_PYTHON` | GET /api/v2/colonists/detailed | hediffs where is_permanent or chronic defs | YES | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | is_permanent observed (e.g. old gunshot). Chronic classification may use KB labels. |
| 56 | PAWNS | Needs | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed; GET /api/v1/colonists | pawn.hunger; detailes.{sleep,comfort,joy,beauty,energy,drugs_desire} | YES |  |  | `FAST_STATE` |  | Y | Y | Y |  | `PARTIAL` | hunger/mood on fast row; richer needs on detailed. energy=0.0 observed — treat as observed value, not coerce. |
| 57 | PAWNS | Mood | P0 | `OBSERVED_RIMAPI` | GET /api/v1/colonists; GET /api/v2/colonists/detailed | pawn.mood | YES |  |  | `FAST_STATE` | Y | Y | Y | Y |  | `AVAILABLE` |  |
| 58 | PAWNS | Current job | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | work_info.current_job | YES |  |  | `FAST_STATE` |  | Y | Y | Y |  | `AVAILABLE` | String job def observed (e.g. Wait_Combat). |
| 59 | PAWNS | Work priorities | P0 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | work_info.work_priorities[] | YES |  |  | `STRATEGIC_POLL` |  | Y | Y | Y |  | `AVAILABLE` | work_type/priority/is_totally_disabled observed. |
| 60 | PAWNS | Equipment | P0 | `NEEDS_LIVE_PROBE` | GET /api/v1/colonist/inventory; GET /api/v1/pawns/inventory | UNKNOWN — not in v2 detailes wrap | NO |  |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `NEEDS_PROBE` | Playbooks read pawn.equipment but observer merge does not populate it from detailed. Inventory GETs listed; probe required. Missing stays UNKNOWN. |
| 61 | PAWNS | Apparel | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/colonist/inventory; GET /api/v1/pawns/inventory; GET /api/v1/outfits | UNKNOWN | NO |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | Absent from v2 detailed probe. |
| 62 | PAWNS | Combat capability | P0 | `DERIVED_PYTHON` | GET /api/v2/colonists/detailed (+ inventory when probed) | derived from Shooting/Melee + equipment + health | PARTIAL | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `PARTIAL` | Skills/health observed; equipment unknown until probe. Combat Director remains FROZEN — intel scores only. |
| 63 | PAWNS | Relationships | P1 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed; GET /api/v1/pawns/relations; GET /api/v1/pawns/opinions | social_info.direct_relations[]; children_count | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `PARTIAL` | direct_relations Parent/Lover observed. Friend/rival opinions need /pawns/opinions probe. Mutation POSTs forbidden. |
| 64 | PAWNS | Ideology | P1 | `NOT_EXPOSED` | (no ideology GET in endpoints dump) | null | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | No /ideology* routes among 105 GETs. v2 detailed has no ideo fields. Remain UNKNOWN — do not invent from DLC enabled. |
| 65 | PAWNS | Royalty status | P1 | `NOT_EXPOSED` | (no royalty/title GET) | null | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | Absent from detailed probe. Grand dossier reads optional keys if ever present; currently UNKNOWN. |
| 66 | PAWNS | Genes / xenotype | P1 | `NOT_EXPOSED` | (no gene/xenotype GET) | null | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | Not in v2 detailed keys. Biotech active in mods/list does not expose pawn genes. |
| 67 | PAWNS | Mechanitor status | P2 | `NOT_EXPOSED` | (no mechanitor GET) | null | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 68 | PAWNS | Children / growth | P2 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed | social_info.children_count; growth fields UNKNOWN | PARTIAL |  |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `PARTIAL` | children_count observed. Pregnancy/growth stage not in probe — UNKNOWN. |
| 69 | PAWNS | Anomaly-relevant pawn state | P2 | `NEEDS_LIVE_PROBE` | GET /api/v2/colonists/detailed (hediffs) | hediffs may carry anomaly defs — unconfirmed | NO | Y | Y | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` | No dedicated anomaly pawn route. Only possible via hediff DefNames if present. |
| 70 | HUMAN_CAPITAL | Pawn role assignment | P0 | `DERIVED_PYTHON` | colonists/detailed skills/traits/incap | derived ColonyCapabilityMatrix roles | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` | WAVE 2 Agent F. Inputs AVAILABLE (skills etc.). |
| 71 | HUMAN_CAPITAL | Primary specialization | P0 | `DERIVED_PYTHON` | (derived) | PawnDevelopmentPlan.primary | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 72 | HUMAN_CAPITAL | Secondary specialization | P0 | `DERIVED_PYTHON` | (derived) | PawnDevelopmentPlan.secondary | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 73 | HUMAN_CAPITAL | Backup specialization | P0 | `DERIVED_PYTHON` | (derived) | PawnDevelopmentPlan.backup | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 74 | HUMAN_CAPITAL | Capability matrix | P0 | `DERIVED_PYTHON` | (derived from pawn dossiers) | ColonyCapabilityMatrix | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y | Y | Y | Y | `DEFERRED` | Coverage bands NONE..STRONG — not highest-skill-only. |
| 75 | HUMAN_CAPITAL | Single points of failure | P0 | `DERIVED_PYTHON` | (derived) | RoleCoverage.SINGLE_POINT_FAILURE | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 76 | HUMAN_CAPITAL | Role conflicts | P0 | `DERIVED_PYTHON` | (derived) | RoleConflict[] | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 77 | HUMAN_CAPITAL | Recruitment needs | P1 | `DERIVED_PYTHON` | (derived) | RecruitmentNeeds | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y |  | `DEFERRED` | No recruit mutation from intel. |
| 78 | HUMAN_CAPITAL | Prisoner/recruit evaluation | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/pawns (+ detailed) | prisoners UNKNOWN until map/pawns schema probed | NO | Y |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` | /map/pawns listed; not in Observer strategic set. Prisoner fields unobserved. |
| 79 | HUMAN_CAPITAL | Pawn development plans | P0 | `DERIVED_PYTHON` | (derived) | PawnDevelopmentPlan | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 80 | COLONY_SYSTEMS | Food | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/map/things; GET /api/v1/ui/alerts | resources nutrition; things food stacks; alerts | YES | Y |  | `FAST_STATE` | Y | Y | Y | Y | Y | `AVAILABLE` | compute_derived food_days/bands; forbidden vs accessible stacks live-proven. |
| 81 | COLONY_SYSTEMS | Medicine | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/map/things | resources medicine; things Medicine* | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `AVAILABLE` |  |
| 82 | COLONY_SYSTEMS | Mood (colony) | P1 | `DERIVED_PYTHON` | GET /api/v1/colonists | aggregate pawn.mood + BREAK_RISK alerts | YES | Y |  | `FAST_STATE` | Y | Y |  | Y |  | `PARTIAL` | No separate colony mood endpoint. |
| 83 | COLONY_SYSTEMS | Housing | P0 | `DERIVED_PYTHON` | GET /api/v1/map/rooms; GET /api/v1/map/buildings; GET /api/v1/ui/alerts | beds/rooms vs living_colonists | YES | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `PARTIAL` | bed_capacity/shelter_capacity derived facts in observation_catalog. |
| 84 | COLONY_SYSTEMS | Temperature | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/weather; GET /api/v1/map/rooms; GET /api/v1/ui/alerts | weather.temperature; rooms[].temperature | YES | Y |  | `FAST_STATE` |  | Y | Y | Y |  | `AVAILABLE` | temperature_emergency derived; safe Goto logic separate (combat frozen N/A). |
| 85 | COLONY_SYSTEMS | Power | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/power/info | power.{current_power,total_consumption,…} | YES | Y |  | `FAST_STATE` | Y | Y | Y | Y |  | `AVAILABLE` | power_margin derived; live PRE50 power scenario evidence. |
| 86 | COLONY_SYSTEMS | Research | P0 | `OBSERVED_RIMAPI` | GET /api/v1/research/summary; /progress; /tree; /finished | research.* | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `AVAILABLE` | Observer strategic polls summary/progress/tree. |
| 87 | COLONY_SYSTEMS | Production | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/work-tables; GET /api/v1/buildings/bills | work-tables[]; bills[] | YES | Y |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Tables+bills polled. Full ProductionChainState analyzer deferred to WAVE 1/2. |
| 88 | COLONY_SYSTEMS | Storage | P1 | `OBSERVED_RIMAPI` | GET /api/v1/resources/stored; GET /api/v1/resources/storages/summary; GET /api/v1/map/zones | stored; storages/summary; zones stockpile | PARTIAL |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | stored + zones observed via Observer. storages/summary listed but not polled — probe for capacity. |
| 89 | COLONY_SYSTEMS | Logistics | P1 | `DERIVED_PYTHON` | things positions + stockpile zones | approx haul distance — no full pathing every tick | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` | G008/G009: no expensive full pathing. |
| 90 | COLONY_SYSTEMS | Animals (colony system) | P1 | `DERIVED_PYTHON` | GET /api/v1/map/animals | owned animals food burden | PARTIAL | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Overlaps wildlife owned-economy. |
| 91 | COLONY_SYSTEMS | Apparel (colony stores) | P2 | `OBSERVED_RIMAPI` | GET /api/v1/map/things; GET /api/v1/outfits | things apparel defs; outfits | PARTIAL |  |  | `STRATEGIC_POLL` |  | Y |  | Y |  | `PARTIAL` | outfits GET unprobed. |
| 92 | COLONY_SYSTEMS | Drugs | P2 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/things; GET /api/v1/resources/summary | drug DefNames UNKNOWN until seen | NO |  | Y | `STRATEGIC_POLL` |  | Y |  | Y |  | `NEEDS_PROBE` | drugs_desire need observed on pawns; colony drug stocks not artifacted. |
| 93 | COLONY_SYSTEMS | Policies | P1 | `OBSERVED_RIMAPI` | GET /api/v2/colonists/detailed; GET /api/v1/outfits | policies_info.{food_policy_id,hostility_response,medical_policy_id} | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | IDs observed, not full policy contents. No policy mutation unless allowlisted. |
| 94 | COLONY_SYSTEMS | Schedules | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/time-assignments | UNKNOWN until probe | NO |  |  | `STRATEGIC_POLL` |  | Y |  | Y |  | `NEEDS_PROBE` | GET listed. POST colonist/time-assignment is UNKNOWN write (not allowlisted) — plan-only until allowed. |
| 95 | COLONY_SYSTEMS | Rooms | P0 | `OBSERVED_RIMAPI` | GET /api/v1/map/rooms | rooms[] | YES |  |  | `COMMANDER_REFRESH` | Y | Y | Y | Y |  | `AVAILABLE` |  |
| 96 | CONSTRUCTION | Master base plan | P0 | `DERIVED_PYTHON` | (synthesis over map candidates) | ConstructionMasterPlan | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` | WAVE 2 Agent H. No planner coordinates. |
| 97 | CONSTRUCTION | District plan | P0 | `DERIVED_PYTHON` | (derived) | DistrictPlan bound to candidate IDs | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 98 | CONSTRUCTION | Building projects | P0 | `DERIVED_PYTHON` | GET /api/v1/map/buildings (+ blueprints) | ConstructionProject + observed unfinished | PARTIAL | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `PARTIAL` | Buildings observed; project model not built. unfinished_critical_construction derived fact exists. |
| 99 | CONSTRUCTION | Project dependency graph | P0 | `DERIVED_PYTHON` | (derived + RESEARCH_KB research prereqs) | DAG | N/A | Y | Y | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` |  |
| 100 | CONSTRUCTION | Construction queue/portfolio | P0 | `DERIVED_PYTHON` | (derived) | ConstructionPortfolio MUST/NEXT/LATER/DEFERRED | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 101 | CONSTRUCTION | Expansion phases | P0 | `DERIVED_PYTHON` | (derived) | SURVIVAL→…→SPECIALIZATION | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y |  | `DEFERRED` | colony_phase derived fact exists at coarse level. |
| 102 | CONSTRUCTION | Material budget | P0 | `DERIVED_PYTHON` | resources/summary + things | derived vs project costs (KB) | PARTIAL | Y | Y | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `PARTIAL` | Stock levels observed; recipe costs need KB/item recipes probe. |
| 103 | CONSTRUCTION | Labor budget | P0 | `DERIVED_PYTHON` | colonists skills/work priorities | derived builder coverage | YES | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `PARTIAL` | builder_candidates already derived. |
| 104 | SECURITY | Defense geometry | P0 | `DERIVED_PYTHON` | map terrain + buildings | DefenseDossier topology | N/A | Y | Y | `STATIC_PER_MAP` | Y | Y |  | Y |  | `DEFERRED` | Combat FROZEN. No forced killbox. Topology-only until WAVE 2. |
| 105 | SECURITY | Combat roster | P0 | `DERIVED_PYTHON` | colonists detailed + equipment probe | derived capable fighters | PARTIAL | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y |  | `PARTIAL` | combat_capable_colonists derived today from skills/health without reliable equipment. |
| 106 | SECURITY | Safe zones | P1 | `DERIVED_PYTHON` | map/zones + rooms | derived | N/A | Y |  | `COMMANDER_REFRESH` |  | Y | Y |  |  | `DEFERRED` |  |
| 107 | SECURITY | Civilian retreat zones | P1 | `DERIVED_PYTHON` | (derived) | derived | N/A | Y |  | `COMMANDER_REFRESH` |  | Y | Y |  |  | `DEFERRED` |  |
| 108 | SECURITY | Fire safety | P1 | `OBSERVED_RIMAPI` | GET /api/v1/ui/alerts; map things/buildings | FIRE alerts; fire emergency derived | YES | Y |  | `FAST_STATE` |  | Y | Y | Y |  | `PARTIAL` | fire_emergency in derived facts. Full fire-spread map NOT_EXPOSED. |
| 109 | SECURITY | Raid fallback positions | P1 | `DERIVED_PYTHON` | map topology | derived candidates | N/A | Y |  | `STATIC_PER_MAP` | Y | Y |  |  |  | `DEFERRED` | Combat FROZEN — dossier only. |
| 110 | SECURITY | Critical asset protection | P1 | `DERIVED_PYTHON` | buildings + power + research | derived asset list | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 111 | DLC | Ideology progression | P1 | `NOT_EXPOSED` | (no ideology GET) | null | NO |  | Y | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | DLC installed (mods/list) but no RIMAPI ideology read route in dump. |
| 112 | DLC | Ideology roles | P1 | `NOT_EXPOSED` | (no ideology GET) | null | NO |  |  | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 113 | DLC | Ritual calendar | P1 | `NOT_EXPOSED` | (no ritual GET) | null | NO |  |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 114 | DLC | Royalty progression | P1 | `NOT_EXPOSED` | (no royalty GET) | null | NO |  | Y | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | Honor/titles not in observed pawn payloads. |
| 115 | DLC | Psycasts | P2 | `NOT_EXPOSED` | (no psycast GET) | null | NO |  | Y | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 116 | DLC | Biotech progression | P1 | `NOT_EXPOSED` | (no biotech GET) | null | NO |  | Y | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 117 | DLC | Mechanitor/mechs | P2 | `NEEDS_LIVE_PROBE` | GET /api/v1/map/creatures/summary; GET /api/v1/map/pawns; GET /api/v1/map/buildings | mechs may appear as creatures/buildings — unconfirmed | NO | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | No mechanitor API. Possible incidental observation only. |
| 118 | DLC | Gene strategy | P2 | `NOT_EXPOSED` | (no gene GET) | null | NO |  | Y | `STARTUP_ONCE` | Y |  |  |  |  | `NOT_EXPOSED` | KB may hold general gene doctrine; no colony gene inventory. |
| 119 | DLC | Pollution | P2 | `NOT_EXPOSED` | (no pollution GET) | null | NO |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NOT_EXPOSED` |  |
| 120 | DLC | Anomaly progression | P2 | `NOT_EXPOSED` | (no anomaly GET) | null | NO |  | Y | `STARTUP_ONCE` | Y | Y |  |  |  | `NOT_EXPOSED` | insectoid_count is proxy only — not monolith/study progress. |
| 121 | DLC | Containment | P2 | `NOT_EXPOSED` | (no containment GET) | null | NO |  |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 122 | ECONOMY | Colony wealth | P0 | `OBSERVED_RIMAPI` | GET /api/v1/game/state | game/state.colony_wealth | YES |  |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `AVAILABLE` | Live capabilities_readonly game_state.colony_wealth. Also metric_extract from resources when present. |
| 123 | ECONOMY | Wealth growth | P0 | `DERIVED_PYTHON` | game/state.colony_wealth history | delta / wealth_trend | YES | Y |  | `STRATEGIC_POLL` | Y | Y |  | Y | Y | `PARTIAL` | Requires persistence of snapshots (WAVE 2 store). Trend UNKNOWN without history. |
| 124 | ECONOMY | Wealth allocation | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/resources/summary; GET /api/v1/game/state | category breakdown UNKNOWN if not exposed | NO | Y |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | G101: category breakdown UNKNOWN if not exposed — do not invent. |
| 125 | ECONOMY | Resource reserves | P0 | `OBSERVED_RIMAPI` | GET /api/v1/resources/summary; GET /api/v1/resources/stored | resources.*; stored | YES | Y |  | `STRATEGIC_POLL` | Y | Y | Y | Y | Y | `AVAILABLE` |  |
| 126 | ECONOMY | Strategic reserves | P0 | `DERIVED_PYTHON` | resources + food_days + medicine | bands abundant..critical | YES | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `PARTIAL` | Relative bands only; no universal invented thresholds (C113). |
| 127 | ECONOMY | Trade economy | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/traders/defs; world settlements | UNKNOWN | NO | Y |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` |  |
| 128 | ECONOMY | Export candidates | P1 | `DERIVED_PYTHON` | resources/things + KB value | derived surplus | N/A | Y | Y | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` | Never sell survival reserves for value alone. |
| 129 | ECONOMY | Import priorities | P1 | `DERIVED_PYTHON` | gaps from reserves/capability | derived | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` |  |
| 130 | TIME | Season | P0 | `OBSERVED_RIMAPI` | GET /api/v1/datetime | datetime season/quadrum fields | PARTIAL |  |  | `FAST_STATE` | Y | Y | Y | Y |  | `PARTIAL` | datetime polled every fast cycle; exact season key names need confirmation from live sample — day/tick available via game state. |
| 131 | TIME | Growing calendar | P0 | `DERIVED_PYTHON` | datetime + tile climate + RESEARCH_KB | derived growing days | PARTIAL | Y | Y | `STATIC_PER_MAP` | Y | Y |  | Y |  | `PARTIAL` | Grand EnvironmentDossier.growing_season uses observed climate; full calendar UNKNOWN without KB+season. |
| 132 | TIME | Winter deadline | P0 | `DERIVED_PYTHON` | datetime + climate | UpcomingDeadline | N/A | Y | Y | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` | No storyteller prediction (H301). |
| 133 | TIME | Summer/heat deadline | P1 | `DERIVED_PYTHON` | datetime + climate | UpcomingDeadline | N/A | Y | Y | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` |  |
| 134 | TIME | Ritual deadlines | P1 | `NOT_EXPOSED` | (no ritual GET) | null | NO |  |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NOT_EXPOSED` |  |
| 135 | TIME | Quest expiries | P1 | `NEEDS_LIVE_PROBE` | GET /api/v1/quests?map_id= | active_quests[*].expiry UNKNOWN | PARTIAL |  |  | `STRATEGIC_POLL` | Y | Y |  | Y |  | `NEEDS_PROBE` | Container keys observed; expiry field not verified. |
| 136 | TIME | Research horizon | P1 | `DERIVED_PYTHON` | GET /api/v1/research/tree; /progress | derived next projects | YES | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` |  |
| 137 | TIME | Construction deadlines | P1 | `DERIVED_PYTHON` | (portfolio + labor/materials) | derived | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  |  |  | `DEFERRED` |  |
| 138 | TIME | Caravan windows | P2 | `NEEDS_LIVE_PROBE` | GET /api/v1/world/caravans; datetime | UNKNOWN | NO | Y |  | `STRATEGIC_POLL` | Y | Y |  |  |  | `NEEDS_PROBE` |  |
| 139 | STRATEGIC_SYNTHESIS | Strengths | P0 | `DERIVED_PYTHON` | (intelligence synthesis) | StrategicSynthesis.Strength | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` | WAVE 3. Evidence-backed only. |
| 140 | STRATEGIC_SYNTHESIS | Weaknesses | P0 | `DERIVED_PYTHON` | (intelligence synthesis) | StrategicSynthesis.Weakness | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 141 | STRATEGIC_SYNTHESIS | Opportunities | P0 | `DERIVED_PYTHON` | (intelligence synthesis) | StrategicSynthesis.Opportunity | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 142 | STRATEGIC_SYNTHESIS | Threats | P0 | `DERIVED_PYTHON` | (intelligence synthesis + alerts/creatures) | StrategicSynthesis.Threat | PARTIAL | Y |  | `COMMANDER_REFRESH` | Y | Y | Y | Y | Y | `PARTIAL` | Acute threats partially available via alerts/hostiles/creatures today; SWOT model deferred. |
| 143 | STRATEGIC_SYNTHESIS | Hard constraints | P0 | `DERIVED_PYTHON` | (intelligence synthesis) | HardConstraint | N/A | Y |  | `GRAND_REFRESH` | Y | Y | Y | Y | Y | `DEFERRED` |  |
| 144 | STRATEGIC_SYNTHESIS | Strategic dependencies | P0 | `DERIVED_PYTHON` | (intelligence synthesis) | StrategicDependency | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 145 | STRATEGIC_SYNTHESIS | Critical bottlenecks | P0 | `DERIVED_PYTHON` | (economy/production/capability) | Bottleneck | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` |  |
| 146 | STRATEGIC_SYNTHESIS | Single-point failures | P0 | `DERIVED_PYTHON` | (capability matrix) | SinglePointFailure | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` | Duplicates human-capital SPF once matrix exists. |
| 147 | STRATEGIC_SYNTHESIS | Recruitment profile | P1 | `DERIVED_PYTHON` | (RecruitmentNeeds) | derived profile | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 148 | STRATEGIC_SYNTHESIS | Research opportunities | P1 | `DERIVED_PYTHON` | research/tree + gaps + RESEARCH_KB | derived | PARTIAL | Y | Y | `STRATEGIC_POLL` | Y | Y |  | Y |  | `PARTIAL` | Tree observed; opportunity ranking deferred. |
| 149 | STRATEGIC_SYNTHESIS | Construction priorities | P0 | `DERIVED_PYTHON` | (ConstructionPortfolio) | MUST/NEXT/LATER | N/A | Y |  | `COMMANDER_REFRESH` | Y | Y |  | Y |  | `DEFERRED` |  |
| 150 | STRATEGIC_SYNTHESIS | World opportunities | P1 | `DERIVED_PYTHON` | quests/factions/sites when probed | derived | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y |  | `DEFERRED` | Blocked on faction/quest probes. |
| 151 | STRATEGIC_SYNTHESIS | Strategic questions | P0 | `DERIVED_PYTHON` | (evidence gaps) | StrategicQuestion[] | N/A | Y |  | `GRAND_REFRESH` | Y | Y |  | Y | Y | `DEFERRED` | Evidence-driven only — no free-form mystery claims. |
| 152 | STRATEGIC_SYNTHESIS | Relevant KB cards | P0 | `RESEARCH_KB` | lexical RAG SHADOW | card ids from synthesis queries | N/A |  | Y | `GRAND_REFRESH` | Y | Y |  | Y |  | `PARTIAL` | KB corpus exists; semantic RAG OFF. Needle OFF for KB. Query builder exists in knowledge package. |
| 153 | STRATEGIC_SYNTHESIS | Grand doctrine | P0 | `DERIVED_PYTHON` | (GrandStartupBrief from intel) | doctrine fields only | N/A | Y | Y | `GRAND_REFRESH` | Y |  |  | Y | Y | `DEFERRED` | Existing grand dossier is pre-intel snapshot. Replace with intelligence-grounded brief in WAVE 3. No ActionIntent. |
| 154 | STRATEGIC_SYNTHESIS | Commander 48h plan | P0 | `DERIVED_PYTHON` | (CommanderBrief) | objectives ~48h | N/A | Y |  | `COMMANDER_REFRESH` |  | Y |  | Y | Y | `DEFERRED` | WAVE 3. Existing commander path remains until grounded. |
| 155 | STRATEGIC_SYNTHESIS | Needle tactical context | P0 | `DERIVED_PYTHON` | (compact delta context) | Needle compact — not full dossiers | PARTIAL | Y |  | `FAST_STATE` |  |  | Y | Y |  | `PARTIAL` | needle_context exists today from ColonyState; intelligence-compact form deferred. No full dossiers to Needle. |

## High-value live probes (GET only)

Ordered for WAVE 6 / Agent B–E read-only recon — no mutations:

- **005 Factions** — `GET /api/v1/factions; GET /api/v1/faction; GET /api/v1/faction/player; GET /api/v1/faction/def` — Routes listed in endpoints dump + observation_catalog. No saved live payload fields in repo — do not infer schema from names. GET-only probe required.
- **006 Diplomacy/goodwill** — `GET /api/v1/faction/relations; GET /api/v1/faction/relation-with` — GET routes exist. POST /faction/goodwill and /faction/change/goodwill are ADMIN_FORBIDDEN — intelligence must never mutate. Read payload unverified.
- **007 Faction settlements** — `GET /api/v1/world/settlements` — Endpoint in dump. Distinct from observed /world/player/settlements. Field set unknown.
- **008 World sites** — `GET /api/v1/world/sites` — Endpoint listed; no live sample artifact.
- **010 Trade destinations** — `GET /api/v1/traders/defs; GET /api/v1/world/settlements` — traders/defs in dump (TradeController). Settlement tradeability not verified. No travel cost invention.
- **011 Caravan routes** — `GET /api/v1/world/caravans; GET /api/v1/world/caravan/path` — Endpoints exist. No live path-cost sample. B013: no guessed travel math.
- **028 Other mineable resources** — `GET /api/v1/map/ore` — WorldCache fetches /map/ore but no schema artifact. Do not invent ore DefNames.
- **032 Healroot** — `GET /api/v1/map/things; GET /api/v1/map/plants` — No artifacted healroot rows. KB may describe use once DefName observed.
- **034 Geothermal vents** — `GET /api/v1/map/things; GET /api/v1/map/buildings` — map_analysis.geothermal_count exists but needs verified thing/building DefNames. power.py knows GeothermalGenerator building only.
- **036 Special DLC resources** — `GET /api/v1/map/things; GET /api/v1/resources/summary` — Do not guess Anomaly/Biotech resource DefNames. KB cards only after DefName seen.
- **048 Backstories** — `GET /api/v1/colonists/detailed; GET /api/v1/colonist/detailed; GET /api/v1/pawns/details` — v2 detailed probe has no backstory keys. Bare /pawns/details 404 without query (colonist_schema). Probe documented query only.
- **060 Equipment** — `GET /api/v1/colonist/inventory; GET /api/v1/pawns/inventory` — Playbooks read pawn.equipment but observer merge does not populate it from detailed. Inventory GETs listed; probe required. Missing stays UNKNOWN.
- **061 Apparel** — `GET /api/v1/colonist/inventory; GET /api/v1/pawns/inventory; GET /api/v1/outfits` — Absent from v2 detailed probe.
- **069 Anomaly-relevant pawn state** — `GET /api/v2/colonists/detailed (hediffs)` — No dedicated anomaly pawn route. Only possible via hediff DefNames if present.
- **078 Prisoner/recruit evaluation** — `GET /api/v1/map/pawns (+ detailed)` — /map/pawns listed; not in Observer strategic set. Prisoner fields unobserved.
- **092 Drugs** — `GET /api/v1/map/things; GET /api/v1/resources/summary` — drugs_desire need observed on pawns; colony drug stocks not artifacted.
- **094 Schedules** — `GET /api/v1/time-assignments` — GET listed. POST colonist/time-assignment is UNKNOWN write (not allowlisted) — plan-only until allowed.
- **117 Mechanitor/mechs** — `GET /api/v1/map/creatures/summary; GET /api/v1/map/pawns; GET /api/v1/map/buildings` — No mechanitor API. Possible incidental observation only.
- **124 Wealth allocation** — `GET /api/v1/resources/summary; GET /api/v1/game/state` — G101: category breakdown UNKNOWN if not exposed — do not invent.
- **127 Trade economy** — `GET /api/v1/traders/defs; world settlements` — 
- **135 Quest expiries** — `GET /api/v1/quests?map_id=` — Container keys observed; expiry field not verified.
- **138 Caravan windows** — `GET /api/v1/world/caravans; datetime` — 

## PASS criteria (A012)

- Explicit classification for concepts 01–155: **PASS**

