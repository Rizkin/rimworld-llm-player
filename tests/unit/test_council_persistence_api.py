"""Persistence round-trip and GET /api/dashboard/council current vs historical."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rimplayer.council.catalog import ObjectiveKind
from rimplayer.council.compiler import COMPILER_POLICY_VERSION
from rimplayer.council.dashboard_view import council_block_from_cycle, enrich_council_dashboard_block
from rimplayer.council.models import (
    GUARDIAN_RANK,
    ArbiterDecision,
    CouncilCallRecord,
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
from rimplayer.council.status import publish_council_status, register_council_store
from rimplayer.council.store import (
    ARBITER_POLICY_VERSION,
    COUNCIL_SCHEMA_VERSION,
    NOT_AVAILABLE,
    CouncilCycleRecord,
    MemoryCouncilStore,
)
from rimplayer.dashboard import routes as dashboard_routes

FOOD = ObjectiveKind.FOOD_MEALS_SECURE.value
MED = ObjectiveKind.MED_RESERVE_HOLD.value
POWER = ObjectiveKind.POWER_MARGIN_RESTORE.value


def _arbiter() -> ArbiterDecision:
    return ArbiterDecision(
        locked_priorities=[GuardianId.FOOD_AGRICULTURE, GuardianId.MEDICAL_HEALTH],
        locked_objective_ids=[FOOD, MED],
        allowed_objective_ids=[FOOD, MED, POWER],
        deferred_objective_ids=[],
        deferred_conflicts=["steel contested"],
        priority_tiers={
            FOOD: PriorityTier.TIER_0,
            MED: PriorityTier.TIER_1,
            POWER: PriorityTier.TIER_2,
        },
        must_precede=[],
        hard_constraints=["P0 keep colonists alive"],
        locked_allocations=[],
    )


def _reports() -> list[GuardianReport]:
    return [
        GuardianReport(
            guardian_id=g,
            severity=Severity.CRITICAL if i == 0 else Severity.LOW,
            risks=[f"risk-{g.value}"],
            candidates=[],
        )
        for i, g in enumerate(GUARDIAN_RANK)
    ]


def _synthesis(run_id: str = "run-a", cycle_id: str = "c0") -> CouncilSynthesisPacket:
    return CouncilSynthesisPacket(
        snapshot_id=f"council-{run_id}-{cycle_id}",
        material_hash="abc",
        compact_summary="g",
        guardian_reports=[],
        pruned_candidates=[],
        arbiter={},
        previous_directive_summary=None,
        execution_digest={},
        synthesis_packet_hash="hash1",
        logical_call_id=f"call-{run_id}-{cycle_id}",
    )


def _directive(snapshot_id: str, *, order: list[str]) -> FiveDayDirective:
    return FiveDayDirective(
        directive_id="council-test-dir",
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
        needle_operating_brief="brief",
        hard_constraints=["P0 keep colonists alive"],
        allocations=[],
        invalidation_conditions=["COLONIST_DEATH"],
        install_source=InstallSource.PROVIDER,
    )


def _candidates() -> list[ObjectiveCandidate]:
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


def test_cycle_story_persistence_round_trip() -> None:
    store = MemoryCouncilStore()
    arbiter = _arbiter()
    reports = _reports()
    candidates = _candidates()
    synthesis = _synthesis("run-persist", "c1")
    order = [FOOD, MED, POWER]
    requested = [MED, FOOD, POWER]
    compile_result = DirectiveCompileResult(
        directive=_directive(synthesis.snapshot_id, order=order),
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
    store.save_compile_audit(synthesis.logical_call_id, compile_result=compile_result)
    record = store.save_cycle(
        run_id="run-persist",
        cycle_id="c1",
        snapshot_id=synthesis.snapshot_id,
        material_hash="abc",
        synthesis=synthesis,
        reports=reports,
        arbiter=arbiter,
        proposal=None,
        directive=compile_result.directive,
        call_record=CouncilCallRecord(
            model="qwen/qwen3.7-flash",
            requested_model="qwen/qwen3.7-flash",
            provider_success=True,
            schema_valid=True,
            semantic_valid=True,
            outcome="ok",
            install_source=InstallSource.PROVIDER,
            logical_call_id=synthesis.logical_call_id,
            input_tokens=10,
            output_tokens=20,
            total_tokens=30,
            reported_cost_usd=0.01,
            latency_ms=12.0,
        ),
        candidates=candidates,
        compile_result=compile_result,
    )

    assert record.council_schema_version == COUNCIL_SCHEMA_VERSION
    assert record.arbiter_policy_version == ARBITER_POLICY_VERSION
    assert record.compiler_policy_version == COMPILER_POLICY_VERSION
    assert record.model_order_status == ModelOrderStatus.CANONICALIZED.value
    assert json.loads(record.model_requested_order_json or "[]") == requested
    assert json.loads(record.effective_compiled_order_json or "[]") == order
    assert len(json.loads(record.corrections_json or "[]")) == 2
    assert record.install_source == InstallSource.PROVIDER.value
    assert record.needle_strategy_source_id == "council-test-dir"
    assert record.candidates_json is not None
    assert len(json.loads(record.reports_json)) == 10

    store.save_cycle(
        run_id="run-persist",
        cycle_id="c1",
        snapshot_id=synthesis.snapshot_id,
        material_hash="abc",
        synthesis=synthesis,
        reports=reports,
        arbiter=arbiter,
        proposal=None,
        directive=compile_result.directive,
        call_record=None,
        candidates=candidates,
        compile_result=compile_result,
    )
    assert len(store.list_cycles("run-persist")) == 1

    block = council_block_from_cycle(
        run_id="run-persist",
        cycle=record,
        enabled_setting=True,
        status_label="ACTIVE",
        view_label="CURRENT",
    )
    assert block["council_schema_version"] == COUNCIL_SCHEMA_VERSION
    assert block["arbiter_policy_version"] == ARBITER_POLICY_VERSION
    assert block["compiler_policy_version"] == COMPILER_POLICY_VERSION
    assert block["model_order_status"] == ModelOrderStatus.CANONICALIZED.value
    assert block["model_requested_order"] == requested
    assert block["effective_compiled_order"] == order
    assert block["why_this_directive"]["order_canonicalized"] is True
    assert block["why_this_directive"]["top_selected_objective"] == FOOD
    assert block["order_comparison"]["model_requested_order"] == requested
    assert block["guardian_count"] == 10
    assert block["needle"]["strategy_source_id"] == "council-test-dir"
    # ObjectivePlanEntry imported to keep catalog helpers honest for lane C fixtures.
    assert ObjectivePlanEntry(
        objective_id=FOOD, priority_order=1, phase=ProposalPhase.IMMEDIATE
    ).objective_id == FOOD


def test_historical_cycle_not_reinterpreted_missing_fields() -> None:
    """Legacy row without policy/order stamps → NOT AVAILABLE; no recompile."""
    synthesis = _synthesis("run-old", "c0")
    legacy = CouncilCycleRecord(
        run_id="run-old",
        cycle_id="c0",
        snapshot_id=synthesis.snapshot_id,
        material_hash="m",
        packet_hash="p",
        logical_call_id=synthesis.logical_call_id,
        reports_json="[]",
        arbiter_json="{}",
        proposal_json=None,
        directive_json=json.dumps(
            {
                "directive_id": "council-legacy",
                "snapshot_id": synthesis.snapshot_id,
                "window_start_tick": 0,
                "window_end_tick": 1,
                "window_days": 5,
                "objectives": [],
                "needle_operating_brief": "x",
                "hard_constraints": [],
                "allocations": [],
                "invalidation_conditions": [],
                "install_source": "PROVIDER",
            }
        ),
        call_record_json=None,
    )
    block = council_block_from_cycle(
        run_id="run-old",
        cycle=legacy,
        enabled_setting=False,
        status_label="STORED",
        view_label="HISTORICAL",
    )
    assert block["view_label"] == "HISTORICAL"
    assert block["historical"] is True
    assert block["council_schema_version"] == NOT_AVAILABLE
    assert block["arbiter_policy_version"] == NOT_AVAILABLE
    assert block["compiler_policy_version"] == NOT_AVAILABLE
    assert block["model_order_status"] == NOT_AVAILABLE
    assert block["model_requested_order"] == NOT_AVAILABLE
    assert block["effective_compiled_order"] == NOT_AVAILABLE
    assert block["why_this_directive"]["order_canonicalized"] == NOT_AVAILABLE
    assert block["order_comparison"]["corrections"] == NOT_AVAILABLE


def test_api_council_current_vs_historical(tmp_path: Path) -> None:
    store = MemoryCouncilStore()
    register_council_store(store)
    arbiter = _arbiter()
    reports = _reports()
    syn_cur = _synthesis("run-api", "c1")
    syn_old = _synthesis("run-api", "c0")
    order = [FOOD, MED, POWER]
    compile_result = DirectiveCompileResult(
        directive=_directive(syn_cur.snapshot_id, order=order),
        model_order_status=ModelOrderStatus.ACCEPTED,
        model_requested_order=order,
        effective_compiled_order=order,
        corrections=[],
    )
    for syn, cycle in ((syn_old, "c0"), (syn_cur, "c1")):
        store.save_cycle(
            run_id="run-api",
            cycle_id=cycle,
            snapshot_id=syn.snapshot_id,
            material_hash="m",
            synthesis=syn,
            reports=reports,
            arbiter=arbiter,
            proposal=None,
            directive=_directive(syn.snapshot_id, order=order),
            call_record=CouncilCallRecord(
                model="qwen/qwen3.7-flash",
                requested_model="qwen/qwen3.7-flash",
                provider_success=True,
                outcome="ok",
                logical_call_id=syn.logical_call_id,
            ),
            candidates=[],
            compile_result=compile_result if cycle == "c1" else None,
            model_order_status=None if cycle == "c0" else ModelOrderStatus.ACCEPTED.value,
        )
        if cycle == "c0":
            row = store.get_cycle("run-api", "c0")
            assert row is not None
            row.model_order_status = None
            row.model_requested_order_json = None
            row.effective_compiled_order_json = None
            row.corrections_json = None
            row.council_schema_version = None
            row.arbiter_policy_version = None
            row.compiler_policy_version = None

    live = enrich_council_dashboard_block(
        {
            "enabled_setting": True,
            "status_label": "ACTIVE",
            "run_id": "run-api",
            "cycle_id": "c1",
            "snapshot_id": syn_cur.snapshot_id,
            "directive_id": "council-test-dir",
            "install_source": "PROVIDER",
            "model_order_status": ModelOrderStatus.ACCEPTED.value,
            "model_requested_order": order,
            "effective_compiled_order": order,
            "corrections": [],
            "council_schema_version": COUNCIL_SCHEMA_VERSION,
            "arbiter_policy_version": ARBITER_POLICY_VERSION,
            "compiler_policy_version": COMPILER_POLICY_VERSION,
            "reports": [r.model_dump(mode="json") for r in reports],
            "view_label": "CURRENT",
        }
    )
    publish_council_status(live)

    db = tmp_path / "dash.sqlite3"
    db.touch()
    dashboard_routes.configure(db, dist=None)
    app = FastAPI()
    app.include_router(dashboard_routes.router)
    client = TestClient(app)

    current = client.get("/api/dashboard/council", params={"run_id": "run-api", "cycle_id": "c1"})
    assert current.status_code == 200
    cur_body = current.json()
    assert cur_body["view_label"] == "CURRENT"
    assert cur_body["model_order_status"] == ModelOrderStatus.ACCEPTED.value
    assert cur_body["effective_compiled_order"] == order
    assert "why_this_directive" in cur_body
    assert cur_body["why_this_directive"]["order_canonicalized"] is False
    assert cur_body["guardian_count"] == 10

    historical = client.get(
        "/api/dashboard/council", params={"run_id": "run-api", "cycle_id": "c0"}
    )
    assert historical.status_code == 200
    hist = historical.json()
    assert hist["view_label"] == "HISTORICAL"
    assert hist["historical"] is True
    assert hist["council_schema_version"] == NOT_AVAILABLE
    assert hist["model_order_status"] == NOT_AVAILABLE
    assert hist["order_comparison"]["model_requested_order"] == NOT_AVAILABLE
