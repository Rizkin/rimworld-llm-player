from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from rimplayer.commitments.candidates import active_domains, generate_candidates
from rimplayer.commitments.domain import Domain
from rimplayer.commitments.models import ObjectiveCandidate, PredicateOutcome
from rimplayer.commitments.predicates import (
    BLOCKED_PREDICATES,
    PREDICATES,
    PredicateError,
    evaluate,
    registry_document,
    validate_args,
)
from rimplayer.state import ColonyState, compute_derived


def _pawn(pid: int, *, downed: bool | None = False, works: dict[str, int] | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": pid, "name": f"P{pid}"}
    if downed is not None:
        row["colonist_medical_info"] = {"is_dead": False, "is_downed": downed, "hediffs": []}
    if works is not None:
        row["colonist_work_info"] = {
            "work_priorities": [
                {"work_type": name, "priority": value, "is_totally_disabled": False}
                for name, value in works.items()
            ]
        }
    return row


def _meal(count: int, *, forbidden: bool = False) -> dict[str, Any]:
    return {
        "def_name": "MealSimple",
        "categories": ["FoodMeals"],
        "stack_count": count,
        "is_forbidden": forbidden,
    }


def _state(
    *,
    tick: int = 120000,
    pawns: list[dict[str, Any]] | None = None,
    things: list[dict[str, Any]] | None = None,
    resources: dict[str, Any] | None = None,
    research: dict[str, Any] | None = None,
) -> ColonyState:
    state = ColonyState(
        game_tick=tick,
        pawns=pawns if pawns is not None else [_pawn(1), _pawn(2), _pawn(3)],
        things=things,
        resources=resources or {},
        research=research or {},
    )
    state.derived = compute_derived(state)
    return state


FULL_WORK = {"Cooking": 3, "Doctor": 3, "Growing": 3, "Hauling": 3, "Construction": 3, "Research": 3}


def test_registry_ids_are_fixed_and_blocked_are_documented() -> None:
    assert set(PREDICATES) == {
        "food.days_at_least",
        "food.meals_at_least",
        "logistics.no_forbidden_food",
        "medical.medicine_at_least",
        "population.none_downed",
        "workforce.work_type_covered",
        "research.any_target_active",
    }
    assert "power.margin_non_negative" in BLOCKED_PREDICATES
    assert not set(BLOCKED_PREDICATES) & set(PREDICATES)
    doc = registry_document()
    assert len(doc["implemented"]) == len(PREDICATES)
    assert len(doc["blocked_missing_readback"]) == len(BLOCKED_PREDICATES)


def test_unknown_predicate_and_bad_args_rejected() -> None:
    with pytest.raises(PredicateError):
        validate_args("food.free_form", {})
    with pytest.raises(PredicateError):
        validate_args("food.days_at_least", {})
    with pytest.raises(PredicateError):
        validate_args("food.days_at_least", {"min_days": 3, "extra": 1})
    with pytest.raises(PredicateError):
        validate_args("workforce.work_type_covered", {"work": "Cooking", "min_pawns": True})


@pytest.mark.parametrize(
    ("predicate_id", "args", "state_kwargs", "expected"),
    [
        ("food.days_at_least", {"min_days": 3.0}, {"things": [_meal(20)]}, PredicateOutcome.SATISFIED),
        ("food.days_at_least", {"min_days": 3.0}, {"things": [_meal(2)]}, PredicateOutcome.NOT_SATISFIED),
        ("food.days_at_least", {"min_days": 3.0}, {"things": None}, PredicateOutcome.UNKNOWN),
        ("food.meals_at_least", {"min_meals": 5}, {"things": [_meal(5)]}, PredicateOutcome.SATISFIED),
        (
            "food.meals_at_least",
            {"min_meals": 5},
            {"things": [_meal(3), _meal(9, forbidden=True)]},
            PredicateOutcome.NOT_SATISFIED,
        ),
        ("food.meals_at_least", {"min_meals": 5}, {"things": None}, PredicateOutcome.UNKNOWN),
        ("logistics.no_forbidden_food", {}, {"things": [_meal(3)]}, PredicateOutcome.SATISFIED),
        (
            "logistics.no_forbidden_food",
            {},
            {"things": [_meal(3, forbidden=True)]},
            PredicateOutcome.NOT_SATISFIED,
        ),
        ("logistics.no_forbidden_food", {}, {"things": None}, PredicateOutcome.UNKNOWN),
        (
            "medical.medicine_at_least",
            {"min_units": 3.0},
            {"resources": {"critical_resources": {"medicine_total": 7}}},
            PredicateOutcome.SATISFIED,
        ),
        (
            "medical.medicine_at_least",
            {"min_units": 3.0},
            {"resources": {"critical_resources": {"medicine_total": 1}}},
            PredicateOutcome.NOT_SATISFIED,
        ),
        ("medical.medicine_at_least", {"min_units": 3.0}, {"resources": {}}, PredicateOutcome.UNKNOWN),
        ("population.none_downed", {}, {}, PredicateOutcome.SATISFIED),
        (
            "population.none_downed",
            {},
            {"pawns": [_pawn(1, downed=True), _pawn(2)]},
            PredicateOutcome.NOT_SATISFIED,
        ),
        ("population.none_downed", {}, {"pawns": [_pawn(1, downed=None)]}, PredicateOutcome.UNKNOWN),
        (
            "workforce.work_type_covered",
            {"work": "Cooking", "min_pawns": 1},
            {"pawns": [_pawn(1, works={"Cooking": 2})]},
            PredicateOutcome.SATISFIED,
        ),
        (
            "workforce.work_type_covered",
            {"work": "Cooking", "min_pawns": 1},
            {"pawns": [_pawn(1, works={"Hauling": 2})]},
            PredicateOutcome.NOT_SATISFIED,
        ),
        (
            "workforce.work_type_covered",
            {"work": "Cooking", "min_pawns": 1},
            {"pawns": [_pawn(1)]},
            PredicateOutcome.UNKNOWN,
        ),
        (
            "research.any_target_active",
            {},
            {"research": {"progress": {"name": "Pemmican", "progress": 0.0}}},
            PredicateOutcome.SATISFIED,
        ),
        (
            "research.any_target_active",
            {},
            {"research": {"progress": {"name": "none"}}},
            PredicateOutcome.NOT_SATISFIED,
        ),
        ("research.any_target_active", {}, {"research": {}}, PredicateOutcome.UNKNOWN),
    ],
)
def test_completion_predicate_fixtures(
    predicate_id: str, args: dict[str, Any], state_kwargs: dict[str, Any], expected: PredicateOutcome
) -> None:
    assert evaluate(predicate_id, args, _state(**state_kwargs)).outcome == expected


def test_candidates_only_for_gaps_with_exclusions() -> None:
    state = _state(
        pawns=[_pawn(i, works=FULL_WORK) for i in (1, 2, 3)],
        things=[_meal(40)],
        resources={"critical_resources": {"medicine_total": 7}},
        research={"progress": {"name": "Pemmican"}},
    )
    result = generate_candidates(state, active_guardians=["FOOD_AGRICULTURE", "TECHNOLOGY_RESEARCH"])
    assert result.candidates == []
    reasons = {item.rule: item.reason for item in result.exclusions}
    assert reasons["food.days"] == "SATISFIED"
    assert reasons["logistics.forbidden_food"] == "SATISFIED"
    assert reasons["research.active"] == "SATISFIED"
    assert reasons["medical.medicine"] == "DOMAIN_INACTIVE"


def test_candidate_generation_is_deterministic_and_typed() -> None:
    state = _state(
        pawns=[_pawn(1, downed=True, works={"Hauling": 3}), _pawn(2, works={"Hauling": 3})],
        things=[_meal(1), _meal(4, forbidden=True)],
        resources={"critical_resources": {"medicine_total": 0}},
        research={"progress": {"name": "none"}},
    )
    guardians = ["FOOD_AGRICULTURE", "TECHNOLOGY_RESEARCH", "MEDICAL_HEALTH"]
    first = generate_candidates(state, active_guardians=guardians)
    second = generate_candidates(state, active_guardians=guardians)
    assert first.model_dump() == second.model_dump()
    ids = [c.objective_id for c in first.candidates]
    assert ids == [
        "food.days_at_least:3",
        "food.meals_at_least:6",
        "logistics.no_forbidden_food",
        "medical.medicine_at_least:2",
        "population.none_downed",
        "workforce.work_type_covered:Cooking",
        "workforce.work_type_covered:Doctor",
        "workforce.work_type_covered:Growing",
        "workforce.work_type_covered:Research",
        "research.any_target_active",
    ]
    for candidate in first.candidates:
        assert candidate.completion_predicate_id in PREDICATES
        assert all(e.startswith(f"obs:{state.game_tick}:") for e in candidate.evidence_ids)
        low, high = candidate.allowed_horizon_hours
        assert 0 < low <= high


def test_readback_missing_yields_exclusion_not_candidate() -> None:
    state = _state(pawns=[_pawn(1, downed=None)], things=None, resources={}, research={})
    result = generate_candidates(state, active_guardians=["TECHNOLOGY_RESEARCH", "MEDICAL_HEALTH"])
    assert result.candidates == []
    unavailable = {item.rule for item in result.exclusions if item.reason == "READBACK_UNAVAILABLE"}
    assert {"food.days", "food.meals", "logistics.forbidden_food", "medical.medicine"} <= unavailable
    assert {"population.downed", "research.active", "workforce.Cooking"} <= unavailable


def test_candidate_rejects_free_form_ids_and_non_commitment_domains() -> None:
    with pytest.raises(ValidationError):
        ObjectiveCandidate(
            objective_id="Build a killbox now!",
            domain=Domain.FOOD,
            completion_predicate_id="food.days_at_least",
            completion_args={"min_days": 3.0},
            allowed_horizon_hours=(1.0, 2.0),
            source_guardian="FOOD_AGRICULTURE",
        )
    with pytest.raises(ValidationError):
        ObjectiveCandidate(
            objective_id="power.margin_ok",
            domain=Domain.POWER,
            completion_predicate_id="food.days_at_least",
            completion_args={},
            allowed_horizon_hours=(1.0, 2.0),
            source_guardian="POWER_INFRASTRUCTURE",
        )


def test_active_domains_map_guardians() -> None:
    assert active_domains(["FOOD_AGRICULTURE"]) == {Domain.FOOD, Domain.LOGISTICS}
    assert active_domains(["HOSTILE_DEFENSE"]) == frozenset()
