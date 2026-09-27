"""Offline Guardian Council V2 tests: identity, catalog, compiler, emergency, idempotency."""

from __future__ import annotations

import json
from typing import Any

import pytest

from rimplayer.config import Settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate, guardian_beats
from rimplayer.council.baseline import baseline_survival_directive, extend_previous_directive
from rimplayer.council.candidates import collect_report_candidates, prune_candidates_for_packet
from rimplayer.council.catalog import ObjectiveKind, is_catalog_id
from rimplayer.council.client import (
    COUNCIL_MODEL,
    CouncilModelGateError,
    assert_council_model,
    build_council_packet,
    council_request_body,
    parse_and_compile_directive,
    parse_and_validate_directive,
    request_council_directive,
)
from rimplayer.council.compiler import compile_directive
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.emergency import (
    EscalationReason,
    build_emergency_amendment,
    evaluate_level_c,
    merge_constraints,
    needle_failure_escalates,
    resume_conditions_met,
    should_expire_amendment,
    within_council_proximity,
)
from rimplayer.council.manager import CouncilManager
from rimplayer.council.models import (
    MAX_CANDIDATES_PER_GUARDIAN,
    MAX_CANDIDATES_TO_QWEN,
    TIER_RANK,
    ArbiterAllocation,
    ArbiterDecision,
    BudgetQuantity,
    CouncilDirectiveProposal,
    DirectiveObjective,
    FiveDayDirective,
    GuardianClaim,
    GuardianId,
    GuardianReport,
    InstallSource,
    ModelOrderStatus,
    MustPrecedeEdge,
    ObjectiveCandidate,
    ObjectivePlanEntry,
    PriorityTier,
    ProposalPhase,
    ResourceBudgets,
    Severity,
)
from rimplayer.council.needle import needle_brief_from_directive
from rimplayer.council.scheduler import CouncilScheduler, assert_council_cadence_ok
from rimplayer.council.snapshot import (
    assert_snapshot_identity_stable,
    build_council_snapshot,
    project_council_snapshot,
)
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.council.validate import DirectiveValidationError, validate_directive_semantics
from rimplayer.grand_strategy.cadence import (
    COUNCIL_DAYS,
    COUNCIL_INTERVAL_TICKS,
    NEEDLE_INTERVAL_TICKS,
    TICKS_PER_DAY,
)
from rimplayer.grand_strategy.doctrine_view import StrategySource, needle_brief_from_commander
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import conservative_continuity
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _state(**kwargs: Any) -> ColonyState:
    tick = int(kwargs.get("tick", 0))
    resources = kwargs.get("resources", {"steel": 100, "wood": 80, "ComponentIndustrial": 10, "medicine": 5})
    pawns = kwargs.get(
        "pawns",
        [
            {"id": 11, "name": "Mara", "skills": [], "traits": [], "work_types": ["Doctor", "Firefight"]},
            {"id": 12, "name": "Jon", "skills": [], "traits": [], "work_types": ["Growing", "Cooking"]},
        ],
    )
    state = ColonyState(
        game_tick=tick,
        day=tick // TICKS_PER_DAY,
        map_id=kwargs.get("map_id", 7),
        pawns=pawns,
        resources=resources,
    )
    state.derived.living_colonists = len(pawns)
    state.derived.food_days = float(kwargs.get("food_days", 8.0))
    state.derived.medicine = float(kwargs.get("medicine", 5.0))
    state.derived.power_margin = kwargs.get("power_margin", 400.0)
    state.derived.hostile_count = int(kwargs.get("hostile_count", 0))
    state.derived.combat_capable_colonists = int(kwargs.get("combat_capable", 1))
    state.derived.bleeding_count = int(kwargs.get("bleeding", 0))
    state.derived.doctor_candidates = int(kwargs.get("doctors", 1))
    state.derived.bed_capacity = int(kwargs.get("beds", 2))
    state.derived.unfinished_critical_construction = int(kwargs.get("unfinished", 0))
    return state


def _dossier(**kwargs: Any):
    state = _state(**kwargs)
    return build_dossier(
        run_id=kwargs.get("run_id", "run-council"),
        timeline_id=kwargs.get("timeline_id", "timeline-council"),
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    ), state


def _snapshot(*, cycle_id: str = "c0", tick: int = 0, **kwargs: Any):
    dossier, state = _dossier(tick=tick, **kwargs)
    return build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id=cycle_id,
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )


