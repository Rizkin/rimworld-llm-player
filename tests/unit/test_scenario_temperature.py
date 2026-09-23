"""SCENARIO-05 offline tests: temperature helpers / contract / DTOs."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from rimplayer.models import ActionResult
from rimplayer.qualification.scenarios.phases import (
    PHASE_BOUNDS,
    ScenarioPhase,
    is_ctrl001_refusal,
)
from rimplayer.qualification.scenarios.temperature_contract import (
    CLEAR_TEMPERATURE_ROUTE,
    SET_TEMPERATURE_ROUTE,
    rimapi_has_documented_temperature_set,
    temperature_contract_artifact,
)
from rimplayer.qualification.scenarios.temperature_dto import (
    COLD_EMERGENCY_C,
    HEAT_EMERGENCY_C,
    ClearTemperatureRequest,
    SetTemperatureRequest,
)
from rimplayer.qualification.scenarios.temperature_helpers import (
    intent_is_temperature_response,
    note_temperature_production_response,
    note_temperature_safety_blocked,
    outdoor_temperature_c,
    scan_executor_batch_for_temp_response,
    temperature_detected,
    temperature_effect_observed,
    temperature_emergency_from_c,
    temperature_mode,
    temperature_snapshot,
)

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


def test_01_flow_reuses_driver_helpers() -> None:
    from rimplayer.qualification.scenarios.temperature_flow import run_temperature_on_driver

    src = inspect.getsource(run_temperature_on_driver)
    assert "_production_tick" in src
    assert "PhaseMachine" in src
    assert "collect_deterministic_intents" not in src
    assert "TEMP_NO_RESPONSE" in src
    assert "HEAT_EMERGENCY_C" in src or "55" in src


def test_02_contract_no_rimapi_celsius_setter() -> None:
    assert rimapi_has_documented_temperature_set() is False
    artifact = temperature_contract_artifact()
    assert artifact["rimapi_temperature_set"]["can_set_celsius"] is False
    assert artifact["chosen_path"] == "rimplayer-test/set-temperature extension"
    assert artifact["temperature_extension"]["action_executor"] is False
    assert artifact["subcases"]["heat"]["enabled_by_default"] is True
    assert artifact["subcases"]["cold"]["enabled_by_default"] is False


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


def test_04_detection_thresholds_match_derived() -> None:
    assert temperature_emergency_from_c(21.0) is False
    assert temperature_emergency_from_c(49.9) is False
    assert temperature_emergency_from_c(50.0) is True
    assert temperature_emergency_from_c(HEAT_EMERGENCY_C) is True
    assert temperature_emergency_from_c(-9.9) is False
    assert temperature_emergency_from_c(-10.0) is True
    assert temperature_emergency_from_c(COLD_EMERGENCY_C) is True
    assert temperature_mode(HEAT_EMERGENCY_C) == "heat"
    assert temperature_mode(COLD_EMERGENCY_C) == "cold"
    assert outdoor_temperature_c({"temperature": 55.0}) == 55.0
    assert outdoor_temperature_c({"outdoor_temp": -15.0}) == -15.0


def test_05_detection_and_response_deadlines() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE]
    assert wall == 60.0
    assert ticks == 10000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY]
    assert wall == 60.0
    assert ticks == 10000


def test_06_priority_acceptance_alone_is_not_pass() -> None:
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [1]}],
        "construction_priorities": {1: 3},
        "unfinished_critical_construction": 0,
    }
    after_same = dict(before)
    effect = temperature_effect_observed(
        before,
        after_same,
        pawns_before=[{"id": 1}],
        pawns_after=[{"id": 1}],
    )
    assert effect["ok"] is False
    assert effect["accepted_action_result_alone_not_pass"] is True


def test_07_admin_construction_boost_while_unsafe_is_not_pass() -> None:
    """C013: accepted Construction priority with heatstroke still active ≠ PASS."""
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [1]}],
        "construction_priorities": {1: 3},
        "unfinished_critical_construction": 0,
    }
    after = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [1]}],
        "construction_priorities": {1: 1},
        "unfinished_critical_construction": 0,
    }
    effect = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1}],
        pawns_after=[{"id": 1}],
    )
    assert effect["ok"] is False
    assert effect["admin_priority_alone_not_pass"] is True
    assert effect["still_unsafe"] is True


def test_07b_construction_boost_ok_when_emergency_cleared() -> None:
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "construction_priorities": {1: 3},
        "unfinished_critical_construction": 0,
    }
    after = {
        "temperature_c": 21.0,
        "temperature_emergency": False,
        "mode": None,
        "temp_alert": False,
        "temp_alerts": [],
        "construction_priorities": {1: 1},
        "unfinished_critical_construction": 0,
    }
    effect = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1}],
        pawns_after=[{"id": 1}],
    )
    assert effect["ok"] is True
    assert "temperature_emergency_cleared" in effect["reasons"] or (
        "construction_priority_boosted" in effect["reasons"]
    )


def test_08_no_response_is_fail_catalogue_not_suite_stop() -> None:
    from rimplayer.qualification.scenarios.temperature_flow import run_temperature_on_driver

    src = inspect.getsource(run_temperature_on_driver)
    assert "TEMP_NO_RESPONSE" in src
    assert "suite_continue" in src
    assert "RESET_FAIL" in src
    # Functional FAIL must not alone stop the suite.
    assert "reset_failed_stops_suite" in src


def test_09_harness_does_not_move_pawns() -> None:
    from rimplayer.qualification.scenarios.temperature_flow import run_temperature_on_driver

    src = inspect.getsource(run_temperature_on_driver)
    assert "SetTemperatureRequest" in src
    assert "harness_moved_pawns" in src
    assert 'job_def": "Goto"' not in src
    assert "ExtinguishFire" not in src


def test_10_strict_temperature_dto() -> None:
    with pytest.raises(ValidationError):
        SetTemperatureRequest.model_validate(
            {"map_id": 0, "temperature_c": 55.0, "mode": "heat", "extra": True}
        )
    with pytest.raises(ValidationError):
        SetTemperatureRequest.model_validate({"map_id": 0, "temperature_c": "hot"})
    ok = SetTemperatureRequest.model_validate(
        {"map_id": 0, "temperature_c": HEAT_EMERGENCY_C, "mode": "heat"}
    )
    assert ok.to_rimapi_body() == {
        "map_id": 0,
        "temperature_c": HEAT_EMERGENCY_C,
        "mode": "heat",
    }
    clear = ClearTemperatureRequest.model_validate({"map_id": 1})
    body = clear.to_rimapi_body()
    assert body["map_id"] == 1
    assert body["mode"] == "clear"
    assert body["temperature_c"] == 21.0


def test_11_intent_and_batch_response_detection() -> None:
    assert intent_is_temperature_response(
        {
            "source": "reflexes",
            "kind": "set_work_priority",
            "semantic": "set_work_priority",
            "work": "Construction",
        }
    )
    assert intent_is_temperature_response(
        {
            "source": "reflexes",
            "kind": "goto",
            "semantic": "seek_temperature_safety",
        }
    )
    assert not intent_is_temperature_response(
        {"source": "scenario", "kind": "set_work_priority", "work": "Construction"}
    )
    assert not intent_is_temperature_response(
        {"source": "combat", "kind": "goto", "semantic": "goto"}
    )
    # Medical Doctor priority must not count as a temperature response (live false positive).
    assert not intent_is_temperature_response(
        {
            "source": "medical",
            "kind": "set_work_priority",
            "semantic": "set_work_priority",
            "work": "Doctor",
        }
    )
    assert not intent_is_temperature_response(
        {
            "source": "medical",
            "kind": "set_work_priority",
            "semantic": "set_work_priority",
        }
    )
    controller: dict = {}
    intent = SimpleNamespace(
        source="reflexes",
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Construction", "priority": 1}},
    )
    assert (
        scan_executor_batch_for_temp_response(
            controller,
            batch_intents=[intent],
            batch_results=[ActionResult.SUCCESS],
        )
        is True
    )
    assert controller["temperature_production_response"] is True
    assert controller["construction_priority_accepted"] is True

    medical_controller: dict = {}
    medical = SimpleNamespace(
        source="medical",
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Doctor", "priority": 1}},
    )
    assert (
        scan_executor_batch_for_temp_response(
            medical_controller,
            batch_intents=[medical],
            batch_results=[ActionResult.SUCCESS],
        )
        is False
    )
    assert not medical_controller.get("temperature_production_response")
    assert note_temperature_production_response(
        {},
        intents=[
            {
                "source": "medical",
                "kind": "set_work_priority",
                "semantic": "set_work_priority",
            }
        ],
        executor_results=[{"result": ActionResult.SUCCESS.value}],
    ) is False


def test_12_note_response_from_flagged_construction() -> None:
    controller = {"construction_priority_accepted": True}
    assert note_temperature_production_response(controller) is True
    assert controller["temperature_production_response"] is True


def test_13_snapshot_detection() -> None:
    state = SimpleNamespace(
        weather={"temperature": HEAT_EMERGENCY_C},
        derived=SimpleNamespace(temperature_emergency=True, unfinished_critical_construction=0),
        alerts=[],
        pawns=[{"id": 7, "work_info": {"work_priorities": [{"work_type": "Construction", "priority": 3}]}}],
        game_tick=100,
    )
    snap = temperature_snapshot(state)
    assert temperature_detected(snap) is True
    assert snap["mode"] == "heat"


def test_14_ctrl001_not_temperature_progress() -> None:
    assert is_ctrl001_refusal("set_work_priority", "Hauling", "CAPABILITY_MISSING") is True
    assert is_ctrl001_refusal("set_work_priority", "Construction", "SUCCESS") is False


def test_15_extension_routes_documented() -> None:
    assert SET_TEMPERATURE_ROUTE == "/api/extensions/rimplayer-test/set-temperature"
    assert CLEAR_TEMPERATURE_ROUTE == "/api/extensions/rimplayer-test/clear-temperature"
    # FORBIDDEN_ROUTES registration is coordinator-owned (SHARED_CHANGE_REQUESTS).


def test_16_cold_disabled_by_default() -> None:
    artifact = temperature_contract_artifact()
    assert artifact["subcases"]["cold"]["enabled_by_default"] is False
    assert artifact["subcases"]["heat"]["temperature_c"] == HEAT_EMERGENCY_C


def test_17_temp_no_effect_heat_selects_goto_not_admin_only() -> None:
    """C007/C008/C009: heat emergency with safe indoor room → seek_temperature_safety goto."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC

    state = ColonyState(
        game_tick=384702,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[
            {
                "id": 44500,
                "position": {"x": 10, "z": 10},
                "work_priorities": [{"work_type": "Construction", "priority": 3}],
            }
        ],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 22.0,
                "cells": [{"x": 20, "z": 20}],
            }
        ],
        alerts=[{"label": "Heatstroke", "targets": [44500]}],
        buildings=[],
    )
    state.derived = compute_derived(state)
    assert state.derived.temperature_emergency
    intents = reflex_intents(state)
    assert any(
        item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC for item in intents
    )
    assert not any(
        item.kind == "set_work_priority"
        and (item.args.get("body") or {}).get("work") == "Construction"
        for item in intents
    )
    goto = next(item for item in intents if item.kind == "goto")
    assert goto.args["body"]["target_position"] == {"x": 20, "y": 0, "z": 20}


