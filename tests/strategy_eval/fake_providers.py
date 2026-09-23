"""Fake Grand / Commander providers for Tier-1 strategic quality eval (P50-02).

Scripted, fixture-addressable. No RIMAPI. No live cloud.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from rimplayer.strategy.models import (
    ObjectiveCategory,
    ObjectiveStatus,
    StrategicObjective,
    SuccessMetric,
)

# Objective contract fields required on every Commander objective (P50-02).
OBJECTIVE_CONTRACT_FIELDS: frozenset[str] = frozenset(
    {
        "objective_id",
        "category",
        "title",
        "description",
        "priority",
        "status",
        "success_metric",
        "target_day",
        "hard_dependencies",
        "blocked_reason",
        "created_day",
        "completed_day",
    }
)

NEEDLE_OBJECTIVE_FIELDS: frozenset[str] = frozenset(
    {"objective_id", "title", "status", "blocked_reason", "availability"}
)


def prompt_fingerprint(compiled_prompt: str) -> str:
    return hashlib.sha256(compiled_prompt.encode("utf-8")).hexdigest()


def compile_prompt(layer: str, state: dict[str, Any]) -> str:
    """Deterministic compiled prompt from structured state (metamorphic stable)."""
    payload = {"layer": layer, "state": state}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@dataclass
class StrategyPairCase:
    case_id: str
    layer: str  # GRAND | COMMANDER
    state: dict[str, Any]
    required_goal_categories: list[str] = field(default_factory=list)
    expected_changed_fields: list[str] = field(default_factory=list)
    expected_stable_fields: list[str] = field(default_factory=list)
    prior_output: dict[str, Any] | None = None


@dataclass
class ProviderResult:
    case_id: str
    layer: str
    compiled_prompt: str
    prompt_fingerprint: str
    output: dict[str, Any]
    assertions_ok: bool
    assertion_notes: list[str] = field(default_factory=list)


def needle_objective_view(objective: StrategicObjective | dict[str, Any]) -> dict[str, Any]:
    """Needle may see objective / blocker / availability only."""
    if isinstance(objective, StrategicObjective):
        data = objective.model_dump(mode="json")
    else:
        data = dict(objective)
    availability = "AVAILABLE"
    status = str(data.get("status") or "")
    if status == ObjectiveStatus.BLOCKED.value or data.get("blocked_reason"):
        availability = "BLOCKED"
    elif status in {ObjectiveStatus.SUCCESS.value, ObjectiveStatus.CANCELLED.value}:
        availability = "CLOSED"
    return {
        "objective_id": data.get("objective_id"),
        "title": data.get("title"),
        "status": data.get("status"),
        "blocked_reason": data.get("blocked_reason"),
        "availability": availability,
    }


def assert_objective_contract(objective: dict[str, Any]) -> list[str]:
    missing = sorted(OBJECTIVE_CONTRACT_FIELDS - set(objective))
    notes: list[str] = []
    if missing:
        notes.append(f"missing_contract_fields:{','.join(missing)}")
    if "success_metric" in objective and not isinstance(objective["success_metric"], dict):
        notes.append("success_metric_not_object")
    return notes


class FakeGrandProvider:
    """Scripted Grand doctrine emitter — fixture-addressable by case_id."""

    def __init__(self, fixtures: dict[str, dict[str, Any]] | None = None) -> None:
        self._fixtures = fixtures or {}

    def decide(self, case: StrategyPairCase) -> ProviderResult:
        prompt = compile_prompt("GRAND", case.state)
        fp = prompt_fingerprint(prompt)
        if case.case_id in self._fixtures:
            output = dict(self._fixtures[case.case_id])
        else:
            output = self._scripted(case)
        notes = self._assert(case, output)
        return ProviderResult(
            case_id=case.case_id,
            layer="GRAND",
            compiled_prompt=prompt,
            prompt_fingerprint=fp,
            output=output,
            assertions_ok=not notes,
            assertion_notes=notes,
        )

    def _scripted(self, case: StrategyPairCase) -> dict[str, Any]:
        food = float(case.state.get("food_days") or 0)
        pop = int(case.state.get("population") or 0)
        goals = list(case.required_goal_categories) or ["SURVIVAL", "INFRASTRUCTURE"]
        if food < 3:
            goals = ["SURVIVAL", *goals]
        return {
            "doctrine_status": "ACTIVE",
            "goal_categories": list(dict.fromkeys(goals)),
            "population_minimum": max(1, min(pop, 3)),
            "food_reserve_days": max(4.0, food),
            "hard_constraints": ["NO_RISKY_COMBAT"] if case.state.get("under_attack") else [],
            "short_rationale": f"scripted grand for {case.case_id}",
            "changed_fields": list(case.expected_changed_fields),
            "stable_fields": list(case.expected_stable_fields) or ["doctrine_status"],
        }

    def _assert(self, case: StrategyPairCase, output: dict[str, Any]) -> list[str]:
        notes: list[str] = []
        cats = {str(c) for c in output.get("goal_categories") or []}
        for req in case.required_goal_categories:
            if req not in cats:
                notes.append(f"missing_goal_category:{req}")
        if case.prior_output and case.expected_stable_fields:
            for key in case.expected_stable_fields:
                if case.prior_output.get(key) != output.get(key):
                    notes.append(f"unstable_field:{key}")
        if case.prior_output and case.expected_changed_fields:
            for key in case.expected_changed_fields:
                if case.prior_output.get(key) == output.get(key):
                    notes.append(f"unchanged_field:{key}")
        return notes


class FakeCommanderProvider:
    """Scripted Commander epoch-plan emitter with objective contract fields."""

    def __init__(self, fixtures: dict[str, dict[str, Any]] | None = None) -> None:
        self._fixtures = fixtures or {}

    def decide(self, case: StrategyPairCase) -> ProviderResult:
        prompt = compile_prompt("COMMANDER", case.state)
        fp = prompt_fingerprint(prompt)
        if case.case_id in self._fixtures:
            output = dict(self._fixtures[case.case_id])
        else:
            output = self._scripted(case)
        notes = self._assert(case, output)
        for obj in output.get("objectives") or []:
            notes.extend(assert_objective_contract(obj))
            needle = needle_objective_view(obj)
            extra = set(needle) - NEEDLE_OBJECTIVE_FIELDS
            if extra:
                notes.append(f"needle_leak:{sorted(extra)}")
        return ProviderResult(
            case_id=case.case_id,
            layer="COMMANDER",
            compiled_prompt=prompt,
            prompt_fingerprint=fp,
            output=output,
            assertions_ok=not notes,
            assertion_notes=notes,
        )

    def _scripted(self, case: StrategyPairCase) -> dict[str, Any]:
        day = float(case.state.get("day") or 1.0)
        food = float(case.state.get("food_days") or 4.0)
        categories = list(case.required_goal_categories) or [
            ObjectiveCategory.SURVIVAL.value,
            ObjectiveCategory.INFRASTRUCTURE.value,
            ObjectiveCategory.ECONOMY.value,
        ]
        while len(categories) < 3:
            categories.append(ObjectiveCategory.TECHNOLOGY.value)
        objectives: list[dict[str, Any]] = []
        for idx, cat in enumerate(categories[:5], start=1):
            blocked = None
            status = ObjectiveStatus.ACTIVE.value
            if case.state.get("medicine", 1) <= 0 and cat == ObjectiveCategory.SURVIVAL.value and idx == 1:
                # Keep food objective active; medicine gap as separate blocked when requested.
                pass
            if case.state.get("block_research") and cat == ObjectiveCategory.TECHNOLOGY.value:
                blocked = "CAPABILITY_MISSING"
                status = ObjectiveStatus.BLOCKED.value
            try:
                category = ObjectiveCategory(cat)
            except ValueError:
                category = ObjectiveCategory.SURVIVAL
            obj = StrategicObjective(
                objective_id=f"{case.case_id}.obj{idx}",
                category=category,
                title=f"{cat} objective {idx}",
                description=f"Scripted {cat} objective for fixture {case.case_id}",
                priority=idx,
                status=ObjectiveStatus(status),
                success_metric=SuccessMetric(
                    name="food_days" if cat == ObjectiveCategory.SURVIVAL.value else f"metric_{cat.lower()}",
                    target_value=food if cat == ObjectiveCategory.SURVIVAL.value else float(idx),
                    unit="days" if cat == ObjectiveCategory.SURVIVAL.value else "count",
                ),
                target_day=day + 2.0,
                hard_dependencies=[],
                blocked_reason=blocked,
                created_day=day,
                completed_day=None,
            )
            objectives.append(obj.model_dump(mode="json"))
        return {
            "epoch_id": f"epoch-{case.case_id}",
            "goal_categories": categories,
            "objectives": objectives,
            "needle_operating_brief": "hold food; no combat escalation",
            "short_rationale": f"scripted commander for {case.case_id}",
            "changed_fields": list(case.expected_changed_fields),
            "stable_fields": list(case.expected_stable_fields) or ["epoch_id"],
        }

    def _assert(self, case: StrategyPairCase, output: dict[str, Any]) -> list[str]:
        notes: list[str] = []
        cats = {str(c) for c in output.get("goal_categories") or []}
        for req in case.required_goal_categories:
            if req not in cats:
                notes.append(f"missing_goal_category:{req}")
        objs = output.get("objectives") or []
        if len(objs) < 3:
            notes.append("objective_count_below_3")
        if case.prior_output and case.expected_stable_fields:
            for key in case.expected_stable_fields:
                if case.prior_output.get(key) != output.get(key):
                    notes.append(f"unstable_field:{key}")
        return notes
