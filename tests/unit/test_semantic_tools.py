"""Offline tests for Needle semantic tool retrieval and capability routing."""

from __future__ import annotations

from rimplayer.models import EnvironmentClass, FoodBand
from rimplayer.planner.capability_router import route_semantic_proposal, route_semantic_proposals
from rimplayer.planner.semantic_registry import (
    SEMANTIC_REGISTRY,
    is_presented_eligible,
    presented_eligible_count,
    registry_size,
)
from rimplayer.planner.state import PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import (
    COMPLEX_MAX,
    NORMAL_MAX,
    NORMAL_MIN,
    retrieve_semantic_tools,
)
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS, SEMANTIC_TOOLS, tool_names
from rimplayer.state import ColonyState, DerivedMetrics, SpatialCandidate
from rimplayer.strategy.needle_context import (
    NeedleContextBuilder,
    OperationalDomain,
    request_from_observation,
)


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "t1",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 0.8,
        "combat_capable": 2,
        "commander_brief": "Commander policy. Objectives: Stabilize food buffer",
        "hard_constraints": [],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_registry_size_in_target_band() -> None:
    size = registry_size()
    assert 40 <= size <= 100
    assert len(SEMANTIC_TOOLS) == size
    assert len(tool_names()) == size
    assert presented_eligible_count() == sum(1 for item in SEMANTIC_REGISTRY if item.routed)
    assert len(NEEDLE_CATALOGUE_TOOLS) == presented_eligible_count()
    assert presented_eligible_count() < size
    assert "expand_crops" in tool_names()
    assert "increase_meal_production" in tool_names()
    assert "hold_current_plan" in tool_names()
    assert "raise_food_buffer" not in tool_names()


def test_unrouted_tools_never_presented() -> None:
    unrouted = {item.name for item in SEMANTIC_REGISTRY if not is_presented_eligible(item)}
    assert unrouted
    for domain in OperationalDomain:
        result = retrieve_semantic_tools(_obs(), domain=domain)
        assert all(is_presented_eligible(item) for item in result.candidates)
        assert unrouted.isdisjoint(result.names)
    catalogue_names = {tool.name for tool in NEEDLE_CATALOGUE_TOOLS}
    assert unrouted.isdisjoint(catalogue_names)
    assert all(is_presented_eligible(item) for item in SEMANTIC_REGISTRY if item.name in catalogue_names)


def test_meta_actions_preferred_in_candidates() -> None:
    for domain in (
        OperationalDomain.FOOD,
        OperationalDomain.LABOUR,
        OperationalDomain.DEFENSE,
        OperationalDomain.GENERAL,
    ):
        result = retrieve_semantic_tools(_obs(), domain=domain)
        assert "hold_current_plan" in result.names
        assert "mark_objective_blocked" in result.names
        assert "request_strategic_review" in result.names


def test_domain_filter_food_prefers_food_and_labour() -> None:
    result = retrieve_semantic_tools(_obs(food_days=0.6), domain=OperationalDomain.FOOD)
    domains = {item.domain for item in result.candidates}
    assert "FOOD" in domains or "LABOUR" in domains
    assert "META" in domains
    assert all(item.domain in {"FOOD", "LABOUR", "PRODUCTION", "META", "GENERAL"} for item in result.candidates)


def test_candidate_count_bounds() -> None:
    for domain in OperationalDomain:
        result = retrieve_semantic_tools(_obs(), domain=domain)
        assert NORMAL_MIN <= len(result.candidates) <= NORMAL_MAX
        complex_result = retrieve_semantic_tools(
            _obs(food_days=0.2, threats=["hostiles"], construction_backlog=8),
            domain=domain,
            complex_call=True,
        )
        assert NORMAL_MIN <= len(complex_result.candidates) <= COMPLEX_MAX


def test_hold_current_plan_always_present() -> None:
    result = retrieve_semantic_tools(_obs())
    assert "hold_current_plan" in result.names


def test_precondition_strips_impossible_hunting() -> None:
    colony = ColonyState(
        derived=DerivedMetrics(
            living_colonists=3,
            cook_candidates=2,
            grower_candidates=2,
            combat_capable_colonists=0,
            food_days=0.5,
            food_band=FoodBand.CRITICAL,
        ),
        raw_strategic={"/api/v1/map/animals": {"animals": []}},
    )
    result = retrieve_semantic_tools(
        _obs(food_days=0.5, combat_capable=0),
        domain=OperationalDomain.FOOD,
        colony=colony,
        commander_policy=[],
    )
    assert "start_hunting" not in result.names
    assert any(item.startswith("start_hunting:") for item in result.stripped)


