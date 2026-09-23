# WAVE 1 / Agent C report — LOCAL_MAP + MAP_RESOURCES

## AGENT
C (LOCAL_MAP + MAP_RESOURCES)

## DOMAINS
- LOCAL_MAP (matrix rows 13–25)
- MAP_RESOURCES (matrix rows 26–36)

## OBSERVABLE fields
| Field | Source | Notes |
| --- | --- | --- |
| Map dimensions | OBSERVED `/map/terrain` | width/height |
| Terrain topology | OBSERVED RLE palette+grid | via `farm.decode_terrain_grid` |
| Fertility (when present) | OBSERVED terrain.fertility or def/all lookup | PARTIAL |
| Water/marsh | OBSERVED/DERIVED palette tokens + optional water grid | |
| Mountains/rock | OBSERVED rock/mountain payload or rock tokens | PARTIAL |
| Enclosed rooms | OBSERVED `/map/rooms` | cells_count, temperature, open_roof_count |
| Stored steel/wood/components/medicine | OBSERVED resources/summary + `/map/things` | |
| Stone chunks | OBSERVED Chunk* / StoneChunks | |
| Food stacks (things) | OBSERVED Food* categories | plants dump NOT polled |
| Forbidden vs accessible | OBSERVED `is_forbidden` | C110 preserved |

## DERIVED fields
| Field | Notes |
| --- | --- |
| Walkability / buildability | Coarse; water/marsh/ice/mountain approx — not full pathfinding |
| Connected walkable/buildable/fertility/mountain/water regions | Compact `MapRegionSummary` |
| Edge access (N/S/E/W) | Walkable border cells |
| Natural chokepoint candidates | Local bridge heuristic — not raid paths |
| Broad attack approach corridors | Edge→colony greedy bands; C017 disclaimer |
| BaseSiteCandidate[] | Scores exposed as components; planners get IDs via `planner_candidate_views` |
| Fertile farmland cell count | growable_cells / farm summary |
| Resource clusters + relative bands | TOTAL/ACCESSIBLE/FORBIDDEN/DISTANT; ABUNDANT only vs peers |
| Approx haul distance | Manhattan from colony origin |

## UNAVAILABLE / UNKNOWN (matrix-respecting)
| Field | Status |
| --- | --- |
| Per-cell roof / fog-grid | PARTIAL / UNKNOWN |
| Exact raid path prediction | Never claimed (C017) |
| `/map/ore` deposit schema | NEEDS_PROBE |
| Geothermal vents | NEEDS_PROBE until SteamGeyser observed |
| Compact machinery DefName | UNKNOWN until things confirm |
| Healroot / DLC special resources | NEEDS_PROBE — not invented |
| Water-power opportunities | DEFERRED |
| DANGEROUS resource class | null without wildlife/hostile overlay |

## LIVE_PROBES_REQUIRED
1. GET `/api/v1/map/ore` — persist field schema / deposit labels
2. Confirm geothermal DefName on things/buildings (`SteamGeyser` vs others)
3. Confirm Component* / compact machinery DefNames in a things sample
4. Optional: healroot DefName if present (still avoid unbounded plants)

## MODELS / ANALYZERS
- Models: `LocalMapDossier`, `BaseSiteCandidate`, `MapRegionSummary`, `RegionBounds`, `EnclosedRoomSummary`, `ResourceDossier`, `ResourceCluster`, `ResourceCategorySummary`
- Analyzers: `analyze_topology` (fingerprint cache), `analyze_resources`, `planner_candidate_views`
- Collectors: `collect_local_map(state, cache)`, `collect_map_resources(state, cache)` — no Transport / no mutations

## FILES_CHANGED
- `src/rimplayer/intelligence/models/local_map.py`
- `src/rimplayer/intelligence/models/resources.py`
- `src/rimplayer/intelligence/analyzers/topology.py`
- `src/rimplayer/intelligence/analyzers/resources.py`
- `src/rimplayer/intelligence/collectors/local_map.py`
- `src/rimplayer/intelligence/collectors/resources.py`
- `src/rimplayer/intelligence/analyzers/__init__.py` (merge WORLD + map)
- `tests/unit/test_intelligence_local_map.py`
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_c.md`
- `artifacts/intelligence/WAVE1_AGENT_C_REPORT.md` (this file)
- Touched shared `models/common.py` only for `ProvenanceKind` alias / ResourceBand coexistence (see SCR)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_c.md` (SCR-INTEL-C-001…007).

## TESTS
`tests/unit/test_intelligence_local_map.py`
- open field, mountain valley, marsh split, single choke, two-base determinism, rich-soil cluster
- forbidden vs accessible resources, geothermal observed, rooms + cache, edge access

## FOCUSED_TEST_RESULT
```
10 passed
ruff check (Agent C modules): All checks passed
mypy (Agent C modules): Success: no issues found in 6 source files
```
Full `pytest -q` / WAVE 5–6 not run (per scope).

## PERFORMANCE
- Topology: O(cells) connected components on decoded grid; cached by fingerprint+origin
- No `/map/plants` poll
- No zone_validate / builder mutation
- Resource pass: O(things) + spatial buckets; synthetic 12×12–20×20 fixtures <2s suite

## READY_FOR_MERGE
YES — with coordinator applying SCR-INTEL-C-001/002 package export merges and keeping analyzers dual export.

## REMAINING_GAPS
- Ore schema probe; geothermal confirmation; compact machinery DefName
- Roof per-cell still UNKNOWN
- Resource `DANGEROUS` class needs wildlife/hostile join (Agent D)
- Construction districts (Agent H) should bind to `base_*` candidate IDs
- Persistence of candidates by fingerprint (Agent J)
- Do not wire into Grand/Commander until WAVE 3 synthesis
