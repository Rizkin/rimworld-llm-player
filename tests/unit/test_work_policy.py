from __future__ import annotations

from rimplayer.models import FoodBand
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, DerivedMetrics, compute_derived
from rimplayer.work_policy import apply_safety_floor, day0_work_priorities, work_type_blocked


def test_safety_floor() -> None:
    merged = apply_safety_floor({"Firefighter": 4, "Mining": 1})
    assert merged["Firefighter"] == 1
    assert merged["Mining"] == 1
    assert "BedRest" not in merged


def test_day0_work_intersects_live_and_pawn_capabilities() -> None:
    pawn = {
        "id": 7,
        "work_priorities": [
            {"work_type": "Firefighter", "is_totally_disabled": False},
            {"work_type": "Patient", "is_totally_disabled": False},
            {"work_type": "Hauling", "is_totally_disabled": False},
            {"work_type": "Doctor", "is_totally_disabled": True},
            {"work_type": "Research", "is_totally_disabled": True},
        ],
    }
    live = {"Firefighter", "Patient", "Doctor", "Hauling", "Research", "Mining"}
    got = day0_work_priorities(pawn, live)
    assert got["Firefighter"] == 1
    assert got["Hauling"] == 2
    assert "Doctor" not in got
    assert "Research" not in got
    assert "BedRest" not in got
    assert "Mining" not in got


def test_work_type_blocked_disabled_list_and_totally_disabled_row() -> None:
    by_list = {"id": 1, "disabled_work_types": ["Cooking", "Hunting"]}
    assert work_type_blocked(by_list, "Cooking")
    assert work_type_blocked(by_list, "Hunting")
    assert not work_type_blocked(by_list, "Hauling")

    by_row = {
        "id": 2,
        "work_priorities": [
            {"work_type": "Hauling", "is_totally_disabled": True},
            {"work_type": "Firefighter", "is_totally_disabled": False},
        ],
    }
    assert work_type_blocked(by_row, "Hauling")
    assert not work_type_blocked(by_row, "Firefighter")


def test_work_type_blocked_incapability_aliases() -> None:
    # Cover Hunting, Hauling, Firefighting, Cooking (CTRL-001 + fire/food).
    assert work_type_blocked({"id": 1, "incapabilities": ["Violence"]}, "Hunting")
    assert work_type_blocked({"id": 2, "incapable_of": ["Dumb Labor"]}, "Hauling")
    assert work_type_blocked({"id": 3, "incapabilities": ["Firefighting"]}, "Firefighter")
    assert work_type_blocked({"id": 4, "incapabilities": ["Cooking"]}, "Cooking")
    assert not work_type_blocked({"id": 5, "incapabilities": ["Violence"]}, "Cooking")
    # Growing gap from repair summary — PlantWork / Plants aliases.
    assert work_type_blocked({"id": 6, "incapabilities": ["PlantWork"]}, "Growing")
    assert work_type_blocked({"id": 7, "incapabilities": ["Plants"]}, "Growing")


def test_reflexes_never_emit_blocked_hunting_hauling_firefighting_cooking() -> None:
    state = ColonyState(
        game_tick=50,
        pawns=[
            {
                "id": 1,
                "incapabilities": ["Violence", "Dumb Labor", "Firefighting", "Cooking"],
                "work_priorities": [
                    {"work_type": "Growing", "is_totally_disabled": False},
                    {"work_type": "Construction", "is_totally_disabled": False},
                ],
            }
        ],
        fires=[{"id": 9}],
        alerts=[{"label": "Low food"}],
        weather={"temperature": 55},
    )
    state.derived = compute_derived(state)
    # Force food + fire + temp paths even if band math differs.
    state.derived = DerivedMetrics(
        **{
            **state.derived.__dict__,
            "food_band": FoodBand.STABLE,
            "fire_emergency": True,
            "temperature_emergency": True,
            "accessible_food_stacks": 0,
            "food_days": 5.0,
        }
    )
    intents = reflex_intents(state)
    works = [
        str((item.args or {}).get("body", {}).get("work") or "")
        for item in intents
        if item.kind == "set_work_priority"
    ]
    assert "Hunting" not in works
    assert "Hauling" not in works
    assert "Firefighter" not in works
    assert "Cooking" not in works
    # Growing / Construction still allowed when not incap-blocked.
    assert "Growing" in works or "Construction" in works
