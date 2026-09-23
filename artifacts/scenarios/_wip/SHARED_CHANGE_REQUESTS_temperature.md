# SHARED_CHANGE_REQUESTS — temperature (SCENARIO-05 / survival-pack)

Owned temperature module is offline-complete. Coordinator must merge the items
below before live survival-pack. Do **not** have scenario agents edit these files.

## 1. RimPlayerBridge (`mods/RimPlayerBridge/Source/RimPlayerBridge.cs`)

Add qualification-only routes (BOT_DISPOSABLE + scenario mode), never via ActionExecutor:

| Method | Route | Capability token | Behavior |
|--------|-------|------------------|----------|
| POST | `/api/extensions/rimplayer-test/set-temperature` | `set-temperature` | Force outdoor/ambient map °C. Body: `{map_id:int, temperature_c:float, mode:"heat"|"cold"|"clear"}`. Heat default **55°C** (non-lethal, ≥ derived emergency 50). Must **not** edit pawn health/needs/stats. Must make subsequent `GET /api/v1/map/weather?map_id=…` report the forced `temperature` (or equivalent key Observer already reads). Log `TEST_SCENARIO_SETUP`. |
| POST | `/api/extensions/rimplayer-test/clear-temperature` | `clear-temperature` | Restore ambient (~21°C) or drop override. Log `TEST_SCENARIO_CLEANUP`. Optional if baseline reload is always used. |

Update health capability list to include `set-temperature` / `clear-temperature` (same pattern as `fire` / `extinguish-fire`).

## 2. `authorization.py`

Add to `FORBIDDEN_ROUTES` (executor must never call):

- `("POST", "/api/extensions/rimplayer-test/set-temperature")`
- `("POST", "/api/extensions/rimplayer-test/clear-temperature")`

(Weather `/api/v1/map/weather/change` already forbidden; keep it — WeatherDef only, not °C.)

## 3. `qualification/scenarios/dto.py`

Re-export or relocate from `temperature_dto.py` (keep `extra="forbid"`):

- `SetTemperatureRequest`
- `ClearTemperatureRequest`
- constants `HEAT_EMERGENCY_C=55.0`, `COLD_EMERGENCY_C=-15.0`, `CLEAR_AMBIENT_C=21.0`

## 4. `qualification/scenarios/transport.py`

Add typed methods (mirror `ignite_fire` / `extinguish_fire`):

- `probe_temperature_capability()` → `{ok, has_set_temperature, has_clear_temperature, …}` from test-ext health
- `set_temperature(SetTemperatureRequest)` → log `TEST_SCENARIO_SETUP`, append `setup_calls`
- `clear_temperature(ClearTemperatureRequest)` → log `TEST_SCENARIO_CLEANUP`, append `cleanup_calls`

No generic `request()` exposure to planners.

## 5. `qualification/scenarios/driver.py`

- `async def run_temperature(self)` → `from …temperature_flow import run_temperature_on_driver; return await run_temperature_on_driver(self)`
- In `_production_tick`, when `source=="reflexes"` and `set_work_priority` with `work=="Construction"` and result in PASS_RESULTS, set:
  - `controller["construction_priority_accepted"] = True`
  - `controller["temperature_production_response"] = True`
  - bump `temperature_action_count`
- Treat `/rimplayer-test/set-temperature` and `/clear-temperature` on executor routes as `forbidden_route_via_executor`
- Artifact writer: persist `temperature_setup.json` when present; REPORT.md section for temperature (detect/response/effect ticks, harness_moved_pawns, suite_continue)

## 6. `qualification/commands.py`

- `qualify scenario temperature` → `run_temperature_scenario`
- `qualify scenario survival-pack` → serial: food → combat-waves → temperature → power with shared baseline `rimplayer_survival_pack_baseline`, `[n/4]` console lines, DEFECTS.json catalogue; functional FAIL continues; `RESET_FAIL` stops

## 7. `qualification/scenarios/__init__.py`

Export `run_temperature_scenario` once driver hook lands (optional).

## Semantics (already in temperature module)

- Heat-only default; cold second subcase only if set-temperature + baseline reload are cheap.
- Accept any production temperature path (Construction priority / apparel / build cooler/heater jobs).
- **No response = functional FAIL (`TEMP_NO_RESPONSE`) catalogue**, not suite stop.
- Harness must not move/teleport/draft pawns for the controller.
- ActionResult alone is not PASS — need observed colony effect.

## Offline status

Temperature module + unit tests land without the above. Live run is **BLOCKED_API_CAPABILITY** until bridge + transport + driver hooks exist.
