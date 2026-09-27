"""DirectiveCompiler: CouncilDirectiveProposal → FiveDayDirective. No string coercion.

Order policy: topological walk over ArbiterDecision.must_precede, then Arbiter tier,
then deterministic deadline, then Qwen priority_order, then stable objective_id.
Does not reimplement severity, guardian rank, or conflict policy.
"""

from __future__ import annotations

import hashlib

from rimplayer.council.catalog import CATALOG_BY_ID, catalog_spec, is_catalog_id
from rimplayer.council.models import (
    TIER_RANK,
    ArbiterDecision,
    CouncilDirectiveProposal,
    CouncilSnapshot,
    DirectiveCompileResult,
    DirectiveObjective,
    FiveDayDirective,
    InstallSource,
    ModelOrderStatus,
    ObjectiveCandidate,
    OrderCorrection,
    PriorityTier,
)
from rimplayer.council.validate import DirectiveValidationError
from rimplayer.grand_strategy.cadence import COUNCIL_DAYS, COUNCIL_INTERVAL_TICKS

COMPILER_POLICY_VERSION = "tier_order_topo_v1"


class CompilerError(DirectiveValidationError):
    """Proposal failed compilation. Maps to MODEL_RESULT_INVALID — no second call."""


def _tier(arbiter: ArbiterDecision, objective_id: str) -> PriorityTier:
    return arbiter.priority_tiers.get(objective_id, PriorityTier.TIER_3)


def _deadline_day(
    arbiter: ArbiterDecision,
    candidates: list[ObjectiveCandidate],
    objective_id: str,
) -> float:
    if objective_id in arbiter.deadlines:
        return float(arbiter.deadlines[objective_id])
    for candidate in candidates:
        if candidate.objective_id == objective_id and candidate.deadline_day is not None:
            return float(candidate.deadline_day)
    return float("inf")


def _correction_reason(
    *,
    objective_id: str,
    requested_index: int,
    compiled_index: int,
    arbiter: ArbiterDecision,
    predecessors: dict[str, set[str]],
    requested_order: list[str],
    compiled_order: list[str],
) -> str:
    """Explain why an objective moved; deterministic, no invented prose."""
    reasons: list[str] = []
    if predecessors.get(objective_id):
        reasons.append("must_precede")
    # Cross-pair must_precede that this move repairs: some later-requested parent of a
    # earlier-requested child, or this id was forced ahead of a must_precede child.
    for edge in arbiter.must_precede:
        if edge.before_id not in requested_order or edge.after_id not in requested_order:
            continue
        req_before = requested_order.index(edge.before_id)
        req_after = requested_order.index(edge.after_id)
        if req_before > req_after and (
            objective_id == edge.before_id or objective_id == edge.after_id
        ):
            if "must_precede" not in reasons:
                reasons.append("must_precede")
            break
    if compiled_index < requested_index:
        # Moved earlier relative to Qwen — likely tier or deadline vs peers it overtook.
        overtook = compiled_order[compiled_index:requested_index]
        for other in overtook:
            if other == objective_id:
                continue
            if TIER_RANK[_tier(arbiter, objective_id)] < TIER_RANK[_tier(arbiter, other)]:
                if "tier" not in reasons:
                    reasons.append("tier")
            # Same-tier earlier deadline
            # (deadline comparison done by caller context; mark if we beat other on deadline
            #  while same tier and Qwen had other first)
            break
    # Compare against the objective that occupied this compiled slot in the request.
    if compiled_index < len(requested_order):
        displaced = requested_order[compiled_index]
        if displaced != objective_id:
            same_tier = _tier(arbiter, objective_id) == _tier(arbiter, displaced)
            if not same_tier and TIER_RANK[_tier(arbiter, objective_id)] < TIER_RANK[
                _tier(arbiter, displaced)
            ]:
                if "tier" not in reasons:
                    reasons.append("tier")
    if not reasons:
        # Deadline or Qwen-tie residual — prefer deadline when indices differ under same tier.
        if compiled_index != requested_index:
            reasons.append("deadline")
        else:
            reasons.append("canonicalized")
    return "+".join(reasons)


def canonicalize_objective_order(
    requested_order: list[str],
    *,
    arbiter: ArbiterDecision,
    candidates: list[ObjectiveCandidate],
) -> tuple[list[str], list[OrderCorrection], ModelOrderStatus]:
    """Topological walk: must_precede parents → tier → deadline → Qwen order → id.

    Guardian rank is not a global sort key. Qwen breaks ties only when every
    deterministic rule leaves the pair equivalent. A must_precede edge always beats Qwen.
    """
    if len(requested_order) != len(set(requested_order)):
        raise CompilerError("MODEL_RESULT_INVALID:duplicate objective_id in plan")

    plan_set = set(requested_order)
    qwen_index = {oid: idx for idx, oid in enumerate(requested_order)}

    predecessors: dict[str, set[str]] = {oid: set() for oid in requested_order}
    for edge in arbiter.must_precede:
        if edge.before_id not in plan_set or edge.after_id not in plan_set:
            continue
        if edge.before_id == edge.after_id:
            raise CompilerError(
                f"MODEL_RESULT_INVALID:must_precede self-edge {edge.before_id}"
            )
        predecessors[edge.after_id].add(edge.before_id)

    remaining = set(requested_order)
    compiled: list[str] = []
    emitted: set[str] = set()

    while remaining:
        eligible = [
            oid for oid in remaining if predecessors[oid].issubset(emitted)
        ]
        if not eligible:
            raise CompilerError(
                "MODEL_RESULT_INVALID:must_precede cycle among selected objectives"
            )

        def sort_key(oid: str) -> tuple[int, float, int, str]:
            return (
                TIER_RANK[_tier(arbiter, oid)],
                _deadline_day(arbiter, candidates, oid),
                qwen_index[oid],
                oid,
            )

        eligible.sort(key=sort_key)
        chosen = eligible[0]
        compiled.append(chosen)
        emitted.add(chosen)
        remaining.remove(chosen)

    corrections: list[OrderCorrection] = []
    for oid in requested_order:
        req_i = qwen_index[oid] + 1
        cmp_i = compiled.index(oid) + 1
        if req_i == cmp_i:
            continue
        corrections.append(
            OrderCorrection(
                objective_id=oid,
                model_requested_index=req_i,
                effective_compiled_index=cmp_i,
                reason=_correction_reason(
                    objective_id=oid,
                    requested_index=req_i,
                    compiled_index=cmp_i,
                    arbiter=arbiter,
                    predecessors=predecessors,
                    requested_order=requested_order,
                    compiled_order=compiled,
                ),
            )
        )

    if not corrections:
        return compiled, [], ModelOrderStatus.ACCEPTED
    return compiled, corrections, ModelOrderStatus.CANONICALIZED