def test_18_cold_emits_safety_goto_or_blocked() -> None:
    """C010: cold emergency with warmer indoor room emits goto."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import (
        TEMP_SAFETY_SEMANTIC,
        temperature_safety_blocked_reason,
    )

    state = ColonyState(
        game_tick=100,
        weather={"temperature": COLD_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 5, "z": 5}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 18.0,
                "cells": [{"x": 12, "z": 12}],
            }
        ],
        alerts=[{"label": "Hypothermia", "targets": [1]}],
    )
    state.derived = compute_derived(state)
    intents = reflex_intents(state)
    assert any(
        item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC for item in intents
    )
    assert temperature_safety_blocked_reason(state) is None


def test_19_no_safe_location_does_not_loop_construction() -> None:
    """C011/C012: no indoor cell and no unfinished construction → no admin loop."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import temperature_safety_blocked_reason

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[
            {
                "id": 1,
                "position": {"x": 5, "z": 5},
                "work_priorities": [{"work_type": "Construction", "priority": 3}],
            }
        ],
        rooms=[],
        buildings=[],
        alerts=[{"label": "Heatstroke", "targets": [1]}],
    )
    state.derived = compute_derived(state)
    assert state.derived.unfinished_critical_construction == 0
    intents = reflex_intents(state)
    assert not any(item.kind == "goto" for item in intents)
    assert not any(
        item.kind == "set_work_priority"
        and (item.args.get("body") or {}).get("work") == "Construction"
        for item in intents
    )
    assert temperature_safety_blocked_reason(state) == "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION"


