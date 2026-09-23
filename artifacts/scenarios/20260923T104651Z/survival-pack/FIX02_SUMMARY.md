# SURVIVAL-PACK-FIX-02 — coordinator merge + one live run

**Status:** Track E complete (one live pack only; no second rerun)  
**FIRST (immutable):** `artifacts/scenarios/20260923T081918Z/survival-pack/`  
**REPAIR-01 (immutable):** `artifacts/scenarios/20260923T095438Z/survival-pack/`  
**FIX-02 live:** `artifacts/scenarios/20260923T104651Z/survival-pack/`  
**Gate 9B touched:** `false`  
**Normal profile touched:** `false`  
**Isolated profile:** `BOT_DISPOSABLE_TEST` / `runtime/rimworld_data`

## SHARED_REQUESTS_APPLIED

| Track | Request | Status |
| --- | --- | --- |
| Temperature | `driver.py` count reflexes `goto`+`seek_temperature_safety` as temperature response + REPORT field | APPLIED |
| Food | Observer plant feed | NOT_APPLIED (observer ownership; unbounded `/map/plants` forbidden) |
| Food | Optional driver food-producing tightening | NOT_APPLIED (optional) |
| Food | Hunter weapon equip | NOT_APPLIED (out of food ownership) |
| Food | Breaker fallthrough glue (offline gate regression) | APPLIED (`refused_works` on `food_priority_works_for_pawn`) |
| Combat | (none) | N/A |
| Power | No food/combat/temp edits; no bridge rebuild unless changed after D | CONFIRMED |

Detail: `artifacts/scenarios/_wip/SHARED_REQUESTS_APPLIED_fix02.md`

## Diff review

- Food: cook→hunt→grow + Growing incap + refused fallthrough; no tile/seed hardcode; admin priorities ≠ functional PASS
- Combat: sticky-threat latch only
- Temperature: prefer Goto seek_temperature_safety; Construction only with unfinished blueprints
- Power: bridge qualification-only fixtures; no production recovery invented; DLL unchanged in Track E

## OFFLINE_GATE

| Check | Result |
| --- | --- |
| `python -m ruff check .` | PASS (fixed `_wip/power_fixture_probe.py` I001) |
| `python -m mypy src/rimplayer` | PASS (206 files) |
| `python -m pytest -q` | **578 passed** (>564) |
| Bridge rebuild | SKIPPED (no post-D bridge edits) |
| RimWorld restart | SKIPPED (isolated RW already on D004 DLL, pid 53476) |

## PRE_LIVE

| Check | Result |
| --- | --- |
| RimWorld isolated process | Running (pid 53476, BOT_DISPOSABLE_TEST) |
| `GET .../rimplayer-test/health` | 200; capabilities include create/destroy-power-fixture |
| Power create/destroy probe | 200 / 200 (cleanup after accidental create) |
| Blocking dialogs | ImmediateWindow/Inspect only; `force_pause=false` |
| Baseline checkpoint | `rimplayer_survival_pack_baseline.rws` present |

## LIVE_RUN

- Command: `python -m rimplayer qualify scenario survival-pack`
- Artifact: `artifacts/scenarios/20260923T104651Z/survival-pack/`
- Log: `artifacts/scenarios/_wip/survival_pack_fix02.log`
- Runner: **PASS** (4/4, resets clean, no early stop)
- Wall: ~335 s

## Per-scenario functional classification

| Scenario | Runner | Functional | Reason | Notes |
| --- | --- | --- | --- | --- |
| Food | PASS | FAIL | `FOOD_NO_RESPONSE` | Detected; food priorities DEFERRED under medical ownership; `food_action_count=0` PASS_RESULTS |
| Combat | PASS | **PASS** | wave1 draft+standdown, wave2 redraft+standdown | Sticky-threat latch fix **CLOSED** |
| Temperature | PASS | FAIL | `TEMP_NO_EFFECT` | Detect+response flags; `temperature_safety_goto_accepted` unset; effect miss |
| Power | PASS | BLOCKED | `POWER_NO_SOURCE_ON_MAP` | Fixture create 200 + consumer powered; observer picker does not see Vanometric as flickable → destroy+reset |

## FIRST vs REPAIR vs FIX-02

| Area | FIRST | REPAIR-01 | FIX-02 | Status |
| --- | --- | --- | --- | --- |
| Runner | FAIL (temp baseline dialog) | PASS 4/4 | **PASS** 4/4 | CLOSED |
| Food | FOOD_NO_EFFECT (+ catalogue noise) | FOOD_NO_EFFECT (41 admin prios) | FOOD_NO_RESPONSE (0 counted food PASS) | STILL_OPEN (CHANGED) |
| Combat | recovery_bound_hit | recovery_bound_hit (w1 stand-down miss) | **PASS** full w1/w2 | **CLOSED** |
| Temperature | INCONCLUSIVE blocking_dialog | TEMP_NO_EFFECT | TEMP_NO_EFFECT | STILL_OPEN (detect/response ok; effect miss) |
| Power | POWER_NO_SOURCE_ON_MAP | POWER_SETUP_FAILED (404 route) | POWER_NO_SOURCE_ON_MAP (fixture ok; picker miss) | STILL_OPEN (CHANGED path; not POWER_RECOVERY_NOT_IMPLEMENTED) |
| Catalogue noise / Gate9B / profile | mixed | cleaned | clean / false / false | CLOSED |

## REMAINING_OPEN

Plan asked for at most one remaining subsystem; three functional gaps remain (combat closed):

1. **Food** — response not accepted (DEFERRED vs medical contention / filter); need executable food path or ownership yield
2. **Temperature** — safety Goto not observed as accepted; effect bound still misses
3. **Power** — harness: prefer fixture `source_building_id` even when `pick_controlled_power_source` returns empty for VanometricPowerCell (or spawn a flickable def the picker knows)

Primary next subsystem to fix if choosing one: **Power harness recognition** (smallest, unblocks recovery classification) or **Food ownership/response** (largest gameplay impact).

## READY_FOR_NEXT

**Further fix** — not ready for Gate 9B on the basis of this pack alone. Runner/safety substrate is healthy; combat stand-down closed. Do not rerun survival-pack until the next targeted offline red-green for one remaining subsystem.
