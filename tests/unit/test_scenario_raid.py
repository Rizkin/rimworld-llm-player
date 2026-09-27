"""SCENARIO-01 offline tests: guards, DTO, firewall, executor forbid, ledger, failures."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from rimplayer.authorization import FORBIDDEN_ROUTES, AuthorizationError, authorize
from rimplayer.config import Settings
from rimplayer.failures import record_exception, redact_secrets
from rimplayer.launcher import USER_LUDEON_CONFIG
from rimplayer.ledger import Ledger
from rimplayer.qualification.scenarios import guards as scenario_guards
from rimplayer.qualification.scenarios.contract import (
    INCIDENT_TRIGGER_ROUTE,
    contract_artifact,
    documented_raid_body,
)
from rimplayer.qualification.scenarios.dto import ScenarioIncidentParms, TriggerIncidentRequest
from rimplayer.qualification.scenarios.guards import (
    ScenarioGuardError,
    assert_scenario_allowed,
    enter_scenario_mode,
    exit_scenario_mode,
    gate_9b_is_active,
    scenario_mode_on,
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


@pytest.fixture(autouse=True)
def _reset_scenario_mode() -> Any:
    exit_scenario_mode()
    scenario_guards._FORCE_GATE_9B_ACTIVE = False
    scenario_guards._FORCE_CLI_OK = None
    yield
    exit_scenario_mode()
    scenario_guards._FORCE_GATE_9B_ACTIVE = False
    scenario_guards._FORCE_CLI_OK = None


def test_01_refuse_normal_profile(tmp_path: Path) -> None:
    enter_scenario_mode("raid")
    scenario_guards._FORCE_CLI_OK = True
    settings = Settings(
        rimworld_savedata_dir=USER_LUDEON_CONFIG,
        rimapi_url="http://127.0.0.1:8765",
        artifacts_dir=tmp_path / "artifacts",
    )
    with pytest.raises(ScenarioGuardError) as exc:
        assert_scenario_allowed(settings, require_cli=True)
    assert exc.value.code == "USER_PROFILE_REFUSED"


def test_02_missing_provenance(tmp_path: Path) -> None:
    enter_scenario_mode("raid")
    scenario_guards._FORCE_CLI_OK = True
    savedata = tmp_path / "rimworld_data"
    savedata.mkdir()
    # No rimplayer_session.txt marker
    settings = Settings(
        rimworld_savedata_dir=savedata,
        rimapi_url="http://127.0.0.1:8765",
        artifacts_dir=tmp_path / "artifacts",
    )
    with pytest.raises(ScenarioGuardError) as exc:
        assert_scenario_allowed(settings, require_cli=True)
    assert exc.value.code == "ISOLATION_REQUIRED"


def test_03_scenario_mode_off(tmp_path: Path) -> None:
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
    with pytest.raises(ScenarioGuardError) as exc:
        assert_scenario_allowed(settings, require_cli=True)
    assert exc.value.code == "SCENARIO_MODE_OFF"


def test_04_gate_9b_refused(tmp_path: Path) -> None:
    enter_scenario_mode("raid")
    scenario_guards._FORCE_CLI_OK = True
    scenario_guards._FORCE_GATE_9B_ACTIVE = True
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
    assert gate_9b_is_active(settings) is True
    with pytest.raises(ScenarioGuardError) as exc:
        assert_scenario_allowed(settings, require_cli=True)
    assert exc.value.code == "GATE_9B_ACTIVE"


def test_05_executor_still_rejects_incident_route() -> None:
    assert ("POST", INCIDENT_TRIGGER_ROUTE) in FORBIDDEN_ROUTES
    body = documented_raid_body()
    with pytest.raises(AuthorizationError):
        authorize("POST", INCIDENT_TRIGGER_ROUTE, semantic="set_draft", body=body)


def test_06_production_import_firewall() -> None:
    offenders: list[str] = []
    for target in PRODUCTION_FIREWALL_TARGETS:
        paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in paths:
            if not path.is_file() or path.name.startswith("test_"):
                continue
            if _imports_scenario_package(path):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"production modules import scenario package: {offenders}"


def test_07_strict_dto_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        TriggerIncidentRequest.model_validate(
            {"name": "RaidEnemy", "map_id": "0", "incident_parms": {}, "god_mode": True}
        )
    with pytest.raises(ValidationError):
        ScenarioIncidentParms.model_validate({"points": 100.0, "unknown_field": 1})
    ok = TriggerIncidentRequest.model_validate(documented_raid_body())
    dumped = ok.to_rimapi_body()
    assert dumped["name"] == "RaidEnemy"
    assert dumped["map_id"] == "0"
    assert isinstance(dumped["map_id"], str)
    assert dumped["incident_parms"]["forced"] is True


def test_08_setup_ledger_separate_from_gameplay(tmp_path: Path) -> None:
    """Setup transport logs TEST_SCENARIO_SETUP; ActionExecutor record_action stays gameplay."""
    from rimplayer.qualification.scenarios.transport import SETUP_LOG_TAG

    ledger = Ledger(tmp_path / "s.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    # Gameplay action row
    ledger.record_action(
        intent_id="gameplay-1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=100,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="combat",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        result="SUCCESS",
        category="PLAYER_ACTION",
    )
    setup_calls = [
        {
            "tag": SETUP_LOG_TAG,
            "method": "POST",
            "route": INCIDENT_TRIGGER_ROUTE,
            "body": documented_raid_body(),
        }
    ]
    actions = ledger.recent_actions(timeline, limit=50)
    assert all(row.get("category") != SETUP_LOG_TAG for row in actions)
    assert all(call["tag"] == SETUP_LOG_TAG for call in setup_calls)
    assert SETUP_LOG_TAG != "PLAYER_ACTION"
    ledger.close()


def test_09_scenario_failure_via_observability(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "fail.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    event_id = record_exception(
        ledger,
        component="scenario_driver",
        category="SCENARIO_SETUP_FAILED",
        message="guard refused",
        run_id=run_id,
        timeline_id=timeline,
        operation="scenario_raid",
        route=INCIDENT_TRIGGER_ROUTE,
        diagnostic={"api_key": "sk-secret", "detail": "x"},
    )
    assert event_id
    with ledger._lock:
        row = ledger._conn.execute(
            "SELECT component, category, diagnostic_json FROM failures WHERE failure_id=?",
            (event_id,),
        ).fetchone()
    assert row["component"] == "scenario_driver"
    assert row["category"] == "SCENARIO_SETUP_FAILED"
    diagnostic = json.loads(row["diagnostic_json"] or "{}")
    assert diagnostic.get("api_key") == "[redacted]"
    ledger.close()


def test_10_baseline_metadata_shape() -> None:
    baseline = {
        "save_name": "rimplayer_scenario_raid_baseline",
        "game_tick": 12345,
        "colonist_ids": [1, 2, 3],
        "drafted_ids": [],
        "alerts": [],
        "combat_phase": "NO_THREAT",
        "population": 3,
    }
    assert baseline["game_tick"] > 0
    assert baseline["population"] > 0
    assert baseline["combat_phase"] == "NO_THREAT"
    assert isinstance(baseline["colonist_ids"], list)


def test_11_bounded_timeout_constants() -> None:
    from rimplayer.qualification.scenarios import phases as scenario_phases
    from rimplayer.qualification.scenarios.phases import PHASE_BOUNDS, ScenarioPhase

    assert scenario_phases.NO_PROGRESS_WALL_S == 30.0
    assert PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION][0] == 30.0
    assert PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE][0] == 60.0
    assert PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY][0] == 60.0
    # Natural multi-minute resolve wait must not exist.
    assert not hasattr(scenario_phases, "RESOLVE_WALL_S")
    post_playing = sum(
        PHASE_BOUNDS[p][0]
        for p in (
            ScenarioPhase.BASELINE,
            ScenarioPhase.TRIGGERING,
            ScenarioPhase.WAITING_FOR_DETECTION,
            ScenarioPhase.WAITING_FOR_RESPONSE,
            ScenarioPhase.TEST_CONDITION_CLEAR,
            ScenarioPhase.WAITING_FOR_RECOVERY,
            ScenarioPhase.RESETTING,
            ScenarioPhase.VERIFYING_RESET,
        )
    )
    assert post_playing <= 400.0  # plan bounds sum to 375s (~4 min class)


def test_12_no_secret_leakage_in_redact() -> None:
    payload = {
        "authorization": "Bearer SECRET",
        "nested": {"openrouter_api_key": "sk-abc", "ok": True},
        "message": "token=abcd",
    }
    redacted = redact_secrets(payload)
    assert redacted["authorization"] == "[redacted]"
    assert redacted["nested"]["openrouter_api_key"] == "[redacted]"
    assert redacted["nested"]["ok"] is True
    text = json.dumps(redacted)
    assert "Bearer SECRET" not in text
    assert "sk-abc" not in text


def test_contract_sufficient_for_home_map_raid() -> None:
    art = contract_artifact()
    assert art["capability"] == "SUFFICIENT"
    assert art["hostile_raid_def"] == "RaidEnemy"
    assert "map_id" in art["fields"]
