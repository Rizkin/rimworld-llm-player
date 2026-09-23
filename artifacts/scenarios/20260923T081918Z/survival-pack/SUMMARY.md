# SURVIVAL-PACK FINAL SUMMARY

- runner_verdict: `FAIL`
- scenarios_completed: `4/4`
- stopped_early: `false`
- stop_reason: `None`
- Gate 9B touched: `false`
- Normal profile touched: `false`
- baseline_save: `rimplayer_survival_pack_baseline`
- artifact: `artifacts\scenarios\20260923T081918Z\survival-pack`

## Per-scenario

- [1/4] `food` runner=`PASS` functional=`FAIL` reason=`FOOD_NO_EFFECT` reset_ok=`True`
- [2/4] `combat-waves` runner=`PASS` functional=`FAIL` reason=`recovery_bound_hit` reset_ok=`True`
- [3/4] `temperature` runner=`FAIL` functional=`INCONCLUSIVE` reason=`blocking_dialog_at_baseline` reset_ok=`None`
- [4/4] `power` runner=`PASS` functional=`BLOCKED` reason=`POWER_NO_SOURCE_ON_MAP` reset_ok=`True`

## Defects

- `SCENARIO_RESET_FAILED` severity=`P0` count=`1` scenarios=`['food']`
- `FOOD_NOT_DETECTED` severity=`P1` count=`1` scenarios=`['food']`
- `FOOD_NO_EFFECT` severity=`P1` count=`3` scenarios=`['food']`
- `FOOD_NO_RESPONSE` severity=`P1` count=`1` scenarios=`['food']`
- `FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE` severity=`P2` count=`1` scenarios=`['food']`
- `POWER_NO_SOURCE_ON_MAP` severity=`P2` count=`3` scenarios=`['power']`
- `C-11` severity=`P3` count=`1` scenarios=`['combat-waves']`
- `CTRL-001` severity=`P3` count=`2` scenarios=`['combat-waves', 'temperature']`
- `SCENARIO_SETUP_FAILED` severity=`P3` count=`1` scenarios=`['temperature']`
- `SCENARIO_TIMEOUT` severity=`P3` count=`1` scenarios=`['combat-waves']`
- `SCN-001` severity=`P3` count=`2` scenarios=`['combat-waves', 'temperature']`
- `TEMP-NO-EFFECT` severity=`P3` count=`1` scenarios=`['temperature']`
- `TEMP-NO-RESPONSE` severity=`P3` count=`1` scenarios=`['temperature']`
- `TEMP-NOT-DETECTED` severity=`P3` count=`1` scenarios=`['temperature']`
- `UX-001` severity=`P3` count=`2` scenarios=`['combat-waves', 'temperature']`
- `recovery_bound_hit` severity=`P3` count=`1` scenarios=`['combat-waves']`
