"""P50-03 survival-closure focused offline tests."""

from __future__ import annotations

from rimplayer.models import EnvironmentClass
from rimplayer.production import (
    FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
    food_candidate_feasibility,
    food_priority_works_for_pawn,
    production_intents,
)
from rimplayer.qualification.scenarios.food_helpers import (
    FOOD_ADMIN_RESPONSE_ONLY,
    FOOD_EFFECT_VERIFIED,
    FOOD_PRODUCTIVE_ACTION,
    classify_food_effect_miss,
    classify_food_layers,
)
from rimplayer.qualification.scenarios.power_helpers import reconcile_power_calm_reset
from rimplayer.qualification.scenarios.temperature_dto import HEAT_EMERGENCY_C
from rimplayer.qualification.scenarios.temperature_helpers import (
    TEMP_GOTO_ACCEPTED_NO_MOVEMENT,
    classify_temperature_effect_miss,
    temperature_effect_observed,
)
from rimplayer.state import ColonyState, compute_derived
from rimplayer.temperature_safety import (
    TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
    find_temperature_safe_cell,
)
from rimplayer.watchdogs import (
    ACTION_NO_EFFECT_LOOP,
    ActionSpamTracker,
    evaluate_action_spam,
    evaluate_pending_horizon,
)


def test_food_effect_states_admin_productive_verified() -> None:
    admin = classify_food_layers(
        response={"ok": True},
        effect={"ok": False, "reasons": []},
        executor_results=[
            {"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes"}
        ],
    )
    assert admin["effect_state"] == FOOD_ADMIN_RESPONSE_ONLY

    productive = classify_food_layers(
        response={"ok": True},
        effect={"ok": False, "reasons": ["production_safe_hunt_progress"]},
        executor_results=[
            {"kind": "safe_hunt", "result": "ACCEPTED", "source": "production"}
        ],
    )
    assert productive["effect_state"] == FOOD_PRODUCTIVE_ACTION

    verified = classify_food_layers(
        response={"ok": True},
        effect={"ok": True, "reasons": ["food_days_up", "raw_food_appeared"]},
        executor_results=[
            {"kind": "safe_hunt", "result": "ACCEPTED", "source": "production"}
        ],
    )
    assert verified["effect_state"] == FOOD_EFFECT_VERIFIED
    assert verified[FOOD_EFFECT_VERIFIED] is True


def test_food_feasibility_blocks_production_and_classifies() -> None:
    state = ColonyState(
        game_tick=10,
        pawns=[
            {
                "id": 1,
                "incapabilities": ["Cooking", "Dumb Labor", "Violence", "PlantWork"],
                "position": {"x": 1, "z": 1},
            }
        ],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[
            {"label": "Low food"},
            {"label": "Need meal source"},
            {"label": "Hunter lacks suitable weapon"},
        ],
        environment=[EnvironmentClass.NO_PRACTICAL_FARMING],
        raw_strategic={"/api/v1/map/plants": [], "/api/v1/map/animals": []},
    )
    state.derived = compute_derived(state)
    feas = food_candidate_feasibility(state)
    assert feas["blocker"] == FOOD_BLOCKED_NO_FEASIBLE_SOURCE
    kinds = {i.kind for i in production_intents(state)}
    assert "tree_harvest" not in kinds
    assert "safe_hunt" not in kinds
    miss = classify_food_effect_miss(
        effect={"ok": False, "reasons": []},
        executor_results=[
            {"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes"}
        ],
        food_action_count=3,
        feasibility=feas,
    )
    assert miss["classification"] == FOOD_BLOCKED_NO_FEASIBLE_SOURCE


def test_food_priority_noop_when_already_one() -> None:
    pawn = {
        "id": 7,
        "position": {"x": 1, "z": 1},
        "work_info": {
            "work_priorities": [
                {"work_type": "Hunting", "priority": 1},
                {"work_type": "Growing", "priority": 3},
                {"work_type": "Cooking", "priority": 0},
            ]
        },
    }
    state = ColonyState(
        game_tick=1,
        pawns=[pawn],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}],
        resources={"edible_nutrition": 0.1},
        buildings=[],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 9, "def_name": "Hare", "position": {"x": 3, "y": 0, "z": 3}},
            ]
        },
    )
    state.derived = compute_derived(state)
    works = food_priority_works_for_pawn(state, pawn)
    assert "Hunting" not in works
    assert works == ["Growing"]


def test_food_claim_ownership_false_leaves_third_worker() -> None:
    state = ColonyState(
        game_tick=10,
        pawns=[
            {"id": 1, "position": {"x": 10, "z": 10}},
            {"id": 2, "position": {"x": 11, "z": 10}},
            {"id": 3, "position": {"x": 12, "z": 10}},
        ],
        resources={"edible_nutrition": 0.0},
        alerts=[{"label": "Low food"}],
        raw_strategic={
            "/api/v1/map/plants": [
                {"def_name": "Plant_TreeOak", "growth": 1.0, "position": {"x": 14, "y": 0, "z": 11}},
            ],
        },
    )
    state.derived = compute_derived(state)
    harvest = [i for i in production_intents(state) if i.kind == "tree_harvest"]
    assert harvest
    assert all(i.claim_ownership is False for i in harvest)


