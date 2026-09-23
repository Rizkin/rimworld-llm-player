"""SCENARIO-06 offline tests: combat-waves (manhunter ×2). Harness never drafts."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.arbiter import breaker_key
from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.combat import CombatDirector
from rimplayer.intents import intent
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, CombatPhase, Priority
from rimplayer.qualification.scenarios.combat_waves_contract import (
    CLEAR_MANHUNTERS_ROUTE,
    MANHUNTER_INCIDENT_DEF,
    clear_raid_handles_manhunters,
    combat_waves_contract_artifact,
    documented_manhunter_body,
)
from rimplayer.qualification.scenarios.combat_waves_dto import ClearManhuntersRequest
from rimplayer.qualification.scenarios.combat_waves_helpers import (
    colony_is_calm,
    draft_on_keys_for_wave,
    empty_wave_controller,
    keys_disjoint,
    manhunter_animal_ids,
    production_draft_accepted,
    threat_detected,
)
from rimplayer.qualification.scenarios.phases import (
    PHASE_BOUNDS,
    ScenarioPhase,
)
from rimplayer.state import ColonyState, compute_derived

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


def _state(
    *,
    drafted: bool = False,
    phase: CombatPhase = CombatPhase.NO_THREAT,
    threat_alerts: int = 0,
    fresh_wounds: int = 0,
    wave_pawn_id: int = 1,
) -> ColonyState:
    hediffs = []
    if fresh_wounds > 0:
        hediffs = [
            {"def_name": "Bite", "age_ticks": 100} for _ in range(fresh_wounds)
        ]
    pawns = [
        {
            "id": wave_pawn_id,
            "downed": False,
            "is_drafted": drafted,
            "incapabilities": [],
            "hediffs": hediffs,
        }
    ]
    alerts: list[dict[str, object]] = []
    if threat_alerts > 0:
        alerts = [{"label": "Manhunter pack", "explanation": "animals insane"}]
    state = ColonyState(
        game_tick=1000,
        pawns=pawns,
        combat_phase=phase,
        alerts=alerts,
    )
    state.derived = compute_derived(state)
    return state


def test_01_contract_manhunter_trigger_and_clear_gap() -> None:
    assert clear_raid_handles_manhunters() is False
    artifact = combat_waves_contract_artifact()
    assert artifact["scenario"] == "combat-waves"
    assert artifact["harness_drafts"] is False
    assert artifact["trigger"]["incident_def"] == MANHUNTER_INCIDENT_DEF
    assert artifact["trigger"]["action_executor"] is False
    assert artifact["harness_capability"] == "NEEDS_CLEAR_MANHUNTERS_EXTENSION"
    body = documented_manhunter_body()
    assert body["name"] == "AnimalInsanitySingle"
    assert "points" in body["incident_parms"]


def test_02_strict_clear_manhunters_dto() -> None:
    with pytest.raises(ValidationError):
        ClearManhuntersRequest.model_validate({"map_id": 0, "extra": True})
    with pytest.raises(ValidationError):
        ClearManhuntersRequest.model_validate({"map_id": "0"})
    ok = ClearManhuntersRequest.model_validate(
        {"map_id": 0, "pawn_thing_ids": ["Animal1"], "pawn_ids": [42]}
    )
    assert ok.to_rimapi_body() == {
        "map_id": 0,
        "pawn_thing_ids": ["Animal1"],
        "pawn_ids": [42],
    }


def test_03_executor_cannot_trigger_or_clear_manhunters() -> None:
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/incident/trigger",
            semantic="set_draft",
            body=documented_manhunter_body(),
        )
    # Deny-by-default: clear-manhunters not on allowlist.
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            CLEAR_MANHUNTERS_ROUTE,
            semantic="set_draft",
            body={"map_id": 0},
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


def test_05_manhunter_threat_detected_without_enemies_count() -> None:
    # Factionless manhunters: enemies_count stays 0; alerts/wounds still count.
    calm = _state()
    assert threat_detected(calm) is False
    alerted = _state(threat_alerts=1)
    assert threat_detected(alerted) is True
    wounded = _state(fresh_wounds=1)
    assert threat_detected(wounded) is True


def test_06_wave_idempotency_keys_disjoint() -> None:
    combat = CombatDirector(MapAnalyst())
    combat.wave = 1
    combat.note_draft(1, True)
    state = _state(drafted=True, phase=CombatPhase.ENGAGE)
    keys1 = draft_on_keys_for_wave(combat, state)
    assert keys1 == ["draft:1:on:w1"]
    combat.wave = 2
    keys2 = draft_on_keys_for_wave(combat, state)
    assert keys2 == ["draft:1:on:w2"]
    assert keys_disjoint(keys1, keys2) is True
    assert keys_disjoint(keys1, keys1) is False


def test_07_c11_breaker_on_off_split() -> None:
    """Failed set_draft(true) must not share breaker with undraft (C-11)."""
    draft_on = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=0,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="draft:1:on:w1",
    )
    draft_off = intent(
        source="combat",
        priority=Priority.P1_LETHAL,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": False}},
        created_game_tick=0,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="draft:1:off:w1",
    )
    assert breaker_key(draft_on) == "set_draft:on"
    assert breaker_key(draft_off) == "set_draft:off"
    assert breaker_key(draft_on) != breaker_key(draft_off)
    assert combat_waves_contract_artifact()["c11"]


def test_08_phase_bounds_match_plan() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE]
    assert wall == 60.0
    assert ticks == 10000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY]
    assert wall == 60.0
    assert ticks == 10000


def test_09_harness_never_drafts() -> None:
    from rimplayer.qualification.scenarios import combat_waves_flow as flow_mod
    from rimplayer.qualification.scenarios.combat_waves_flow import run_combat_waves_on_driver

    src = inspect.getsource(run_combat_waves_on_driver)
    mod_src = inspect.getsource(flow_mod)
    assert "harness_drafts" in src or "harness_drafted" in src
    # Flow must not construct set_draft intents itself.
    assert 'kind="set_draft"' not in mod_src
    assert 'is_drafted": True' not in mod_src and "is_drafted': True" not in mod_src
    # Cleanup / trigger go through scenario transport, not executor draft.
    assert "trigger_raid" in src
    assert "clear_manhunters" in src
    assert "_production_tick" in mod_src


def test_10_stand_down_requires_calm_and_undrafted() -> None:
    combat = CombatDirector(MapAnalyst())
    combat.phase = CombatPhase.NO_THREAT
    calm = _state(phase=CombatPhase.NO_THREAT, drafted=False)
    assert colony_is_calm(calm, combat) is True
    drafted = _state(phase=CombatPhase.NO_THREAT, drafted=True)
    combat.note_draft(1, True)
    assert colony_is_calm(drafted, combat) is False
    combat.note_draft(1, False)
    threatened = _state(threat_alerts=1, phase=CombatPhase.NO_THREAT)
    # Lingering alert alone is not active hostiles once animals/wounds are gone.
    assert threat_detected(threatened) is True
    assert colony_is_calm(threatened, combat) is True
    wounded = _state(fresh_wounds=1, phase=CombatPhase.NO_THREAT)
    assert colony_is_calm(wounded, combat) is False


def test_20_sticky_alert_after_clear_must_undraft() -> None:
    """Live repair artifact: animals cleared, manhunter letter lingers past cooldown.

    CombatDirector must stay on stand-down (undraft) instead of re-engaging on the
    sticky alert; otherwise WAITING_FOR_RECOVERY hits recovery_bound_hit.
    """
    from rimplayer.combat import STANDDOWN_COOLDOWN_TICKS
    from rimplayer.models import ActionResult

    combat = CombatDirector(MapAnalyst())
    tick = 10_000
    for _ in range(8):
        state = _state(drafted=False, threat_alerts=1, phase=combat.phase)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is True:
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 50
    assert combat.phase in {CombatPhase.DRAFT, CombatPhase.RALLY, CombatPhase.ENGAGE}
    assert combat.drafted_flags().get(1) is True

    combat.note_hostiles_cleared(tick)
    # Past the short cooldown window with the same letter still posted.
    tick = tick + STANDDOWN_COOLDOWN_TICKS + 200
    undraft = False
    for _ in range(8):
        state = _state(drafted=True, threat_alerts=1, phase=combat.phase)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is False:
                undraft = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    assert undraft is True
    assert combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}
    calm = _state(drafted=False, threat_alerts=1, phase=combat.phase)
    calm.combat_phase = combat.phase
    assert colony_is_calm(calm, combat) is True


def test_21_stale_wounds_after_clear_do_not_block_undraft() -> None:
    """Pre-clear bite hediffs must not re-fire combat after map cleanup."""
    from rimplayer.models import ActionResult

    combat = CombatDirector(MapAnalyst())
    tick = 20_000
    for _ in range(8):
        state = _state(drafted=False, threat_alerts=1, fresh_wounds=1, phase=combat.phase)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is True:
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 50
    combat.note_hostiles_cleared(tick)
    undraft = False
    for _ in range(8):
        # Animals gone; same wound rows still present; letter may linger.
        state = _state(drafted=True, threat_alerts=1, fresh_wounds=1, phase=combat.phase)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is False:
                undraft = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    assert undraft is True
    assert combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}
    calm = _state(drafted=False, threat_alerts=1, fresh_wounds=1, phase=combat.phase)
    calm.combat_phase = combat.phase
    assert colony_is_calm(calm, combat) is True


def test_22_rising_wounds_zero_hostiles_after_clear_still_stand_down() -> None:
    """FAIL 20260923T111509Z: wound-count jitter after clear re-opened RALLY (goto, no undraft).

    Manhunter enemies_count stays 0; rising fresh_wounds must not hold draft forever.
    """
    from rimplayer.models import ActionResult

    combat = CombatDirector(MapAnalyst())
    tick = 283_000
    for _ in range(8):
        state = _state(drafted=False, threat_alerts=1, fresh_wounds=2, phase=combat.phase)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is True:
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 50
    assert combat.phase in {CombatPhase.DRAFT, CombatPhase.RALLY, CombatPhase.ENGAGE}
    combat.note_hostiles_cleared(tick)

    undraft = False
    saw_goto = False
    wounds = 2
    for _ in range(12):
        wounds += 1  # observer / hediff jitter with animals already gone
        state = _state(
            drafted=True,
            threat_alerts=1,
            fresh_wounds=wounds,
            phase=combat.phase,
        )
        state.game_tick = tick
        state.derived = compute_derived(state)
        assert state.derived.hostile_count == 0
        for item in combat.plan(state):
            if item.kind == "goto":
                saw_goto = True
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is False:
                undraft = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100

    assert saw_goto is False
    assert undraft is True
    assert combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}
    calm = _state(drafted=False, threat_alerts=1, fresh_wounds=wounds, phase=combat.phase)
    calm.combat_phase = combat.phase
    assert colony_is_calm(calm, combat) is True


def test_23_reset_ok_requires_calm_phase_no_tick_escape() -> None:
    """M005: cleanup_or_reset must not accept stale RALLY via baseline_tick+5000 hatch."""
    import inspect

    from rimplayer.qualification.scenarios.driver import ScenarioDriver

    src = inspect.getsource(ScenarioDriver.cleanup_or_reset)
    assert "baseline_tick + 5000" not in src
    assert "CombatPhase.NO_THREAT" in src
    assert "state.combat_phase in CALM_PHASES" in src


def test_18_wave_cycle_draft_cleanup_undraft_redraft() -> None:
    """w1 draft → clear → undraft → w2 redraft → clear → undraft; keys disjoint; C-11."""
    from rimplayer.models import ActionResult

    combat = CombatDirector(MapAnalyst())
    tick = 10_000
    manhunter_alert = 1

    def _advance_to_draft(wave_alerts: int) -> list[str]:
        nonlocal tick
        keys: list[str] = []
        for _ in range(8):
            state = _state(
                drafted=False,
                phase=combat.phase,
                threat_alerts=wave_alerts,
                wave_pawn_id=1,
            )
            state.game_tick = tick
            state.derived = compute_derived(state)
            for item in combat.plan(state):
                body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
                if item.kind == "set_draft" and body.get("is_drafted") is True:
                    keys.append(item.idempotency_key)
                    combat.note_draft_result(item, ActionResult.SUCCESS)
            tick += 50
            if keys:
                break
        return keys

    keys1 = _advance_to_draft(manhunter_alert)
    assert keys1 == ["draft:1:on:w1"]
    assert combat.wave == 1

    # Cleanup: animals gone, letter may linger; director must stand down and undraft.
    combat.note_hostiles_cleared(tick)
    undraft1 = False
    for _ in range(6):
        state = _state(drafted=True, phase=combat.phase, threat_alerts=manhunter_alert)
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            if item.kind == "set_draft" and item.args.get("body", {}).get("is_drafted") is False:
                undraft1 = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    assert undraft1 is True
    assert combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}
    calm_state = _state(drafted=False, phase=combat.phase, threat_alerts=manhunter_alert)
    calm_state.combat_phase = combat.phase
    assert colony_is_calm(calm_state, combat) is True

    # Failed draft-on must not share breaker with undraft (C-11).
    from rimplayer.arbiter import IntentArbiter, breaker_key
    from rimplayer.intents import intent
    from rimplayer.models import ActionClass, Priority

    arb = IntentArbiter()
    draft_on = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=tick,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="draft:1:on:fail",
    )
    for _ in range(5):
        arb.mark_failure_for(draft_on)
    assert arb.decide(draft_on, tick) is not None  # circuit open on :on
    draft_off = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": False}},
        created_game_tick=tick,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="draft:1:off:w1",
    )
    assert breaker_key(draft_on) != breaker_key(draft_off)
    assert arb.decide(draft_off, tick) is None  # undraft not blocked

    # Wave2: arm gate so alert-only engage works; keys must not collide with w1.
    combat.arm_next_wave()
    keys2 = _advance_to_draft(manhunter_alert)
    assert keys2 == ["draft:1:on:w2"]
    assert combat.wave == 2
    assert keys_disjoint(keys1, keys2) is True

    combat.note_hostiles_cleared(tick)
    undraft2 = False
    for i in range(8):
        # Wound jitter after clear must not re-engage (enemies_count stays 0 for manhunters).
        state = _state(
            drafted=True,
            phase=combat.phase,
            threat_alerts=manhunter_alert,
            fresh_wounds=1 + i,
        )
        state.game_tick = tick
        state.derived = compute_derived(state)
        for item in combat.plan(state):
            if item.kind == "goto":
                pytest.fail("rally goto after wave2 clear with zero hostiles")
            if item.kind == "set_draft" and item.args.get("body", {}).get("is_drafted") is False:
                undraft2 = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    assert undraft2 is True


def test_19_already_satisfied_draft_on_does_not_restick_overlay() -> None:
    from rimplayer.intents import intent
    from rimplayer.models import ActionClass, ActionResult, Priority

    combat = CombatDirector(MapAnalyst())
    combat.note_draft(1, True)
    # Live undraft via medical/reflexes.
    combat.note_draft(1, False)
    stuck = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=0,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="draft:1:on:w1",
    )
    combat.note_draft_result(stuck, ActionResult.ALREADY_SATISFIED)
    assert combat.drafted_flags().get(1) is False


def test_11_manhunter_animal_id_extraction() -> None:
    rows = [
        {"id": 10, "thing_id": "Rat1", "manhunter": True},
        {"id": 11, "ThingID": "Boar2", "mental_state": "Manhunter"},
        {"id": 12, "def_name": "Chicken"},  # not manhunter
    ]
    got = manhunter_animal_ids(rows)
    assert "Rat1" in got["pawn_thing_ids"]
    assert "Boar2" in got["pawn_thing_ids"]
    assert 10 in got["pawn_ids"]
    assert 12 not in got["pawn_ids"]


def test_12_wave2_gated_on_wave1_stand_down() -> None:
    """Second wave only after first-cycle stand-down (plan / raid runner convention)."""
    ctrl = empty_wave_controller()
    allow_wave2 = bool(ctrl.get("wave1_stand_down"))
    assert allow_wave2 is False
    ctrl["wave1_draft"] = True
    ctrl["wave1_stand_down"] = True
    assert bool(ctrl.get("wave1_stand_down")) is True
    from rimplayer.qualification.scenarios.combat_waves_flow import run_combat_waves_on_driver

    src = inspect.getsource(run_combat_waves_on_driver)
    assert "wave1_stand_down" in src
    assert "wave2_redraft" in src
    assert "stand1" in src  # gate variable before wave2 trigger


def test_13_production_draft_flag() -> None:
    assert production_draft_accepted({"draft_from_production": True}) is True
    assert production_draft_accepted({"production_response": True}) is True
    assert production_draft_accepted({}) is False


def test_14_entrypoint_banner_ascii() -> None:
    from rimplayer.qualification.scenarios.combat_waves import format_scenario_banner

    banner = format_scenario_banner("PASS")
    assert "SCENARIO-06" in banner
    assert "combat-waves" in banner
    assert all(ord(c) < 128 for c in banner)


def test_15_driver_hook_expected_by_coordinator() -> None:
    """Shared wiring requested; module provides run_combat_waves_on_driver."""
    from rimplayer.qualification.scenarios.combat_waves_flow import run_combat_waves_on_driver
    from rimplayer.qualification.scenarios.driver import ScenarioDriver

    assert callable(run_combat_waves_on_driver)
    # Until coordinator merges: thin run_combat_waves may be absent.
    assert hasattr(ScenarioDriver, "run_raid")
    assert hasattr(ScenarioDriver, "_production_tick")
    assert hasattr(ScenarioDriver, "cleanup_or_reset")


def test_16_reset_fail_stops_suite_shape() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "verdict": "PASS",
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
        "suite_continue": False,
    }
    assert report["suite_continue"] is False
    assert report["runner_verdict"] == RunnerVerdict.RESET_FAIL.value


def test_17_empty_controller_defaults() -> None:
    ctrl = empty_wave_controller()
    assert ctrl["harness_drafted"] is False
    assert ctrl["c11_breaker_split"] is True
    assert ctrl["wave1_draft"] is False
    assert ctrl["wave2_redraft"] is False
