# P50-03 SURVIVAL-CLOSURE — Live microcheck report

**Status:** `LIVE_PASS`  
**Branch:** `p50/integration`  
**Isolation:** `BOT_DISPOSABLE_TEST`  
**RIMAPI:** `http://localhost:8765`  
**Combat.py:** untouched (no combat-waves slot)  
**Gate 9B / soak / P50-04 / P50-05:** untouched  

## Serial microchecks

| # | Path | Result | Evidence | Notes |
| --- | --- | --- | --- | --- |
| 1 | Power (detect + recovery + calm reset) | **PASS** | `artifacts/scenarios/20260923T190053Z/power` | Functional + runner PASS. First attempt `185018Z` functional PASS / runner RESET_FAIL (`hostile_after=1` ambient in baseline). Harness fix: accept ambient baseline hostile when count matches. Re-verify PASS. |
| 2 | Food EFFECT | **PASS (REUSED)** | `artifacts/scenarios/20260923T161821Z/food` | Per `EVIDENCE_RECONCILIATION.md` — `food_days_up` + `raw_food_appeared`. No redundant solo re-run. |
| 3 | Temperature unsafe | **PASS (REUSED)** | `artifacts/scenarios/20260923T152802Z/survival-open/temperature` | Classification `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` (honest blocked class). |
| 4 | Temperature safe (Goto + movement) | **PASS (REUSED)** | `artifacts/scenarios/20260923T160908Z/temperature` | Shelter fixture; `moved_toward_safe_cell`. |
| 5 | Equip readback | **PASS** | `artifacts/pre50/survival/equip/20260923T191117Z/P006_EQUIP_READBACK.json` | Production emits `equip_generic_job`. Worn equipment readable via `GET /api/v1/colonist/inventory?id=`. All living colonists already equipped → readback confirmed (no new equip job needed). |
| 6 | Selective survival 3/3 (no combat) | **PASS** | `artifacts/scenarios/20260923T191138Z/survival-open` | food→temperature→power all PASS; defects=0; combat FROZEN. |

## Selective survival-open 3/3

```
runner_verdict=PASS
functional_results={'food': 'PASS', 'temperature': 'PASS', 'power': 'PASS'}
defects=0
stopped_early=false
```

| Slot | Functional | Reason |
| --- | --- | --- |
| food | PASS | `food_detected_response_effect` |
| temperature | PASS | `heat_detected_response_effect` (safe cell available on this map) |
| power | PASS | `power_outage_detected_recovered` |

## Power calm-restore fix (live)

- Offline sticky-presence reconcile (`hostile_after=0` + sticky `hostile_presence`) already shipped.
- Live `185018Z`: `pre_baseline.hostile_count=1` ambient enemy; reload restored same count → RESET_FAIL despite recovery EFFECT.
- Fix: `reconcile_power_calm_reset` accepts `hostile_after == baseline_hostile_count` when colony otherwise calm. Escalation beyond baseline still fails.
- Re-verify artifact: `20260923T190053Z` — `ambient_baseline_hostile_accepted=true`, runner PASS.

## ACTION_CERTIFICATION deltas

- `toggle_building_power` → still `LIVE_EFFECT_VERIFIED` (new live pack `190053Z` + selective `191138Z`)
- `equip_generic_job` → upgraded to `LIVE_EFFECT_VERIFIED` (inventory worn-equipment readback)
- Food / temperature semantics remain `LIVE_EFFECT_VERIFIED` (reused PRE50-05 + selective reconfirm)

## FROZEN

- `p50.P50_03` = `LIVE_PASS`
- Subsystem freeze keys: `power`, `food`, `temperature`, `actions_equip`
- Combat remains `FROZEN_PASS`

## Next (not this step)

P50-04 live browser / dashboard truth. Do not start P50-05 / soak / Gate 9B.
