"""Deterministic severity-then-rank arbiter with priority tiers and must_precede."""

from __future__ import annotations

from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.models import (
    GUARDIAN_RANK_INDEX,
    SEVERITY_RANK,
    ArbiterAllocation,
    ArbiterDecision,
    GuardianReport,
    MustPrecedeEdge,
    ObjectiveCandidate,
    PriorityTier,
    Severity,
)


def _sort_key(report: GuardianReport) -> tuple[int, int, float, str]:
    deadline = report.deadline_day if report.deadline_day is not None else 1e18
    return (
        SEVERITY_RANK[report.severity],
        GUARDIAN_RANK_INDEX[report.guardian_id],
        deadline,
        report.guardian_id.value,
    )


def _tier_for_severity(severity: Severity) -> PriorityTier:
    if severity == Severity.CRITICAL:
        return PriorityTier.TIER_0
    if severity == Severity.HIGH:
        return PriorityTier.TIER_1
    if severity == Severity.MEDIUM:
        return PriorityTier.TIER_2
    return PriorityTier.TIER_3


def _candidate_sort(candidate: ObjectiveCandidate) -> tuple[int, int, int, float, str]:
    deadline = candidate.deadline_day if candidate.deadline_day is not None else 1e18
    return (
        0 if candidate.locked else 1,
        SEVERITY_RANK[candidate.severity],
        GUARDIAN_RANK_INDEX[candidate.guardian_id],
        deadline,
        candidate.objective_id,
    )


def arbitrate(
    reports: list[GuardianReport],
    *,
    p0_p1_constraints: list[str] | None = None,
) -> ArbiterDecision:
    """Conflict order: P0/P1 → severity → guardian rank → deadline → stable id.

    Rank only breaks a real resource conflict. Non-conflicting claims both survive.
    """
    ordered = sorted(reports, key=_sort_key)
    locked_priorities = [item.guardian_id for item in ordered]
    hard = list(p0_p1_constraints or [])
    hard.extend(
        f"{item.guardian_id.value}:{constraint}"
        for item in ordered
        if item.severity in {Severity.CRITICAL, Severity.HIGH}
        for constraint in item.constraints
    )
    seen: set[str] = set()
    hard_constraints: list[str] = []
    for item in hard:
        if item in seen:
            continue
        seen.add(item)
        hard_constraints.append(item)

    allocations: list[ArbiterAllocation] = []
    claimed_keys: set[str] = set()
    deferred: list[str] = []
    for report in ordered:
        for quantity in report.budget_demand.quantities:
            if quantity.unknown or quantity.amount is None:
                continue
            if quantity.key in claimed_keys:
                winner = next(a.guardian_id for a in allocations if a.key == quantity.key)
                deferred.append(
                    f"{quantity.key} contested by {report.guardian_id.value}; locked to {winner.value}"
                )
                continue
            claimed_keys.add(quantity.key)
            allocations.append(
                ArbiterAllocation(
                    key=quantity.key,
                    guardian_id=report.guardian_id,
                    amount=quantity.amount,
                    unknown=False,
                )
            )

    discretionary = [
        item.guardian_id.value
        for item in ordered
        if item.severity in {Severity.LOW, Severity.OPPORTUNISTIC}
    ]

    all_candidates = collect_report_candidates([list(r.candidates) for r in reports])
    by_id = {c.objective_id: c for c in all_candidates}
    sorted_cands = sorted(all_candidates, key=_candidate_sort)

    locked_ids: list[str] = []
    allowed_ids: list[str] = []
    deferred_ids: list[str] = []
    priority_tiers: dict[str, PriorityTier] = {}
    for candidate in sorted_cands:
        tier = _tier_for_severity(candidate.severity)
        priority_tiers[candidate.objective_id] = tier
        if candidate.locked or candidate.severity in {Severity.CRITICAL, Severity.HIGH}:
            locked_ids.append(candidate.objective_id)
            allowed_ids.append(candidate.objective_id)
        elif candidate.severity == Severity.MEDIUM:
            allowed_ids.append(candidate.objective_id)
        else:
            allowed_ids.append(candidate.objective_id)
            if candidate.severity == Severity.OPPORTUNISTIC:
                deferred_ids.append(candidate.objective_id)

    # must_precede: only among locked ids across tiers (Qwen may sequence freely inside a tier).
    must_precede: list[MustPrecedeEdge] = []
    locked_set = set(locked_ids)
    locked_by_tier: dict[PriorityTier, list[str]] = {
        PriorityTier.TIER_0: [],
        PriorityTier.TIER_1: [],
        PriorityTier.TIER_2: [],
        PriorityTier.TIER_3: [],
    }
    for oid in locked_ids:
        locked_by_tier[priority_tiers[oid]].append(oid)
    for before_tier, after_tiers in (
        (PriorityTier.TIER_0, (PriorityTier.TIER_1, PriorityTier.TIER_2, PriorityTier.TIER_3)),
        (PriorityTier.TIER_1, (PriorityTier.TIER_2, PriorityTier.TIER_3)),
    ):
        for before in locked_by_tier[before_tier]:
            for after_tier in after_tiers:
                for after in locked_by_tier[after_tier]:
                    must_precede.append(
                        MustPrecedeEdge(
                            before_id=before,
                            after_id=after,
                            reason=f"{before_tier.value}_before_{after_tier.value}",
                        )
                    )
    del locked_set
    del by_id  # retained for future conflict→objective mapping

    return ArbiterDecision(
        locked_priorities=locked_priorities,
        locked_allocations=allocations,
        hard_constraints=hard_constraints,
        discretionary_capacity=discretionary,
        deferred_conflicts=deferred,
        ordered_guardians=locked_priorities,
        locked_objective_ids=locked_ids,
        allowed_objective_ids=allowed_ids,
        deferred_objective_ids=deferred_ids,
        priority_tiers=priority_tiers,
        must_precede=must_precede,
    )


def guardian_beats(left: GuardianReport, right: GuardianReport) -> bool:
    """True when left outranks right under arbiter order."""
    return _sort_key(left) < _sort_key(right)
