from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PlannerObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planner_request_id: str
    observation_game_tick: int
    day: int
    priorities: list[str] = Field(default_factory=list)
    environment: list[str] = Field(default_factory=list)
    population: int = 0
    food_days: float = 0.0
    temperature: float | None = None
    construction_backlog: int = 0
    combat_capable: int = 0
    health: dict[str, Any] = Field(default_factory=dict)
    mood_risks: list[str] = Field(default_factory=list)
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    active_alerts: list[dict[str, Any]] = Field(default_factory=list)
    recent_alert_transitions: list[dict[str, Any]] = Field(default_factory=list)
    resources: dict[str, Any] = Field(default_factory=dict)
    shelter: dict[str, Any] = Field(default_factory=dict)
    production: dict[str, Any] = Field(default_factory=dict)
    power: dict[str, Any] = Field(default_factory=dict)
    research: dict[str, Any] = Field(default_factory=dict)
    defenses: dict[str, Any] = Field(default_factory=dict)
    threats: list[str] = Field(default_factory=list)
    named_spatial_candidates: list[str] = Field(default_factory=list)
    unresolved_tasks: list[str] = Field(default_factory=list)
    recent_strategic_decisions: list[str] = Field(default_factory=list)
    suppressed_failures: list[str] = Field(default_factory=list)
    semantic_tools: list[str] = Field(default_factory=list)
    strategy_cards: list[dict[str, Any]] = Field(default_factory=list)
    commander_brief: str = ""
    hard_constraints: list[str] = Field(default_factory=list)
    # Phase 2 Needle-only inputs; excluded from dumps so cloud prompts / hashes stay unchanged.
    active_commitments: list[str] = Field(default_factory=list, exclude=True)
    monitoring_signals: list[str] = Field(default_factory=list, exclude=True)
    # THAW-03 Needle-only inputs (flag commitment_actions_enabled); excluded like the Phase 2 fields.
    commitment_targets: list[str] = Field(default_factory=list, exclude=True)
    commitment_tools: list[str] = Field(default_factory=list, exclude=True)
    # Phase 4 Needle-only inputs (strategic_digest_enabled / scene_graph_enabled); excluded likewise.
    digest_lines: list[str] = Field(default_factory=list, exclude=True)
    scene_lines: list[str] = Field(default_factory=list, exclude=True)


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class SemanticProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""


class PlannerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposals: list[SemanticProposal] = Field(default_factory=list)
    confidence: float | None = None
    escalate: bool = False
    escalation_reason: str | None = None
    source: str = "none"
    raw: dict[str, Any] = Field(default_factory=dict)


class GraphState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    observation_tick: int
    observation: PlannerObservation
    need_planning: bool = False
    needle_proposal: PlannerDecision | None = None
    needle_confidence: float | None = None
    escalation_reason: str | None = None
    cloud_proposal: PlannerDecision | None = None
    validation_results: list[str] = Field(default_factory=list)
    final_proposals: list[SemanticProposal] = Field(default_factory=list)