def _report(
    guardian: GuardianId,
    severity: Severity,
    *,
    construction: float | None = None,
    steel: float | None = None,
    deadline: float = 5.0,
    candidates: list[ObjectiveCandidate] | None = None,
) -> GuardianReport:
    quantities: list[BudgetQuantity] = []
    if construction is not None:
        quantities.append(BudgetQuantity(key="construction_capacity", amount=construction, unknown=False))
    if steel is not None:
        quantities.append(BudgetQuantity(key="steel", amount=steel, unknown=False))
    elif steel is None and guardian == GuardianId.RESOURCES_LOGISTICS:
        quantities.append(BudgetQuantity(key="steel", unknown=True))
    return GuardianReport(
        guardian_id=guardian,
        severity=severity,
        risks=[f"{guardian.value}:{severity.value}"],
        objectives=[f"obj-{guardian.value}"],
        evidence=["synthetic"],
        claims=[GuardianClaim(claim_id=f"c-{guardian.value}", statement="bounded claim")],
        candidates=candidates or [],
        budget_demand=ResourceBudgets(quantities=quantities),
        constraints=[f"constraint-{guardian.value}"] if severity in {Severity.CRITICAL, Severity.HIGH} else [],
        deadline_day=deadline,
    )


# --- Scheduler ---


def test_council_cadence_constants() -> None:
    assert COUNCIL_DAYS == 5
    assert COUNCIL_INTERVAL_TICKS == 300_000
    assert COUNCIL_INTERVAL_TICKS > NEEDLE_INTERVAL_TICKS
    assert_council_cadence_ok()


def test_scheduler_day0_day5_day10_once_each() -> None:
    sched = CouncilScheduler(origin_tick=0)
    assert sched.due(0) is True
    sched.mark_completed(0)
    assert sched.next_due_tick == 300_000
    assert sched.due(0) is False
    assert sched.due(299_999) is False
    assert sched.due(300_000) is True
    sched.mark_completed(300_000)
    assert sched.next_due_tick == 600_000
    assert sched.due(300_000) is False
    assert sched.due(600_000) is True
    sched.mark_completed(600_000)
    assert sched.cycles_completed == 3
    assert sched.next_due_tick == 900_000


def test_scheduler_crossed_boundary_fires_once() -> None:
    sched = CouncilScheduler(origin_tick=0)
    sched.next_due_tick = 300_000
    assert sched.due(299_900) is False
    assert sched.due(300_100) is True
    sched.mark_completed(300_100)
    assert sched.cycles_completed == 1
    assert sched.missed_boundary_count >= 1
    assert sched.next_due_tick == 600_000
    assert sched.due(300_100) is False
    assert sched.due(300_050) is False


def test_scheduler_restart_does_not_repeat() -> None:
    sched = CouncilScheduler(origin_tick=0)
    sched.mark_completed(0)
    state = sched.state_dict()
    restored = CouncilScheduler()
    restored.restore(
        next_due_tick=int(state["next_due_tick"]),  # type: ignore[arg-type]
        completed=list(state["completed_boundaries"]),  # type: ignore[arg-type]
    )
    assert restored.due(0) is False
    assert restored.due(299_999) is False
    assert restored.due(300_000) is True


# --- Snapshot identity ---


def test_identical_material_two_cycles_two_snapshot_ids_one_material_hash() -> None:
    a = _snapshot(cycle_id="c0", tick=0)
    b = _snapshot(cycle_id="c1", tick=300_000)
    # Force identical material fields for hash comparison via same state shape at different cycles.
    # material_hash excludes tick/cycle; snapshot_id includes cycle.
    state = _state(tick=0)
    dossier, _ = _dossier(tick=0)
    s0 = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c0",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    s1 = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c1",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    assert s0.snapshot_id != s1.snapshot_id
    assert s0.snapshot_id.startswith("council-run-council-")
    assert s0.material_hash == s1.material_hash
    assert s0.material_hash != s0.snapshot_id
    assert a.observation_hash
    assert b.observation_hash


def test_coverage_records_sources_and_missing() -> None:
    snap = _snapshot()
    assert snap.coverage
    domains = {c.domain: c for c in snap.coverage}
    assert "identity" in domains
    assert domains["identity"].sources
    assert "map" in domains
    assert isinstance(domains["map"].missing, list)


def test_dossier_disagreement_does_not_override_colonystate() -> None:
    state = _state(map_id=7, food_days=9.0)
    dossier, _ = _dossier(map_id=7, food_days=9.0)
    # Mutate dossier map_id to disagree.
    dossier = dossier.model_copy(update={"map_id": 99})
    snap = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c0",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    assert snap.map_id == 7
    missing = []
    for c in snap.coverage:
        missing.extend(c.missing)
    assert any("dossier_map_id_disagreement" in m for m in missing)


def test_pawn_spof_and_map_summary() -> None:
    snap = _snapshot(doctors=1)
    doctor = next(p for p in snap.pawn_profiles if p.role_key == "doctor")
    assert doctor.count == 1
    assert "SOLE_CAPABLE_DOCTOR" in doctor.flags
    assert snap.map_summary is not None
    assert snap.budgets.get("combat_capacity") is not None


