# SHARED_CHANGE_REQUESTS — POWER (SURVIVAL-FINAL-BLOCKERS-03 / Track C)

Owned by power track. Coordinator applies shared items once during Track D merge.
**No shared production edits required** from this track.

## Applied (power agent — this track)

| Area | Change |
| --- | --- |
| `power_helpers.py` | `select_power_source_after_fixture`: when fixture returns `source_building_id` + `consumer_powered`, select that id/DefName without requiring `pick_controlled_power_source` first; fix preferred token `vanometricpowercell` |
| `power_flow.py` | Post-create selection uses `select_power_source_after_fixture` (fixture id wins over empty observer building list) |
| `tests/unit/test_scenario_power.py` | 06b fixture Vanometric without observer buildings; 06c consumer/non-source negatives; 06d solar/wind/generator regressions |

## Still coordinator

1. No food / combat / temperature / medical edits from this track.
2. No bridge rebuild — controller-side only.
3. After A/B/C merge + M001–M003: one survival-pack live run.
4. Expected power functional after live: `FAIL` / `POWER_RECOVERY_NOT_IMPLEMENTED` (not `BLOCKED` / `POWER_NO_SOURCE_ON_MAP`), runner `PASS` when reset cleans fixture.
5. Do **not** invent a production power-recovery subsystem.

## Recovery capability (unchanged)

```text
toggle source via production intent  → NO
fuel / construct / re-enable         → NO
POWER_RECOVERY_NOT_IMPLEMENTED       → catalogue + suite continue
```
