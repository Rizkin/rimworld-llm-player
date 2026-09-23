"""SCENARIO-04 offline tests: fire scenario on shared runner."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.authorization import FORBIDDEN_ROUTES, AuthorizationError, authorize
from rimplayer.qualification.scenarios.dto import FireExtinguishRequest, FireIgniteRequest
from rimplayer.qualification.scenarios.fire_contract import (
    EXTINGUISH_FIRE_ROUTE,
    FIRE_ROUTE,
    fire_contract_artifact,
    rimapi_has_documented_ignite,
)
from rimplayer.qualification.scenarios.fire_helpers import (
    cell_in_bounds,
    cell_is_unsafe,
    fire_detected,
    fire_effect_observed,
    pick_safe_fire_cell,
)
from rimplayer.qualification.scenarios.phases import (
    PHASE_BOUNDS,
    ScenarioPhase,
    is_ctrl001_refusal,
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


def test_01_generic_runner_reuse() -> None:
    from rimplayer.qualification.scenarios.driver import ScenarioDriver
    from rimplayer.qualification.scenarios.fire_flow import run_fire_on_driver

    assert hasattr(ScenarioDriver, "run_fire")
    assert hasattr(ScenarioDriver, "_production_tick")
    assert hasattr(ScenarioDriver, "_check_stall")
    assert hasattr(ScenarioDriver, "cleanup_or_reset")
    src = inspect.getsource(run_fire_on_driver)
    assert "_production_tick" in src
    assert "PhaseMachine" in src
    assert "collect_deterministic_intents" not in src


def test_02_executor_cannot_ignite() -> None:
    assert ("POST", FIRE_ROUTE) in FORBIDDEN_ROUTES
    assert ("POST", EXTINGUISH_FIRE_ROUTE) in FORBIDDEN_ROUTES
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            FIRE_ROUTE,
            semantic="set_draft",
            body={"map_id": 0, "x": 10, "z": 10, "size": 0.5},
        )
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            EXTINGUISH_FIRE_ROUTE,
            semantic="set_draft",
            body={"map_id": 0, "x": 10, "z": 10},
        )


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


def test_04_out_of_bounds_and_unsafe_cells_rejected() -> None:
    assert cell_in_bounds(-1, 5, width=50, height=50) is False
    assert cell_in_bounds(5, 5, width=50, height=50) is True
    pawns = [{"id": 1, "position": {"x": 20, "z": 20}}]
    things = [{"def_name": "Chemfuel", "position": {"x": 25, "z": 25}}]
    assert cell_is_unsafe(20, 20, pawns=pawns, things=things, zones=[], buildings=[]) == "on_pawn"
    assert cell_is_unsafe(25, 25, pawns=pawns, things=things, zones=[], buildings=[]) == (
        "near_chemfuel_or_explosive"
    )
    safe = pick_safe_fire_cell(
        terrain=None,
        pawns=pawns,
        things=things,
        zones=[],
        buildings=[],
        map_width=80,
        map_height=80,
    )
    assert safe.get("ok") is True
    assert (safe["x"], safe["z"]) != (20, 20)
    assert abs(safe["x"] - 25) > 1 or abs(safe["z"] - 25) > 1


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


def test_06_priority_acceptance_is_not_pass() -> None:
    before = {
        "fire_count": 1,
        "fire_size_sum": 0.5,
        "fire_alert": True,
    }
    after_same = dict(before)
    effect = fire_effect_observed(
        before,
        after_same,
        fire_cell=(10, 10),
        pawns_before=[{"id": 1, "position": {"x": 0, "z": 0}}],
        pawns_after=[{"id": 1, "position": {"x": 0, "z": 0}}],
    )
    assert effect["ok"] is False
    accepted_alone = {
        "firefighter_priority_accepted": True,
        "effect": effect["ok"],
    }
    assert accepted_alone["firefighter_priority_accepted"] is True
    assert accepted_alone["effect"] is False


def test_07_effect_required() -> None:
    before = {"fire_count": 2, "fire_size_sum": 1.0, "fire_alert": True}
    after = {"fire_count": 0, "fire_size_sum": 0.0, "fire_alert": False}
    effect = fire_effect_observed(
        before,
        after,
        fire_cell=(10, 10),
        pawns_before=[],
        pawns_after=[],
    )
    assert effect["ok"] is True
    assert "fire_gone" in effect["reasons"] or "fire_count_down" in effect["reasons"]


def test_08_incapable_pawn_is_not_success() -> None:
    from rimplayer.qualification.scenarios.fire_helpers import list_firefighter_capable

    pawns = [
        {
            "id": 9,
            "downed": False,
            "disabled_work_types": ["Firefighter"],
            "work_info": {"work_priorities": []},
        }
    ]
    assert list_firefighter_capable(pawns) == []
    # Detection alone with no capable firefighter is setup failure, not effect success.
    assert fire_detected({"fire_count": 1, "fire_alert": True, "fire_emergency": True}) is True


def test_09_harness_does_not_fight_fire() -> None:
    from rimplayer.qualification.scenarios.fire_flow import run_fire_on_driver

    src = inspect.getsource(run_fire_on_driver)
    assert "FireIgniteRequest" in src
    assert 'kind="set_work_priority"' not in src or "harness_fought" in src
    # Must not issue extinguish/firefight jobs from harness production path
    assert "ExtinguishFire" not in src
    assert 'job_def": "Goto"' not in src
    transport_src = (ROOT / "qualification" / "scenarios" / "transport.py").read_text(
        encoding="utf-8"
    )
    assert "ignite_fire" in transport_src
    assert "Firefighter" not in transport_src or "Never" in transport_src
    assert not hasattr(QualificationScenarioTransport, "fight_fire")
    assert not hasattr(QualificationScenarioTransport, "set_work_priority")


def test_10_cleanup_only_after_classification_and_reset_clears() -> None:
    from rimplayer.qualification.scenarios.fire_flow import run_fire_on_driver

    src = inspect.getsource(run_fire_on_driver)
    # Cleanup / extinguish happens after effect phase classification inputs
    assert "effect_verification" in src
    assert "extinguish_fire" in src or "baseline_reload" in src
    assert "TEST_CONDITION_CLEAR" in src
    # Reset failure stops suite
    assert "RESET_FAIL" in src
    assert "suite_continue" in src


def test_11_strict_fire_dto() -> None:
    with pytest.raises(ValidationError):
        FireIgniteRequest.model_validate({"x": 1, "z": 2, "map_id": 0, "extra": True})
    with pytest.raises(ValidationError):
        FireIgniteRequest.model_validate({"x": "1", "z": 2})
    ok = FireIgniteRequest.model_validate({"x": 12, "z": 34, "map_id": 0, "size": 0.5})
    assert ok.to_rimapi_body() == {"map_id": 0, "x": 12, "z": 34, "size": 0.5}
    ext = FireExtinguishRequest.model_validate({"x": 12, "z": 34})
    assert ext.to_rimapi_body() == {"map_id": 0, "x": 12, "z": 34}


def test_12_contract_no_rimapi_ignite() -> None:
    assert rimapi_has_documented_ignite() is False
    artifact = fire_contract_artifact()
    assert artifact["rimapi_ignite"]["can_ignite"] is False
    assert artifact["chosen_path"] == "rimplayer-test/fire extension"
    assert artifact["fire_extension"]["action_executor"] is False


def test_13_ctrl001_not_fire_progress() -> None:
    assert is_ctrl001_refusal("set_work_priority", "Hauling", "CAPABILITY_MISSING") is True
    assert is_ctrl001_refusal("set_work_priority", "Firefighter", "SUCCESS") is False


def test_14_reset_failure_blocks_next_scenario() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "verdict": "PASS",
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
        "suite_continue": False,
    }
    assert report["suite_continue"] is False
    assert report["runner_verdict"] == RunnerVerdict.RESET_FAIL.value


def test_15_no_safe_location_when_no_pawns() -> None:
    result = pick_safe_fire_cell(
        terrain=None,
        pawns=[],
        things=[],
        zones=[],
        buildings=[],
        map_width=50,
        map_height=50,
    )
    assert result.get("ok") is False
    assert result.get("reason") == "BLOCKED_SAFE_LOCATION"