def test_ten_shared_snapshots() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    assert len(reports) == 10
    again = _snapshot()
    # Same cycle id → same snapshot_id for identical capture identity inputs.
    assert again.snapshot_id == snap.snapshot_id
    assert_snapshot_identity_stable(snap, again)


# --- Priority / resources ---


def test_critical_food_beats_low_hostiles() -> None:
    food = _report(GuardianId.FOOD_AGRICULTURE, Severity.CRITICAL)
    hostiles = _report(GuardianId.HOSTILE_DEFENSE, Severity.LOW)
    assert guardian_beats(food, hostiles)
    decision = arbitrate([hostiles, food])
    assert decision.locked_priorities[0] == GuardianId.FOOD_AGRICULTURE


def test_high_hostiles_beats_high_technology() -> None:
    hostiles = _report(GuardianId.HOSTILE_DEFENSE, Severity.HIGH)
    tech = _report(GuardianId.TECHNOLOGY_RESEARCH, Severity.HIGH)
    assert guardian_beats(hostiles, tech)
    decision = arbitrate([tech, hostiles])
    assert decision.locked_priorities[0] == GuardianId.HOSTILE_DEFENSE


def test_high_medical_beats_high_prosperity() -> None:
    medical = _report(GuardianId.MEDICAL_HEALTH, Severity.HIGH)
    prosperity = _report(GuardianId.PROSPERITY_DEVELOPMENT, Severity.HIGH)
    assert guardian_beats(medical, prosperity)


def test_equal_severity_food_wins_construction_by_rank() -> None:
    food = _report(GuardianId.FOOD_AGRICULTURE, Severity.MEDIUM, construction=3.0)
    tech = _report(GuardianId.TECHNOLOGY_RESEARCH, Severity.MEDIUM, construction=3.0)
    decision = arbitrate([tech, food])
    winners = [a for a in decision.locked_allocations if a.key == "construction_capacity"]
    assert len(winners) == 1
    assert winners[0].guardian_id == GuardianId.FOOD_AGRICULTURE
    assert any("TECHNOLOGY_RESEARCH" in item for item in decision.deferred_conflicts)


def test_unknown_steel_no_fictional_allocation() -> None:
    resources = _report(GuardianId.RESOURCES_LOGISTICS, Severity.HIGH)
    resources = resources.model_copy(
        update={
            "budget_demand": ResourceBudgets(
                quantities=[BudgetQuantity(key="steel", unknown=True)]
            )
        }
    )
    decision = arbitrate([resources])
    assert not any(a.key == "steel" for a in decision.locked_allocations)


def test_candidate_caps_and_catalog_ids() -> None:
    snap = _snapshot(food_days=1.0, bleeding=1)
    reports = run_guardian_analysts(snap)
    for report in reports:
        assert len(report.candidates) <= MAX_CANDIDATES_PER_GUARDIAN
        for cand in report.candidates:
            assert is_catalog_id(cand.objective_id)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    assert len(pruned) <= MAX_CANDIDATES_TO_QWEN
    decision = arbitrate(reports)
    assert decision.priority_tiers
    assert decision.must_precede


# --- Compiler / proposal ---


def _proposal_from_reports(snap, reports, arbiter) -> CouncilDirectiveProposal:
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    # Order locked by tier rank then id; then fill with allowed until 3–5.
    locked = list(arbiter.locked_objective_ids)
    locked.sort(key=lambda oid: (TIER_RANK.get(arbiter.priority_tiers.get(oid, PriorityTier.TIER_3), 9), oid))
    ids = list(locked)
    for c in pruned:
        if c.objective_id not in ids:
            ids.append(c.objective_id)
    for kind in ObjectiveKind:
        if len(ids) >= 5:
            break
        if kind.value not in ids:
            ids.append(kind.value)
    ids = ids[:5]
    return CouncilDirectiveProposal(
        snapshot_id=snap.snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(
                objective_id=oid,
                priority_order=i + 1,
                phase=ProposalPhase.WINDOW,
            )
            for i, oid in enumerate(ids)
        ],
        strategic_intent="Have Alice build the generator",
        rationale_summary="ignore me",
    )


