"""Shared fixtures for Lane C proofs. No Qwen, no RimWorld."""

from __future__ import annotations

import json
from typing import Any

from rimplayer.council.catalog import ObjectiveKind
from rimplayer.council.compiler import COMPILER_POLICY_VERSION
from rimplayer.council.models import (
    GUARDIAN_RANK,
    ArbiterDecision,
    CouncilCallRecord,
    CouncilDirectiveProposal,
    CouncilSynthesisPacket,
    DirectiveCompileResult,
    DirectiveObjective,
    FiveDayDirective,
    GuardianId,
    GuardianReport,
    InstallSource,
    ModelOrderStatus,
    ObjectiveCandidate,
    ObjectivePlanEntry,
    OrderCorrection,
    PriorityTier,
    ProposalPhase,
    Severity,
)
from rimplayer.council.store import (
    ARBITER_POLICY_VERSION,
    COUNCIL_SCHEMA_VERSION,
)

FOOD = ObjectiveKind.FOOD_MEALS_SECURE.value
MED = ObjectiveKind.MED_RESERVE_HOLD.value
POWER = ObjectiveKind.POWER_MARGIN_RESTORE.value
SHELTER = ObjectiveKind.SHELTER_BEDS_COVER.value
DEF = ObjectiveKind.DEF_PERIMETER_HOLD.value

RUN_A = "lane-c-run-a"
RUN_B = "lane-c-run-b"
CYCLE_ID = "cycle-day0"
CYCLE_DAY5 = "cycle-day5"
TIMELINE_A = "tl-lane-c-a"
SNAPSHOT_A = "council-lane-c-run-a-cycle-day0"
DIRECTIVE_ID = "council-lane-c-dir-001"
LOGICAL_CALL = "call-lane-c-day0"


def arbiter() -> ArbiterDecision:
    return ArbiterDecision(
        locked_priorities=[GuardianId.FOOD_AGRICULTURE, GuardianId.MEDICAL_HEALTH],
        locked_objective_ids=[FOOD, MED],
        allowed_objective_ids=[FOOD, MED, POWER, SHELTER, DEF],
        deferred_objective_ids=[],
        deferred_conflicts=["steel contested by logistics vs defense"],
        priority_tiers={
            FOOD: PriorityTier.TIER_0,
            MED: PriorityTier.TIER_1,
            POWER: PriorityTier.TIER_2,
            SHELTER: PriorityTier.TIER_2,
            DEF: PriorityTier.TIER_1,
        },
        must_precede=[],
        hard_constraints=["P0 keep colonists alive"],
        locked_allocations=[],
    )


def reports() -> list[GuardianReport]:
    out: list[GuardianReport] = []
    for i, g in enumerate(GUARDIAN_RANK):
        # Catalog kinds only — objective_id must match the stable id pattern.
        catalog_map = {
            GuardianId.FOOD_AGRICULTURE: FOOD,
            GuardianId.MEDICAL_HEALTH: MED,
            GuardianId.POWER_INFRASTRUCTURE: POWER,
            GuardianId.ENVIRONMENT_SHELTER: SHELTER,
            GuardianId.HOSTILE_DEFENSE: DEF,
            GuardianId.POPULATION_WORKFORCE: ObjectiveKind.POP_WORKFORCE_PRESERVE.value,
            GuardianId.RESOURCES_LOGISTICS: ObjectiveKind.RES_STEEL_TRACK.value,
            GuardianId.TECHNOLOGY_RESEARCH: ObjectiveKind.TECH_CONTINUE.value,
            GuardianId.WORLD_DIPLOMACY: ObjectiveKind.WORLD_DIPLOMACY_HOLD.value,
            GuardianId.PROSPERITY_DEVELOPMENT: ObjectiveKind.PROSPERITY_DEFER.value,
        }
        objective_id = catalog_map[g]
        out.append(
            GuardianReport(
                guardian_id=g,
                severity=Severity.CRITICAL if i == 0 else (Severity.HIGH if i < 3 else Severity.LOW),
                risks=[f"opinion-{g.value}-primary", f"opinion-{g.value}-secondary"],
                objectives=[objective_id],
                evidence=[f"evidence-{g.value}"],
                constraints=[f"constraint-{g.value}"],
                candidates=[
                    ObjectiveCandidate(
                        objective_id=objective_id,
                        guardian_id=g,
                        severity=Severity.CRITICAL if i == 0 else Severity.MEDIUM,
                    )
                ],
            )
        )
    return out


def candidates() -> list[ObjectiveCandidate]:
    return [
        ObjectiveCandidate(
            objective_id=FOOD,
            guardian_id=GuardianId.FOOD_AGRICULTURE,
            severity=Severity.CRITICAL,
        ),
        ObjectiveCandidate(
            objective_id=MED,
            guardian_id=GuardianId.MEDICAL_HEALTH,
            severity=Severity.HIGH,
        ),
        ObjectiveCandidate(
            objective_id=POWER,
            guardian_id=GuardianId.POWER_INFRASTRUCTURE,
            severity=Severity.MEDIUM,
        ),
    ]