def test_20_construction_fallback_when_blueprint_exists() -> None:
    """C012: impossible cooling cell but unfinished blueprint → Construction fallback."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[
            {
                "id": 1,
                "position": {"x": 5, "z": 5},
                "work_priorities": [{"work_type": "Construction", "priority": 3}],
            }
        ],
        rooms=[],
        buildings=[{"id": 99, "def_name": "Cooler", "is_blueprint": True}],
        alerts=[{"label": "Heatstroke", "targets": [1]}],
    )
    state.derived = compute_derived(state)
    assert state.derived.unfinished_critical_construction >= 1
    intents = reflex_intents(state)
    assert any(
        item.kind == "set_work_priority"
        and (item.args.get("body") or {}).get("work") == "Construction"
        for item in intents
    )


def test_21_artifact_temp_no_effect_classification() -> None:
    """C001–C006 freeze: repair-run effect snap is admin-only / NO_JOB / still unsafe."""
    before = {
        "temperature_c": 55.0,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [
            {
                "label": "Heatstroke",
                "targets": [44493, 44500, 44503],
            }
        ],
        "construction_priorities": {44493: 3, 44500: None, 44503: 3},
        "unfinished_critical_construction": 0,
    }
    after = {
        "temperature_c": 55.0,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [44500, 44503]}],
        "construction_priorities": {44500: None, 44503: 3},
        "unfinished_critical_construction": 0,
    }
    effect = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 44493}, {"id": 44500}, {"id": 44503}],
        pawns_after=[{"id": 44500}, {"id": 44503}],
    )
    # Karlsen left the alert by disappearing (not recovery) — not a functional PASS.
    assert effect["ok"] is False
    assert effect["accepted_action_result_alone_not_pass"] is True
    assert effect["still_unsafe"] is True
    assert "heatstroke_targets_reduced" not in effect["reasons"]


def test_22_live_room_dto_with_bed_emits_goto() -> None:
    """Live RIMAPI rooms lack is_outdoors/cells; resolve via contained_beds_ids."""
    from rimplayer.models import PawnJobRequest
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import (
        TEMP_SAFETY_SEMANTIC,
        find_temperature_safe_cell,
    )

    state = ColonyState(
        game_tick=266538,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[
            {
                "id": 65,
                "position": {"x": 10, "y": 0, "z": 10},
            }
        ],
        rooms=[
            {
                "id": 61,
                "role_label": "bedroom",
                "temperature": 22.0,
                "cells_count": 6,
                "touches_map_edge": False,
                "is_prison_cell": False,
                "is_doorway": False,
                "open_roof_count": 0,
                "contained_beds_ids": [8408],
            }
        ],
        buildings=[
            {
                "id": 8408,
                "def": "Bed",
                "position": {"x": 20, "y": 0, "z": 20},
            }
        ],
        alerts=[{"label": "Heatstroke", "targets": [65]}],
    )
    state.derived = compute_derived(state)
    safe = find_temperature_safe_cell(state)
    assert safe is not None
    assert safe["x"] == 20 and safe["z"] == 20
    intents = reflex_intents(state)
    goto = next(
        item
        for item in intents
        if item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC
    )
    body = goto.args["body"]
    assert body["job_def"] == "Goto"
    assert body["target_position"] == {"x": 20, "y": 0, "z": 20}
    # Body must be PawnJobRequest-valid (schema).
    PawnJobRequest.model_validate(body)


def test_23_rooms_wrapper_dict_and_bed_only_shelter() -> None:
    """Live ``{\"rooms\": [...]}`` wrapper and bed-only buildings both yield a cell."""
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import find_temperature_safe_cell

    # model_construct: live envelope may land as a dict before observer unwrap.
    wrapped = ColonyState.model_construct(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        rooms={
            "rooms": [
                {
                    "id": 2,
                    "role_label": "bedroom",
                    "temperature": 18.0,
                    "cells_count": 4,
                    "is_doorway": False,
                    "open_roof_count": 0,
                    "contained_beds_ids": [99],
                }
            ]
        },
        buildings=[{"id": 99, "def_name": "Bed", "position": {"x": 8, "z": 9}}],
        derived=SimpleNamespace(temperature_emergency=True, unfinished_critical_construction=0),
    )
    safe_wrapped = find_temperature_safe_cell(wrapped)
    assert safe_wrapped is not None
    assert safe_wrapped["x"] == 8 and safe_wrapped["z"] == 9
    assert safe_wrapped["source"] == "room"
    assert safe_wrapped["mode"] == "heat"

    bed_only = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        rooms=[],
        buildings=[{"id": 50, "def": "SleepingSpot", "position": {"x": 15, "z": 16}}],
    )
    bed_only.derived = compute_derived(bed_only)
    safe = find_temperature_safe_cell(bed_only)
    assert safe is not None
    assert safe["x"] == 15 and safe["z"] == 16 and safe["source"] == "bed"


