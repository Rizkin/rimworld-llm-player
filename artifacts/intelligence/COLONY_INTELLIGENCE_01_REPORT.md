# COLONY-INTELLIGENCE-01

Final report (§69). WAVE 0–5 offline PASS; WAVE 6 one short live read-only qualify.

## CAPABILITY MATRIX

| Metric | Count |
| --- | --- |
| total fields | 155 |
| available | 27 |
| partial | 44 |
| NEEDS_PROBE (matrix) | 22 |
| derived (source DERIVED_PYTHON) | 71 |
| KB-backed (source RESEARCH_KB) | 3 |
| unknown / NOT_EXPOSED | 15 |
| deferred | 47 |

Machine copy: `artifacts/intelligence/INFORMATION_CAPABILITY_MATRIX.json`  
Docs: `docs/intelligence/INFORMATION_CAPABILITY_MATRIX.md`

Live WORLD probes (WAVE 6) upgraded operational coverage for factions/settlements/sites/quests containers without rewriting every matrix row in this pass. `/faction/relations` and `/world/caravan/path` remain 404.

## WORLD

| Field | Value |
| --- | --- |
| status | PARTIAL |
| verified data | version 1.5.4063 / RIMAPI 1.10.0; 15 factions (goodwill on `/factions`); 67 settlements; sites/caravans/traders GET 200; quests container 200 (0 active) |
| unknown data | WORLD_DIPLOMACY (`/faction/relations` 404); ROADS_RIVERS NOT_EXPOSED; SCENARIO NEEDS_PROBE; caravan path cost 404 |

Artifact: `artifacts/intelligence/world_dossier.json`, `live_world_probe.json`

## MAP

| Field | Value |
| --- | --- |
| status | PASS |
| size | 250×250 |
| regions | walkable/buildable/fertility derived; fertile_cells≈51988 |
| resource clusters | per-category clusters in ResourceDossier |
| base candidates | 1 planner-safe candidate ID |

Artifact: `map_dossier.json`, `live_map_probe.json`, `resource_dossier.json`

## PAWNS

| Field | Value |
| --- | --- |
| count | 3 |
| fully parsed | 3 startup PawnDossiers (skills/health/needs from detailed poll) |
| partial | equipment/DLC character fields remain UNKNOWN/NOT_EXPOSED per matrix |

## HUMAN CAPITAL

| Field | Value |
| --- | --- |
| critical gaps | ranged + melee SPF |
| single points | ranged, melee |
| role conflicts | 0 |
| recruitment needs | melee P1, ranged P1, grower P2, social_warden P2 |

## ECONOMY

| Field | Value |
| --- | --- |
| food | STABLE; food_days≈6.0; accessible stacks 11 |
| power | gen=0 / consume=0 (no grid yet) |
| production | work tables / bills observed |
| logistics | DEFERRED (no full pathing) |
| wealth | 19309.78 OBSERVED; category breakdown UNKNOWN; delta UNKNOWN (no prior snapshot) |

## CONSTRUCTION

| Field | Value |
| --- | --- |
| master plan | current_phase=STABILIZATION |
| projects | 9 |
| portfolio | must=0 next=0 later=3 deferred=6 |
| blocked projects | 0 |

## WORLD STRATEGY

| Field | Value |
| --- | --- |
| factions | 15 PARTIAL (goodwill on faction rows) |
| quests | 0 active; container verified |
| trade | traders/defs GET 200 |
| caravan | list GET 200; path cost NOT_EXPOSED |

## DLC

| Field | Value |
| --- | --- |
| ideology | installed; detail dossier NOT_EXPOSED |
| royalty | installed; detail NOT_EXPOSED |
| biotech | installed; detail NOT_EXPOSED |
| anomaly | installed; insectoid proxy PARTIAL where creatures summary present |

## STRATEGIC SYNTHESIS

| Field | Count |
| --- | --- |
| strengths | 7 |
| weaknesses | 5 |
| opportunities | 6 |
| threats | 14 |
| hard_constraints | 4 |
| single_point_failures | 2 |
| bottlenecks | 3 |

## GRAND

| Field | Value |
| --- | --- |
| startup brief | PASS (3407/12000 chars; baseline_fallback=false) |
| grounded on intelligence | PASS |

## COMMANDER

| Field | Value |
| --- | --- |
| startup brief | PASS (12 semantic objectives) |
| grounded | PASS |

## DASHBOARD

| Field | Value |
| --- | --- |
| intelligence visible | PASS (panel.present=true; 12 domain cards; status PARTIAL) |
| truth check | PARTIAL — SQLite→projection recorded in `dashboard_truth.json`; live browser HTTP/UI not opened this recon |

## OFFLINE

| Gate | Result |
| --- | --- |
| ruff | PASS (WAVE 5 + WAVE 6 module) |
| mypy | PASS (WAVE 5: 305 files) |
| pytest | PASS 1086 passed / 1 skipped (WAVE 5) |
| vitest / npm test | PASS 20 (WAVE 5) |
| dashboard build | PASS (WAVE 5) |

## LIVE READ-ONLY QUALIFICATION

**PASS** (`python -m rimplayer qualify intelligence`)

| Check | Status |
| --- | --- |
| LIV001 Map stabilizes | PASS — Playing map_id=0 tick=233000 day≈3 |
| LIV002 World dossier | PASS — factions=15 PARTIAL |
| LIV003 Map dossier | PASS — 250×250 candidates=1 |
| LIV004 Resource dossier | PASS |
| LIV005 PawnDossiers | PASS — 3/3 |
| LIV006 Capability matrix | PASS — 19 roles |
| LIV007 Strategic synthesis | PASS — 42 items |
| LIV008 Grand brief | PASS |
| LIV009 Commander brief | PASS |
| LIV010 Dashboard truth | PARTIAL — projection only |
| LIV011 Zero mutations | PASS — mutation_requests=0; block_mutations=True |

Connectivity evidence: `127.0.0.1:8765` unreachable; working URL `http://localhost:8765`. Isolation: `BOT_DISPOSABLE_TEST` under `runtime/rimworld_data`. Wall time ≈7.6s. ActionExecutor unused for intel path.

| Guard | Value |
| --- | --- |
| Game mutations during intelligence qualification | **0** |
| Gate9B touched | **false** |
| 50-day soak started | **false** |
| Normal profile touched | **false** |
| Combat FROZEN | **true** |
| Survival-pack rewrite | **false** |

## Definition of Done (§70) — WAVE 6 closeout

Offline stack + one live GET-only recon are complete. Remaining non-blocking follow-ups: GameLoop persist wiring (SCR-J), Observer WORLD bag (SCR-B), live browser dashboard check, optional matrix row updates from live faction samples. Do **not** start Gate 9B / soak from this report.