def test_temp_goto_accepted_no_movement_classification() -> None:
    before = {
        "temperature_c": HEAT_EMERGENCY_C,
        "temperature_emergency": True,
        "mode": "heat",
        "temp_alert": True,
        "temp_alerts": [{"label": "Heatstroke", "targets": [65]}],
        "construction_priorities": {65: 3},
        "unfinished_critical_construction": 0,
        "safe_x": 20,
        "safe_z": 20,
    }
    after = dict(before)
    effect = temperature_effect_observed(
        before,
        after,
        pawns_before=[{"id": 65, "position": {"x": 10, "z": 10}}],
        pawns_after=[{"id": 65, "position": {"x": 10, "z": 10}}],
        safe_cell={"x": 20, "z": 20},
    )
    assert effect["ok"] is False
    assert effect["stationary_goto_not_pass"] is True
    miss = classify_temperature_effect_miss(
        effect=effect,
        controller={"temperature_safety_goto_accepted": True},
    )
    assert miss["classification"] == TEMP_GOTO_ACCEPTED_NO_MOVEMENT


def test_temp_safe_location_analyzer_two_cases() -> None:
    blocked = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 5, "z": 5}}],
        rooms=[],
        buildings=[],
    )
    blocked.derived = compute_derived(blocked)
    assert find_temperature_safe_cell(blocked) is None

    safe_state = ColonyState(
        game_tick=1,
        weather={"temperature": HEAT_EMERGENCY_C},
        pawns=[{"id": 1, "position": {"x": 5, "z": 5}}],
        rooms=[
            {
                "id": 9,
                "role_label": "bedroom",
                "cells_count": 4,
                "is_doorway": False,
                "is_outdoors": False,
                "temperature": 22.0,
                "cells": [{"x": 20, "z": 20}],
                "contained_beds_ids": [50],
            }
        ],
        buildings=[{"id": 50, "def": "Bed", "position": {"x": 20, "z": 20}}],
    )
    safe_state.derived = compute_derived(safe_state)
    cell = find_temperature_safe_cell(safe_state)
    assert cell is not None
    assert cell["x"] == 20 and cell["z"] == 20


def test_power_unknown_not_healthy_zero() -> None:
    from rimplayer.power import margin_from_power_payload, power_outage_pressure

    assert margin_from_power_payload({}) is None
    assert margin_from_power_payload(None) is None
    # Empty payload must not look healthy.
    assert power_outage_pressure({}, []) is False


def test_power_detection_fixture_from_live_capture() -> None:
    import json
    from pathlib import Path

    fixture = Path("artifacts/pre50/survival/power/power_info_live_capture.json")
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    from rimplayer.power import margin_from_power_payload

    healthy = margin_from_power_payload(payload["healthy"])
    outage = margin_from_power_payload(payload["outage"])
    assert healthy is not None and healthy > 0
    assert outage is not None and outage < healthy


def test_power_calm_reset_reconcile_sticky_presence() -> None:
    raw = {
        "ok": False,
        "hostile_after": 0,
        "hostile_presence_after": True,
        "combat_phase_after": "NO_THREAT",
        "population_after": 3,
        "drafted_after": [],
        "blocking_dialog": False,
    }
    fixed = reconcile_power_calm_reset(raw)
    assert fixed["ok"] is True
    assert fixed["sticky_hostile_presence_ignored"] is True
    # Real hostiles still fail when count exceeds baseline ambient.
    bad = reconcile_power_calm_reset({**raw, "hostile_after": 2, "baseline_hostile_count": 0})
    assert bad["ok"] is False


def test_power_calm_reset_reconcile_baseline_ambient_hostile() -> None:
    """185018Z: ambient enemy already in baseline; reload restores same count."""
    raw = {
        "ok": False,
        "hostile_after": 1,
        "hostile_presence_after": True,
        "combat_phase_after": "NO_THREAT",
        "population_after": 3,
        "drafted_after": [],
        "blocking_dialog": False,
        "baseline_hostile_count": 1,
    }
    fixed = reconcile_power_calm_reset(raw)
    assert fixed["ok"] is True
    assert fixed["ambient_baseline_hostile_accepted"] is True
    # Escalation beyond baseline ambient must still fail.
    escalated = reconcile_power_calm_reset({**raw, "hostile_after": 2})
    assert escalated["ok"] is False


def test_watchdog_libs_action_effect_and_pending() -> None:
    finding = evaluate_action_spam(
        semantic="toggle_building_power",
        target=1,
        desired_state=True,
        had_effect=False,
        recent_same_count=5,
    )
    assert finding is not None
    assert finding.code == ACTION_NO_EFFECT_LOOP

    tracker = ActionSpamTracker()
    last = None
    for _ in range(5):
        last = tracker.note(
            semantic="safe_hunt",
            target=9,
            desired_state="done",
            had_effect=False,
        )
    assert last is not None

    pending = evaluate_pending_horizon(
        pending_actions=[{"id": "a1", "created_game_tick": 0, "semantic": "goto"}],
        current_tick=20_000,
    )
    assert pending is not None
    assert pending.code == "PENDING_ACTIONS_PAST_HORIZON"


def test_blocked_temp_class_unchanged() -> None:
    miss = classify_temperature_effect_miss(
        effect={"ok": False},
        controller={"temperature_safety_blocked": TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION},
    )
    assert miss["classification"] == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
