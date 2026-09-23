# COLONY-INTELLIGENCE-01 — WAVE 6 / Agent N report (§68)

## AGENT
N / LIVE READ-ONLY QUALIFY + FINAL REPORT

## DOMAINS
- Live GET-only intelligence recon (`qualify intelligence`)
- WORLD / MAP / RESOURCES / PAWNS / HUMAN_CAPITAL / ECONOMY / CONSTRUCTION / DEFENSE / DLC / SYNTHESIS / BRIEFS / DASHBOARD_TRUTH
- §50 artifacts + `COLONY_INTELLIGENCE_01_REPORT.md`
- LIV001–LIV011

## OBSERVABLE_FIELDS
| Field | Source | Notes |
| --- | --- | --- |
| Game state / maps / colonists | Observer FAST+STRATEGIC | Playing tick 233000; pop 3 |
| Terrain / map size | WorldCache GET `/map/terrain` | 250×250; no `/map/plants` |
| Factions | GET `/factions` | 15 rows; goodwill present |
| Settlements / sites / caravans / traders | GET world/* | 200 |
| Quests container | GET `/quests?map_id=` | 200; 0 active |
| Wealth | `game/state.colony_wealth` | 19309.78 |
| Power info | `/map/power/info` | zeros (no grid) |
| DLC installs | `/mods/list` | Royalty/Ideology/Biotech/Anomaly |

## DERIVED_FIELDS
| Field | Notes |
| --- | --- |
| Topology / base candidates | `analyze_topology` |
| Resource bands | wood ADEQUATE; food/medicine/components SCARCE; stone ABUNDANT |
| Capability / recruitment | ranged+melee SPF; P1 recruit needs |
| Construction phase | STABILIZATION; 9 projects |
| StrategicSynthesis | 42 items |
| Grand/Commander briefs | grounded; baseline_fallback=false |

## UNAVAILABLE_FIELDS
| Field | Status |
| --- | --- |
| `/faction/relations` | 404 — WORLD_DIPLOMACY NEEDS_PROBE |
| `/world/caravan/path` | 404 — travel cost NOT_EXPOSED |
| Scenario DefName | NEEDS_PROBE |
| Roads/rivers | NOT_EXPOSED |
| Ideology/Royalty detail dossiers | NOT_EXPOSED |
| Geothermal vents | NEEDS_PROBE |
| Wealth category breakdown / delta | UNKNOWN |
| Live browser dashboard | NOT_RUN (projection PARTIAL) |
| GameLoop intel persist wiring | SCR pending |

## LIVE_PROBES_REQUIRED
Completed GET-only probes listed in `SHARED_CHANGE_REQUESTS_wave6.md`. No further mutating probes.

## MODELS_ADDED
None (reuse WAVE 1–5 models).

## ANALYZERS_ADDED
None (reuse WAVE 1–5 analyzers).

## FILES_CHANGED
- `src/rimplayer/qualification/intelligence.py` (new)
- `src/rimplayer/qualification/commands.py` (intelligence phase)
- `src/rimplayer/cli.py` (choices)
- `artifacts/intelligence/*` (§50 live artifacts + report)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave6.md`
- `artifacts/intelligence/WAVE6_AGENT_N_REPORT.md` (this file)
- `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`
- `IMPLEMENTATION_STATUS.md`
- `CHECKLIST.md`

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave6.md` (W6-001…003 applied; J-002/J-003/B-001/L-K remain).

## TESTS_ADDED
None required for WAVE 6 live path (offline suite already WAVE 5 PASS). Live evidence is `LIVE_CAPABILITY_PROBE.json`.

## FOCUSED_TEST_RESULT
```
python -m rimplayer qualify intelligence
→ LIVE_PASS mutations=0 ok=True wall≈7.6s
LIV001–LIV009 PASS; LIV010 PARTIAL; LIV011 PASS
```

## PERFORMANCE
- Wall ≈7.6s attach+poll+world probes+topology+persist
- No `/map/plants`; mutations blocked; ActionExecutor unused

## READY_FOR_MERGE
true — WAVE 6 complete; COLONY-INTELLIGENCE-01 live recon PASS. Do not start Gate 9B / soak / survival-pack from this wave.

## REMAINING_GAPS
- Optional: update matrix rows for live faction goodwill OBSERVED; mark `/faction/relations` 404
- Wire IntelligenceStore into GameLoop (SCR-J)
- Live browser dashboard truth (LIV010 → PASS)
- PRE50 intelligence gates when soak prep resumes
- Combat remains FROZEN