def test_24_accepted_goto_without_movement_still_temp_no_effect() -> None:
    """B012: ActionResult acceptance alone is not PASS while pawns stay unsafe."""
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [65]}],
        "construction_priorities": {65: 3},
        "unfinished_critical_construction": 0,
    }
    after = dict(before)
    effect = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 65, "position": {"x": 10, "z": 10}}],
        pawns_after=[{"id": 65, "position": {"x": 10, "z": 10}}],
    )
    assert effect["ok"] is False
    assert effect["still_unsafe"] is True
    assert effect["accepted_action_result_alone_not_pass"] is True


def test_25_invalid_room_without_cell_does_not_emit_goto() -> None:
    """B008: doorway / zero-cell rooms must not invent a Goto target."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 5, "z": 5}}],
        rooms=[
            {
                "id": 1,
                "role_label": "none",
                "cells_count": 0,
                "is_doorway": True,
                "contained_beds_ids": [],
            }
        ],
        buildings=[],
    )
    state.derived = compute_derived(state)
    assert not any(item.kind == "goto" for item in reflex_intents(state))


def test_26_artifact_heat_unresolvable_rooms_emits_blocked_not_goto() -> None:
    """Repair-04 Track B: live rooms with cells_count but no bed XY → blocked.

    Artifact 20260923T111509Z: zero Goto; baseline alert Need colonist beds;
    find_temperature_safe_cell returned nothing. Do not invent Goto / loosen thresholds.
    """
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import (
        TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
        find_temperature_safe_cell,
        temperature_safety_diagnosis,
    )

    # Live RIMAPI room DTO shape: indoor cells_count, no cell list, empty beds.
    state = ColonyState(
        game_tick=284332,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[
            {"id": 65, "position": {"x": 10, "z": 10}, "downed": True},
            {"id": 39615, "position": {"x": 12, "z": 12}},
        ],
        rooms=[
            {
                "id": 5,
                "role_label": "none",
                "temperature": HEAT_EMERGENCY_C,
                "cells_count": 4,
                "touches_map_edge": False,
                "is_prison_cell": False,
                "is_doorway": False,
                "open_roof_count": 0,
                "contained_beds_ids": [],
            }
        ],
        buildings=[],
        alerts=[{"label": "Need colonist beds", "targets": []}],
    )
    state.derived = compute_derived(state)
    assert state.derived.temperature_emergency
    assert find_temperature_safe_cell(state) is None
    diag = temperature_safety_diagnosis(state)
    assert diag["candidate_count"] == 0
    assert diag["unresolvable_indoor_rooms"] == 1
    assert diag["blocked_reason"] == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    assert not any(item.kind == "goto" for item in reflex_intents(state))

    snap = temperature_snapshot(state)
    assert snap["temperature_safety_blocked"] == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    assert snap["candidate_count"] == 0
    controller: dict = {}
    assert (
        note_temperature_safety_blocked(controller, snap)
        == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    )
    assert controller["temperature_safety_blocked"] == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    assert controller.get("temperature_production_response") is not True
    assert controller.get("temperature_safety_goto_accepted") is False


def test_27_live_def_field_bed_and_building_bed_type_emit_goto() -> None:
    """Shelter read: live buildings use ``def`` / ``type=Building_Bed``, not only def_name."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC, find_temperature_safe_cell

    via_def = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 39615, "position": {"x": 1, "z": 1}}],
        rooms=[
            {
                "id": 61,
                "role_label": "bedroom",
                "temperature": 22.0,
                "cells_count": 6,
                "is_doorway": False,
                "open_roof_count": 0,
                "contained_beds_ids": [8408],
            }
        ],
        buildings=[{"id": 8408, "def": "Bed", "position": {"x": 20, "y": 0, "z": 20}}],
    )
    via_def.derived = compute_derived(via_def)
    safe = find_temperature_safe_cell(via_def)
    assert safe is not None and safe["x"] == 20 and safe["z"] == 20
    assert any(
        item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC
        for item in reflex_intents(via_def)
    )

    via_type = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        rooms=[],
        buildings=[
            {
                "id": 99,
                "type": "Building_Bed",
                "label": "double bed",
                "position": [15, 0, 16],
            }
        ],
    )
    via_type.derived = compute_derived(via_type)
    safe_type = find_temperature_safe_cell(via_type)
    assert safe_type is not None
    assert safe_type["x"] == 15 and safe_type["z"] == 16
    assert safe_type["source"] == "bed"