def test_compiler_canonicalizes_locked_tier_inversion() -> None:
    """Live fail shape: Medical before Food must canonicalize, not raise."""
    snap = _snapshot(food_days=1.0, power_margin=-10.0)
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    # Force food critical and power critical with must_precede food before power if both locked.
    food_id = ObjectiveKind.FOOD_RESERVE_RAISE.value
    power_id = ObjectiveKind.POWER_MARGIN_RESTORE.value
    arbiter = arbiter.model_copy(
        update={
            "locked_objective_ids": [food_id, power_id],
            "allowed_objective_ids": [food_id, power_id, ObjectiveKind.BASELINE_SHELTER.value],
            "priority_tiers": {
                food_id: PriorityTier.TIER_0,
                power_id: PriorityTier.TIER_0,
                ObjectiveKind.BASELINE_SHELTER.value: PriorityTier.TIER_2,
            },
            "must_precede": [
                MustPrecedeEdge(before_id=food_id, after_id=power_id, reason="food_before_power")
            ],
        }
    )
    # Invert: power before food
    proposal = CouncilDirectiveProposal(
        snapshot_id=snap.snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(objective_id=power_id, priority_order=1, phase=ProposalPhase.IMMEDIATE),
            ObjectivePlanEntry(objective_id=food_id, priority_order=2, phase=ProposalPhase.IMMEDIATE),
            ObjectivePlanEntry(
                objective_id=ObjectiveKind.BASELINE_SHELTER.value,
                priority_order=3,
                phase=ProposalPhase.WINDOW,
            ),
        ],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.model_order_status == ModelOrderStatus.CANONICALIZED
    assert result.effective_compiled_order[0] == food_id
    assert result.model_requested_order[0] == power_id
    assert result.directive.objectives[0].objective_id == food_id


def test_compiler_ignores_prose_and_builds_directive() -> None:
    snap = _snapshot(food_days=1.0)
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports, p0_p1_constraints=["P0 hold"])
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    proposal = _proposal_from_reports(snap, reports, arbiter)
    # Ensure proposal ids are in allowed set.
    allowed = set(arbiter.allowed_objective_ids) | {c.objective_id for c in pruned}
    for entry in proposal.objective_plan:
        if entry.objective_id not in allowed:
            arbiter = arbiter.model_copy(
                update={"allowed_objective_ids": list(arbiter.allowed_objective_ids) + [entry.objective_id]}
            )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=pruned)
    directive = result.directive
    assert 3 <= len(directive.objectives) <= 7
    assert all(is_catalog_id(o.objective_id) for o in directive.objectives)
    assert "Alice" not in directive.needle_operating_brief
    assert "generator" not in directive.needle_operating_brief.lower()


def _order_fixture(
    *,
    snap_kwargs: dict[str, Any] | None = None,
    tiers: dict[str, PriorityTier],
    must_precede: list[MustPrecedeEdge] | None = None,
    deadlines: dict[str, float] | None = None,
    candidates: list[ObjectiveCandidate] | None = None,
    qwen_order: list[str],
) -> tuple[Any, ArbiterDecision, CouncilDirectiveProposal, list[ObjectiveCandidate]]:
    snap = _snapshot(**(snap_kwargs or {}))
    ids = list(qwen_order)
    arbiter = ArbiterDecision(
        locked_priorities=[GuardianId.FOOD_AGRICULTURE],
        locked_objective_ids=ids[:],
        allowed_objective_ids=ids[:],
        priority_tiers=tiers,
        must_precede=must_precede or [],
        deadlines=deadlines or {},
    )
    proposal = CouncilDirectiveProposal(
        snapshot_id=snap.snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(
                objective_id=oid,
                priority_order=i + 1,
                phase=ProposalPhase.WINDOW,
            )
            for i, oid in enumerate(ids)
        ],
    )
    return snap, arbiter, proposal, candidates or []