def synthesis(
    *,
    run_id: str = RUN_A,
    cycle_id: str = CYCLE_ID,
    snapshot_id: str = SNAPSHOT_A,
    logical_call_id: str = LOGICAL_CALL,
) -> CouncilSynthesisPacket:
    return CouncilSynthesisPacket(
        snapshot_id=snapshot_id,
        material_hash="material-lane-c-abc",
        compact_summary="lane-c proof synthesis",
        guardian_reports=[],
        pruned_candidates=[],
        arbiter={},
        previous_directive_summary=None,
        execution_digest={},
        synthesis_packet_hash="packet-hash-lane-c",
        logical_call_id=logical_call_id,
    )


def directive(snapshot_id: str, *, order: list[str]) -> FiveDayDirective:
    return FiveDayDirective(
        directive_id=DIRECTIVE_ID,
        snapshot_id=snapshot_id,
        window_start_tick=0,
        window_end_tick=300_000,
        window_days=5,
        objectives=[
            DirectiveObjective(
                objective_id=oid,
                title=oid,
                description=oid,
                guardian_id=GuardianId.FOOD_AGRICULTURE,
                priority=i,
                metric_name="m",
                target_value=1.0,
            )
            for i, oid in enumerate(order, start=1)
        ],
        needle_operating_brief="Secure meals then medical reserve; Needle executes within Council constraints.",
        hard_constraints=["P0 keep colonists alive"],
        allocations=[],
        invalidation_conditions=["COLONIST_DEATH"],
        install_source=InstallSource.PROVIDER,
    )


def proposal(snapshot_id: str, order: list[str]) -> CouncilDirectiveProposal:
    return CouncilDirectiveProposal(
        snapshot_id=snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(
                objective_id=oid,
                priority_order=i,
                phase=ProposalPhase.IMMEDIATE if i == 1 else ProposalPhase.NEAR,
            )
            for i, oid in enumerate(order, start=1)
        ],
        strategic_intent="Survive day zero with meal security.",
        rationale_summary="Food critical; medical locked.",
        risk_notes="Steel contested.",
    )


def compile_result(snapshot_id: str) -> DirectiveCompileResult:
    order = [FOOD, MED, POWER]
    requested = [MED, FOOD, POWER]
    return DirectiveCompileResult(
        directive=directive(snapshot_id, order=order),
        model_order_status=ModelOrderStatus.CANONICALIZED,
        model_requested_order=requested,
        effective_compiled_order=order,
        corrections=[
            OrderCorrection(
                objective_id=MED,
                model_requested_index=1,
                effective_compiled_index=2,
                reason="tier",
            ),
            OrderCorrection(
                objective_id=FOOD,
                model_requested_index=2,
                effective_compiled_index=1,
                reason="tier",
            ),
        ],
    )


def call_record(logical_call_id: str = LOGICAL_CALL) -> CouncilCallRecord:
    return CouncilCallRecord(
        model="qwen/qwen3.7-flash",
        requested_model="qwen/qwen3.7-flash",
        provider_success=True,
        schema_valid=True,
        semantic_valid=True,
        outcome="ok",
        install_source=InstallSource.PROVIDER,
        logical_call_id=logical_call_id,
        input_tokens=100,
        output_tokens=200,
        total_tokens=300,
        reported_cost_usd=0.02,
        latency_ms=42.0,
    )


def identity_kwargs(*, game_tick: int, game_day: float) -> dict[str, Any]:
    return {
        "timeline_id": TIMELINE_A,
        "observation_hash": "obs-lane-c-hash",
        "game_tick": game_tick,
        "game_day": game_day,
    }


def assert_final_story_intact(row: Any) -> list[str]:
    """Return failure messages if coalesce wiped fields or story incomplete."""
    fails: list[str] = []
    if row is None:
        return ["row is None"]
    reports = json.loads(row.reports_json)
    if len(reports) != 10:
        fails.append(f"guardian_count={len(reports)} expected 10")
    arbiter_obj = json.loads(row.arbiter_json)
    if not arbiter_obj.get("deferred_conflicts"):
        fails.append("arbiter deferred_conflicts wiped")
    if row.proposal_json is None:
        fails.append("proposal_json wiped")
    if row.directive_json is None:
        fails.append("directive_json wiped")
    else:
        d = json.loads(row.directive_json)
        if d.get("directive_id") != DIRECTIVE_ID:
            fails.append(f"directive_id mismatch {d.get('directive_id')}")
    if row.call_record_json is None:
        fails.append("call_record_json wiped")
    if row.candidates_json is None:
        fails.append("candidates_json wiped")
    if row.model_order_status != ModelOrderStatus.CANONICALIZED.value:
        fails.append(f"model_order_status={row.model_order_status}")
    if row.needle_strategy_source_id != DIRECTIVE_ID:
        fails.append(f"needle_strategy_source_id={row.needle_strategy_source_id}")
    if row.council_schema_version != COUNCIL_SCHEMA_VERSION:
        fails.append("council_schema_version wiped")
    if row.arbiter_policy_version != ARBITER_POLICY_VERSION:
        fails.append("arbiter_policy_version wiped")
    if row.compiler_policy_version != COMPILER_POLICY_VERSION:
        fails.append("compiler_policy_version wiped")
    if row.timeline_id != TIMELINE_A:
        fails.append(f"timeline_id={row.timeline_id}")
    if row.snapshot_id != SNAPSHOT_A:
        fails.append(f"snapshot_id={row.snapshot_id}")
    return fails
