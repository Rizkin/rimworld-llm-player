# COLONY-INTELLIGENCE-01 — WAVE 2 / Agent H report (§68)

AGENT: H  
DOMAINS: CONSTRUCTION (#96–#103), SECURITY (#104–#110), COLONY_SYSTEMS schedules/policies (#93–#94), TIME/calendar (#130–#137)  
WAVE: 2  
SCOPE: derived models + analyzers under `src/rimplayer/intelligence/` (read-only). Reuses WAVE 1 topology/resources/pawns/economy. No Gate 9B / soak / survival-pack. Combat FROZEN (defense analysis only).

## OBSERVABLE fields (matrix-backed)
- Buildings / blueprints / unfinished (`state.buildings` → unfinished count, wall/turret/bed/power defs)
- Beds / shelter / rooms (via `derived` + rooms)
- Resources wood/steel/components (amounts → material bands)
- Builder candidates / living colonists (`derived.builder_candidates`)
- Combat-capable / hostiles / fire (`derived` + alerts/fires)
- Policy IDs + hostility_response on detailed colonists (`policies_info`)
- Research current project (when present)
- Weather outdoor temperature (when present)
- Season when supplied via `GameContext` (datetime keys PARTIAL until live confirm)
- Growing-season text when present on farms / map info raw payloads
- Topology chokepoints / approaches / base candidates (WAVE 1 `LocalMapDossier`)
- Geothermal vent count when `ResourceDossier` provenance OBSERVED

## DERIVED fields
- `ExpansionPhase` SURVIVAL→STABILIZATION→GROWTH→SPECIALIZATION from day/shelter/beds
- `DistrictPlan[]` bound to map **candidate_id** (housing/production/storage/farming/defense/power)
- `ConstructionProject[]` + dependency DAG edges + impossible prereqs (e.g. geothermal absent)
- `ConstructionPortfolio` MUST/NEXT/LATER/DEFERRED with labor/material/component/wealth soft constraints
- `DefenseProgression` MINIMAL→ADVANCED from walls/barricades/turrets + choke evidence
- Preferred defense approaches (chokepoint/perimeter/mountain/open-field) — **killbox never forced**
- Combat roster entries (capability from incap/downed; equipment UNKNOWN)
- Critical asset list from finished building defs
- `UpcomingDeadline[]` (winter/heat/growing/construction/research) — no storyteller prediction
- Needle near-term deadline filter; Commander full deadline list helpers

## UNAVAILABLE / UNKNOWN (respect matrix — not invented)
- Schedules contents — `NEEDS_PROBE` until GET `/api/v1/time-assignments` live probe (#94)
- Full policy bodies / outfits — PARTIAL (#93/#91)
- Ritual calendar — `NOT_EXPOSED` (#113/#134)
- Quest expiry — `NEEDS_PROBE` (#135) unless verified expiry passed in
- Caravan windows — `NEEDS_PROBE` (#138)
- Safe / civilian retreat / raid fallback zones — `DEFERRED` (#106–#109)
- Exact recipe/build material costs — UNKNOWN without KB (#102)
- Exact raid path prediction — NOT_CLAIMED (C017 / H101)
- Season key names — PARTIAL without confirmed datetime sample (#130)
- Full growing-day calendar — PARTIAL (#131)

## LIVE_PROBES_REQUIRED
1. GET `/api/v1/time-assignments` schema + fields (schedules)
2. Confirm `/api/v1/datetime` season/quadrum key names
3. Quest expiry field on active quests (or confirm NOT_EXPOSED)
4. Optional GET `/api/v1/outfits` / policy body routes
5. Optional geothermal/building def samples for richer critical-asset taxonomy

## MODELS / ANALYZERS
- `models/construction.py`: ExpansionPhase, DistrictPlan, ConstructionProject, ConstructionPortfolio, ConstructionMasterPlan, material/labor budget slices
- `models/defense.py`: DefenseDossier, DefenseGeometrySlice, CombatRosterEntry, CriticalAsset, FireSafetySlice, SafeZoneSlice (DEFERRED)
- `models/calendar.py`: StrategicCalendar, UpcomingDeadline, GrowingCalendarSlice, SchedulePlan, PolicyDossier
- `analyzers/construction.py`: `analyze_construction`, `derive_expansion_phase`, `planner_construction_view`
- `analyzers/defense.py`: `analyze_defense`, `planner_defense_view`
- `analyzers/calendar.py`: `analyze_calendar`, `analyze_schedules`, `analyze_policies`, Needle/Commander helpers
- `models/colony_systems.py`: SchedulesSlice default → NEEDS_PROBE (aligned with H)
- Additive exports in `analyzers/__init__.py` and existing `models/__init__.py`

## FILES_CHANGED
- src/rimplayer/intelligence/models/construction.py (new)
- src/rimplayer/intelligence/models/defense.py (new)
- src/rimplayer/intelligence/models/calendar.py (new)
- src/rimplayer/intelligence/analyzers/construction.py (new)
- src/rimplayer/intelligence/analyzers/defense.py (new)
- src/rimplayer/intelligence/analyzers/calendar.py (new)
- src/rimplayer/intelligence/analyzers/__init__.py (additive H + keep F)
- src/rimplayer/intelligence/models/colony_systems.py (SchedulesSlice NEEDS_PROBE)
- tests/unit/test_intelligence_construction_defense_calendar.py (new)
- tests/unit/test_intelligence_economy.py (schedules status assert)
- artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_h.md
- artifacts/intelligence/AGENT_H_REPORT.md (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_h.md`:
- SCR-INTEL-H-001..002 package export merge hygiene
- SCR-INTEL-H-003 time-assignments live probe
- SCR-INTEL-H-004 policy/outfits probe
- SCR-INTEL-H-005 datetime season keys
- SCR-INTEL-H-006 quest expiry
- SCR-INTEL-H-007 ledger tables (J)
- SCR-INTEL-H-008 planner brief wiring (K)
- SCR-INTEL-H-009 combat remains FROZEN
- SCR-INTEL-H-010 SchedulesSlice alignment

No observer/state/loop/ledger/combat/ActionExecutor edits applied by Agent H.

## TESTS
- tests/unit/test_intelligence_construction_defense_calendar.py (13 cases)
- tests/unit/test_intelligence_economy.py (schedules assert updated)

## FOCUSED_TEST_RESULT
```
python -m pytest tests/unit/test_intelligence_construction_defense_calendar.py tests/unit/test_intelligence_economy.py -q
.......................  23 passed
```
Full pytest / WAVE 5–6 not run (per scope).

## PERFORMANCE
- Pure in-memory over ColonyState + optional WAVE 1 dossiers
- No RIMAPI calls, no pathing, no `/map/plants`
- O(buildings + pawns + projects) — suitable for GRAND_REFRESH / COMMANDER_REFRESH
- Topology reused from WAVE 1 cache when caller passes `LocalMapDossier`

## READY_FOR_MERGE
YES — prefer leaf imports (`analyzers.construction`, `models.defense`, etc.). Contested package `__init__` files updated additively; merge carefully with Agents F/J.

## REMAINING_GAPS
- Wire into refresh/store (Agent J) and Grand/Commander/Needle briefs (Agent K)
- Live time-assignments + datetime season + quest expiry probes
- Safe/retreat zone derivation when zone semantics richer
- Recipe-cost material budgets via KB (exact costs stay UNKNOWN)
- Optional: feed Agent F `ColonyCapabilityMatrix` ranged/melee roles into defense roster enrichment (equipment still PARTIAL)
