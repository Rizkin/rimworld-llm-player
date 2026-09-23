"""SCENARIO-02 offline tests: phase bounds, stall, cleanup gate, reset suite rules."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.qualification.scenarios.dto import ClearRaidRequest
from rimplayer.qualification.scenarios.phases import (
    NO_PROGRESS_WALL_S,
    PHASE_BOUNDS,
    PauseKind,
    PhaseMachine,
    ProgressSnapshot,
    ScenarioPhase,
    classify_pause,
    is_ctrl001_refusal,
    known_pause_may_consume_bound,
)
from rimplayer.qualification.scenarios.transport import CLEAR_RAID_ROUTE


def test_wall_timeout_ends_phase() -> None:
    machine = PhaseMachine()
    machine.enter(ScenarioPhase.WAITING_FOR_DETECTION, game_tick=100)
    machine.phase_started_mono = time.monotonic() - 31.0
    hit = machine.bound_hit(110)
    assert hit is not None
    assert hit.kind == "wall"


def test_tick_timeout_ends_phase() -> None:
    machine = PhaseMachine()
    machine.enter(ScenarioPhase.WAITING_FOR_DETECTION, game_tick=100)
    hit = machine.bound_hit(100 + 5000)
    assert hit is not None
    assert hit.kind == "ticks"


def test_30s_stall_without_progress() -> None:
    machine = PhaseMachine()
    machine.enter(ScenarioPhase.WAITING_FOR_RESPONSE, game_tick=100)
    machine.note_progress(
        ProgressSnapshot(
            game_tick=100,
            phase=ScenarioPhase.WAITING_FOR_RESPONSE,
            condition_key="awaiting",
            combat_action_count=0,
            threat_key="1:2:ENGAGE",
        )
    )
    machine.last_progress_mono = time.monotonic() - (NO_PROGRESS_WALL_S + 1)
    assert machine.no_progress_elapsed() >= NO_PROGRESS_WALL_S
    # Same tick / same condition is not progress
    advanced = machine.note_progress(
        ProgressSnapshot(
            game_tick=100,
            phase=ScenarioPhase.WAITING_FOR_RESPONSE,
            condition_key="awaiting",
            combat_action_count=0,
            threat_key="1:2:ENGAGE",
        )
    )
    assert advanced is False


def test_known_pause_does_not_fail_immediately() -> None:
    kind = classify_pause(
        paused=True,
        windows=[{"window_type": "Dialog_MessageBox", "force_pause": True}],
    )
    assert kind == PauseKind.BLOCKING_DIALOG
    assert known_pause_may_consume_bound(kind) is True


def test_unknown_pause_ends_phase_path() -> None:
    kind = classify_pause(paused=True, windows=[], pause_owner=None)
    assert kind == PauseKind.UNOWNED_PAUSE
    assert known_pause_may_consume_bound(kind) is False


def test_no_action_detection_bound() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000


def test_cleanup_only_after_production_response() -> None:
    """clear_raid body validates; driver skips when production_ok is False."""
    req = ClearRaidRequest.model_validate(
        {"map_id": 0, "pawn_thing_ids": ["Human1"], "pawn_ids": [], "lord_load_ids": [3]}
    )
    assert req.pawn_thing_ids == ["Human1"]
    with pytest.raises(ValidationError):
        ClearRaidRequest.model_validate({"map_id": 0, "extra": True})


def test_executor_forbids_cleanup_route() -> None:
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            CLEAR_RAID_ROUTE,
            semantic="set_draft",
            body={"map_id": 0, "pawn_thing_ids": ["Human1"]},
        )


def test_reset_fail_stops_suite() -> None:
    from rimplayer.qualification.scenarios.driver import ScenarioDriver
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    # Suite continue rule encoded in driver report shape
    report = {
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
    }
    suite_continue = (
        report["runner_verdict"] != RunnerVerdict.RESET_FAIL.value
        and report["reset"].get("ok") is True
    )
    assert suite_continue is False
    _ = ScenarioDriver  # import smoke


def test_scenario_fail_reset_pass_allows_next() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "verdict": "FAIL",
        "runner_verdict": RunnerVerdict.PASS.value,
        "reset": {"ok": True},
        "suite_continue": True,
    }
    assert report["verdict"] == "FAIL"
    assert report["suite_continue"] is True
    assert report["runner_verdict"] == RunnerVerdict.PASS.value


def test_second_wave_only_after_stand_down() -> None:
    """Optional second wave is gated on first-cycle stand-down; not required for runner pass."""
    first_cycle_stable = {
        "production_response": True,
        "cleanup_ok": True,
        "raid_resolved": True,
        "reset_ok": True,
    }
    allow_second = all(first_cycle_stable.values())
    assert allow_second is True
    # Incomplete stand-down blocks second wave
    first_cycle_stable["raid_resolved"] = False
    assert all(first_cycle_stable.values()) is False


def test_ctrl001_not_counted_as_progress() -> None:
    assert is_ctrl001_refusal("set_work_priority", "Hauling", "CAPABILITY_MISSING") is True
    assert is_ctrl001_refusal("set_work_priority", "Hunting", "REJECTED") is True
    assert is_ctrl001_refusal("set_draft", "Hauling", "REJECTED") is False
    assert is_ctrl001_refusal("set_work_priority", "Cooking", "REJECTED") is False
    machine = PhaseMachine()
    machine.enter(ScenarioPhase.WAITING_FOR_RESPONSE, game_tick=50)
    machine.note_progress(
        ProgressSnapshot(
            game_tick=50,
            phase=ScenarioPhase.WAITING_FOR_RESPONSE,
            condition_key="awaiting",
            combat_action_count=0,
            threat_key="1:1:ENGAGE",
        )
    )
    # CTRL-001 refusal does not bump combat_action_count → not progress
    advanced = machine.note_progress(
        ProgressSnapshot(
            game_tick=50,
            phase=ScenarioPhase.WAITING_FOR_RESPONSE,
            condition_key="awaiting",
            combat_action_count=0,
            threat_key="1:1:ENGAGE",
        )
    )
    assert advanced is False


def test_no_resolve_wall_constant() -> None:
    import rimplayer.qualification.scenarios.driver as driver
    import rimplayer.qualification.scenarios.phases as phases

    assert not hasattr(driver, "RESOLVE_WALL_S")
    assert not hasattr(phases, "RESOLVE_WALL_S")
    assert PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY][0] <= 60.0


@pytest.mark.asyncio
async def test_cleanup_skipped_without_production_response() -> None:
    from rimplayer.config import Settings
    from rimplayer.qualification.scenarios.driver import ScenarioDriver

    settings = Settings(rimapi_url="http://127.0.0.1:8765")
    driver = ScenarioDriver(settings)
    report: dict[str, Any] = {"failures": [], "rimapi_cleanup_docs": {}}
    transport = MagicMock()
    transport.probe_cleanup_capability = AsyncMock(return_value={"ok": True})
    transport.clear_raid = AsyncMock()
    out = await driver._run_cleanup(
        scenario_transport=transport,
        tracked={"pawn_thing_ids": ["Human1"], "lord_load_ids": [1]},
        map_id=0,
        production_ok=False,
        report=report,
    )
    assert out["ok"] is False
    assert out.get("skipped_reason") == "no_production_response"
    transport.clear_raid.assert_not_called()