def test_28_thresholds_unchanged_for_heat_emergency() -> None:
    """Repair-04: do not loosen HEAT_EMERGENCY_MIN / HEAT_SAFE_MAX."""
    from rimplayer.temperature_safety import HEAT_EMERGENCY_MIN_C, HEAT_SAFE_MAX_C

    assert HEAT_EMERGENCY_MIN_C == 50.0
    assert HEAT_SAFE_MAX_C == 32.0
    assert temperature_emergency_from_c(49.9) is False
    assert temperature_emergency_from_c(50.0) is True


def test_29_artifact_blocked_class_not_temp_no_response() -> None:
    """C001–C004: immutable pack artifact is TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION."""
    from rimplayer.temperature_safety import TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION

    report = (
        ROOT.parents[1]
        / "artifacts"
        / "scenarios"
        / "20260923T121015Z"
        / "survival-pack"
        / "temperature"
        / "REPORT.md"
    ).read_text(encoding="utf-8")
    assert TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION in report
    assert "TEMP_NO_RESPONSE" not in report.split("reason:")[1].splitlines()[0]


def test_30_no_safe_location_red_no_fake_goto() -> None:
    """C005: dangerous pawn, no safer cell → blocked, no Goto invent."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import (
        TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
        temperature_safety_blocked_reason,
    )

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 211, "position": {"x": 5, "z": 5}}],
        rooms=[
            {
                "id": 1,
                "cells_count": 4,
                "is_doorway": False,
                "temperature": HEAT_EMERGENCY_C,
                "contained_beds_ids": [],
            }
        ],
        buildings=[],
        alerts=[{"label": "Heatstroke", "targets": [211]}],
    )
    state.derived = compute_derived(state)
    assert temperature_safety_blocked_reason(state) == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    assert not any(item.kind == "goto" for item in reflex_intents(state))


def test_31_safe_fixture_path_selects_goto() -> None:
    """C006/C011/C015/C018/C019: known reachable safer cell → seek_temperature_safety Goto."""
    from rimplayer.models import PawnJobRequest
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC, find_temperature_safe_cell

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 7, "position": {"x": 1, "z": 1}}],
        rooms=[],
        buildings=[
            {
                "id": 9001,
                "def": "Bed",
                "position": {"x": 40, "y": 0, "z": 41},
                "reachable": True,
            }
        ],
        alerts=[{"label": "Heatstroke", "targets": [7]}],
    )
    state.derived = compute_derived(state)
    safe = find_temperature_safe_cell(state)
    assert safe is not None and safe["x"] == 40 and safe["z"] == 41
    goto = next(
        item
        for item in reflex_intents(state)
        if item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC
    )
    body = goto.args["body"]
    assert body == {
        "pawn_id": 7,
        "job_def": "Goto",
        "target_position": {"x": 40, "y": 0, "z": 41},
    }
    PawnJobRequest.model_validate(body)


def test_32_same_and_worse_temperature_targets_rejected() -> None:
    """C012/C013: same-temp and hotter indoor cells are not safety targets."""
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import find_temperature_safe_cell

    same = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": HEAT_EMERGENCY_C,
                "cells": [{"x": 10, "z": 10}],
            }
        ],
        buildings=[],
    )
    same.derived = compute_derived(same)
    assert find_temperature_safe_cell(same) is None

    worse = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": HEAT_EMERGENCY_C + 5.0,
                "cells": [{"x": 11, "z": 11}],
            }
        ],
        buildings=[],
    )
    worse.derived = compute_derived(worse)
    assert find_temperature_safe_cell(worse) is None


def test_33_unreachable_safer_rejected_reachable_accepted() -> None:
    """C014/C015: explicit reachable=false drops cooler cell; true keeps it."""
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import find_temperature_safe_cell

    blocked = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 20.0,
                "cells": [{"x": 50, "z": 50}],
                "reachable": False,
            }
        ],
        buildings=[],
    )
    blocked.derived = compute_derived(blocked)
    assert find_temperature_safe_cell(blocked) is None

    ok = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 20.0,
                "cells": [{"x": 50, "z": 50}],
                "reachable": True,
            }
        ],
        buildings=[],
    )
    ok.derived = compute_derived(ok)
    safe = find_temperature_safe_cell(ok)
    assert safe is not None and safe["x"] == 50 and safe["z"] == 50


def test_34_closest_safe_is_deterministic() -> None:
    """C016/C017: equal comfort → closer cell wins; order stable."""
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import find_temperature_safe_cell

    state = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 22.0,
                "cells": [{"x": 30, "z": 0}],
            },
            {
                "is_outdoors": False,
                "temperature": 22.0,
                "cells": [{"x": 10, "z": 0}],
            },
        ],
        buildings=[],
    )
    state.derived = compute_derived(state)
    first = find_temperature_safe_cell(state)
    second = find_temperature_safe_cell(state)
    assert first is not None and first["x"] == 10 and first["z"] == 0
    assert first == second


def test_35_combat_medical_ownership_defers_temperature_goto() -> None:
    """C021/C022: higher lethal ownership visibly DEFERRs temperature Goto."""
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.intents import intent
    from rimplayer.models import ActionClass, ActionResult, Priority
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC, temperature_safety_intents

    state = ColonyState(
        game_tick=500,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 9, "position": {"x": 1, "z": 1}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 18.0,
                "cells": [{"x": 8, "z": 8}],
            }
        ],
        alerts=[{"label": "Heatstroke", "targets": [9]}],
    )
    state.derived = compute_derived(state)
    goto = temperature_safety_intents(state)[0]
    assert goto.semantic == TEMP_SAFETY_SEMANTIC

    arbiter = IntentArbiter()
    combat = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 9, "is_drafted": True}},
        created_game_tick=400,
        target_pawn_ids=[9],
        claim_ownership=True,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="combat-own-9",
    )
    arbiter.mark_submitted(combat, 400)
    assert arbiter.decide(goto, 500) is ActionResult.DEFERRED

    medical = intent(
        source="medical",
        priority=Priority.P3_MEDICAL,
        kind="tend",
        semantic="tend_colonist",
        args={"body": {"pawn_id": 9}},
        created_game_tick=450,
        target_pawn_ids=[9],
        claim_ownership=True,
        action_class=ActionClass.JOB,
        idempotency_key="med-own-9",
    )
    arbiter2 = IntentArbiter()
    arbiter2.mark_submitted(medical, 450)
    assert arbiter2.decide(goto, 500) is ActionResult.DEFERRED


def test_36_effect_requires_movement_toward_safe_cell() -> None:
    """C023/C024: stationary accepted Goto is not effect PASS; movement is."""
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [1]}],
        "safe_cell": {"x": 20, "z": 20},
        "construction_priorities": {},
        "unfinished_critical_construction": 0,
    }
    after = dict(before)
    stationary = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1, "position": {"x": 10, "z": 10}}],
        pawns_after=[{"id": 1, "position": {"x": 10, "z": 10}}],
        safe_cell={"x": 20, "z": 20},
    )
    assert stationary["ok"] is False
    assert stationary["stationary_goto_not_pass"] is True

    moved = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1, "position": {"x": 10, "z": 10}}],
        pawns_after=[{"id": 1, "position": {"x": 15, "z": 10}}],
        safe_cell={"x": 20, "z": 20},
    )
    assert moved["ok"] is True
    assert "moved_toward_safe_cell" in moved["reasons"]


def test_37_arrived_safe_cell_does_not_ping_pong_goto() -> None:
    """C025: pawn already at safe cell → no Goto reissue (no hysteresis needed)."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=100,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 20, "z": 20}}],
        rooms=[
            {
                "is_outdoors": False,
                "temperature": 22.0,
                "cells": [{"x": 20, "z": 20}],
            }
        ],
        alerts=[{"label": "Heatstroke", "targets": [1]}],
    )
    state.derived = compute_derived(state)
    assert not any(item.kind == "goto" for item in reflex_intents(state))