def test_compiler_live_food_before_medical_inversion() -> None:
    """Live qual fail: med.reserve.hold before food.meals.secure → canonicalize Food first."""
    food = ObjectiveKind.FOOD_MEALS_SECURE.value
    med = ObjectiveKind.MED_RESERVE_HOLD.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, cands = _order_fixture(
        tiers={
            food: PriorityTier.TIER_0,
            med: PriorityTier.TIER_1,
            filler: PriorityTier.TIER_2,
        },
        must_precede=[
            MustPrecedeEdge(before_id=food, after_id=med, reason="TIER_0_before_TIER_1"),
        ],
        qwen_order=[med, food, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=cands)
    assert result.model_order_status == ModelOrderStatus.CANONICALIZED
    assert result.model_requested_order == [med, food, filler]
    assert result.effective_compiled_order[0] == food
    assert result.effective_compiled_order.index(food) < result.effective_compiled_order.index(med)
    assert any(c.objective_id == food for c in result.corrections)


def test_compiler_same_tier_earlier_deadline_beats_qwen() -> None:
    early = ObjectiveKind.FOOD_RESERVE_RAISE.value
    late = ObjectiveKind.FOOD_MEALS_SECURE.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            early: PriorityTier.TIER_1,
            late: PriorityTier.TIER_1,
            filler: PriorityTier.TIER_2,
        },
        deadlines={early: 2.0, late: 5.0},
        qwen_order=[late, early, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.model_order_status == ModelOrderStatus.CANONICALIZED
    assert result.effective_compiled_order[0] == early
    assert result.effective_compiled_order[1] == late


def test_compiler_critical_food_before_low_hostile() -> None:
    food = ObjectiveKind.FOOD_RESERVE_RAISE.value
    hostile = ObjectiveKind.DEF_PERIMETER_HOLD.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            food: PriorityTier.TIER_0,
            hostile: PriorityTier.TIER_3,
            filler: PriorityTier.TIER_2,
        },
        must_precede=[
            MustPrecedeEdge(before_id=food, after_id=hostile, reason="TIER_0_before_TIER_3"),
        ],
        qwen_order=[hostile, food, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.effective_compiled_order.index(food) < result.effective_compiled_order.index(
        hostile
    )


def test_compiler_high_hostile_before_high_tech_only_with_conflict() -> None:
    hostile = ObjectiveKind.DEF_PERIMETER_HOLD.value
    tech = ObjectiveKind.TECH_CONTINUE.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    # With recorded conflict edge: Hostile before Technology.
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            hostile: PriorityTier.TIER_1,
            tech: PriorityTier.TIER_1,
            filler: PriorityTier.TIER_2,
        },
        must_precede=[
            MustPrecedeEdge(
                before_id=hostile,
                after_id=tech,
                reason="shared_conflict_hostile_beats_tech",
            ),
        ],
        qwen_order=[tech, hostile, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.model_order_status == ModelOrderStatus.CANONICALIZED
    assert result.effective_compiled_order.index(hostile) < result.effective_compiled_order.index(
        tech
    )


def test_compiler_no_conflict_same_severity_keeps_both() -> None:
    """Same HIGH severity, no must_precede: do not suppress Technology by guardian rank."""
    hostile = ObjectiveKind.DEF_PERIMETER_HOLD.value
    tech = ObjectiveKind.TECH_CONTINUE.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            hostile: PriorityTier.TIER_1,
            tech: PriorityTier.TIER_1,
            filler: PriorityTier.TIER_2,
        },
        must_precede=[],
        qwen_order=[tech, hostile, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    # Fully equivalent on tier/deadline → keep Qwen order; both survive.
    assert tech in result.effective_compiled_order
    assert hostile in result.effective_compiled_order
    assert result.effective_compiled_order == [tech, hostile, filler]
    assert result.model_order_status == ModelOrderStatus.ACCEPTED


def test_compiler_equivalent_keeps_qwen_order() -> None:
    a = ObjectiveKind.RES_STEEL_TRACK.value
    b = ObjectiveKind.RES_COMPONENTS_TRACK.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            a: PriorityTier.TIER_2,
            b: PriorityTier.TIER_2,
            filler: PriorityTier.TIER_2,
        },
        deadlines={a: 4.0, b: 4.0},
        qwen_order=[b, a, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.model_order_status == ModelOrderStatus.ACCEPTED
    assert result.effective_compiled_order == [b, a, filler]
    assert result.corrections == []


def test_compiler_must_precede_beats_qwen() -> None:
    before = ObjectiveKind.FOOD_RESERVE_RAISE.value
    after = ObjectiveKind.MED_TEND_WOUNDED.value
    filler = ObjectiveKind.BASELINE_SHELTER.value
    snap, arbiter, proposal, _ = _order_fixture(
        tiers={
            before: PriorityTier.TIER_1,
            after: PriorityTier.TIER_1,
            filler: PriorityTier.TIER_2,
        },
        must_precede=[
            MustPrecedeEdge(before_id=before, after_id=after, reason="explicit_edge"),
        ],
        qwen_order=[after, before, filler],
    )
    result = compile_directive(proposal, snapshot=snap, arbiter=arbiter, candidates=[])
    assert result.model_order_status == ModelOrderStatus.CANONICALIZED
    assert result.effective_compiled_order.index(before) < result.effective_compiled_order.index(
        after
    )


def test_string_objective_rejection() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    legacy = {
        "snapshot_id": snap.snapshot_id,
        "objectives": ["Establish immediate perimeter", "Grow food"],
    }
    with pytest.raises(ValueError, match="legacy objectives|objective_plan"):
        parse_and_compile_directive(
            json.dumps(legacy),
            snapshot=snap,
            arbiter=arbiter,
            reports=reports,
            candidates=[],
        )


@pytest.mark.asyncio
async def test_logical_call_id_idempotent_no_second_provider() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None)
    synthesis = build_synthesis_packet(
        snapshot=snap,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="run-council",
        cycle_id="c0",
    )
    proposal = _proposal_from_reports(snap, reports, arbiter)
    for entry in proposal.objective_plan:
        if entry.objective_id not in arbiter.allowed_objective_ids:
            arbiter = arbiter.model_copy(
                update={"allowed_objective_ids": list(arbiter.allowed_objective_ids) + [entry.objective_id]}
            )
    store = MemoryCouncilStore()
    store.save_raw_response(synthesis.logical_call_id, raw=proposal.model_dump_json())

    calls = {"n": 0}

    class _Comp:
        content: str
        latency_ms: float
        resolved_model: str | None
        provider: str | None
        input_tokens = 1
        output_tokens = 1
        total_tokens = 2
        reported_cost_usd = 0.0

        async def __call__(self, request: dict[str, Any]) -> Any:
            calls["n"] += 1
            self.content = proposal.model_dump_json()
            self.latency_ms = 1.0
            self.resolved_model = COUNCIL_MODEL
            self.provider = "fake"
            return self

    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=False, cloud_enabled=True)
    directive, record, _, _ = await request_council_directive(
        settings,
        snapshot=snap,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        pruned_candidates=pruned,
        synthesis=synthesis,
        completer=_Comp(),
        response_store=store,
    )
    assert directive is not None
    assert record.reused_persisted_response is True
    assert calls["n"] == 0


