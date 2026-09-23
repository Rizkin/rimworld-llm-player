# SHARED_CHANGE_REQUESTS — POWER (SCENARIO-08 repair)

Owned by power track. Applied in this repair for fixture create/destroy.
Remaining coordinator-owned items listed under OPEN.

## Applied (power agent)

| Area | Change |
| --- | --- |
| `RimPlayerBridge.cs` | `POST …/create-power-fixture`, `POST …/destroy-power-fixture` |
| `authorization.py` `FORBIDDEN_ROUTES` | both new routes forbidden for ActionExecutor |
| `qualification/scenarios/transport.py` | `create_power_fixture` / `destroy_power_fixture` |
| `power_dto.py` / `power_flow.py` / `power_contract.py` / `power_helpers.py` | fixture before baseline; cut source; destroy on cleanup; reset to pre-fixture save |
| `tests/unit/test_scenario_power.py` | fixture DTO, FORBIDDEN, recovery≠BLOCKED |

## Still coordinator (optional)

1. `driver.py` `_production_tick` forbidden-route detector: add
   `/rimplayer-test/create-power-fixture` and `/rimplayer-test/destroy-power-fixture`
   next to set-temperature (belt-and-suspenders; authorize already blocks).
2. Bridge compile / deploy before live survival-pack rerun.
3. Do **not** change production power recovery based on first-run BLOCKED.

## Expected live (after merge + bridge rebuild)

- Functional: `FAIL` / `POWER_RECOVERY_NOT_IMPLEMENTED` (not `BLOCKED` / `POWER_NO_SOURCE_ON_MAP`)
- Runner: `PASS` when reset cleans fixture
- Baseline shows fixture consumer powered, then source cut
