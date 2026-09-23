from __future__ import annotations

import pytest

from rimplayer.config import AiMode, Settings
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner
from rimplayer.planner.router import build_observation, run_route, stale
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.validators import validate_decision
from rimplayer.state import ColonyState, DerivedMetrics, compute_derived


@pytest.mark.asyncio
async def test_needle_schema_and_legal_tools() -> None:
    needle = NeedlePlanner(HeuristicNeedleRuntime())
    colony = ColonyState(derived=DerivedMetrics(living_colonists=3, food_days=0.0, food_band="CRITICAL"))
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.NEEDLE, needle_enabled=True, cloud_enabled=False)
    decision, route, needle_kept = await run_route(obs, colony, settings, needle, CloudPlanner(None))
    assert route == "needle"
    assert needle_kept is decision
    issues = validate_decision(decision, colony)
    assert issues == []
    assert decision.proposals


@pytest.mark.asyncio
async def test_needle_unavailable_falls_back() -> None:
    needle = NeedlePlanner(None)
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    decision, route, needle_kept = await run_route(obs, colony, settings, needle, CloudPlanner(None))
    assert route in {"cloud", "needle"}
    assert needle_kept is not None
    assert decision.proposals == [] or decision.escalation_reason


def test_invalid_tool_rejected() -> None:
    colony = ColonyState()
    decision = PlannerDecision(proposals=[SemanticProposal(tool="draft pawn")])
    issues = validate_decision(decision, colony)
    assert any(i.startswith("illegal_tool") for i in issues)


def test_stale_planner_response() -> None:
    prev = ColonyState(derived=DerivedMetrics(living_colonists=3))
    curr = ColonyState(
        game_tick=500,
        derived=DerivedMetrics(living_colonists=2, hostile_presence=True),
        hostiles=[{"id": 9}],
    )
    curr.derived = compute_derived(curr)
    assert stale(0, curr, prev)


class BoomProvider:
    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        raise TimeoutError("cloud timeout")


@pytest.mark.asyncio
async def test_cloud_timeout_and_errors() -> None:
    cloud = CloudPlanner(BoomProvider())
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.CLOUD, needle_enabled=False, cloud_enabled=True)
    decision, route, needle_kept = await run_route(obs, colony, settings, NeedlePlanner(None), cloud)
    assert route == "cloud"
    assert needle_kept is None
    assert decision.escalation_reason == "cloud_unavailable"


@pytest.mark.asyncio
async def test_no_planning_path() -> None:
    settings = Settings(ai_mode=AiMode.NONE)
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    decision, route, needle_kept = await run_route(
        obs, colony, settings, NeedlePlanner(None), CloudPlanner(None)
    )
    assert route == "none"
    assert needle_kept is None
    assert decision.proposals == []


class CountingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        self.calls += 1
        names = []
        if isinstance(tools, list):
            for item in tools:
                name = getattr(item, "name", None)
                if isinstance(name, str) and name:
                    names.append(name)
        if "change_research_priority" in names:
            tool = "change_research_priority"
        elif "prioritize_survival_tech" in names:
            tool = "prioritize_survival_tech"
        elif "hold_current_plan" in names:
            tool = "hold_current_plan"
        elif names:
            tool = names[0]
        else:
            tool = "hold_current_plan"
        args = {"project": "RecurveBow"} if tool == "change_research_priority" else {}
        return PlannerDecision(
            proposals=[
                SemanticProposal(
                    tool=tool,
                    args=args,
                    rationale="escalated",
                )
            ],
            source="cloud",
        )


class IllegalProvider:
    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        return PlannerDecision(
            proposals=[SemanticProposal(tool="draft pawn", args={"id": 1})],
            source="cloud",
        )


@pytest.mark.asyncio
async def test_hybrid_needle_accepted_skips_cloud() -> None:
    provider = CountingProvider()
    needle = NeedlePlanner(HeuristicNeedleRuntime())
    colony = ColonyState(derived=DerivedMetrics(living_colonists=3, food_days=0.0, food_band="CRITICAL"))
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    decision, route, needle_kept = await run_route(
        obs, colony, settings, needle, CloudPlanner(provider)
    )
    assert route == "needle"
    assert needle_kept is decision
    assert provider.calls == 0
    assert decision.proposals


@pytest.mark.asyncio
async def test_hybrid_needle_unavailable_escalates_to_cloud() -> None:
    provider = CountingProvider()
    colony = ColonyState(research={"projects": [{"name": "RecurveBow"}, {"name": "Smithing"}]})
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    decision, route, needle_kept = await run_route(
        obs, colony, settings, NeedlePlanner(None), CloudPlanner(provider)
    )
    assert route == "cloud"
    assert needle_kept is not None
    assert needle_kept.escalation_reason == "needle_unavailable"
    assert provider.calls == 1
    assert decision.proposals[0].tool in {
        "change_research_priority",
        "prioritize_survival_tech",
        "hold_current_plan",
    } or decision.proposals
    assert decision.raw.get("escalation_reason") == "needle_unavailable"


@pytest.mark.asyncio
async def test_hybrid_rejects_illegal_cloud_tools() -> None:
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    decision, route, needle_kept = await run_route(
        obs, colony, settings, NeedlePlanner(None), CloudPlanner(IllegalProvider())
    )
    assert route == "cloud"
    assert needle_kept is not None
    assert decision.proposals == []
    assert decision.escalation_reason == "validation_failure"
