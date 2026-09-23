from __future__ import annotations

from typing import Protocol

from rimplayer.planner.state import PlannerDecision, PlannerObservation, ToolDefinition


class BrainProvider(Protocol):
    async def decide(
        self,
        observation: PlannerObservation,
        tools: list[ToolDefinition],
    ) -> PlannerDecision:
        ...
