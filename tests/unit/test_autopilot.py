from __future__ import annotations

from rimplayer.combat import CombatDirector
from rimplayer.config import AiMode, Settings
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst
from rimplayer.medical import medical_intents
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.production import production_intents
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, compute_derived


def test_food_fire_medical_with_ai_disabled() -> None:
    settings = Settings(ai_mode=AiMode.NONE)
    assert settings.ai_mode == AiMode.NONE
    state = ColonyState(
        game_tick=100,
        pawns=[
            {"id": 1, "bleeding": True, "skills": {"Medicine": {"level": 8}}, "position": {"x": 10, "z": 10}},
            {"id": 2, "skills": {"Cooking": {"level": 6}}, "position": {"x": 11, "z": 10}},
        ],
        fires=[{"id": 9}],
        resources={"edible_nutrition": 0.1},
        buildings=[{"id": 50, "def_name": "FueledStove"}],
        alerts=[{"label": "Low food"}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 77, "def_name": "Hare", "position": {"x": 12, "y": 0, "z": 12}},
            ]
        },
    )
    state.derived = compute_derived(state)
    food = reflex_intents(state)
    med = medical_intents(state)
    prod = production_intents(state)
    assert any(
        i.kind == "set_work_priority" and (i.args.get("body") or {}).get("work") in {"Cooking", "Hunting", "Growing"}
        for i in food
    )
    assert any(i.kind == "medical_tend" for i in med)
    # bill_add is not executable (no building_id allowlist) — hunt/harvest instead.
    assert not any(i.semantic == "bill_add" for i in prod)
    assert any(i.semantic == "safe_hunt" for i in prod)


def test_wild_harvest_without_growth_field() -> None:
    from rimplayer.production import production_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=50,
        map_id=0,
        pawns=[{"id": 1}],
        resources={"edible_nutrition": 0.1},
        raw_strategic={
            "/api/v1/map/plants": [
                {"def_name": "Plant_Grass", "position": {"x": 1, "y": 0, "z": 1}},
                {"def_name": "Plant_TreeOak", "position": {"x": 4, "y": 0, "z": 5}},
            ]
        },
    )
    state.derived = compute_derived(state)
    intents = production_intents(state)
    harvest = [item for item in intents if item.kind == "tree_harvest"]
    assert len(harvest) == 1
    assert harvest[0].args["body"]["point_a"] == {"x": 4, "y": 0, "z": 5}

    stored_state = ColonyState(
        game_tick=50,
        map_id=0,
        pawns=[{"id": 1}],
        resources={
            "edible_nutrition": 0.1,
            "stored": {"plants": [{"def_name": "Plant_TreePoplar", "position": {"x": 8, "y": 0, "z": 9}}]},
        },
    )
    stored_state.derived = compute_derived(stored_state)
    stored_harvest = [item for item in production_intents(stored_state) if item.kind == "tree_harvest"]
    assert stored_harvest[0].args["body"]["point_a"] == {"x": 8, "y": 0, "z": 9}


def test_temperature_reflex() -> None:
    from rimplayer.temperature_safety import TEMP_SAFETY_SEMANTIC

    state = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 3, "z": 3}}],
        weather={"temperature": -25},
        rooms=[{"is_outdoors": False, "temperature": 15.0, "cells": [{"x": 8, "z": 8}]}],
    )
    state.derived = compute_derived(state)
    assert state.derived.temperature_emergency
    intents = reflex_intents(state)
    assert intents
    assert any(item.kind == "goto" and item.semantic == TEMP_SAFETY_SEMANTIC for item in intents)


def test_fire_reflex_skips_disabled_firefighter() -> None:
    state = ColonyState(
        game_tick=10,
        pawns=[{
            "id": 1,
            "work_priorities": [{"work_type": "Firefighter", "is_totally_disabled": True}],
        }],
        fires=[{"id": 9}],
    )
    state.derived = compute_derived(state)
    assert state.derived.fire_emergency
    assert not any(item.args["body"]["work"] == "Firefighter" for item in reflex_intents(state))


def test_collect_deterministic_intents_includes_directors() -> None:
    state = ColonyState(
        game_tick=100,
        day=0,
        pawns=[
            {"id": 1, "bleeding": True, "skills": {"Medicine": {"level": 8}}, "position": {"x": 10, "z": 10}},
            {"id": 2, "skills": {"Cooking": {"level": 6}}, "position": {"x": 11, "z": 10}},
        ],
        fires=[{"id": 9}],
        resources={"edible_nutrition": 0.1},
        buildings=[{"id": 50, "def_name": "FueledStove"}],
        zones=[{"name": "stockpile_A", "label": "stockpile_A", "type": "Zone_Stockpile"}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 55, "def_name": "Hare", "position": {"x": 12, "y": 0, "z": 12}},
            ]
        },
    )
    state.derived = compute_derived(state)
    intents = collect_deterministic_intents(
        state, CombatDirector(MapAnalyst()), CrashlandedDay0(MapAnalyst()), include_day0=True
    )
    kinds = {item.kind for item in intents}
    assert "set_work_priority" in kinds
    assert "medical_tend" in kinds
    # production uses hunt/harvest; day0 may still propose meal bill separately.
    assert "safe_hunt" in kinds or "tree_harvest" in kinds
    sources = {item.source for item in intents}
    assert "reflexes" in sources
    assert "medical" in sources
    assert "production" in sources
    assert sources.isdisjoint({"needle", "cloud", "planner"})


def test_food_days_from_live_critical_resources() -> None:
    state = ColonyState(
        game_tick=10,
        pawns=[{"id": 1}, {"id": 2}],
        resources={
            "critical_resources": {
                "food_summary": {"food_total": 57, "total_nutrition": 8.32, "meals_count": 0},
                "medicine_total": 34,
            }
        },
    )
    state.derived = compute_derived(state)
    assert state.derived.edible_nutrition == 8.32
    assert state.derived.food_days == 8.32 / 3.2
    assert state.derived.food_band.value == "BUILD_BUFFER"
    assert state.derived.medicine == 34.0

