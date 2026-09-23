# PRE50 Readiness Report

**PRE50_READY=false**

Do not start the 50-day soak. Do not write `soak50_lock.json`. Gate 9B untouched. Combat FROZEN. Normal Ludeon profile untouched. Isolation: BOT_DISPOSABLE_TEST.

## What closed this pass

| Check | Result | Artifact |
| --- | --- | --- |
| P004 temperature safe | PASS `heat_detected_response_effect` | `artifacts/scenarios/20260923T160908Z/temperature` |
| P003 temperature blocked | PASS classification (prior) | `artifacts/scenarios/20260923T152802Z/survival-open/temperature` |
| P002 food EFFECT | PASS `food_days_up` + `raw_food_appeared` | `artifacts/scenarios/20260923T161821Z/food` |
| P001 power recovery | PASS functional; runner RESET_FAIL | `artifacts/scenarios/20260923T155211Z/power` |
| P005 bills | N/A (production does not emit `bill_add`) | — |
| P007/P008 dialogs | PASS naming E2E + unknown fail-closed | `artifacts/qualification/20260923T162001Z/07_dialogs` |
| Hierarchy smoke | PASS Grand/Commander/Needle 16L, RAG SHADOW | `artifacts/rimapi_live/hierarchy_smoke_32dd8b34-d11c-416e-83f5-5b342c9f35e9.json` |
| Dashboard truth | PASS HTTP + `/ws/live` snapshot tick 180170 | `artifacts/pre50/DASHBOARD_TRUTH_REPORT.json` |

P004 root cause: a bare outdoor bed’s room temperature tracks forced outdoor heat, so scoring correctly rejected it. The qualification fixture now spawns a small roofed wood enclosure.

Food EFFECT: live `/map/animals` positions use `y` as the map axis (`z: 0`). Hunt cells were collapsing onto the map edge. After that fix, hunt plus unforbid of drop-pod weapons produced raw food. No unbounded `/map/plants`. Harness did not create the food.

## Blockers (section 16)

1. **P006 equip readback** — controller used `equip_generic_job` (ACCEPTED_PENDING). Worn-equipment change was not read back.
2. **Power cleanup** — recovery effect PASS, but calm-restore runner is RESET_FAIL.
3. **Offline gate stale** — ruff/mypy/pytest/Vitest/dashboard build were PASS (922 / 256 / 19) before this pass’s production, temperature, and RimPlayerBridge edits. Not re-run after those edits.

## Freeze

See `artifacts/pre50/FROZEN.json`. Frozen: combat, temperature, food, dialogs, hierarchy. Not frozen: power, equip.

## Soak

Not started.
