from __future__ import annotations

import pytest

from rimplayer.config import AiMode, Settings
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.graph import compile_graph, plan
from rimplayer.planner.needle import NeedlePlanner
from rimplayer.planner.router import build_observation
from rimplayer.state import ColonyState


@pytest.mark.asyncio
async def test_langgraph_optional_and_no_plan() -> None:
    compile_graph()
    settings = Settings(ai_mode=AiMode.NONE)
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    graph_state = await plan(obs, colony, settings, NeedlePlanner(None), CloudPlanner(None))
    assert graph_state.need_planning is False
    assert graph_state.final_proposals == []
    assert graph_state.needle_proposal is None
    assert graph_state.cloud_proposal is None


@pytest.mark.asyncio
async def test_hybrid_graph_keeps_needle_on_cloud_escalate() -> None:
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    colony = ColonyState()
    obs = build_observation(colony, [], [])
    graph_state = await plan(obs, colony, settings, NeedlePlanner(None), CloudPlanner(None))
    assert graph_state.need_planning is True
    assert graph_state.needle_proposal is not None
    assert graph_state.needle_proposal.escalation_reason == "needle_unavailable"
    assert graph_state.cloud_proposal is not None
    assert graph_state.final_proposals == []
    assert graph_state.escalation_reason in {"cloud_unavailable", "needle_unavailable"}