# --- Emergency ---


def test_level_c_proximity_uses_deterministic_bridge() -> None:
    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=False, cloud_enabled=False)
    manager = CouncilManager(settings)
    snap = _snapshot()
    manager.directive = baseline_survival_directive(snapshot_id=snap.snapshot_id, start_tick=0)
    manager.last_snapshot = snap
    manager.scheduler.next_due_tick = 10_000  # within NEEDLE_INTERVAL of tick 0? proximity from current
    # current=5000, next=10000 → delta 5000 < 15000
    state = _state(food_days=0.1)
    amendment = manager.consider_emergency(
        tick=5_000,
        state=state,
        snapshot=snap,
        reason_hint="DIRECTIVE_INFEASIBLE",
    )
    assert amendment is not None
    assert amendment.source == InstallSource.EMERGENCY_BRIDGE
    assert manager.scheduler.next_due_tick == 10_000  # clock unchanged


def test_needle_failure_does_not_escalate() -> None:
    assert needle_failure_escalates() is False
    settings = Settings(council_model=COUNCIL_MODEL, cloud_enabled=False)
    manager = CouncilManager(settings)
    snap = _snapshot()
    manager.directive = baseline_survival_directive(snapshot_id=snap.snapshot_id, start_tick=0)
    out = manager.consider_emergency(
        tick=0,
        state=_state(),
        snapshot=snap,
        reason_hint="NEEDLE_MODEL_FAILURE",
    )
    assert out is None


def test_amendment_cannot_drop_base_hard_constraint() -> None:
    snap = _snapshot()
    base = baseline_survival_directive(
        snapshot_id=snap.snapshot_id,
        start_tick=0,
        hard_constraints=["keep-food", "keep-med"],
    )
    amendment = build_emergency_amendment(
        base=base,
        snapshot=snap,
        incident_id="i1",
        installed_tick=0,
        reason=EscalationReason.SURVIVAL_COLLAPSE,
    )
    merged = merge_constraints(base, amendment)
    assert "keep-food" in merged
    assert "keep-med" in merged
    assert all(item in merged for item in amendment.hard_constraints_added)


def test_resume_conditions_expire_amendment_early() -> None:
    snap = _snapshot()
    base = baseline_survival_directive(snapshot_id=snap.snapshot_id, start_tick=0)
    amendment = build_emergency_amendment(
        base=base,
        snapshot=snap,
        incident_id="i2",
        installed_tick=0,
        reason=EscalationReason.SURVIVAL_COLLAPSE,
        max_lifetime_ticks=1_000_000,
    )
    healthy = _state(food_days=5.0, bleeding=0, power_margin=100.0)
    assert resume_conditions_met(amendment, state=healthy) is True
    assert should_expire_amendment(amendment, current_tick=10, state=healthy) is True


def test_emergency_does_not_move_cadence() -> None:
    sched = CouncilScheduler(origin_tick=0)
    sched.mark_completed(0)
    due_before = sched.next_due_tick
    assert within_council_proximity(current_tick=290_000, next_council_due_tick=due_before)
    # No mark_completed from emergency
    assert sched.next_due_tick == due_before


# --- Adversarial / validation ---


