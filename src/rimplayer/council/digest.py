"""ExecutionDigest from previous directive outcomes. No LLM."""

from __future__ import annotations

from rimplayer.council.models import ExecutionDigest, FiveDayDirective


def build_execution_digest(
    *,
    previous: FiveDayDirective | None,
    completed: list[str] | None = None,
    partial: list[str] | None = None,
    blocked: list[str] | None = None,
    material_changes: list[str] | None = None,
    major_events: list[str] | None = None,
    safety_overrides: list[str] | None = None,
    resource_budget_outcomes: list[str] | None = None,
    manpower_conflicts: list[str] | None = None,
    not_attempted: list[str] | None = None,
    known_reasons: list[str] | None = None,
) -> ExecutionDigest:
    return ExecutionDigest(
        previous_directive_id=None if previous is None else previous.directive_id,
        completed_objectives=list(completed or []),
        partial_objectives=list(partial or []),
        blocked_objectives=list(blocked or []),
        material_changes=list(material_changes or []),
        major_events=list(major_events or []),
        safety_overrides=list(safety_overrides or []),
        resource_budget_outcomes=list(resource_budget_outcomes or []),
        manpower_conflicts=list(manpower_conflicts or []),
        not_attempted=list(not_attempted or []),
        known_reasons=list(known_reasons or []),
    )
