# SURVIVAL-OPEN FINAL SUMMARY

- runner_verdict: `PASS`
- scenarios_completed: `3/3`
- stopped_early: `false`
- stop_reason: `None`
- Gate 9B touched: `false`
- Normal profile touched: `false`
- baseline_save: `rimplayer_survival_pack_baseline`
- artifact: `artifacts\scenarios\20260923T152802Z\survival-open`

## Per-scenario

- [1/3] `food` runner=`PASS` functional=`FAIL` reason=`FOOD_NO_EFFECT` reset_ok=`True`
- [2/3] `temperature` runner=`PASS` functional=`FAIL` reason=`TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` reset_ok=`True`
- [3/3] `power` runner=`PASS` functional=`FAIL` reason=`POWER_NO_RESPONSE` reset_ok=`True`

## Defects

- `FOOD_NO_EFFECT` severity=`P1` count=`2` scenarios=`['food']`
- `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` severity=`P1` count=`2` scenarios=`['temperature']`
- `POWER_NO_RESPONSE` severity=`P3` count=`3` scenarios=`['power']`