def test_policy_strips_hunting() -> None:
    result = retrieve_semantic_tools(
        _obs(hard_constraints=["Do not hunt wildlife."]),
        domain=OperationalDomain.FOOD,
    )
    assert "start_hunting" not in result.names


def test_needle_context_never_dumps_full_registry() -> None:
    names = [item.name for item in SEMANTIC_REGISTRY]
    assert len(names) > 20
    candidates = retrieve_semantic_tools(_obs(food_days=0.7)).names
    built = NeedleContextBuilder().build(
        request_from_observation(_obs(food_days=0.7), candidate_tools=candidates)
    )
    assert "TOOLS " in built.text
    assert built.text.count("|") + 1 <= 10 or built.text.split("TOOLS ", 1)[1].count("|") < 10
    for name in names:
        if name not in candidates and name not in built.text:
            continue
    # Full dump of every registry name must not appear as a JSON schema blob.
    assert '"parameters"' not in built.text
    assert "Schemas:" not in built.text
    visible = built.text.split("TOOLS ", 1)[1].splitlines()[0]
    for name in names:
        if name not in candidates:
            assert name not in visible


def test_raise_food_buffer_split_routing() -> None:
    colony = ColonyState(
        game_tick=5000,
        map_id=0,
        derived=DerivedMetrics(living_colonists=2, cook_candidates=1, food_days=0.4, food_band=FoodBand.CRITICAL),
        pawns=[{"id": 11, "name": "Cook"}, {"id": 12, "name": "Grow"}],
        buildings=[{"def_name": "FueledStove"}],
        bills=[],
        candidates=[
            SpatialCandidate(
                name="farm_A",
                valid=True,
                cells=[{"x": 10, "z": 10}, {"x": 14, "z": 14}],
            )
        ],
    )
    # C-10: meal bill tool is registered but not presented/routed until bill_add works.
    meal_tool = next(item for item in SEMANTIC_REGISTRY if item.name == "increase_meal_production")
    assert is_presented_eligible(meal_tool) is False
    meal = route_semantic_proposal(
        SemanticProposal(tool="increase_meal_production"),
        colony,
        "needle",
    )
    assert meal == []

    crops = route_semantic_proposal(
        SemanticProposal(tool="expand_crops", args={"crop_bias": "fast"}),
        colony,
        "needle",
    )
    assert any(item.semantic == "growing_zone_create" for item in crops)
    plant = next(
        item.args.get("body", {}).get("plant_def")
        for item in crops
        if item.semantic == "growing_zone_create"
    )
    assert plant == "Plant_Potato"

    hunt = route_semantic_proposals(
        [SemanticProposal(tool="start_hunting")],
        ColonyState(
            game_tick=5000,
            map_id=0,
            derived=DerivedMetrics(living_colonists=1, combat_capable_colonists=1),
            pawns=[{"id": 7, "name": "Hunter", "position": {"x": 0, "z": 0}}],
            raw_strategic={
                "/api/v1/map/animals": {
                    "animals": [{"id": 99, "position": {"x": 2, "z": 2}, "def_name": "Hare"}]
                }
            },
        ),
        "needle",
    )
    assert any(item.semantic == "safe_hunt" for item in hunt)


def test_meta_tools_emit_no_intents() -> None:
    colony = ColonyState(pawns=[{"id": 1}])
    for name in ("hold_current_plan", "mark_objective_blocked", "request_strategic_review", "request_grand_review"):
        assert route_semantic_proposal(SemanticProposal(tool=name), colony, "needle") == []


def test_stub_domain_tools_emit_no_intents() -> None:
    colony = ColonyState(pawns=[{"id": 1}])
    assert route_semantic_proposal(SemanticProposal(tool="strengthen_defense"), colony, "needle") == []
    assert route_semantic_proposal(SemanticProposal(tool="advance_royalty_goal"), colony, "needle") == []


def test_no_practical_farming_strips_expand_crops() -> None:
    colony = ColonyState(
        environment=[EnvironmentClass.NO_PRACTICAL_FARMING],
        derived=DerivedMetrics(living_colonists=3, grower_candidates=2, cook_candidates=1),
    )
    result = retrieve_semantic_tools(_obs(), domain=OperationalDomain.FOOD, colony=colony)
    assert "expand_crops" not in result.names
