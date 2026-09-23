# SURVIVAL-PACK-REPAIR-01 — merge-rerun summary

**Status:** merge-rerun **completed** (one live pack only)  
**First run (immutable):** `artifacts/scenarios/20260923T081918Z/survival-pack/`  
**Repair run:** `artifacts/scenarios/20260923T095438Z/survival-pack/`  
**Gate 9B touched:** `false`  
**Normal profile touched:** `false`

## Offline gate

- `ruff check .` — pass
- `mypy src/rimplayer` — pass
- `pytest -q` — **564 passed**
- Bridge Release build — pass; deploy hash match (`skipped_identical`)
- ActionExecutor — all `rimplayer-test` admin routes remain in `FORBIDDEN_ROUTES` (incl. create/destroy-power-fixture)

## Shared merges applied

1. Work filter: `work_type_blocked` (disabled rows + incap aliases) before `set_work_priority` in `reflexes.py`; regression for Hunting/Hauling/Firefighter/Cooking
2. Food: driver counts `tree_harvest`/`safe_hunt` SUCCESS as food response; `_collect_defects` ignores catalogue legend dicts
3. Combat REPORT: flat `wave1_draft` / `wave2_redraft` (not nested `waves`)
4. Temperature: `fire_flow`/`medical_flow` use `ensure_baseline_ready` (no crude force_pause FAIL)
5. Power: forbidden-route detector for create/destroy-power-fixture; bridge rebuilt/deployed (running process still needed restart for new routes — see Power)

## FIRST vs REPAIR

| Area | FIRST | REPAIR | Prior defect | Status |
|------|-------|--------|--------------|--------|
| **Runner** | FAIL (temp hard-fail) | **PASS** 4/4, resets clean | runner FAIL via temp baseline | **CLOSED** |
| **Food** | FAIL `FOOD_NO_EFFECT` (false response; food_action_count=0) | FAIL `FOOD_NO_EFFECT` (real work prio; food_action_count=41) | `FOOD_NO_EFFECT` | **STILL_OPEN** (path **CHANGED**) |
| Food catalogue noise | `FOOD_NOT_DETECTED` / `FOOD_NO_RESPONSE` / `SCENARIO_RESET_FAILED` despite reset_ok | absent from DEFECTS | legend-dict ingest | **CLOSED** |
| **Combat** | FAIL `recovery_bound_hit`; REPORT waves `None` | FAIL `recovery_bound_hit`; REPORT `wave1_draft=True`, stand_down/w2 false | `recovery_bound_hit` | **STILL_OPEN** (**CHANGED**: w1 stand-down missed; no w2) |
| Combat REPORT flat fields | nested `waves` → None | flat flags populated | reporting bug | **CLOSED** |
| **Temperature** | INCONCLUSIVE `blocking_dialog_at_baseline`; runner FAIL | FAIL `TEMP_NO_EFFECT`; runner PASS; detect+response | baseline dialog | **CLOSED** (dialog); effect **STILL_OPEN** / **CHANGED** |
| **Power** | BLOCKED `POWER_NO_SOURCE_ON_MAP` | BLOCKED `POWER_SETUP_FAILED` (create-power-fixture **Endpoint not found** in running RW) | no-source fixture gap | **CHANGED** (fixture code present; live process missing route — restart RW to load new DLL) |
| CTRL-001 catalogue | combat+temp legend keys | gone from DEFECTS | CTRL-001 noise | **CLOSED** |
| Gate9B / profile | false | false | — | **CLOSED** (unchanged) |

## Defect ledger (FIRST → REPAIR)

| Defect | Status |
|--------|--------|
| `blocking_dialog_at_baseline` / runner FAIL | **CLOSED** |
| `FOOD_NO_EFFECT` | **STILL_OPEN** (strategy/effect; no longer false Firefighter response) |
| `FOOD_NOT_DETECTED` / `FOOD_NO_RESPONSE` / false `SCENARIO_RESET_FAILED` | **CLOSED** (catalogue legend) |
| `recovery_bound_hit` | **STILL_OPEN** (**CHANGED** phase: w1 stand-down) |
| Combat REPORT empty wave fields | **CLOSED** |
| `POWER_NO_SOURCE_ON_MAP` | **CHANGED** → `POWER_SETUP_FAILED` (endpoint not loaded) |
| `CTRL-001` / `SCN-001` / `UX-001` legend noise | **CLOSED** |
| `TEMP-NOT-DETECTED` / `TEMP-NO-RESPONSE` (first inconclusive) | **CHANGED** → reached `TEMP_NO_EFFECT` |

## Open risk (not re-run)

- Power needs **RimWorld restart** so bridge picks up `create-power-fixture` / `destroy-power-fixture`.
- Growing still refused for incapable pawn (not in CTRL-001 set); extend filter if needed.
- Combat w1 stand-down still timing out with “work settings not initialized” spam on one pawn.
- Food/temp effects still miss within bound despite accepted production responses.
