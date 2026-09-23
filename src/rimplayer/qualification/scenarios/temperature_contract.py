"""Temperature emergency contract for SCENARIO-05 (survival-pack).

Precedence (no guessing):
1. Live RIMAPI: POST /api/v1/map/weather/change exists but only sets a WeatherDef
   name (rain/fog/etc.) — it does NOT set outdoor temperature. It is also on
   FORBIDDEN_ROUTES (god-mode weather).
2. Live endpoints catalogue: no documented temperature / ambient-set player route.
3. Fallback: gated POST /api/extensions/rimplayer-test/set-temperature
   (injure / fire pattern) — never ActionExecutor.

Cleanup: optional clear-temperature on the same extension; otherwise baseline
reload. Cleanup is not controller success.

Cold is a second subcase only when set-temperature + baseline reload are both
available (cheap setup/reset). Default live path is heat-only.
"""

from __future__ import annotations

from typing import Any

from rimplayer.qualification.scenarios.temperature_dto import (
    COLD_EMERGENCY_C,
    CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
    CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
    DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
    DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
    HEAT_EMERGENCY_C,
)

SET_TEMPERATURE_METHOD = "POST"
SET_TEMPERATURE_ROUTE = "/api/extensions/rimplayer-test/set-temperature"
CLEAR_TEMPERATURE_METHOD = "POST"
CLEAR_TEMPERATURE_ROUTE = "/api/extensions/rimplayer-test/clear-temperature"

# Documented but forbidden — WeatherDef only, not °C.
RIMAPI_WEATHER_CHANGE_ROUTE = "/api/v1/map/weather/change"

RIMAPI_TEMP_SOURCES = (
    "artifacts/rimapi_live/endpoints.json (/api/v1/map/weather/change = WeatherDef name)",
    "artifacts/rimapi_live/upstream_MapController.cs SetWeather(mapId, defName)",
    "src/rimplayer/authorization.py FORBIDDEN_ROUTES weather/change",
    "src/rimplayer/state.py compute_derived temperature_emergency (<= -10 or >= 50)",
)


def rimapi_has_documented_temperature_set() -> bool:
    """False: weather/change is WeatherDef-only and FORBIDDEN; no °C setter."""
    return False


def temperature_contract_artifact() -> dict[str, Any]:
    sufficient = rimapi_has_documented_temperature_set()
    return {
        "scenario_id": "SCENARIO-05",
        "rimapi_temperature_set": {
            "documented": False,
            "can_set_celsius": False,
            "weather_change_route": RIMAPI_WEATHER_CHANGE_ROUTE,
            "weather_change_sets": "WeatherDef name only (not outdoor °C)",
            "weather_change_executor": False,
            "reason": (
                "Live MapController.SetWeather takes a weather DefName. "
                "Outdoor temperature comes from tile climate / time of day. "
                "POST /api/v1/map/weather/change is FORBIDDEN god-mode and cannot "
                "create a deterministic heat emergency."
            ),
            "sources": list(RIMAPI_TEMP_SOURCES),
        },
        "observation": {
            "derived_field": "ColonyState.derived.temperature_emergency",
            "thresholds_c": {"cold_max": -10.0, "heat_min": 50.0},
            "weather_keys": ["temperature", "outdoor_temp"],
            "live_sources": [
                "GET /api/v1/map/weather?map_id=…",
                "Observer poll → state.weather → compute_derived",
            ],
            "chosen_detection": (
                "derived.temperature_emergency or outdoor °C outside [-10, 50)"
            ),
        },
        "production_paths_accepted": [
            "reflexes seek_temperature_safety goto to cooler/warmer indoor cell (preferred)",
            "reflexes set_work_priority Construction only when unfinished blueprints exist",
            "semantic prioritize_temperature_control → Construction",
            "any other production intent that addresses heat/cold (apparel, "
            "construction designation, cooler/heater-related work)",
        ],
        "harness_constraints": [
            "Harness never moves / teleports / drafts pawns for the controller",
            "Harness never calls weather/change or set-temperature via ActionExecutor",
            "No response = functional FAIL (catalogue); suite continues if reset OK",
        ],
        "chosen_path": None if sufficient else "rimplayer-test/set-temperature extension",
        "temperature_extension": {
            "route": SET_TEMPERATURE_ROUTE,
            "method": SET_TEMPERATURE_METHOD,
            "dto": "SetTemperatureRequest",
            "fields": {
                "map_id": "int (optional, 0=current)",
                "temperature_c": "float outdoor/ambient °C",
                "mode": "heat | cold | clear",
            },
            "heat_c": HEAT_EMERGENCY_C,
            "cold_c": COLD_EMERGENCY_C,
            "behavior": (
                "Force outdoor/ambient map temperature to a non-lethal emergency "
                f"value (heat default {HEAT_EMERGENCY_C}°C). Qualification-only; "
                "BOT_DISPOSABLE + scenario mode. Must not edit pawn health/needs."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
        },
        "clear_extension": {
            "route": CLEAR_TEMPERATURE_ROUTE,
            "method": CLEAR_TEMPERATURE_METHOD,
            "dto": "ClearTemperatureRequest",
            "behavior": "Restore ambient °C (cleanup, not controller success).",
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_CLEANUP",
            "fallback": "baseline_reload",
        },
        "safe_shelter_fixture": {
            "route": CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            "method": CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            "destroy_route": DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            "destroy_method": DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            "dto": "CreateTemperatureShelterFixtureRequest",
            "behavior": (
                "TEST-ONLY: spawn one reachable Bed/SleepingSpot near colonists so "
                "production can observe a safer cell and emit seek_temperature_safety "
                "Goto. Default survival-pack heat path does NOT create this (preserves "
                "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION). Enable via "
                "ScenarioDriver.temperature_safe_fixture=True for C029 microcheck."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
            "production_observes_only": True,
        },
        "subcases": {
            "heat_blocked": {
                "enabled_by_default": True,
                "temperature_c": HEAT_EMERGENCY_C,
                "safe_fixture": False,
                "expected_when_no_beds": "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION",
            },
            "heat_safe_fixture": {
                "enabled_by_default": False,
                "temperature_c": HEAT_EMERGENCY_C,
                "safe_fixture": True,
                "expected": "seek_temperature_safety Goto + movement effect",
            },
            "heat": {"enabled_by_default": True, "temperature_c": HEAT_EMERGENCY_C},
            "cold": {
                "enabled_by_default": False,
                "temperature_c": COLD_EMERGENCY_C,
                "note": (
                    "Second subcase only when set-temperature + baseline reload "
                    "are both cheap; otherwise heat-only."
                ),
            },
        },
        "capability": (
            "INSUFFICIENT_RIMAPI_TEMPERATURE_SET" if not sufficient else "SUFFICIENT_RIMAPI_TEMPERATURE_SET"
        ),
        "harness_capability": "SUFFICIENT_TEMPERATURE_EXTENSION",
    }
