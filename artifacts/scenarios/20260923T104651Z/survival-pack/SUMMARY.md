# SURVIVAL-PACK FINAL SUMMARY

- runner_verdict: `PASS`
- scenarios_completed: `4/4`
- stopped_early: `false`
- stop_reason: `None`
- Gate 9B touched: `false`
- Normal profile touched: `false`
- baseline_save: `rimplayer_survival_pack_baseline`
- artifact: `artifacts\scenarios\20260923T104651Z\survival-pack`

## Per-scenario

- [1/4] `food` runner=`PASS` functional=`FAIL` reason=`FOOD_NO_RESPONSE` reset_ok=`True`
- [2/4] `combat-waves` runner=`PASS` functional=`PASS` reason=`manhunter_wave1_draft_standdown_wave2_redraft_standdown` reset_ok=`True`
- [3/4] `temperature` runner=`PASS` functional=`FAIL` reason=`TEMP_NO_EFFECT` reset_ok=`True`
- [4/4] `power` runner=`PASS` functional=`BLOCKED` reason=`POWER_NO_SOURCE_ON_MAP` reset_ok=`True`

## Defects

- `FOOD_NO_RESPONSE` severity=`P1` count=`2` scenarios=`['food']`
- `POWER_NO_SOURCE_ON_MAP` severity=`P2` count=`3` scenarios=`['power']`
- `TEMP_NO_EFFECT` severity=`P3` count=`2` scenarios=`['temperature']`
