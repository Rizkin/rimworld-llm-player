from __future__ import annotations

import pytest

from rimplayer.classify import DiagnosticSignals, classify_run
from rimplayer.models import EngineeringFailure, GameplayOutcome, RunStatus
from rimplayer.reporting import classify_outcome
from rimplayer.state import ColonyState, compute_derived


def _colony(**kwargs: object) -> ColonyState:
    state = ColonyState(**kwargs)  # type: ignore[arg-type]
    state.derived = compute_derived(state)
    return state


def test_day15_healthy_and_survival() -> None:
    healthy = _colony(
        day=15,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 20},
    )
    classified = classify_run(healthy, days=15)
    assert classified.outcome == GameplayOutcome.HEALTHY_COLONY_PASS.value
    assert classified.failure is None
    assert classified.ended is True
    assert classified.unclassified() is False
    survival = _colony(day=15, pawns=[{"id": 1}], resources={"edible_nutrition": 8})
    assert classify_run(survival, days=15).outcome == GameplayOutcome.SURVIVAL_PASS.value


def test_wipe_is_never_unclassified() -> None:
    wipe = _colony(day=8, pawns=[], resources={"edible_nutrition": 40}, weather={"temperature": 21})
    classified = classify_run(wipe, days=8)
    assert classified.outcome == GameplayOutcome.COLONY_WIPE.value
    assert classified.failure == EngineeringFailure.COLONY_WIPE.value
    assert classified.ended is True
    combat = _colony(day=8, pawns=[], hostiles=[{"id": 2}])
    assert classify_run(combat, days=8).failure == EngineeringFailure.COMBAT_FAILURE.value


def test_forbidden_food_is_not_food_and_starvation_alert_is_critical() -> None:
    """Live: total_nutrition 16.64 with every MealSurvivalPack forbidden and a Starvation alert."""
    forbidden = _colony(
        day=1,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"critical_resources": {"food_summary": {"total_nutrition": 16.64, "meals_count": 0}}},
        things=[
            {"thing_id": 1, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": True},
            {"thing_id": 2, "def_name": "Steel", "categories": ["ResourcesRaw"], "is_forbidden": True},
        ],
    )
    assert forbidden.derived.forbidden_food_stacks == 1
    assert forbidden.derived.accessible_food_stacks == 0
    assert forbidden.derived.food_days == 0.0
    assert forbidden.derived.food_band.value == "CRITICAL"
    partly = _colony(
        day=1,
        pawns=[{"id": 1}],
        resources={"critical_resources": {"food_summary": {"total_nutrition": 16.64}}},
        things=[
            {"thing_id": 1, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": True},
            {"thing_id": 3, "def_name": "MealSimple", "categories": ["FoodMeals"], "is_forbidden": False},
        ],
    )
    assert partly.derived.accessible_food_stacks == 1
    assert partly.derived.forbidden_food_stacks == 1
    # Only the accessible MealSimple (0.9) counts — not the forbidden pack or total_nutrition.
    assert partly.derived.edible_nutrition == pytest.approx(0.9)
    assert partly.derived.food_days == pytest.approx(0.9 / 1.6)
    starving = _colony(
        day=1,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 40},
        alerts=[{"label": "Starvation", "explanation": "These colonists are starving", "targets": [1, 2, 3]}],
    )
    assert starving.derived.starving_colonists == 3
    assert starving.derived.food_band.value == "CRITICAL"


def test_starving_wipe_is_starvation_even_if_animals_finished_it() -> None:
    wipe = _colony(day=6, pawns=[], resources={"edible_nutrition": 16})
    signals = DiagnosticSignals(last_hostiles=True, last_starving=True)
    assert classify_run(wipe, days=6, signals=signals).failure == EngineeringFailure.STARVATION.value
    only_hostiles = DiagnosticSignals(last_hostiles=True)
    assert classify_run(wipe, days=6, signals=only_hostiles).failure == EngineeringFailure.COMBAT_FAILURE.value


def test_fresh_bite_is_hostile_presence_without_enemies_count() -> None:
    """Live creatures/summary enemies_count stayed 0 during a manhunter pack."""
    attacked = _colony(
        day=3,
        pawns=[
            {
                "id": 1,
                "colonist_medical_info": {
                    "hediffs": [
                        {"def_name": "Bite", "age_ticks": 300, "bleeding": True, "bleed_rate": 0.2},
                        {"def_name": "Scarification", "age_ticks": 258200, "bleeding": False},
                    ]
                },
            }
        ],
        resources={"edible_nutrition": 40},
    )
    assert attacked.derived.fresh_wounds == 1
    assert attacked.derived.hostile_presence is True
    assert attacked.derived.bleeding_count == 1
    healed = _colony(
        day=3,
        pawns=[{"id": 1, "colonist_medical_info": {"hediffs": [{"def_name": "Bite", "age_ticks": 103829}]}}],
        resources={"edible_nutrition": 40},
    )
    assert healed.derived.fresh_wounds == 0
    assert healed.derived.hostile_presence is False


def test_in_progress_before_day15() -> None:
    state = _colony(day=6, pawns=[{"id": 1}, {"id": 2}], resources={"edible_nutrition": 10})
    classified = classify_run(state, days=6)
    assert classified.outcome == RunStatus.IN_PROGRESS.value
    assert classified.ended is False
    assert classified.unclassified() is False
    assert classify_outcome(state, days=6, forbidden=False, manual=False) is None


def test_ended_engineering_is_classified() -> None:
    state = _colony(day=4, pawns=[{"id": 1}], resources={"edible_nutrition": 8})
    classified = classify_run(state, days=4, signals=DiagnosticSignals(rimworld_dead=True))
    assert classified.ended is True
    assert classified.failure == EngineeringFailure.RIMWORLD_CRASH.value
    assert classified.unclassified() is False
    assert classify_outcome(state, days=4, forbidden=True, manual=False) == EngineeringFailure.OTHER_CLASSIFIED.value