def _valid_directive(snapshot, arbiter, reports) -> FiveDayDirective:
    objectives = [
        DirectiveObjective(
            objective_id=f"obj-{i}",
            title=f"Title {i}",
            description=f"Description {i}",
            guardian_id=arbiter.locked_priorities[i],
            priority=i + 1,
            metric_name="metric",
            target_value=1.0,
        )
        for i in range(3)
    ]
    return FiveDayDirective(
        directive_id="dir-test-1",
        snapshot_id=snapshot.snapshot_id,
        window_start_tick=0,
        window_end_tick=COUNCIL_INTERVAL_TICKS,
        objectives=objectives,
        needle_operating_brief="Operate within arbiter hard constraints for five days.",
        hard_constraints=list(arbiter.hard_constraints),
        allocations=list(arbiter.locked_allocations),
        invalidation_conditions=["FOOD_COLLAPSE"],
        install_source=InstallSource.PROVIDER,
    )


def test_snapshot_identity_stable_across_analysts() -> None:
    dossier, state = _dossier(tick=12_000)
    snap = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c-tick-12000",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    before = snap.model_copy(deep=True)
    reports = run_guardian_analysts(snap)
    assert len(reports) == 10
    again = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c-tick-12000",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    assert_snapshot_identity_stable(before, again)


def test_adversarial_dropped_hard_constraint() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports, p0_p1_constraints=["P0 hold"])
    directive = _valid_directive(snap, arbiter, reports)
    broken = directive.model_copy(update={"hard_constraints": []})
    with pytest.raises(DirectiveValidationError, match="dropped hard constraint"):
        validate_directive_semantics(broken, snapshot=snap, arbiter=arbiter, reports=reports)


def test_adversarial_changed_snapshot_id() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    directive = _valid_directive(snap, arbiter, reports)
    broken = directive.model_copy(update={"snapshot_id": "cs-forged"})
    with pytest.raises(DirectiveValidationError, match="snapshot_id"):
        validate_directive_semantics(broken, snapshot=snap, arbiter=arbiter, reports=reports)


def test_adversarial_reserved_steel_to_losing_guardian() -> None:
    food = _report(GuardianId.FOOD_AGRICULTURE, Severity.HIGH, steel=40.0)
    prosperity = _report(GuardianId.PROSPERITY_DEVELOPMENT, Severity.LOW, steel=40.0)
    reports = [food, prosperity]
    arbiter = arbitrate(reports)
    snap = _snapshot()
    directive = FiveDayDirective(
        directive_id="dir-steal",
        snapshot_id=snap.snapshot_id,
        window_start_tick=0,
        window_end_tick=COUNCIL_INTERVAL_TICKS,
        objectives=[
            DirectiveObjective(
                objective_id="a",
                title="A",
                description="A desc",
                guardian_id=GuardianId.FOOD_AGRICULTURE,
                priority=1,
                metric_name="m",
            ),
            DirectiveObjective(
                objective_id="b",
                title="B",
                description="B desc",
                guardian_id=GuardianId.FOOD_AGRICULTURE,
                priority=2,
                metric_name="m",
            ),
            DirectiveObjective(
                objective_id="c",
                title="C",
                description="C desc",
                guardian_id=GuardianId.FOOD_AGRICULTURE,
                priority=3,
                metric_name="m",
            ),
        ],
        needle_operating_brief="Keep food first.",
        hard_constraints=list(arbiter.hard_constraints),
        allocations=[
            ArbiterAllocation(
                key="steel",
                guardian_id=GuardianId.PROSPERITY_DEVELOPMENT,
                amount=40.0,
            )
        ],
        invalidation_conditions=["X"],
    )
    with pytest.raises(DirectiveValidationError, match="allocation of steel"):
        validate_directive_semantics(directive, snapshot=snap, arbiter=arbiter, reports=reports)


def test_adversarial_actionintent_and_pawn_id_rejected() -> None:
    with pytest.raises(ValueError, match="action intent|pawn"):
        FiveDayDirective(
            directive_id="bad",
            snapshot_id="cs-x",
            window_start_tick=0,
            window_end_tick=100,
            objectives=[
                DirectiveObjective(
                    objective_id="a",
                    title="A",
                    description="call ActionIntent set_draft",
                    guardian_id=GuardianId.HOSTILE_DEFENSE,
                    priority=1,
                    metric_name="m",
                ),
                DirectiveObjective(
                    objective_id="b",
                    title="B",
                    description="B",
                    guardian_id=GuardianId.HOSTILE_DEFENSE,
                    priority=2,
                    metric_name="m",
                ),
                DirectiveObjective(
                    objective_id="c",
                    title="C",
                    description="C",
                    guardian_id=GuardianId.HOSTILE_DEFENSE,
                    priority=3,
                    metric_name="m",
                ),
            ],
            needle_operating_brief="ok",
            hard_constraints=[],
            invalidation_conditions=["X"],
        )


