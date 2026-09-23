# COLONY-INTELLIGENCE-01 — WAVE 2 / Agent J report (§68)

## AGENT
J / PERSISTENCE + REFRESH + DELTAS

## DOMAINS
- Persistence (J301–J306): intelligence-local SQLite summaries
- Refresh cadence (J101–J113): `IntelligenceRefreshManager`
- Meaningful deltas (J201–J203): `IntelligenceDelta` / `compute_deltas`

## OBSERVABLE fields
| Field | Source | Notes |
| --- | --- | --- |
| ColonyState pawn ids / living set | OBSERVED via state | join/death events |
| derived bleeding / downed | OBSERVED/DERIVED | major injury signal |
| building list length | OBSERVED | building-change signal |
| research dict fingerprint | OBSERVED when present | research-change |
| wealth / food_band / food_days / medicine | OBSERVED/DERIVED | shortage + wealth delta |
| map_fingerprint | DERIVED (Agent C `map_fingerprint`) | STATIC_PER_MAP gate |

## DERIVED fields
| Field | Notes |
| --- | --- |
| RefreshPlan.domains / triggers | FULL_STARTUP, events, COMMANDER/GRAND/STRATEGIC_POLL |
| terrain_reread_allowed | False when fingerprint stable; never every cycle |
| IntelligenceDelta[] | Meaningful only; hunger/sleep/comfort listed as ignored_noise |
| Stored JSON summaries | Cell grids stripped (`cells`/`grid`/… omitted) |
| latest_wealth() | For EconomyDossier.delta hook (Agent G) |

## UNAVAILABLE / UNKNOWN
| Field | Status |
| --- | --- |
| Equipment-change live signal | PARTIAL — trigger reserved; pawn equipment often UNKNOWN |
| Shared ledger tables | SCR only — local `IntelligenceStore` until coordinator merges |
| Observer/loop auto-wiring | SCR-INTEL-J-003 |
| StrategicSynthesis payload schema | Placeholder table ready; WAVE 3 Agent K owns content |
| Construction/human-capital row writers | Tables ready; F/H fill summaries |

## LIVE_PROBES_REQUIRED
None for Agent J (offline store/refresh). WAVE 6 may assert persist artifacts + 0 mutations.

## MODELS / ANALYZERS
- Models: `RefreshCadence`, `IntelDomain`, `RefreshTrigger`, `DeltaKind`, `DossierMeta`, `RefreshPlan`, `IntelligenceDelta`, `IntelligenceDeltaBatch`, `SnapshotSignature`
- Modules: `store.IntelligenceStore`, `refresh.IntelligenceRefreshManager`, `deltas.compute_deltas`, `diagnostics.INTEL_*`
- No RIMAPI / Transport / ActionExecutor / Ledger imports

## FILES_CHANGED
- `src/rimplayer/intelligence/models/persistence.py` (new)
- `src/rimplayer/intelligence/store.py` (new)
- `src/rimplayer/intelligence/refresh.py` (new)
- `src/rimplayer/intelligence/deltas.py` (new)
- `src/rimplayer/intelligence/diagnostics.py` (new)
- `src/rimplayer/intelligence/models/__init__.py` (additive WAVE 1+F+H+J coalesce)
- `src/rimplayer/intelligence/analyzers/__init__.py` (optional `analyze_construction`)
- `tests/unit/test_intelligence_persistence.py` (new)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_j.md`
- `artifacts/intelligence/WAVE2_AGENT_J_REPORT.md` (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_j.md` (SCR-INTEL-J-001…006).

## TESTS
`tests/unit/test_intelligence_persistence.py`
- no mutation/ledger imports
- FULL_STARTUP then stable fingerprint skips LOCAL_MAP
- fingerprint change allows terrain reread
- pawn join/death → domains + triggers
- hunger noise → zero deltas
- COMMANDER / GRAND boundaries
- store strips cell grids; candidate upsert by fingerprint
- wealth/food shortage deltas
- models package coalesce

## FOCUSED_TEST_RESULT
```
10 passed
ruff check (Agent J modules): All checks passed
mypy (Agent J modules): Success: no issues found in 5 source files
```
Full `pytest -q` / WAVE 5–6 not run (per scope).

## PERFORMANCE
- Signature build: O(pawns + buildings); no terrain decode
- Store writes: JSON summaries only; map candidates upserted by fingerprint
- Refresh planning: set unions over domains; no HTTP

## READY_FOR_MERGE
YES — intelligence-local store is self-contained. Coordinator must apply SCR for loop/ledger wiring; keep `models/__init__.py` additive coalesce if siblings rewrite it.

## REMAINING_GAPS
- Wire refresh+store into GameLoop (SCR-J-003)
- Optional ledger mirror (SCR-J-002)
- Equipment event when inventory observed
- Agent K synthesis rows; F/H dossier writers into store tables
- Offline §57 refresh qualification suite (WAVE 5)
- Do not start Gate 9B / soak / survival-pack
