# COLONY-INTELLIGENCE-01 — WAVE 1 / Agent D (WILDLIFE) report (§68)

## AGENT
D / WILDLIFE

## DOMAINS
WILDLIFE (matrix rows 37–45): wild animals, safe/dangerous hunt candidates,
predator risk, taming/livestock/caravan/product opportunities (scaffold),
owned-animal economy.

## OBSERVABLE / DERIVED / UNAVAILABLE

### OBSERVABLE (from GET `/api/v1/map/animals` via ColonyState.raw_strategic)
- animal id, species (`kind`/`def_name`/`def`/`label`/`name`)
- position (live y-axis quirk handled)
- faction → owned_by_player when string contains `player`
- flags when present: manhunter, predator, hostile, dangerous
- optional if present: health, tamed, sex, age, training, pregnancy, bond, zone
  (null when absent — never invented)

### OBSERVABLE (from GET `/api/v1/map/creatures/summary`)
- enemies_count, insectoids_count when keys present
- note: factionless manhunters may keep enemies_count=0 (documented)

### DERIVED
- HuntClass: SAFE / CAUTION / DANGEROUS / UNKNOWN
- WildlifeOpportunity: HUNT / TAME / AVOID / MONITOR (strategy layer — not designation)
- TamingClass / LivestockClass from KB category+functions only
- PredatorProximityRisk band (NONE / PRESENT / NEAR / UNKNOWN)
- AnimalEconomyDossier food_burden_band + animal_food_overload_warning
- useful_pack_animal_ids from KB pack category/functions
- distance_to_colony (Manhattan to colonist centroid)

### UNAVAILABLE / UNKNOWN (respect matrix — not invented)
- sex/age/training/pregnancy/bond/zone/health/tamed until live payload shows them
- numeric taming chance, meat yield, exact danger ratings (not in animals.jsonl)
- STRATEGY catalog values (early/mid/late game value) kept out of FACT `AnimalKbFact`
- Taming/caravan/livestock/product matrix rows remain DEFERRED for full product
  economics; classifications return UNKNOWN/CANDIDATE only when KB supports them

## LIVE_PROBES_REQUIRED
1. Save one GET-only `/api/v1/map/animals` sample → `artifacts/intelligence/live_animals_probe.json`
   (WAVE 6 qualify) to confirm sex/age/training/health field names.
2. No mutating probes. Combat remains FROZEN.

## MODELS / ANALYZERS
- `WildlifeDossier`, `WildlifeAnimalRecord`, `WildlifeOpportunity`
- `PredatorProximityRisk`, `AnimalEconomyDossier` / `AnimalEconomyEntry`
- `AnimalKbFact` (FACT only)
- Collector: `collect_wildlife_dossier(state)` — no separate analyzer module;
  derivation lives in the collector (WAVE 1 scope).
- KB: `intelligence/kb/animal_entities.py` loads `entities/animals.jsonl`

## FILES_CHANGED
- `src/rimplayer/intelligence/models/wildlife.py` (new)
- `src/rimplayer/intelligence/collectors/wildlife.py` (new)
- `src/rimplayer/intelligence/kb/__init__.py` (new)
- `src/rimplayer/intelligence/kb/animal_entities.py` (new)
- `tests/unit/test_intelligence_wildlife.py` (new)
- `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_d.md` (new)
- `artifacts/intelligence/AGENT_D_WILDLIFE_REPORT.md` (this file)
- Touched shared merge surfaces under race pressure (document in SCR):
  - `src/rimplayer/intelligence/models/common.py` (restored Provenanced*/bands + ProvenanceKind alias)
  - `src/rimplayer/intelligence/collectors/__init__.py` (added wildlife export)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_d.md`
(SCR-INTEL-D-001 … D-006). No Observer/state/production edits applied.

## TESTS
- `tests/unit/test_intelligence_wildlife.py`
  - D018 dangerous-hunt exclusion (manhunter/predator/boom)
  - D017 useful pack-animal IDs (Muffalo/Horse vs Chicken)
  - D016 animal-food-overload warning
  - unknown species ≠ SAFE
  - FACT vs STRATEGY separation on KB fact model
  - missing payload → degraded
  - live-shaped y-axis position

## FOCUSED_TEST_RESULT
```
pytest tests/unit/test_intelligence_wildlife.py -q
.......  7 passed
ruff check (wildlife + kb + test): All checks passed
```
No full pytest / WAVE 5–6 / Gate 9B / soak.

## PERFORMANCE
Offline synthetic only. Collector is O(n animals) over cached Observer payload;
no RIMAPI calls; no `/map/plants` poll.

## READY_FOR_MERGE
YES — with coordinator merge of package `__init__` / `common.py` races.
Wildlife leaf modules are self-contained; import
`rimplayer.intelligence.collectors.wildlife.collect_wildlife_dossier` directly.

## REMAINING_GAPS
- Matrix DEFERRED rows 41–44 (tame/caravan/livestock products) need richer KB
  (taming chance, products) before FULL AVAILABLE.
- Owned-animal detail fields PARTIAL until live animals probe.
- Persistence/refresh/deltas (Agent J), planner briefs (Agent K) not in scope.
- Does not designate hunt/tame; production food path unchanged.