def compile_directive(
    proposal: CouncilDirectiveProposal,
    *,
    snapshot: CouncilSnapshot,
    arbiter: ArbiterDecision,
    candidates: list[ObjectiveCandidate],
    previous: FiveDayDirective | None = None,
) -> DirectiveCompileResult:
    """Build FiveDayDirective from catalog ids only. Prose fields are ignored for actions."""
    del previous  # previous used only by install policy, not compilation
    if proposal.snapshot_id != snapshot.snapshot_id:
        raise CompilerError("MODEL_RESULT_INVALID:snapshot_id mismatch")

    candidate_ids = {c.objective_id for c in candidates}
    allowed = set(arbiter.allowed_objective_ids) | set(arbiter.locked_objective_ids)
    plan = sorted(proposal.objective_plan, key=lambda item: item.priority_order)

    if len(plan) < 3 or len(plan) > 7:
        raise CompilerError("MODEL_RESULT_INVALID:objective_plan length must be 3-7")

    # Reject any non-catalog id — never coerce free text / strings into DirectiveObjective.
    for entry in plan:
        if not is_catalog_id(entry.objective_id):
            raise CompilerError(f"MODEL_RESULT_INVALID:unknown catalog id {entry.objective_id}")
        if entry.objective_id not in allowed and entry.objective_id not in candidate_ids:
            raise CompilerError(f"MODEL_RESULT_INVALID:objective not allowed {entry.objective_id}")
        if entry.objective_id in arbiter.deferred_objective_ids and entry.objective_id in arbiter.locked_objective_ids:
            raise CompilerError(f"MODEL_RESULT_INVALID:deferred unsafe objective {entry.objective_id}")

    model_requested_order = [item.objective_id for item in plan]
    effective_order, corrections, order_status = canonicalize_objective_order(
        model_requested_order,
        arbiter=arbiter,
        candidates=candidates,
    )

    objectives: list[DirectiveObjective] = []
    for index, objective_id in enumerate(effective_order, start=1):
        spec = catalog_spec(objective_id)
        target = spec.default_target
        for candidate in candidates:
            if candidate.objective_id == objective_id:
                raw = candidate.parameters.get("target")
                if isinstance(raw, (int, float)):
                    target = float(raw)
                break
        objectives.append(
            DirectiveObjective(
                objective_id=objective_id,
                title=spec.title,
                description=spec.description,
                guardian_id=spec.guardian_id,
                priority=index,
                metric_name=spec.metric_name,
                target_value=target,
            )
        )

    # Prose is non-authoritative: stored nowhere in directive actions; brief is compiler-built.
    locked_titles = [
        CATALOG_BY_ID[oid].title
        for oid in arbiter.locked_objective_ids
        if oid in CATALOG_BY_ID and oid in effective_order
    ]
    brief_parts = [
        "Guardian Council directive for five days.",
        "Locked priorities: " + (", ".join(locked_titles) if locked_titles else "none"),
        "Respect arbiter hard constraints. P0/P1 reflexes preempt this brief.",
    ]
    # Deliberately ignore proposal.strategic_intent / rationale / risk_notes / discretionary_notes
    # for allocations, objectives, and constraints.
    digest = hashlib.sha256(
        f"{snapshot.snapshot_id}:{','.join(effective_order)}".encode()
    ).hexdigest()[:12]

    directive = FiveDayDirective(
        directive_id=f"council-{digest}",
        snapshot_id=snapshot.snapshot_id,
        window_start_tick=snapshot.current_tick,
        window_end_tick=snapshot.current_tick + COUNCIL_INTERVAL_TICKS,
        window_days=COUNCIL_DAYS,
        objectives=objectives,
        needle_operating_brief=" ".join(brief_parts),
        hard_constraints=list(arbiter.hard_constraints),
        allocations=list(arbiter.locked_allocations),
        invalidation_conditions=[
            "COLONIST_DEATH",
            "FOOD_COLLAPSE",
            "HOSTILE_BREACH",
            "POWER_COLLAPSE",
            "MAP_INVALIDATED",
        ],
        install_source=InstallSource.PROVIDER,
    )
    return DirectiveCompileResult(
        directive=directive,
        model_order_status=order_status,
        model_requested_order=model_requested_order,
        effective_compiled_order=effective_order,
        corrections=corrections,
    )
