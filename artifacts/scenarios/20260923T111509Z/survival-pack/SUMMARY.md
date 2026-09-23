# SURVIVAL-PACK FINAL SUMMARY

- runner_verdict: `PASS`
- scenarios_completed: `4/4`
- stopped_early: `false`
- stop_reason: `None`
- Gate 9B touched: `false`
- Normal profile touched: `false`
- baseline_save: `rimplayer_survival_pack_baseline`
- artifact: `artifacts\scenarios\20260923T111509Z\survival-pack`

## Per-scenario

- [1/4] `food` runner=`PASS` functional=`FAIL` reason=`FOOD_NO_EFFECT` reset_ok=`True`
- [2/4] `combat-waves` runner=`PASS` functional=`FAIL` reason=`recovery_bound_hit` reset_ok=`True`
- [3/4] `temperature` runner=`PASS` functional=`FAIL` reason=`TEMP_NO_RESPONSE` reset_ok=`True`
- [4/4] `power` runner=`PASS` functional=`BLOCKED` reason=`POWER_SETUP_FAILED` reset_ok=`True`

## Defects

- `FOOD_NO_EFFECT` severity=`P1` count=`2` scenarios=`['food']`
- `POWER_SETUP_FAILED` severity=`P1` count=`3` scenarios=`['power']`
- `TEMP_NO_RESPONSE` severity=`P1` count=`2` scenarios=`['temperature']`
- `SCENARIO_TIMEOUT` severity=`P3` count=`1` scenarios=`['combat-waves']`
- `recovery_bound_hit` severity=`P3` count=`1` scenarios=`['combat-waves']`