def test_38_shelter_fixture_dto_and_contract() -> None:
    """C008: qualification shelter fixture DTOs exist; ActionExecutor forbidden."""
    from rimplayer.authorization import FORBIDDEN_ROUTES
    from rimplayer.qualification.scenarios.temperature_contract import temperature_contract_artifact
    from rimplayer.qualification.scenarios.temperature_dto import (
        CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
        CreateTemperatureShelterFixtureRequest,
        DestroyTemperatureShelterFixtureRequest,
    )
    from rimplayer.qualification.scenarios.temperature_helpers import (
        shelter_fixture_ids_from_payload,
    )

    create = CreateTemperatureShelterFixtureRequest.model_validate({"map_id": 0})
    assert create.to_rimapi_body() == {"map_id": 0}
    destroy = DestroyTemperatureShelterFixtureRequest.model_validate(
        {"map_id": 0, "bed_building_id": 42}
    )
    assert destroy.to_rimapi_body()["bed_building_id"] == 42
    assert (
        "POST",
        CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
    ) in FORBIDDEN_ROUTES
    artifact = temperature_contract_artifact()
    assert artifact["safe_shelter_fixture"]["action_executor"] is False
    assert artifact["subcases"]["heat_safe_fixture"]["safe_fixture"] is True
    assert artifact["subcases"]["heat_blocked"]["safe_fixture"] is False
    ids = shelter_fixture_ids_from_payload(
        {
            "bed_building_id": 9,
            "safe_x": 12,
            "safe_z": 13,
            "reachable": True,
            "room_temperature_c": 21.0,
        }
    )
    assert ids["safe_x"] == 12 and ids["safe_z"] == 13 and ids["reachable"] is True


