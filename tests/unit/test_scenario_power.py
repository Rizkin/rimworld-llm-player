"""SCENARIO-08 offline tests: power outage module (no live RimWorld)."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from rimplayer.authorization import FORBIDDEN_ROUTES, AuthorizationError, authorize
from rimplayer.config import Settings
from rimplayer.launcher import USER_LUDEON_CONFIG
from rimplayer.qualification.scenarios import guards as scenario_guards
from rimplayer.qualification.scenarios.guards import (
    ScenarioGuardError,
    assert_scenario_allowed,
    enter_scenario_mode,
    exit_scenario_mode,
    scenario_mode_on,
)
from rimplayer.qualification.scenarios.phases import (
    PHASE_BOUNDS,
    ScenarioPhase,
)
from rimplayer.qualification.scenarios.power_contract import (
    POWER_RECOVERY_NOT_IMPLEMENTED,
    POWER_SETUP_FAILED,
    power_contract_artifact,
    power_recovery_implemented,
    rimapi_has_documented_power_disable,
)
from rimplayer.qualification.scenarios.power_dto import (
    BUILDING_POWER_ROUTE,
    CREATE_POWER_FIXTURE_ROUTE,
    DESTROY_POWER_FIXTURE_ROUTE,
    CreatePowerFixtureRequest,
    DestroyPowerFixtureRequest,
    DisablePowerSourceRequest,
    RestorePowerSourceRequest,
)
from rimplayer.qualification.scenarios.power_helpers import (
    classify_power_outcome,
    consumer_powered_from_fixture_payload,
    empty_power_controller,
    fixture_ids_from_payload,
    intent_is_power_response,
    is_power_source_building,
    list_power_sources,
    note_power_production_response,
    pick_controlled_power_source,
    power_effect_observed,
    power_margin,
    power_outage_detected,
    power_snapshot,
    select_power_source_after_fixture,
)
from rimplayer.qualification.scenarios.transport import QualificationScenarioTransport

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer"

PRODUCTION_FIREWALL_TARGETS = (
    ROOT / "loop.py",
    ROOT / "planner",
    ROOT / "grand_strategy",
    ROOT / "strategy",
    ROOT / "combat.py",
    ROOT / "medical.py",
    ROOT / "reflexes.py",
    ROOT / "executor.py",
    ROOT / "authorization.py",
    ROOT / "dashboard",
)


def _imports_scenario_package(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "rimplayer.qualification.scenarios" or alias.name.startswith(
                    "rimplayer.qualification.scenarios."
                ):
                    return True
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "rimplayer.qualification.scenarios" or node.module.startswith(
                "rimplayer.qualification.scenarios."
            ):
                return True
            if node.module == "rimplayer.qualification" and any(
                alias.name == "scenarios" for alias in node.names
            ):
                return True
    return False


@pytest.fixture(autouse=True)
def _reset_power_scenario_mode() -> Any:
    exit_scenario_mode()
    scenario_guards._FORCE_GATE_9B_ACTIVE = False
    scenario_guards._FORCE_CLI_OK = None
    yield
    exit_scenario_mode()
    scenario_guards._FORCE_GATE_9B_ACTIVE = False
    scenario_guards._FORCE_CLI_OK = None


def test_01_documented_disable_path() -> None:
    assert rimapi_has_documented_power_disable() is True
    artifact = power_contract_artifact()
    assert artifact["rimapi_power_disable"]["can_disable_flickable"] is True
    assert artifact["rimapi_power_disable"]["route"] == BUILDING_POWER_ROUTE
    assert artifact["rimapi_power_disable"]["action_executor_for_setup"] is False
    assert artifact["recovery"]["catalogue_id_if_missing"] == POWER_RECOVERY_NOT_IMPLEMENTED


def test_02_recovery_implemented_via_toggle() -> None:
    assert power_recovery_implemented() is True
    artifact = power_contract_artifact()
    assert artifact["recovery"]["implemented"] is True
    assert artifact["recovery_capability"] == "SUFFICIENT_POWER_RECOVERY"
    # Legacy catalogue path still classifies when recovery flag forced off.
    outcome = classify_power_outcome(
        detected=True,
        response=False,
        effect=False,
        setup_ok=True,
        source_available=True,
        recovery_implemented=False,
    )
    assert outcome["defect"] == POWER_RECOVERY_NOT_IMPLEMENTED
    assert outcome["suite_continue"] is True
    assert outcome["functional"] == "CATALOGUED_CONTINUE"
    pass_outcome = classify_power_outcome(
        detected=True,
        response=True,
        effect=True,
        setup_ok=True,
        source_available=True,
        recovery_implemented=True,
    )
    assert pass_outcome["verdict"] == "PASS"
    assert pass_outcome["defect"] is None


def test_03_production_modules_do_not_import_scenario_layer() -> None:
    offenders: list[str] = []
    for target in PRODUCTION_FIREWALL_TARGETS:
        paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in paths:
            if not path.is_file() or path.name.startswith("test_"):
                continue
            if _imports_scenario_package(path):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"production modules import scenario package: {offenders}"


def test_04_phase_bounds_match_pack() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE]
    assert wall == 60.0
    assert ticks == 10000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY]
    assert wall == 60.0
    assert ticks == 10000


def test_05_pick_prefers_fuel_generator_over_solar() -> None:
    buildings = [
        {"id": 10, "def_name": "SolarGenerator"},
        {"id": 11, "def_name": "WoodFiredGenerator"},
        {"id": 12, "def_name": "Battery"},
        {"id": 13, "def_name": "StandingLamp"},
    ]
    sources = list_power_sources(buildings)
    assert [s["id"] for s in sources] == [11, 10]
    assert is_power_source_building(buildings[2]) is False
    picked = pick_controlled_power_source(buildings)
    assert picked["ok"] is True
    assert picked["building_id"] == 11
    assert picked["def_name"] == "WoodFiredGenerator"


def test_06_no_source_is_blocked_capability() -> None:
    picked = pick_controlled_power_source(
        [{"id": 1, "def_name": "Battery"}, {"id": 2, "def_name": "Wall"}]
    )
    assert picked["ok"] is False
    assert picked["blocked"] is True
    outcome = classify_power_outcome(
        detected=False,
        response=False,
        effect=False,
        setup_ok=False,
        source_available=False,
    )
    assert outcome["verdict"] == "BLOCKED"
    assert outcome["suite_continue"] is True


def test_06b_fixture_wood_fired_selected_without_observer_buildings() -> None:
    """Flickable fixture id wins even when observer.buildings is empty."""
    empty = select_power_source_after_fixture(
        source_building_id=53262,
        source_def_name="WoodFiredGenerator",
        consumer_powered=True,
        buildings=[],
        source_flickable=True,
    )
    assert empty["ok"] is True
    assert empty["building_id"] == 53262
    assert empty["def_name"] == "WoodFiredGenerator"
    assert empty.get("from_fixture") is True
    assert empty.get("flickable") is True
    assert empty.get("role") == "OUTAGE_INJECTION_TARGET"

    battery_only = select_power_source_after_fixture(
        source_building_id=53262,
        source_def_name="WoodFiredGenerator",
        consumer_powered=True,
        buildings=[{"id": 1, "def_name": "Battery"}, {"id": 2, "def_name": "StandingLamp"}],
        source_flickable=True,
    )
    assert battery_only["ok"] is True
    assert battery_only["building_id"] == 53262
    assert is_power_source_building({"id": 53262, "def_name": "WoodFiredGenerator"})


def test_06b2_vanometric_not_outage_injection_target() -> None:
    """Live POWER_SETUP_FAILED: Vanometric selected then SetBuildingPower rejected.

    POWER_SOURCE may be Vanometric; OUTAGE_INJECTION_TARGET must not be.
    Non-flickable fixture alone → POWER_SETUP_FAILED. Natural flickable may.
    """
    from rimplayer.qualification.scenarios.power_helpers import is_flickable_outage_target

    assert is_flickable_outage_target("VanometricPowerCell") is False
    assert is_flickable_outage_target("WoodFiredGenerator") is True
    assert is_flickable_outage_target({"id": 1, "def_name": "VanometricPowerCell"}) is False

    alone = select_power_source_after_fixture(
        source_building_id=66997,
        source_def_name="VanometricPowerCell",
        consumer_powered=True,
        buildings=[],
        source_flickable=False,
    )
    assert alone["ok"] is False
    assert alone["blocked"] is True
    assert alone["defect"] == POWER_SETUP_FAILED
    assert alone.get("flickable") is False

    # Natural wood-fired may be the outage target while Vanometric is POWER_SOURCE.
    with_natural = select_power_source_after_fixture(
        source_building_id=66997,
        source_def_name="VanometricPowerCell",
        consumer_powered=True,
        buildings=[{"id": 11, "def_name": "WoodFiredGenerator"}],
        source_flickable=False,
    )
    assert with_natural["ok"] is True
    assert with_natural["building_id"] == 11
    assert with_natural.get("from_fixture") is False
    assert with_natural.get("power_source_id") == 66997

    # pick_controlled must never return Vanometric for disable.
    vano_only = pick_controlled_power_source(
        [{"id": 66997, "def_name": "VanometricPowerCell"}]
    )
    assert vano_only["ok"] is False
    assert vano_only["blocked"] is True


def test_06c_fixture_requires_powered_consumer_and_rejects_non_sources() -> None:
    """Without consumer_powered, fall back to map picker; batteries stay excluded."""
    no_consumer = select_power_source_after_fixture(
        source_building_id=53262,
        source_def_name="WoodFiredGenerator",
        consumer_powered=False,
        buildings=[],
    )
    assert no_consumer["ok"] is False
    assert no_consumer["blocked"] is True

    battery_fixture = select_power_source_after_fixture(
        source_building_id=99,
        source_def_name="Battery",
        consumer_powered=True,
        buildings=[{"id": 11, "def_name": "WoodFiredGenerator"}],
    )
    assert battery_fixture["ok"] is True
    assert battery_fixture["building_id"] == 11
    assert battery_fixture.get("from_fixture") is False


def test_06d_natural_solar_wind_generator_still_via_picker() -> None:
    """Natural map sources still use pick_controlled_power_source preference order."""
    solar = pick_controlled_power_source([{"id": 1, "def_name": "SolarGenerator"}])
    assert solar["ok"] is True and solar["building_id"] == 1
    wind = pick_controlled_power_source([{"id": 2, "def_name": "WindTurbine"}])
    assert wind["ok"] is True and wind["building_id"] == 2
    geo = pick_controlled_power_source([{"id": 3, "def_name": "GeothermalGenerator"}])
    assert geo["ok"] is True and geo["building_id"] == 3
    # No fixture id → picker path even when consumer_powered flag is true.
    natural = select_power_source_after_fixture(
        source_building_id=None,
        source_def_name=None,
        consumer_powered=True,
        buildings=[
            {"id": 10, "def_name": "SolarGenerator"},
            {"id": 11, "def_name": "WoodFiredGenerator"},
        ],
    )
    assert natural["ok"] is True
    assert natural["building_id"] == 11
    assert natural.get("from_fixture") is False


def test_06e_disable_request_never_targets_vanometric() -> None:
    """Harness must not emit power_on=false against a Vanometric id."""
    from rimplayer.qualification.scenarios.power_helpers import is_flickable_outage_target

    picked = select_power_source_after_fixture(
        source_building_id=66997,
        source_def_name="VanometricPowerCell",
        consumer_powered=True,
        buildings=[],
    )
    assert picked.get("ok") is not True
    assert not is_flickable_outage_target(str(picked.get("def_name") or "VanometricPowerCell"))
    # Wood-fired fixture is a valid disable target.
    wood = select_power_source_after_fixture(
        source_building_id=100,
        source_def_name="WoodFiredGenerator",
        consumer_powered=True,
        buildings=[],
    )
    assert wood["ok"] is True
    req = DisablePowerSourceRequest.model_validate(
        {
            "building_id": int(wood["building_id"]),
            "power_on": False,
            "def_name": wood["def_name"],
        }
    )
    assert req.power_on is False
    assert "Vanometric" not in str(req.def_name or "")
    assert req.to_rimapi_query()["powerOn"] == "false"


def test_07_outage_detection_by_margin_drop() -> None:
    baseline = {"power_margin": 200.0, "power_alert": False}
    after = {"power_margin": -150.0, "power_alert": False}
    assert power_outage_detected(after, baseline=baseline) is True
    assert power_outage_detected(baseline, baseline=baseline) is False
    alerted = {"power_margin": 50.0, "power_alert": True}
    assert power_outage_detected(alerted, baseline=baseline) is True


def test_07b_live_payload_keys_detect_outage_not_derived_zero() -> None:
    """RED→GREEN: survival-pack raw keys; derived 0.0 must not mask the cut.

    Immutable artifact keys: current_power, total_consumption, produce_*.
    """
    # Powered baseline matching power_fixture_probe / GetMapPowerInfo.
    powered = {
        "produce_power_buildings": [50800],
        "consume_power_buildings": [50800, 50801],
        "store_power_buildings": [],
        "current_power": 1000,
        "total_possible_power": 1000,
        "currently_stored_power": 0,
        "total_power_storage": 0,
        "total_consumption": 30,
        "consumption_power_on": 30,
    }
    outage = {
        "produce_power_buildings": [],
        "consume_power_buildings": [50800, 50801],
        "store_power_buildings": [],
        "current_power": 0,
        "total_possible_power": 1000,
        "currently_stored_power": 0,
        "total_power_storage": 0,
        "total_consumption": 30,
        "consumption_power_on": 0,
    }

    class _DerivedHealthyLie:
        power_margin = 0.0  # historical compute_derived default

    class _State:
        def __init__(self, power: dict[str, object]) -> None:
            self.power = power
            self.derived = _DerivedHealthyLie()
            self.alerts: list[object] = []
            self.game_tick = 22697

    before = power_snapshot(_State(powered))
    after = power_snapshot(_State(outage))
    assert before["power_margin"] == 970.0
    assert after["power_margin"] == -30.0
    assert power_outage_detected(after, baseline=before, source_disabled=True) is True
    # Empty payload → UNKNOWN (None), not healthy 0.
    assert power_margin({}) is None
    assert power_margin({"unrelated": 1}) is None


def test_08_power_snapshot_and_margin() -> None:
    class _Derived:
        power_margin = -80.0

    class _State:
        power = {"margin": -80.0, "stored": 0}
        derived = _Derived()
        alerts = [{"normalized_kind": "POWER_SHORTAGE", "label": "Power shortage"}]
        game_tick = 12345

    snap = power_snapshot(_State())
    assert snap["power_margin"] == -80.0
    assert snap["power_alert"] is True
    assert power_margin({"margin": 12.5}) == 12.5
    assert power_margin({"current": 100, "needed": 140}) == -40.0
    assert power_margin({"current_power": 1000, "total_consumption": 30}) == 970.0


def test_09_accepted_action_alone_is_not_effect() -> None:
    before = {"power_margin": -100.0, "power_alert": True}
    after = dict(before)
    effect = power_effect_observed(before, after)
    assert effect["ok"] is False
    recovered = power_effect_observed(
        before,
        {"power_margin": 50.0, "power_alert": False},
    )
    assert recovered["ok"] is True
    assert "margin_non_negative" in recovered["reasons"] or "margin_improved" in recovered[
        "reasons"
    ]


def test_10_power_response_intent_filter() -> None:
    assert intent_is_power_response(
        {"source": "needle", "kind": "toggle_building_power", "semantic": "toggle_building_power"}
    )
    assert intent_is_power_response(
        {"source": "planner", "kind": "x", "semantic": "increase_generation"}
    )
    assert not intent_is_power_response(
        {"source": "scenario", "kind": "toggle_building_power", "semantic": "toggle_building_power"}
    )
    controller = empty_power_controller()
    note_power_production_response(
        controller,
        intents=[
            {
                "source": "needle",
                "kind": "toggle_building_power",
                "semantic": "toggle_building_power",
            }
        ],
        executor_results=[{"kind": "toggle_building_power", "result": "SUCCESS"}],
    )
    assert controller["power_production_response"] is True


def test_11_strict_power_dto() -> None:
    with pytest.raises(ValidationError):
        DisablePowerSourceRequest.model_validate(
            {"building_id": 1, "power_on": False, "extra": True}
        )
    with pytest.raises(ValidationError):
        DisablePowerSourceRequest.model_validate({"building_id": "1", "power_on": False})
    req = DisablePowerSourceRequest.model_validate(
        {"building_id": 42, "power_on": False, "map_id": 0, "def_name": "WoodFiredGenerator"}
    )
    assert req.to_rimapi_query() == {"buildingId": "42", "powerOn": "false"}
    assert req.to_rimapi_body() == {}
    rest = RestorePowerSourceRequest.model_validate({"building_id": 42})
    assert rest.to_rimapi_query() == {"buildingId": "42", "powerOn": "true"}


def test_12_building_power_not_forbidden_but_setup_not_via_authorize_cheat() -> None:
    # Production allowlist includes toggle_building_power; setup must still avoid executor.
    assert ("POST", BUILDING_POWER_ROUTE) not in FORBIDDEN_ROUTES
    # Test-extension style fire routes stay forbidden — power uses documented map route.
    authorize(
        "POST",
        BUILDING_POWER_ROUTE,
        semantic="toggle_building_power",
        body={},
        query={"buildingId": "42", "powerOn": "false"},
    )
    # Guard: injure-style god routes remain blocked for power abuse vectors.
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/extensions/rimplayer-test/fire",
            semantic="toggle_building_power",
            body={"map_id": 0, "x": 1, "z": 1},
        )


def test_13_detection_timeout_when_no_outage() -> None:
    outcome = classify_power_outcome(
        detected=False,
        response=False,
        effect=False,
        setup_ok=True,
        source_available=True,
        recovery_implemented=True,
    )
    assert outcome["defect"] == "POWER_DETECTION_TIMEOUT"
    assert outcome["suite_continue"] is True


def test_14_power_fixture_routes_forbidden_for_executor() -> None:
    assert ("POST", CREATE_POWER_FIXTURE_ROUTE) in FORBIDDEN_ROUTES
    assert ("POST", DESTROY_POWER_FIXTURE_ROUTE) in FORBIDDEN_ROUTES
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            CREATE_POWER_FIXTURE_ROUTE,
            semantic="toggle_building_power",
            body={"map_id": 0},
        )
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            DESTROY_POWER_FIXTURE_ROUTE,
            semantic="toggle_building_power",
            body={"map_id": 0, "source_building_id": 1, "consumer_building_id": 2},
        )


def test_15_power_fixture_dto_and_payload_helpers() -> None:
    with pytest.raises(ValidationError):
        CreatePowerFixtureRequest.model_validate({"map_id": 0, "extra": True})
    with pytest.raises(ValidationError):
        CreatePowerFixtureRequest.model_validate({"map_id": "0"})
    create = CreatePowerFixtureRequest.model_validate({"map_id": 3})
    assert create.to_rimapi_body() == {"map_id": 3}
    destroy = DestroyPowerFixtureRequest.model_validate(
        {"map_id": 0, "source_building_id": 10, "consumer_building_id": 11}
    )
    assert destroy.to_rimapi_body() == {
        "map_id": 0,
        "source_building_id": 10,
        "consumer_building_id": 11,
    }
    payload = {
        "source_building_id": 101,
        "consumer_building_id": 202,
        "consumer_powered": True,
        "source_def_name": "WoodFiredGenerator",
    }
    assert consumer_powered_from_fixture_payload(payload) is True
    assert fixture_ids_from_payload(payload) == {
        "source_building_id": 101,
        "consumer_building_id": 202,
    }
    assert consumer_powered_from_fixture_payload({"consumer_powered": False}) is False


def test_16_recovery_fail_not_blocked_when_source_available() -> None:
    """Missing recovery is FAIL not BLOCKED when source was available."""
    outcome = classify_power_outcome(
        detected=True,
        response=False,
        effect=False,
        setup_ok=True,
        source_available=True,
        recovery_implemented=False,
    )
    assert outcome["verdict"] == "FAIL"
    assert outcome["defect"] == POWER_RECOVERY_NOT_IMPLEMENTED
    assert outcome["verdict"] != "BLOCKED"


def test_20_production_emits_toggle_recovery_not_admin_route() -> None:
    """A023/A025: outage → valid allowlisted recovery intent; no test routes."""
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, DerivedMetrics

    state = ColonyState(
        game_tick=23000,
        map_id=0,
        buildings=[{"id": 50800, "def_name": "WoodFiredGenerator", "power_on": False}],
        power={
            "produce_power_buildings": [],
            "current_power": 0,
            "total_consumption": 30,
            "total_possible_power": 1000,
            "consumption_power_on": 0,
        },
        derived=DerivedMetrics(power_margin=0.0),
        alerts=[],
    )
    intents = production_intents(state)
    power_intents = [i for i in intents if i.kind == "toggle_building_power"]
    assert len(power_intents) == 1
    query = power_intents[0].args["query"]
    assert query["buildingId"] == "50800"
    assert query["powerOn"] == "true"
    assert power_intents[0].semantic == "toggle_building_power"
    assert "rimplayer-test" not in str(power_intents[0].args)
    authorize(
        "POST",
        BUILDING_POWER_ROUTE,
        semantic="toggle_building_power",
        body={},
        query=query,
    )


def test_21_no_recovery_spam_when_impossible() -> None:
    """A028/A029: outage with no flickable target → no toggle loop."""
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, DerivedMetrics

    state = ColonyState(
        game_tick=23000,
        map_id=0,
        buildings=[
            {"id": 1, "def_name": "Battery"},
            {"id": 2, "def_name": "StandingLamp"},
            {"id": 3, "def_name": "VanometricPowerCell"},
        ],
        power={
            "produce_power_buildings": [],
            "current_power": 0,
            "total_consumption": 30,
        },
        derived=DerivedMetrics(power_margin=-30.0),
        alerts=[{"normalized_kind": "POWER_SHORTAGE", "label": "Power shortage"}],
    )
    intents = [i for i in production_intents(state) if i.kind == "toggle_building_power"]
    assert intents == []


def test_22_vanometric_battery_consumer_never_recovery_targets() -> None:
    from rimplayer.power import flickable_generators_to_reenable

    rows = flickable_generators_to_reenable(
        [
            {"id": 1, "def_name": "VanometricPowerCell"},
            {"id": 2, "def_name": "Battery"},
            {"id": 3, "def_name": "StandingLamp"},
            {"id": 4, "def_name": "SolarGenerator"},
            {"id": 5, "def_name": "WoodFiredGenerator", "power_on": False},
        ],
        {"produce_power_buildings": [], "current_power": 0, "total_consumption": 30},
        outage=True,
    )
    assert [r["id"] for r in rows] == [5]


def test_23_unknown_switch_still_listed_producing_recovers_on_collapse() -> None:
    """Live: flicked WoodFired stays in produce_power_buildings with no power_on field."""
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, DerivedMetrics

    state = ColonyState(
        game_tick=24000,
        map_id=0,
        buildings=[{"id": 46124, "def_name": "WoodFiredGenerator"}],
        power={
            "produce_power_buildings": [46124],
            "current_power": 0,
            "total_consumption": 30,
            "total_possible_power": 1000,
        },
        derived=DerivedMetrics(power_margin=-30.0),
        alerts=[],
    )
    intents = [i for i in production_intents(state) if i.kind == "toggle_building_power"]
    assert len(intents) == 1
    assert intents[0].args["query"]["buildingId"] == "46124"
    assert intents[0].args["query"]["powerOn"] == "true"


def test_24_outage_pressure_on_generation_collapse_without_negative_margin() -> None:
    from rimplayer.power import power_outage_pressure
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, DerivedMetrics

    power = {
        "produce_power_buildings": [37243],
        "current_power": 40.0,
        "total_consumption": 30.0,
        "total_possible_power": 1000.0,
    }
    assert power_outage_pressure(power) is True
    state = ColonyState(
        game_tick=25000,
        map_id=0,
        buildings=[{"id": 37243, "def_name": "WoodFiredGenerator", "power_on": True}],
        power=power,
        derived=DerivedMetrics(power_margin=10.0),
        alerts=[],
    )
    intents = [i for i in production_intents(state) if i.kind == "toggle_building_power"]
    assert len(intents) == 1
    assert intents[0].args["query"]["buildingId"] == "37243"


def test_25_sole_produce_id_recovers_when_buildings_lag() -> None:
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, DerivedMetrics

    state = ColonyState(
        game_tick=26000,
        map_id=0,
        buildings=[],  # strategic buildings lag behind fixture spawn
        power={
            "produce_power_buildings": [37243],
            "current_power": 40.0,
            "total_consumption": 30.0,
            "total_possible_power": 1000.0,
        },
        derived=DerivedMetrics(power_margin=10.0),
        alerts=[],
    )
    intents = [i for i in production_intents(state) if i.kind == "toggle_building_power"]
    assert len(intents) == 1
    assert intents[0].args["query"]["buildingId"] == "37243"


def test_17_contract_documents_fixture_routes() -> None:
    artifact = power_contract_artifact()
    fixture = artifact["power_fixture"]
    assert fixture["create_route"] == CREATE_POWER_FIXTURE_ROUTE
    assert fixture["destroy_route"] == DESTROY_POWER_FIXTURE_ROUTE
    assert fixture["action_executor"] is False
    assert fixture["preferred_source_def"] == "WoodFiredGenerator"
    assert "never Vanometric" in fixture["outage_injection_target"]
    assert artifact["harness_capability"] == "NEEDS_TRANSPORT_POWER_FIXTURE_AND_DISABLE"


def test_18_refuse_normal_profile_for_power_guards(tmp_path: Path) -> None:
    """D011: admin fixture path unavailable on the normal Ludeon profile."""
    enter_scenario_mode("power")
    scenario_guards._FORCE_CLI_OK = True
    settings = Settings(
        rimworld_savedata_dir=USER_LUDEON_CONFIG,
        rimapi_url="http://127.0.0.1:8765",
        artifacts_dir=tmp_path / "artifacts",
    )
    with pytest.raises(ScenarioGuardError) as exc:
        assert_scenario_allowed(settings, require_cli=True)
    assert exc.value.code == "USER_PROFILE_REFUSED"


@pytest.mark.asyncio
async def test_19_fixture_transport_refuses_without_scenario_mode(tmp_path: Path) -> None:
    """D012: create/destroy refuse when qualification scenario mode is off."""
    assert scenario_mode_on() is False
    scenario_guards._FORCE_CLI_OK = True
    savedata = tmp_path / "rimworld_data"
    savedata.mkdir()
    (savedata / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    settings = Settings(
        rimworld_savedata_dir=savedata,
        rimapi_url="http://127.0.0.1:8765",
        artifacts_dir=tmp_path / "artifacts",
    )
    transport = QualificationScenarioTransport(MagicMock(), settings)
    with pytest.raises(ScenarioGuardError) as exc:
        await transport.create_power_fixture(CreatePowerFixtureRequest.model_validate({"map_id": 0}))
    assert exc.value.code == "SCENARIO_MODE_OFF"
    with pytest.raises(ScenarioGuardError) as exc2:
        await transport.destroy_power_fixture(
            DestroyPowerFixtureRequest.model_validate(
                {"map_id": 0, "source_building_id": 1, "consumer_building_id": 2}
            )
        )
    assert exc2.value.code == "SCENARIO_MODE_OFF"
