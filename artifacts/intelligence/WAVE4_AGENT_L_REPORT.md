# COLONY-INTELLIGENCE-01 — WAVE 4 / Agent L report (§68)

## AGENT
L / DASHBOARD INTELLIGENCE UI + TRUTH

## DOMAINS
- Intelligence Overview (WORLD/MAP/CAPABILITIES/PAWNS/ECONOMY/CONSTRUCTION/DEFENSE/FACTIONS/QUESTS/DLC/RISKS/OPPORTUNITIES)
- SWOT / SPF / bottlenecks / hard constraints (from StrategicSynthesis)
- Capability matrix + recruitment needs
- Colonist strategic cards (development plans)
- Map candidates (IDs + scores; no cell grids)
- World factions / quests (goodwill null when NEEDS_PROBE; auto-accept forbidden)
- Construction MUST/NEXT/LATER/DEFERRED
- Strategic calendar + evidence gaps
- Status-strip intel freshness + DATA_ERROR / NO_DATA / UNKNOWN honesty

## OBSERVABLE fields
| Field | Source | Notes |
| --- | --- | --- |
| Domain snapshots | `intelligence_snapshots` | Latest per domain |
| Capability matrix | `capability_snapshots` / HUMAN_CAPITAL | Coverage bands; capable_count null when UNKNOWN |
| World / factions / quests | `world_dossiers` | Status enums preserved |
| Construction portfolio | CONSTRUCTION snapshot + `construction_projects` | Project labels by id |
| Map candidates | `map_candidate_regions` / LOCAL_MAP | Coordinates/grids stripped |
| Synthesis SWOT | `strategic_synthesis` | Evidence-backed items only |
| Calendar deadlines | CALENDAR snapshot | Ritual NOT_EXPOSED surfaced |
| Provenanced metrics | ECONOMY food/medicine/power | display=UNKNOWN when value null |

## DERIVED fields
| Field | Notes |
| --- | --- |
| `IntelligencePanel` | Compact dashboard DTO; no raw RIMAPI routes / DefName dumps |
| Domain cards + freshness labels | OBSERVED / UNKNOWN / NO_DATA |
| EvidenceGapView[] | From synthesis questions + domain gaps |
| Status strip `Intel` pill | freshness_label from panel |

## UNAVAILABLE / UNKNOWN
| Field | Status |
| --- | --- |
| Missing intel DB / empty store | NO_DATA — not treated as healthy empty colony |
| Open/projection failures | DATA_ERROR note |
| Faction goodwill / diplomacy | NEEDS_PROBE when dossier says so |
| Ideology/DLC detail | NOT_EXPOSED |
| Storyteller prediction | FORBIDDEN / gap label |
| Cell grids / centroids | Omitted from UI |
| Observer/loop persist wiring | SCR only (SCR-J-003 / SCR-L-002) |

## LIVE_PROBES_REQUIRED
None for Agent L offline. WAVE 6 may assert dashboard truth during read-only recon + 0 mutations.

## MODELS / ANALYZERS
- Dashboard models: `IntelligencePanel` + domain/SWOT/capability/construction/calendar views
- Projector: `dashboard/intelligence_panel.py` → `build_intelligence_panel`
- Store readers: `latest_domain_snapshots` / `latest_table_row(s)` (Agent J store additive)
- No ActionExecutor / Transport / RIMAPI mutation imports

## FILES_CHANGED
- `src/rimplayer/intelligence/store.py` (additive read helpers)
- `src/rimplayer/dashboard/intelligence_panel.py` (new)
- `src/rimplayer/dashboard/models.py` (`IntelligencePanel` + views on `DashboardState`)
- `src/rimplayer/dashboard/projection.py` (wire intel into live/empty state)
- `src/rimplayer/dashboard/routes.py` (`GET /api/dashboard/intelligence`; configure path)
- `src/rimplayer/dashboard/app.py` (`intelligence_db_path` arg)
- `src/rimplayer/cli.py` (dashboard command passes intel path)
- `dashboard/src/types.ts`, `model.ts`, `components.tsx`, `pages.tsx`, `App.tsx`, `styles.css`, `deck.test.tsx`
- `tests/unit/test_dashboard_intelligence.py` (new)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave4_agent_l.md`
- `artifacts/intelligence/WAVE4_AGENT_L_REPORT.md` (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave4_agent_l.md` (SCR-INTEL-L-001…005).

## TESTS
`tests/unit/test_dashboard_intelligence.py`
- empty → NO_DATA (not healthy zeros)
- UNKNOWN food_days / capable_count stay null
- map candidates strip cells/centroids
- construction buckets + ritual NOT_EXPOSED
- SWOT + overview domains + quest auto-accept forbidden
- projection + `/api/dashboard/intelligence` read-only
- dashboard package mutation-token scan

`dashboard` Vitest: Strategy page intelligence cards + UNKNOWN labels.

## FOCUSED_TEST_RESULT
```
pytest tests/unit/test_dashboard_intelligence.py: 8 passed
ruff check (Agent L modules): All checks passed (after --fix)
mypy (intelligence_panel + models + projection): Success
dashboard npm test: 20 passed
```
Full `pytest -q` / WAVE 5–6 / Gate 9B not run (per scope).

## PERFORMANCE
- Projection: latest-row SQL only; no terrain/HTTP; panels capped (≤24 colonists, ≤12 candidates, ≤16 deadlines).
- Missing store → empty panel without retries.

## READY_FOR_MERGE
YES — dashboard + store-read additive. Coordinator applies SCR for loop persist + optional Settings path / ledger mirror.
UI stays truthful when intel DB empty (NO_DATA).

## REMAINING_GAPS
- Wire IntelligenceStore persist from GameLoop (SCR-J-003 / L-002) so live Strategy panels fill
- Optional Settings.intelligence_db_path (SCR-L-001)
- PRE50 `DASHBOARD_INTELLIGENCE` gate (WAVE 5/6)
- Live qualify intelligence (WAVE 6)
- Do not start Gate 9B / soak / survival-pack; Combat stays FROZEN