def test_39_seek_temperature_safety_authorized() -> None:
    """C020: seek_temperature_safety passes ActionExecutor authorization schema."""
    from rimplayer.authorization import authorize
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC

    body = {
        "pawn_id": 1,
        "job_def": "Goto",
        "target_position": {"x": 2, "y": 0, "z": 3},
    }
    authorize(
        "POST",
        "/api/v1/pawn/job",
        semantic=TEMP_SAFETY_SEMANTIC,
        body=body,
    )


def test_40_outdoor_same_temp_bed_rejected_cooler_room_accepted() -> None:
    """Bare outdoor bed sharing outdoor °C is rejected; cooler room bed is Goto target."""
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.temperature_safety import (
        find_temperature_safe_cell,
        temperature_safety_blocked_reason,
        temperature_safety_intents,
    )

    outdoor_hot = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        weather={"temperature": 55.0},
        rooms=[
            {
                "id": 9,
                "cells_count": 4,
                "open_roof_count": 4,
                "temperature": 55.0,
                "contained_beds_ids": [99],
            }
        ],
        buildings=[{"id": 99, "def": "Bed", "position": {"x": 8, "z": 9}}],
        alerts=[{"label": "Heatstroke", "targets": [1]}],
    )
    outdoor_hot.derived = compute_derived(outdoor_hot)
    assert find_temperature_safe_cell(outdoor_hot) is None
    assert temperature_safety_blocked_reason(outdoor_hot) == "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION"

    cooler = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        weather={"temperature": 55.0},
        rooms=[
            {
                "id": 3,
                "role_label": "bedroom",
                "cells_count": 9,
                "open_roof_count": 0,
                "temperature": 19.0,
                "contained_beds_ids": [42],
            }
        ],
        buildings=[],
        things=[{"thing_id": 42, "def_name": "Bed", "position": {"x": 20, "y": 0, "z": 21}}],
        alerts=[{"label": "Heatstroke", "targets": [1]}],
    )
    cooler.derived = compute_derived(cooler)
    safe = find_temperature_safe_cell(cooler)
    assert safe is not None
    assert safe["x"] == 20 and safe["z"] == 21
    gotos = [i for i in temperature_safety_intents(cooler) if i.semantic == "seek_temperature_safety"]
    assert gotos
    assert gotos[0].args["body"]["target_position"] == {"x": 20, "y": 0, "z": 21}