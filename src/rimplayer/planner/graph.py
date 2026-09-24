from __future__ import annotations

from typing import Any

from rimplayer.config import Settings
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.needle import NeedlePlanner
from rimplayer.planner.router import run_route
from rimplayer.planner.state import GraphState, PlannerObservation
from rimplayer.state import ColonyState


async def plan(
    observation: PlannerObservation,
    colony: ColonyState,
    settings: Settings,
    needle: NeedlePlanner,
    cloud: CloudPlanner,
    *,
    canonical_alerts: list[Any] | None = None,
    knowledge_lines: list[str] | None = None,
    rag_line_builder: Any | None = None,
) -> GraphState:
    graph_state = GraphState(
        snapshot_id=observation.planner_request_id,
        observation_tick=observation.observation_game_tick,
        observation=observation,
    )
    decision, route, needle_decision = await run_route(
        observation,
        colony,
        settings,
        needle,
        cloud,
        canonical_alerts=canonical_alerts,
        knowledge_lines=knowledge_lines,
        rag_line_builder=rag_line_builder,
    )
    graph_state.need_planning = route != "none"
    if needle_decision is not None:
        graph_state.needle_proposal = needle_decision
        graph_state.needle_confidence = needle_decision.confidence
    if route == "cloud":
        graph_state.cloud_proposal = decision
        graph_state.escalation_reason = decision.escalation_reason or (
            decision.raw.get("escalation_reason") if decision.raw else None
        )
    graph_state.final_proposals = list(decision.proposals)
    graph_state.validation_results = [str(item) for item in (decision.raw.get("validation") or [])]
    return graph_state