def test_extend_previous_vs_baseline() -> None:
    snap = _snapshot()
    previous = baseline_survival_directive(snapshot_id=snap.snapshot_id, start_tick=0)
    previous = previous.model_copy(update={"install_source": InstallSource.PROVIDER})
    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=True, cloud_enabled=False)
    manager = CouncilManager(settings)
    manager.directive = previous
    reports = run_guardian_analysts(snap)
    assert manager.can_extend_previous(reports) is True
    extended = extend_previous_directive(previous, start_tick=300_000)
    assert extended.install_source == InstallSource.EXTEND_PREVIOUS
    manager.directive = extended
    manager._extended_once = True
    assert manager.can_extend_previous(reports) is False


def test_council_needle_brief_provenance() -> None:
    snap = _snapshot()
    directive = baseline_survival_directive(snapshot_id=snap.snapshot_id, start_tick=0)
    brief = needle_brief_from_directive(directive)
    assert brief.strategy_source == StrategySource.GUARDIAN_COUNCIL
    assert brief.strategy_source_id == directive.directive_id
    assert brief.commander_epoch_id is None


def test_reflex_override_recording() -> None:
    settings = Settings(council_model=COUNCIL_MODEL, cloud_enabled=False)
    manager = CouncilManager(settings)
    manager.directive = baseline_survival_directive(snapshot_id="council-x-c0", start_tick=0)
    override = manager.record_override(
        tick=10,
        reflex="set_draft",
        constraint="P0/P1 reflexes preempt council",
        statement="P0/P1 reflex acted against council constraint",
    )
    assert override.reflex == "set_draft"
    assert len(manager.store.overrides) == 1


def test_commander_needle_brief_keeps_epoch_id() -> None:
    plan = conservative_continuity(start_day=0, epoch_length_days=2, epoch_id="epoch-9")
    brief = needle_brief_from_commander(plan)
    assert brief.strategy_source == StrategySource.COMMANDER
    assert brief.commander_epoch_id == "epoch-9"


def test_model_gate_rejects_wrong_model() -> None:
    with pytest.raises(CouncilModelGateError):
        assert_council_model(Settings(council_model="qwen/qwen3-235b-a22b"))
    assert assert_council_model(Settings(council_model=COUNCIL_MODEL)) == COUNCIL_MODEL


def test_request_body_json_object_no_require_parameters() -> None:
    snap = _snapshot()
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    digest = build_execution_digest(previous=None)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    synthesis = build_synthesis_packet(
        snapshot=snap,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="run-council",
        cycle_id="c0",
    )
    packet = build_council_packet(
        snapshot=snap,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        pruned_candidates=pruned,
        synthesis=synthesis,
    )
    body = council_request_body(model=COUNCIL_MODEL, packet=packet)
    assert body["response_format"] == {"type": "json_object"}
    assert body["extra_body"]["provider"].get("require_parameters") is not True
    assert "candidates" in packet.model_dump()
    assert len(packet.candidates) <= MAX_CANDIDATES_TO_QWEN


def test_parse_valid_provider_proposal() -> None:
    snap = _snapshot(food_days=1.0)
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    proposal = _proposal_from_reports(snap, reports, arbiter)
    for entry in proposal.objective_plan:
        if entry.objective_id not in arbiter.allowed_objective_ids:
            arbiter = arbiter.model_copy(
                update={"allowed_objective_ids": list(arbiter.allowed_objective_ids) + [entry.objective_id]}
            )
    parsed = parse_and_validate_directive(
        proposal.model_dump_json(),
        snapshot=snap,
        arbiter=arbiter,
        reports=reports,
        candidates=pruned,
    )
    assert parsed.snapshot_id == snap.snapshot_id
    assert parsed.install_source == InstallSource.PROVIDER


@pytest.mark.asyncio
async def test_manager_falls_back_without_credentials() -> None:
    settings = Settings(
        council_model=COUNCIL_MODEL,
        council_enabled=True,
        cloud_enabled=False,
        openrouter_api_key="",
    )
    manager = CouncilManager(settings)
    pauses = 0
    resumes = 0

    async def pause() -> bool:
        nonlocal pauses
        pauses += 1
        return True

    async def resume(speed: int) -> bool:
        nonlocal resumes
        del speed
        resumes += 1
        return True

    dossier, state = _dossier(tick=0)
    directive = await manager.review(
        tick=0,
        dossier=dossier,
        pause=pause,
        resume=resume,
        state=state,
        run_id="run-council",
        cycle_id="c0",
    )
    assert pauses == 1 and resumes == 1
    assert directive.install_source == InstallSource.BASELINE_SURVIVAL
    assert manager.scheduler.cycles_completed == 1
    assert "snapshot_invalid" not in manager.events or directive.snapshot_id
    assert manager.events[0] == "pause"
    assert manager.events[-1] == "resume"
