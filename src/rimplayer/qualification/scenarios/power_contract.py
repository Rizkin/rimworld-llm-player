"""Power outage contract for SCENARIO-08 (survival-pack power).

Precedence (no guessing):
1. Live RIMAPI: GET /api/v1/map/power/info (observe margin/net).
2. Live RIMAPI: POST /api/v1/map/building/power?buildingId=&powerOn=
   toggles flickable buildings (MapController.SetBuildingPower) — documented
   and allowlisted for production as toggle_building_power, but scenario
   *setup* must use QualificationScenarioTransport, never ActionExecutor.
3. Observation: ColonyState.power / derived.power_margin; alerts POWER_SHORTAGE
   / POWER_FAILURE via normalizer.

Cleanup: restore the same building (powerOn=true) or baseline reload.
Cleanup is not controller success.

Recovery: production emits toggle_building_power (powerOn=true) for flicked-off
fuel generators when live power/info shows an outage. Qualification admin
routes are never used for recovery.
"""

from __future__ import annotations

from typing import Any

from rimplayer.qualification.scenarios.power_dto import (
    BUILDING_POWER_METHOD,
    BUILDING_POWER_ROUTE,
    CREATE_POWER_FIXTURE_METHOD,
    CREATE_POWER_FIXTURE_ROUTE,
    DESTROY_POWER_FIXTURE_METHOD,
    DESTROY_POWER_FIXTURE_ROUTE,
)

POWER_INFO_METHOD = "GET"
POWER_INFO_ROUTE = "/api/v1/map/power/info"
BUILDINGS_LIST_ROUTE = "/api/v1/map/buildings"

# Failure / catalogue ids (coordinator DEFECTS.json).
POWER_RECOVERY_NOT_IMPLEMENTED = "POWER_RECOVERY_NOT_IMPLEMENTED"
POWER_NO_SOURCE_ON_MAP = "POWER_NO_SOURCE_ON_MAP"
POWER_SETUP_FAILED = "POWER_SETUP_FAILED"
POWER_DETECTION_TIMEOUT = "POWER_DETECTION_TIMEOUT"

RIMAPI_POWER_SOURCES = (
    "artifacts/rimapi_live/endpoints.json (/api/v1/map/power/info, /map/building/power)",
    "artifacts/rimapi_live/upstream_MapController.cs GetMapPowerInfo / SetBuildingPower",
    "src/rimplayer/authorization.py AllowedMutation toggle_building_power",
    "src/rimplayer/state.py compute_derived power_margin",
    "src/rimplayer/alerts/normalizer.py POWER_SHORTAGE / POWER_FAILURE",
    "src/rimplayer/production.py _power_recovery_intents",
    "src/rimplayer/power.py margin_from_power_payload",
)


def rimapi_has_documented_power_disable() -> bool:
    """True: POST /map/building/power is documented and toggles flickable power."""
    return True


def power_recovery_implemented() -> bool:
    """True: production re-enables flicked-off fuel generators via toggle_building_power."""
    return True


