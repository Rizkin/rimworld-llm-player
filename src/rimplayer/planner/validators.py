from __future__ import annotations

from rimplayer.planner.commitment_slots import ILLEGAL_TOOL, slot_arg_issue
from rimplayer.planner.semantic_registry import (
    ADVANCE_COMMITMENT_TOOL,
    MEAL_BILL_TOOL,
    all_tool_names,
    meal_bill_issue,
    meal_bill_tool_exposed,
    reserved_work_issue,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.state import ColonyState, research_project_allowlist

LEGAL_TOOLS = set(all_tool_names())


class ValidationError(ValueError):
    pass


def validate_decision(
    decision: PlannerDecision,
    colony: ColonyState,
    *,
    candidate_tools: list[str] | None = None,
) -> list[str]:
    issues: list[str] = []
    allowed = set(candidate_tools) if candidate_tools is not None else LEGAL_TOOLS
    allowlist = research_project_allowlist(colony)
    for proposal in decision.proposals:
        if proposal.tool == ADVANCE_COMMITMENT_TOOL:
            # Legal only when this cycle presented it (flag effective and a slot bound); otherwise the
            # same illegal_tool issue as any tool outside LEGAL_TOOLS.
            if candidate_tools is None or proposal.tool not in allowed:
                issues.append(ILLEGAL_TOOL)
            elif (issue := slot_arg_issue(proposal.args)) is not None:
                issues.append(issue)
            continue
        if proposal.tool not in LEGAL_TOOLS:
            issues.append(f"illegal_tool:{proposal.tool}")
        elif candidate_tools is not None and proposal.tool not in allowed:
            issues.append(f"out_of_candidates:{proposal.tool}")
        if (reserved := reserved_work_issue(proposal.args)) is not None:
            issues.append(reserved)
        if proposal.tool == MEAL_BILL_TOOL and meal_bill_tool_exposed():
            if (meal := meal_bill_issue(proposal.args, colony)) is not None:
                issues.append(meal)
        if proposal.tool in {
            "choose_research_goal",
            "change_research_priority",
            "prioritize_survival_tech",
        }:
            project = proposal.args.get("project")
            if proposal.tool == "prioritize_survival_tech" and project in {None, ""}:
                project = "RecurveBow"
            if not isinstance(project, str) or not project:
                issues.append(f"invalid_args:{proposal.tool}")
            elif not allowlist or project not in allowlist:
                issues.append(f"research_def_not_allowlisted:{project}")
        if proposal.tool == "set_food_buffer_target":
            days = proposal.args.get("days")
            if days is not None and not isinstance(days, (int, float)):
                issues.append("invalid_args:set_food_buffer_target")
    if _conflicts(decision.proposals):
        issues.append("conflicting_actions")
    if colony.derived.hostile_presence or colony.derived.fire_emergency:
        if any(p.tool in {"prioritize_base_expansion", "expand_shelter"} for p in decision.proposals):
            issues.append("violates_safety_floor")
    return issues


def _conflicts(proposals: list[SemanticProposal]) -> bool:
    postures = {p.args.get("posture") for p in proposals if p.tool == "set_expansion_posture"}
    return "expand" in postures and "delay" in postures


def should_escalate(
    decision: PlannerDecision,
    issues: list[str],
    *,
    min_confidence: float | None,
    escalate_low_confidence: bool,
    escalate_empty: bool,
    escalate_validation: bool,
    complex_state: bool,
) -> str | None:
    if decision.escalate:
        return decision.escalation_reason or "model_uncertainty"
    if escalate_empty and not decision.proposals:
        return "empty_tool_selection"
    if escalate_validation and issues:
        return "validation_failure:" + ",".join(issues)
    if (
        escalate_low_confidence
        and min_confidence is not None
        and decision.confidence is not None
        and decision.confidence < min_confidence
    ):
        return "low_confidence"
    if complex_state:
        return "complex_state"
    return None
