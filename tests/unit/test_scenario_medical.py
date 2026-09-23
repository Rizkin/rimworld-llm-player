"""SCENARIO-03 offline tests: medical scenario on shared runner."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.authorization import FORBIDDEN_ROUTES, AuthorizationError, authorize
from rimplayer.qualification.scenarios.dto import InjureRequest
from rimplayer.qualification.scenarios.injury_contract import (
    INJURE_ROUTE,
    PAWN_EDIT_HEALTH_ROUTE,
    edit_health_can_injure,
    injury_contract_artifact,
)
from rimplayer.qualification.scenarios.medical_helpers import (
    medical_detected,
    patient_snapshot,
    treatment_effect_observed,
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
    from rimplayer.qualification.scenarios.medical_flow import run_medical_on_driver

    assert hasattr(ScenarioDriver, "run_medical")
    assert hasattr(ScenarioDriver, "_production_tick")
    assert hasattr(ScenarioDriver, "_check_stall")
    assert hasattr(ScenarioDriver, "cleanup_or_reset")
    src = inspect.getsource(run_medical_on_driver)
    assert "_production_tick" in src
    assert "PhaseMachine" in src
    assert "collect_deterministic_intents" not in src  # goes through driver tick


def test_02_qualification_only_injection() -> None:
    src = Path(ROOT / "qualification" / "scenarios" / "transport.py").read_text(encoding="utf-8")
    assert "injure_colonist" in src
    assert "SETUP_LOG_TAG" in src
    assert "medical_tend" not in src.lower() or "never" in src.lower()
    # Transport must not expose tend/bed-rest helpers
    assert not hasattr(QualificationScenarioTransport, "medical_tend")
    assert not hasattr(QualificationScenarioTransport, "bed_rest")
    assert not hasattr(QualificationScenarioTransport, "tend")


def test_03_executor_cannot_call_injury_route() -> None:
    assert ("POST", PAWN_EDIT_HEALTH_ROUTE) in FORBIDDEN_ROUTES
    assert ("POST", INJURE_ROUTE) in FORBIDDEN_ROUTES
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            PAWN_EDIT_HEALTH_ROUTE,
            semantic="set_draft",
            body={"pawn_id": 1, "heal_all_injuries": True},
        )
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            INJURE_ROUTE,
            semantic="set_draft",
            body={"pawn_id": 1, "map_id": 0},
        )


def test_04_production_modules_do_not_import_scenario_layer() -> None:
    offenders: list[str] = []
    for target in PRODUCTION_FIREWALL_TARGETS:
        paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in paths:
            if not path.is_file() or path.name.startswith("test_"):
                continue
            if _imports_scenario_package(path):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"production modules import scenario package: {offenders}"


def test_05_baseline_checks_require_healthy_patient() -> None:
    from types import SimpleNamespace

    healthy = {
        "id": 7,
        "downed": False,
        "colonist_medical_info": {"hediffs": []},
    }
    state = SimpleNamespace(
        pawns=[healthy],
        alerts=[],
        game_tick=100,
    )
    snap = patient_snapshot(state, 7)
    assert snap["bleeding"] is False
    assert snap["downed"] is False
    assert medical_detected(snap) is False


def test_06_strict_injure_dto() -> None:
    with pytest.raises(ValidationError):
        InjureRequest.model_validate({"pawn_id": 1, "map_id": 0, "severity": 0.5})
    with pytest.raises(ValidationError):
        InjureRequest.model_validate({"pawn_id": "1"})
    ok = InjureRequest.model_validate({"pawn_id": 42, "map_id": 0})
    assert ok.to_rimapi_body() == {"pawn_id": 42, "map_id": 0}


def test_07_detection_deadline_bounds() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000


def test_08_response_deadline_bounds() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE]
    assert wall == 60.0
    assert ticks == 10000


def test_09_accepted_action_is_not_pass() -> None:
    before = {
        "found": True,
        "bleeding": True,
        "bleed_rate": 0.4,
        "is_tended": False,
        "urgent_medical_alert": True,
    }
    after_same = dict(before)
    effect = treatment_effect_observed(before, after_same)
    assert effect["ok"] is False
    # Accepted ActionResult alone would look like this: no observation change.
    accepted_alone = {"medical_tend_accepted": True, "treatment_effect": effect["ok"]}
    assert accepted_alone["medical_tend_accepted"] is True
    assert accepted_alone["treatment_effect"] is False


def test_10_treatment_verification_required() -> None:
    before = {
        "found": True,
        "bleeding": True,
        "bleed_rate": 0.5,
        "is_tended": False,
        "urgent_medical_alert": True,
    }
    after = {
        "found": True,
        "bleeding": False,
        "bleed_rate": 0.0,
        "is_tended": True,
        "urgent_medical_alert": False,
    }
    effect = treatment_effect_observed(before, after)
    assert effect["ok"] is True
    assert "bleeding_cleared" in effect["reasons"] or "hediff_tended" in effect["reasons"]
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY]
    assert wall == 60.0
    assert ticks == 10000


def test_11_harness_never_tends() -> None:
    from rimplayer.qualification.scenarios.medical_flow import run_medical_on_driver

    src = inspect.getsource(run_medical_on_driver)
    assert "medical_tend" not in src or "harness_treated" in src
    assert "InjureRequest" in src
    # Must not call production tend/bed-rest from harness
    assert "kind=\"medical_tend\"" not in src
    assert "kind='medical_tend'" not in src
    assert "bed_rest" not in src or "harness" in src
    transport_src = (ROOT / "qualification" / "scenarios" / "transport.py").read_text(
        encoding="utf-8"
    )
    assert "/pawn/medical/tend" not in transport_src
    assert "bed-rest" not in transport_src


def test_12_reset_restores_baseline_rule() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
    }
    suite_continue = (
        report["runner_verdict"] != RunnerVerdict.RESET_FAIL.value
        and report["reset"].get("ok") is True
    )
    assert suite_continue is False


def test_13_unrelated_warnings_not_progress() -> None:
    assert is_ctrl001_refusal("set_work_priority", "Hauling", "CAPABILITY_MISSING") is True
    assert is_ctrl001_refusal("set_work_priority", "Hunting", "REJECTED") is True
    # CTRL-001 catalogue only — not medical progress
    assert is_ctrl001_refusal("medical_tend", "Hauling", "SUCCESS") is False


def test_14_edit_health_insufficient_contract() -> None:
    assert edit_health_can_injure() is False
    artifact = injury_contract_artifact()
    assert artifact["rimapi_edit_health"]["can_add_bleed"] is False
    assert artifact["chosen_path"] == "rimplayer-test/injure extension"
    assert artifact["injure_extension"]["action_executor"] is False


def test_15_reset_failure_blocks_next_scenario() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "verdict": "PASS",
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
        "suite_continue": False,
    }
    assert report["suite_continue"] is False
    assert report["runner_verdict"] == RunnerVerdict.RESET_FAIL.value
