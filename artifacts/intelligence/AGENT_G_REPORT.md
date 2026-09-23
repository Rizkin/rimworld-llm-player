# COLONY-INTELLIGENCE-01 — WAVE 1 / Agent G report (§68)

AGENT: G
DOMAINS: COLONY_SYSTEMS (#80–#95), ECONOMY (#122–#129)
WAVE: 1
SCOPE: collectors + models under `src/rimplayer/intelligence/` (read-only). No Gate 9B / soak / survival-pack. Combat FROZEN.

## OBSERVABLE fields (matrix-backed)
- Food: derived.food_days / food_band / stacks / nutrition (from Observer resources+things+alerts)
- Medicine: derived.medicine, bleeding, doctor_candidates
- Power: power/info generation, consumption, margin (via power.py helpers + derived.power_margin)
- Production: work-tables + bills → ProductionChainState families from observed recipe_def_name only
- Storage: resources.stored presence; stockpile zone count (capacity UNKNOWN — storages/summary not polled)
- Research: research.current / progress when present on ColonyState
- Rooms / housing / temperature: rooms[], derived beds/shelter, weather.temperature
- Policies: policies_info IDs on detailed colonists (contents not exposed)
- Wealth: game/state.colony_wealth via raw_fast (live-proven) or resources.wealth
- Silver / steel / wood / components amounts from resources when keys present
- Animals count from raw_strategic map/animals; apparel count from things categories

## DERIVED fields
- ReserveBand for food (map from FoodBand) and medicine (relative to living_colonists — not universal thresholds)
- ProductionChainState status ACTIVE/IDLE/NO_BILLS
- Bottleneck[] with stable IDs (bn.food.buffer, bn.power.margin, …) for G019 anti-spam
- WealthDefenseBalance qualitative posture (no raid-point math)
- Colony mood average from pawn.mood when present
- Wealth delta only when caller supplies previous_wealth

## UNAVAILABLE / UNKNOWN (respect matrix — not invented)
- Logistics haul distance — DEFERRED (G008/G009)
- Storage capacity summary — PARTIAL / not polled
- Wealth category allocation — NEEDS_PROBE (#124)
- Wealth growth without history — PARTIAL (#123); UNKNOWN until WAVE 2 store
- Drugs stocks — NEEDS_PROBE (#92)
- Schedules — NEEDS_PROBE (#94; Agent H)
- Trade export/import — DEFERRED (#128–#129)
- Apparel outfits GET — unprobed
- Animal food burden / AnimalEconomyDossier — Agent D

## LIVE_PROBES_REQUIRED
1. GET /api/v1/resources/storages/summary schema + capacity fields
2. Wealth category breakdown on game/state or resources/summary (or confirm NOT_EXPOSED)
3. GET /api/v1/time-assignments (Agent H)
4. GET /api/v1/outfits (optional apparel)
5. Drug DefNames on things/resources when present in a live colony

## MODELS / ANALYZERS
- `models/economy.py`: EconomyDossier, Food/Medical/Power/Production/Storage/Logistics slices, ProductionChainState, Bottleneck, WealthDossier, WealthDefenseBalance
- `models/colony_systems.py`: ColonySystemsDossier (mood, housing, temperature, research, rooms, policies, animals, apparel, drugs, schedules stubs)
- `collectors/economy.py`: collect_economy, collect_colony_economy_bundle
- `collectors/colony_systems.py`: collect_colony_systems
- Shared enums extended in `models/common.py`: ReserveBand, SeverityBand, BottleneckKind (+LOGISTICS/POLICY), WealthDefensePosture, ProvenancedFloat/Int/Str
- No analyzers package required for G beyond collectors (bottlenecks inline)

## FILES_CHANGED
- src/rimplayer/intelligence/models/economy.py (new)
- src/rimplayer/intelligence/models/colony_systems.py (new)
- src/rimplayer/intelligence/collectors/economy.py (new)
- src/rimplayer/intelligence/collectors/colony_systems.py (new)
- src/rimplayer/intelligence/models/common.py (additive shared enums — merge carefully)
- tests/unit/test_intelligence_economy.py (new)
- artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_g.md
- artifacts/intelligence/AGENT_G_REPORT.md (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_g.md`:
- SCR-INTEL-G-001 surface colony_wealth on ColonyState
- SCR-INTEL-G-002 poll storages/summary
- SCR-INTEL-G-003 wealth category probe
- SCR-INTEL-G-004 schedules/outfits (H)
- SCR-INTEL-G-005 ledger wealth history (J)

No observer/state/loop/ledger edits applied by Agent G.

## TESTS
- tests/unit/test_intelligence_economy.py (10 cases)

## FOCUSED_TEST_RESULT
```
python -m pytest tests/unit/test_intelligence_economy.py -q
..........  10 passed
```
Full pytest / WAVE 5–6 not run (per scope).

## PERFORMANCE
- Pure in-memory over ColonyState; no RIMAPI calls; no pathing; O(bills + things + pawns) — suitable for COMMANDER_REFRESH / FAST_STATE consumers of food/power slices.

## READY_FOR_MERGE
YES — with coordinator note: package-root `__init__.py` files are contested across WAVE 1 agents; import leaf modules (`collectors.economy`, `models.economy`). Shared `models/common.py` changes are additive.

## REMAINING_GAPS
- Wire into refresh/store (Agent J) and planner briefs (Agent K)
- Live wealth-category + storages/summary probes
- Logistics approximations when cheap centroid distances exist (still no full pathing)
- Export/import candidates (DEFERRED)
- Food anti-spam consumer in production/reflex path still uses existing food_pressure helpers; Bottleneck IDs ready for WAVE 2–3 wiring