def power_contract_artifact() -> dict[str, Any]:
    sufficient = rimapi_has_documented_power_disable()
    recovery = power_recovery_implemented()
    return {
        "scenario_id": "SCENARIO-08",
        "scenario": "power",
        "rimapi_power_disable": {
            "documented": True,
            "can_disable_flickable": True,
            "route": BUILDING_POWER_ROUTE,
            "method": BUILDING_POWER_METHOD,
            "query": {"buildingId": "int", "powerOn": "bool"},
            "body": "empty (EmptyJsonBody)",
            "action_executor_for_setup": False,
            "reason": (
                "Live MapController.SetBuildingPower toggles flickable buildings. "
                "Scenario setup uses QualificationScenarioTransport with "
                "TEST_SCENARIO_SETUP — never ActionExecutor. Production recovery "
                "uses allowlisted toggle_building_power (powerOn=true) on fuel "
                "generators when power/info shows an outage."
            ),
            "sources": list(RIMAPI_POWER_SOURCES),
        },
        "observation": {
            "power_info": POWER_INFO_ROUTE,
            "derived_field": "ColonyState.derived.power_margin",
            "state_power_keys": [
                "current_power",
                "total_consumption",
                "total_possible_power",
                "consumption_power_on",
                "produce_power_buildings",
                "margin",
                "net",
            ],
            "alerts": ["POWER_SHORTAGE", "POWER_FAILURE"],
            "live_sources": [
                "GET /api/v1/map/power/info?map_id=…",
                "GET /api/v1/ui/alerts",
                "Observer poll → state.power → compute_derived",
            ],
            "chosen_detection": (
                "current_power − total_consumption margin drop vs baseline and/or "
                "POWER_* alerts and/or generation collapse after controlled disable"
            ),
        },
        "chosen_path": (
            "rimplayer QualificationScenarioTransport → POST building/power "
            "powerOn=false on one generator"
            if sufficient
            else None
        ),
        "disable_extension": {
            "route": BUILDING_POWER_ROUTE,
            "method": BUILDING_POWER_METHOD,
            "dto": "DisablePowerSourceRequest",
            "fields": {
                "building_id": "int thing/building id",
                "power_on": "bool (false to disable)",
                "map_id": "int (optional, 0=current; observation only)",
                "def_name": "optional recorded DefName for artifacts",
            },
            "behavior": (
                "Disable exactly one controlled power *source* (generator / "
                "turbine) that was online on a working grid. Prefer wood/chemfuel "
                "generators over solar when both exist so night/day does not "
                "confound detection. Never destroy buildings; never god-mode."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
        },
        "restore_extension": {
            "route": BUILDING_POWER_ROUTE,
            "method": BUILDING_POWER_METHOD,
            "dto": "RestorePowerSourceRequest",
            "behavior": "Re-enable the same building (cleanup, not controller success).",
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_CLEANUP",
            "fallback": "baseline_reload",
        },
        "recovery": {
            "implemented": recovery,
            "catalogue_id_if_missing": POWER_RECOVERY_NOT_IMPLEMENTED,
            "note": (
                "Detection is required. Production recovery re-enables flicked-off "
                "fuel generators via toggle_building_power. If that path is absent, "
                f"catalogue {POWER_RECOVERY_NOT_IMPLEMENTED}."
            ),
            "production_path": (
                "toggle_building_power powerOn=true on fuel flickable generators"
            ),
            "production_stubs": [
                "increase_generation",
                "increase_storage",
                "reduce_power_load",
                "add_power_redundancy",
                "prioritize_power_repairs",
                "prioritize_power (legacy → Construction only)",
            ],
        },
        "power_fixture": {
            "create_route": CREATE_POWER_FIXTURE_ROUTE,
            "create_method": CREATE_POWER_FIXTURE_METHOD,
            "destroy_route": DESTROY_POWER_FIXTURE_ROUTE,
            "destroy_method": DESTROY_POWER_FIXTURE_METHOD,
            "dto_create": "CreatePowerFixtureRequest",
            "dto_destroy": "DestroyPowerFixtureRequest",
            "behavior": (
                "TEST-ONLY: spawn one tiny flickable source (WoodFiredGenerator "
                "preferred; ChemfuelPoweredGenerator fallback; Vanometric last and "
                "not used for outage) plus one adjacent consumer (StandingLamp), "
                "fuel + flick on, verify consumer PowerOn. Never ActionExecutor. "
                "Destroy before/with reset."
            ),
            "preferred_source_def": "WoodFiredGenerator",
            "outage_injection_target": "flickable POWER_SOURCE only (never Vanometric)",
            "action_executor": False,
            "log_tag_create": "TEST_SCENARIO_SETUP",
            "log_tag_destroy": "TEST_SCENARIO_CLEANUP",
            "when": (
                "Harness creates fixture when the map has no controllable source, "
                "before the powered baseline snapshot, then cuts the source."
            ),
        },
        "blocked_if": {
            "fixture_create_failed": POWER_SETUP_FAILED,
            "no_flickable_generator_after_fixture": POWER_NO_SOURCE_ON_MAP,
            "note": (
                "Crashlanded maps often lack a generator. Harness must create a "
                "tiny source+consumer via rimplayer-test before baseline. Only if "
                "fixture create itself fails → POWER_SETUP_FAILED / BLOCKED. "
                "Missing recovery after a real outage → POWER_RECOVERY_NOT_IMPLEMENTED "
                "(FAIL), not POWER_NO_SOURCE_ON_MAP."
            ),
        },
        "phase_bounds": {
            "detection": {"wall_s": 30.0, "ticks": 5000},
            "response": {"wall_s": 60.0, "ticks": 10000},
            "effect": {"wall_s": 60.0, "ticks": 10000},
        },
        "harness_constraints": [
            "Harness never drafts / teleports / fights for the controller",
            "Harness never calls building/power via ActionExecutor",
            "Detection required; production recovery via toggle_building_power",
        ],
        "capability": (
            "SUFFICIENT_RIMAPI_POWER_DISABLE" if sufficient else "INSUFFICIENT_RIMAPI_POWER_DISABLE"
        ),
        "harness_capability": "NEEDS_TRANSPORT_POWER_FIXTURE_AND_DISABLE",
        "recovery_capability": (
            "SUFFICIENT_POWER_RECOVERY" if recovery else "POWER_RECOVERY_NOT_IMPLEMENTED"
        ),
    }
