"""Local Pydantic + semantic validation for FiveDayDirective. No retries."""

from __future__ import annotations

from rimplayer.council.models import (
    ArbiterDecision,
    CouncilSnapshot,
    FiveDayDirective,
    GuardianId,
    GuardianReport,
    reject_forbidden_text,
)


class DirectiveValidationError(ValueError):
    """Directive failed local semantic checks."""


def validate_directive_semantics(
    directive: FiveDayDirective,
    *,
    snapshot: CouncilSnapshot,
    arbiter: ArbiterDecision,
    reports: list[GuardianReport],
    allow_discretionary_unsupported: bool = False,
) -> None:
    """Raise DirectiveValidationError on any semantic failure."""
    if directive.snapshot_id != snapshot.snapshot_id:
        raise DirectiveValidationError("snapshot_id mismatch")

    for constraint in arbiter.hard_constraints:
        if constraint not in directive.hard_constraints:
            raise DirectiveValidationError(f"dropped hard constraint: {constraint}")

    locked = {(item.key, item.guardian_id, item.amount, item.unknown) for item in arbiter.locked_allocations}
    for allocation in directive.allocations:
        # Reserved resource given to a losing guardian.
        winners = [item for item in arbiter.locked_allocations if item.key == allocation.key]
        if winners and winners[0].guardian_id != allocation.guardian_id:
            raise DirectiveValidationError(
                f"allocation of {allocation.key} must stay with {winners[0].guardian_id.value}"
            )
        if allocation.unknown and allocation.amount is not None:
            raise DirectiveValidationError(f"unknown resource {allocation.key} must not invent amount")
        # Unavailable / unknown in snapshot physical budgets.
        snap_qty = snapshot.budgets.get(allocation.key)
        if snap_qty is not None and snap_qty.unknown and allocation.amount is not None:
            raise DirectiveValidationError(f"unavailable resource {allocation.key}")

    supported: set[GuardianId] = {item.guardian_id for item in reports}
    discretionary = {GuardianId(name) for name in arbiter.discretionary_capacity if name in GuardianId.__members__}
    for objective in directive.objectives:
        if objective.guardian_id is None:
            if not allow_discretionary_unsupported:
                raise DirectiveValidationError(f"objective {objective.objective_id} lacks guardian support")
            continue
        if objective.guardian_id not in supported:
            raise DirectiveValidationError(f"objective {objective.objective_id} references unknown guardian")
        if (
            objective.guardian_id not in arbiter.locked_priorities[:5]
            and objective.guardian_id not in discretionary
            and not allow_discretionary_unsupported
        ):
            # Objectives from lower-ranked guardians need discretionary policy.
            if objective.guardian_id in arbiter.locked_priorities[5:]:
                raise DirectiveValidationError(
                    f"objective {objective.objective_id} has no Guardian support without discretionary policy"
                )

    for text in [directive.needle_operating_brief, *directive.hard_constraints, *directive.invalidation_conditions]:
        reject_forbidden_text(text)
    for objective in directive.objectives:
        reject_forbidden_text(objective.title)
        reject_forbidden_text(objective.description)

    del locked  # reserved for future equality checks
