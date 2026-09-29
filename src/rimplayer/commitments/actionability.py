"""Objective → verified Needle action paths (ADR-V2_1-HIERARCHY-THAW-03 §4.5).

Pure functions of ``ColonyState``. A path is an existing routed Needle tool plus the bound argument
that makes its routed intent move the commitment's completion predicate. Only intent kinds with
VERIFIED_EFFECT evidence on the pinned RIMAPI build (and inferred work-priority mode) count.
Commitment code never routes, emits or executes anything; it only describes and matches paths.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from rimplayer.state import ColonyState, research_project_allowlist
from rimplayer.work_policy import WorkPriorityMode, infer_work_priority_mode

NO_VERIFIED_ACTION_PATH = "NO_VERIFIED_ACTION_PATH"
ACTION_PATH_INEFFECTIVE = "ACTION_PATH_INEFFECTIVE"
# Block reasons the monitor must not clear just because the predicate became readable again.
STICKY_BLOCK_PREFIXES: tuple[str, ...] = (ACTION_PATH_INEFFECTIVE,)

# Capability evidence (artifacts/outcome_fixes/20260928_203234/CAPABILITY_MATRIX_ADDENDUM.json).
CAPABILITY_EVIDENCE: dict[str, str] = {
    "set_work_priority": (
        "ranked_work_priority VERIFIED_LIVE on manual-priorities saves only; "
        "0->n enable (work_type_toggle) ROUTE_PRESENT_UNVERIFIED"
    ),
    "set_research": "research VERIFIED_LIVE (Needle set_research, fresh readback)",
}

SURVIVAL_TECH_DEFAULT_PROJECT = "RecurveBow"

# Routed tools whose work type is fixed by capability_router (not by an argument).
FIXED_WORK_TOOLS: dict[str, str] = {
    "protect_critical_specialist": "Cooking",
    "reduce_food_consumption_pressure": "Cooking",
    "increase_hauling": "Hauling",
    "increase_food_stockpile": "Hauling",
    "protect_food_supply": "Hauling",
}
# Routed tools whose work type is the named argument (capability_router falls back to ``work``).
WORK_ARG_TOOLS: dict[str, str] = {"rebalance_work": "emphasis", "assign_backup_role": "role"}

NO_PATH_REASONS: dict[str, str] = {
    "logistics.no_forbidden_food": "no routed Needle tool emits set_forbidden (unforbid is food/day-0 owned)",
    "food.days_at_least": "no Needle intent moves food_days directly (crop/hunt paths SUBMITTED_UNVERIFIED)",
    "food.meals_at_least": "meal bills unrouted (bill_add GAME_REJECTED on this build)",
    "medical.medicine_at_least": "no Needle intent produces or acquires medicine",
    "population.none_downed": "tend / bed-rest are medical-reflex writes, not Needle intents",
}


@dataclass(frozen=True)
class ActionPath:
    tool: str
    intent_kind: str
    arg: str | None = None
    value: str | None = None

    def label(self) -> str:
        if self.arg is None:
            return self.tool
        return f"{self.tool} {self.arg}={self.value if self.value is not None else '<allowlisted>'}"


@dataclass(frozen=True)
class Actionability:
    predicate_id: str
    paths: tuple[ActionPath, ...]
    reason: str | None = None

    @property
    def actionable(self) -> bool:
        return self.reason is None and bool(self.paths)

    def labels(self) -> list[str]:
        return [path.label() for path in self.paths] if self.actionable else []


def _work_paths(work: str) -> tuple[ActionPath, ...]:
    paths = [
        ActionPath(tool, "set_work_priority", arg=arg, value=work) for tool, arg in WORK_ARG_TOOLS.items()
    ]
    paths.extend(
        ActionPath(tool, "set_work_priority") for tool, fixed in FIXED_WORK_TOOLS.items() if fixed == work
    )
    return tuple(paths)


def _research_paths() -> tuple[ActionPath, ...]:
    return (
        ActionPath("prioritize_survival_tech", "set_research"),
        ActionPath("change_research_priority", "set_research", arg="project"),
    )


def actionability(predicate_id: str, args: Mapping[str, Any], state: ColonyState) -> Actionability:
    if predicate_id == "workforce.work_type_covered":
        work = str(args.get("work") or "")
        paths = _work_paths(work)
        mode = infer_work_priority_mode(state.living())
        if mode != WorkPriorityMode.MANUAL_OBSERVED:
            return Actionability(
                predicate_id,
                paths,
                f"{NO_VERIFIED_ACTION_PATH}: set_work_priority verified only in manual mode (observed {mode.value})",
            )
        return Actionability(predicate_id, paths)
    if predicate_id == "research.any_target_active":
        if not research_project_allowlist(state):
            return Actionability(
                predicate_id, _research_paths(), f"{NO_VERIFIED_ACTION_PATH}: research allowlist unread"
            )
        return Actionability(predicate_id, _research_paths())
    detail = NO_PATH_REASONS.get(predicate_id, "no verified Needle action path")
    return Actionability(predicate_id, (), f"{NO_VERIFIED_ACTION_PATH}: {detail}")


def path_matches(path: ActionPath, tool: str, args: Mapping[str, Any], state: ColonyState) -> bool:
    """True when a Needle proposal ``tool(args)`` would route to this path's effect."""
    if tool != path.tool:
        return False
    if path.intent_kind == "set_research":
        if tool == "prioritize_survival_tech":
            project = str(args.get("project") or SURVIVAL_TECH_DEFAULT_PROJECT)
        else:
            project = str(args.get("project") or "")
        return bool(project) and project in research_project_allowlist(state)
    if path.arg is None:
        return True
    value = args.get(path.arg) or args.get("work")
    return value is not None and str(value) == path.value


def matching_path(
    result: Actionability, tool: str, args: Mapping[str, Any], state: ColonyState
) -> ActionPath | None:
    if not result.actionable:
        return None
    return next((path for path in result.paths if path_matches(path, tool, args, state)), None)


def primary_label(result: Actionability) -> str:
    return result.paths[0].label() if result.paths else ""
