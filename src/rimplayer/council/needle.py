"""Needle adapter for Guardian Council directives + optional emergency amendment."""

from __future__ import annotations

from rimplayer.council.emergency import merge_constraints
from rimplayer.council.models import (
    EmergencySurvivalAmendment,
    FiveDayDirective,
    StrategyOverride,
)
from rimplayer.grand_strategy.doctrine_view import NeedleBrief, StrategySource


def needle_brief_from_directive(
    directive: FiveDayDirective,
    *,
    amendment: EmergencySurvivalAmendment | None = None,
) -> NeedleBrief:
    """Council provenance: strategy_source=GUARDIAN_COUNCIL, commander_epoch_id=null.

    Needle may mark objectives BLOCKED downstream; it may not reorder locked priorities
    or invert must_precede (enforced by not exposing reorder APIs here).
    """
    objectives = [item.title for item in directive.objectives]
    constraints = list(directive.hard_constraints)
    brief = directive.needle_operating_brief
    if amendment is not None and not amendment.expired:
        constraints = merge_constraints(directive, amendment)
        suspended = set(amendment.suspended_objective_ids)
        objectives = [
            title
            for item, title in zip(directive.objectives, objectives, strict=True)
            if item.objective_id not in suspended
        ]
        if amendment.needle_brief_overlay:
            brief = f"{brief} | {amendment.needle_brief_overlay}"
    return NeedleBrief(
        strategy_source=StrategySource.GUARDIAN_COUNCIL,
        strategy_source_id=directive.directive_id,
        commander_epoch_id=None,
        commander_brief=brief,
        objectives=objectives,
        hard_constraints=constraints,
    )


def record_strategy_override(
    *,
    tick: int,
    reflex: str,
    constraint: str,
    statement: str,
    directive_id: str | None,
) -> StrategyOverride:
    """Record when a P0/P1 reflex acts against a council constraint. Does not change reflexes."""
    return StrategyOverride(
        tick=tick,
        reflex=reflex,
        constraint=constraint,
        statement=statement,
        directive_id=directive_id,
    )
