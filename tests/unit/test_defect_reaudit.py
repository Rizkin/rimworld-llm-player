"""Regression re-audit for C-7, C-10, C-11, C-12, E-3, R-3 and Needle presentation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter, breaker_key
from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.config import Settings
from rimplayer.intents import intent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult, FoodBand, Priority
from rimplayer.planner.capability_router import route_semantic_proposal
from rimplayer.planner.semantic_registry import (
    SEMANTIC_REGISTRY,
    get_tool,
    is_presented_eligible,
    presented_eligible_names,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.planner.validators import validate_decision
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState, DerivedMetrics, compute_derived, research_project_allowlist
from rimplayer.strategy.needle_context import OperationalDomain

# DUPLICATE aliases from NEEDLE_TOOL_MATRIX — must not be presented (one concept = one name).
_DUPLICATE_ALIASES = frozenset(
    {
        "choose_research_goal",
        "set_labour_emphasis",
        "prioritize_defenses",
        "prioritize_power",
        "prioritize_temperature_control",
        "prioritize_food_infrastructure",
        "prioritize_base_expansion",
        "delay_expansion",
    }
)

# Hidden until bill_add building_id path is live EFFECT_VERIFIED (C-10 / P005).
_HIDDEN_MEAL_TOOLS = frozenset({"increase_meal_production", "prioritize_food_infrastructure"})


def _obs(**kwargs: object) -> Any:
    from rimplayer.planner.state import PlannerObservation

    base: dict[str, object] = {
        "planner_request_id": "reaudit",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 0.8,
        "combat_capable": 2,
        "commander_brief": "brief",
        "hard_constraints": [],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_c7_planning_snapshot_immutable_under_live_mutation() -> None:
    """One planning cycle uses one immutable snapshot; observer mutation does not rewrite it."""
    live = ColonyState(
        game_tick=1000,
        derived=DerivedMetrics(living_colonists=3, food_days=2.0, food_band=FoodBand.BUILD_BUFFER),
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
    )
    planning_snapshot = live.model_copy(deep=True)
    # Simulate poll_fast mutating the observer's state object mid-cycle.
    live.game_tick = 2500
    live.derived = DerivedMetrics(living_colonists=2, food_days=0.1, food_band=FoodBand.CRITICAL)
    live.pawns = [{"id": 1}, {"id": 2}]
    assert planning_snapshot.game_tick == 1000
    assert planning_snapshot.derived.living_colonists == 3
    assert planning_snapshot.derived.food_days == 2.0
    assert len(planning_snapshot.pawns) == 3
    from rimplayer.planner.router import stale

    assert stale(1000, live, planning_snapshot) is True


def test_c10_meal_bill_tools_hidden_until_bill_add_effect_verified() -> None:
    """bill_add accepts building_id; meal tools stay off presentation until P005 EFFECT_VERIFIED."""
    authorize(
        "POST",
        "/api/v1/buildings/bills/add",
        semantic="bill_add",
        body={"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
        query={"building_id": 14502},
    )
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/buildings/bills/add",
            semantic="bill_add",
            body={"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
            query={"building_id": 14502, "extra": "nope"},
        )
    for name in _HIDDEN_MEAL_TOOLS:
        spec = get_tool(name)
        assert spec is not None
        assert is_presented_eligible(spec) is False
    assert "increase_meal_production" not in presented_eligible_names()
    meal = route_semantic_proposal(
        SemanticProposal(tool="increase_meal_production"),
        ColonyState(buildings=[{"def_name": "FueledStove", "id": 9}], bills=[]),
        "needle",
    )
    assert meal == []


def test_bill_add_query_building_id_required() -> None:
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/buildings/bills/add",
            semantic="bill_add",
            body={"recipe_def_name": "CookMealSimple"},
            query={},
        )


def test_c11_failed_draft_does_not_block_safety_undraft() -> None:
    arbiter = IntentArbiter()
    draft_on = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=1,
        target_pawn_ids=[1],
        idempotency_key="draft:1:on",
    )
    draft_off = intent(
        source="reflex",
        priority=Priority.P1_LETHAL,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": False}},
        created_game_tick=1,
        target_pawn_ids=[1],
        claim_ownership=False,
        idempotency_key="draft:1:off",
    )
    assert breaker_key(draft_on) == "set_draft:on"
    assert breaker_key(draft_off) == "set_draft:off"
    for _ in range(5):
        arbiter.mark_failure_for(draft_on)
    assert arbiter.decide(draft_on, 10) == ActionResult.CIRCUIT_OPEN
    assert arbiter.decide(draft_off, 10) is None


@pytest.mark.asyncio
async def test_c12_load_same_save_twice_posts_distinct_keys(tmp_path: Path) -> None:
    settings = Settings()
    settings.max_load_attempts_per_save = 1
    ledger = Ledger(tmp_path / "c12.sqlite3")
    manager = SaveManager(ledger, settings=settings, savedata=tmp_path)
    posted: list[str] = []

    class FakeExecutor:
        async def execute(self, item: Any) -> ActionResult:
            posted.append(item.idempotency_key)
            return ActionResult.SUCCESS

    result1 = await manager.load("rimplayer_A", FakeExecutor())  # type: ignore[arg-type]
    result2 = await manager.load("rimplayer_A", FakeExecutor())  # type: ignore[arg-type]
    assert result1 == ActionResult.SUCCESS
    assert result2 == ActionResult.SUCCESS
    assert len(posted) == 2
    assert posted[0] != posted[1]
    assert posted[0].startswith("load:rimplayer_A:1:")
    assert posted[1].startswith("load:rimplayer_A:2:")
    ledger.close()


def test_e3_food_days_uses_accessible_nutrition_and_excludes_forbidden() -> None:
    """Survival meals count; forbidden food does not (E-3)."""
    packs = _colony(
        day=0,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"critical_resources": {"food_summary": {"total_nutrition": 5.2, "meals_count": 0}}},
        things=[
            {
                "thing_id": i,
                "def_name": "MealSurvivalPack",
                "categories": ["FoodMeals"],
                "is_forbidden": False,
                "stack_count": 1,
            }
            for i in range(12)
        ],
    )
    # 12 × 0.9 / (3 × 1.6) = 2.25 days — not the misleading LOW 1.08 from total_nutrition.
    assert packs.derived.edible_nutrition == pytest.approx(10.8)
    assert packs.derived.food_days == pytest.approx(2.25)
    assert packs.derived.food_band == FoodBand.BUILD_BUFFER
    assert packs.derived.accessible_food_stacks == 12

    forbidden_only = _colony(
        day=0,
        pawns=[{"id": 1}],
        resources={"critical_resources": {"food_summary": {"total_nutrition": 16.64}}},
        things=[
            {
                "thing_id": 1,
                "def_name": "MealSurvivalPack",
                "categories": ["FoodMeals"],
                "is_forbidden": True,
                "stack_count": 10,
            }
        ],
    )
    assert forbidden_only.derived.edible_nutrition == 0.0
    assert forbidden_only.derived.food_days == 0.0
    assert forbidden_only.derived.forbidden_food_stacks == 1
    assert forbidden_only.derived.accessible_food_stacks == 0


def test_r3_research_defname_must_be_in_live_allowlist_before_intent() -> None:
    colony = ColonyState(
        game_tick=5000,
        research={"projects": [{"name": "RecurveBow"}, {"name": "Smithing"}]},
        raw_strategic={
            "/api/v1/research/tree": {
                "projects": [{"name": "RecurveBow"}, {"name": "Smithing"}]
            }
        },
    )
    assert research_project_allowlist(colony) == frozenset({"RecurveBow", "Smithing"})
    ok = route_semantic_proposal(
        SemanticProposal(tool="change_research_priority", args={"project": "RecurveBow"}),
        colony,
        "needle",
    )
    assert len(ok) == 1 and ok[0].kind == "set_research"
    bad = route_semantic_proposal(
        SemanticProposal(tool="change_research_priority", args={"project": "NotARealProject"}),
        colony,
        "needle",
    )
    assert bad == []
    empty = route_semantic_proposal(
        SemanticProposal(tool="change_research_priority", args={"project": "RecurveBow"}),
        ColonyState(game_tick=1),
        "needle",
    )
    assert empty == []
    issues = validate_decision(
        PlannerDecision(
            proposals=[SemanticProposal(tool="change_research_priority", args={"project": "Nope"})]
        ),
        colony,
    )
    assert any(i.startswith("research_def_not_allowlisted") for i in issues)


def test_needle_duplicates_and_unrouted_never_presented() -> None:
    for name in _DUPLICATE_ALIASES:
        spec = get_tool(name)
        assert spec is not None
        assert is_presented_eligible(spec) is False
        assert name not in presented_eligible_names()
    catalogue = {tool.name for tool in NEEDLE_CATALOGUE_TOOLS}
    assert _DUPLICATE_ALIASES.isdisjoint(catalogue)
    assert _HIDDEN_MEAL_TOOLS.isdisjoint(catalogue)
    unrouted = {item.name for item in SEMANTIC_REGISTRY if not is_presented_eligible(item)}
    assert unrouted
    for domain in (
        OperationalDomain.FOOD,
        OperationalDomain.LABOUR,
        OperationalDomain.RESEARCH,
        OperationalDomain.GENERAL,
    ):
        result = retrieve_semantic_tools(_obs(), domain=domain)
        assert unrouted.isdisjoint(result.names)
        assert _DUPLICATE_ALIASES.isdisjoint(result.names)
    assert unrouted.isdisjoint(catalogue)
    # Invariant: unrouted_visible_to_Needle = 0
    assert len(catalogue & unrouted) == 0


def _colony(**kwargs: object) -> ColonyState:
    state = ColonyState(**kwargs)  # type: ignore[arg-type]
    state.derived = compute_derived(state)
    return state
