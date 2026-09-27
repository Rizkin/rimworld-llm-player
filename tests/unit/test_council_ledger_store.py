"""Focused unit tests for durable council_cycles ledger + LedgerCouncilStore."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.council.catalog import ObjectiveKind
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
    PriorityTier,
    Severity,
)
from rimplayer.council.store import (
    CouncilCycleRecord,
    LedgerCouncilStore,
    MemoryCouncilStore,
    coalesce_cycle_record,
)
from rimplayer.ledger import Ledger

FOOD = ObjectiveKind.FOOD_MEALS_SECURE.value
MED = ObjectiveKind.MED_RESERVE_HOLD.value
POWER = ObjectiveKind.POWER_MARGIN_RESTORE.value


def _arbiter() -> ArbiterDecision:
    return ArbiterDecision(
        locked_priorities=[GuardianId.FOOD_AGRICULTURE],
        locked_objective_ids=[FOOD],
        allowed_objective_ids=[FOOD, MED],
        deferred_objective_ids=[],
        deferred_conflicts=[],
        priority_tiers={FOOD: PriorityTier.TIER_0, MED: PriorityTier.TIER_1},
        must_precede=[],
        hard_constraints=["alive"],
        locked_allocations=[],
    )


def _reports() -> list[GuardianReport]:
    return [
        GuardianReport(
            guardian_id=g,
            severity=Severity.LOW,
            risks=[],
            candidates=[],
        )
        for g in GUARDIAN_RANK
    ]


def _synthesis(run_id: str, cycle_id: str) -> CouncilSynthesisPacket:
    return CouncilSynthesisPacket(
        snapshot_id=f"council-{run_id}-{cycle_id}",
        material_hash="mat",
        compact_summary="g",
        guardian_reports=[],
        pruned_candidates=[],
        arbiter={},
        previous_directive_summary=None,
        execution_digest={},
        synthesis_packet_hash=f"pkt-{cycle_id}",
        logical_call_id=f"call-{run_id}-{cycle_id}",
    )


def _directive(snapshot_id: str) -> FiveDayDirective:
    order = [FOOD, MED, POWER]
    return FiveDayDirective(
        directive_id="dir-1",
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
        needle_operating_brief="survive",
        hard_constraints=[],
        allocations=[],
        invalidation_conditions=[],
        install_source=InstallSource.PROVIDER,
    )


def test_memory_coalesce_keeps_prior_non_null() -> None:
    existing = CouncilCycleRecord(
        run_id="r",
        cycle_id="c0",
        snapshot_id="s",
        material_hash="m",
        packet_hash="p",
        logical_call_id="l",
        reports_json="[]",
        arbiter_json="{}",
        proposal_json='{"ok":true}',
        directive_json=None,
        call_record_json=None,
        timeline_id="tl",
        game_tick=100,
        game_day=1.0,
    )
    incoming = CouncilCycleRecord(
        run_id="r",
        cycle_id="c0",
        snapshot_id="s2",
        material_hash="m2",
        packet_hash="p2",
        logical_call_id="l2",
        reports_json="[1]",
        arbiter_json='{"a":1}',
        proposal_json=None,
        directive_json='{"directive_id":"d"}',
        call_record_json=None,
        timeline_id=None,
        game_tick=None,
        game_day=2.0,
    )
    merged = coalesce_cycle_record(existing, incoming)
    assert merged.proposal_json == '{"ok":true}'
    assert merged.directive_json == '{"directive_id":"d"}'
    assert merged.timeline_id == "tl"
    assert merged.game_tick == 100
    assert merged.game_day == 2.0
    assert merged.snapshot_id == "s2"


def test_ledger_upsert_one_row_coalesce(tmp_path: Path) -> None:
    db = tmp_path / "council.sqlite3"
    ledger = Ledger(path=db)
    store = LedgerCouncilStore(ledger)
    syn = _synthesis("run-a", "c0")
    reports = _reports()
    arbiter = _arbiter()

    store.save_cycle(
        run_id="run-a",
        cycle_id="c0",
        snapshot_id=syn.snapshot_id,
        material_hash="mat",
        synthesis=syn,
        reports=reports,
        arbiter=arbiter,
        proposal=None,
        directive=None,
        call_record=None,
        timeline_id="timeline-1",
        observation_hash="obs-1",
        game_tick=50_000,
        game_day=0.0,
    )
    store.save_cycle(
        run_id="run-a",
        cycle_id="c0",
        snapshot_id=syn.snapshot_id,
        material_hash="mat",
        synthesis=syn,
        reports=reports,
        arbiter=arbiter,
        proposal=None,
        directive=_directive(syn.snapshot_id),
        call_record=CouncilCallRecord(
            model="qwen/qwen3.7-flash",
            requested_model="qwen/qwen3.7-flash",
            provider_success=True,
            outcome="ok",
            install_source=InstallSource.PROVIDER,
            logical_call_id=syn.logical_call_id,
        ),
        compile_result=DirectiveCompileResult(
            directive=_directive(syn.snapshot_id),
            model_order_status=ModelOrderStatus.ACCEPTED,
            model_requested_order=[FOOD],
            effective_compiled_order=[FOOD],
            corrections=[],
        ),
        # Intentionally omit identity — must not clear prior values.
        timeline_id=None,
        observation_hash=None,
        game_tick=None,
        game_day=None,
    )

    rows = ledger.list_council_cycles("run-a")
    assert len(rows) == 1
    row = rows[0]
    assert row["timeline_id"] == "timeline-1"
    assert row["observation_hash"] == "obs-1"
    assert row["game_tick"] == 50_000
    assert row["game_day"] == 0.0
    assert row["directive_json"] is not None
    assert row["call_record_json"] is not None
    assert json.loads(row["reports_json"])  # still present
    got = store.get_cycle("run-a", "c0")
    assert got is not None
    assert got.install_source == InstallSource.PROVIDER.value
    ledger.close()


def test_latest_and_list_order_by_game_tick(tmp_path: Path) -> None:
    db = tmp_path / "order.sqlite3"
    ledger = Ledger(path=db)
    store = LedgerCouncilStore(ledger)
    reports = _reports()
    arbiter = _arbiter()

    for cycle_id, tick, day in (("c-day0", 10_000, 0.0), ("c-day5", 310_000, 5.0)):
        syn = _synthesis("run-ord", cycle_id)
        store.save_cycle(
            run_id="run-ord",
            cycle_id=cycle_id,
            snapshot_id=syn.snapshot_id,
            material_hash="m",
            synthesis=syn,
            reports=reports,
            arbiter=arbiter,
            proposal=None,
            directive=None,
            call_record=None,
            timeline_id="tl",
            observation_hash=f"obs-{cycle_id}",
            game_tick=tick,
            game_day=day,
        )

    listed = store.list_cycles("run-ord")
    assert [c.cycle_id for c in listed] == ["c-day0", "c-day5"]
    latest = store.latest_cycle("run-ord")
    assert latest is not None
    assert latest.cycle_id == "c-day5"
    assert latest.game_tick == 310_000

    # Same tick: cycle_id DESC for latest, ASC for list.
    syn_b = _synthesis("run-ord", "c-z")
    store.save_cycle(
        run_id="run-ord",
        cycle_id="c-z",
        snapshot_id=syn_b.snapshot_id,
        material_hash="m",
        synthesis=syn_b,
        reports=reports,
        arbiter=arbiter,
        proposal=None,
        directive=None,
        call_record=None,
        game_tick=310_000,
        game_day=5.0,
    )
    assert store.latest_cycle("run-ord").cycle_id == "c-z"  # type: ignore[union-attr]
    assert [c.cycle_id for c in store.list_cycles("run-ord")] == [
        "c-day0",
        "c-day5",
        "c-z",
    ]
    ledger.close()


def test_memory_store_ordering_matches_ledger_contract() -> None:
    store = MemoryCouncilStore()
    reports = _reports()
    arbiter = _arbiter()
    for cycle_id, tick in (("early", 1), ("late", 9), ("mid", 5)):
        syn = _synthesis("mem", cycle_id)
        store.save_cycle(
            run_id="mem",
            cycle_id=cycle_id,
            snapshot_id=syn.snapshot_id,
            material_hash="m",
            synthesis=syn,
            reports=reports,
            arbiter=arbiter,
            proposal=None,
            directive=None,
            call_record=None,
            game_tick=tick,
            game_day=float(tick),
        )
    assert [c.cycle_id for c in store.list_cycles("mem")] == ["early", "mid", "late"]
    assert store.latest_cycle("mem").cycle_id == "late"  # type: ignore[union-attr]


def test_schema_creates_council_cycles_and_index(tmp_path: Path) -> None:
    db = tmp_path / "schema.sqlite3"
    ledger = Ledger(path=db)
    with ledger._lock:
        tables = {
            str(r[0])
            for r in ledger._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        indexes = {
            str(r[0])
            for r in ledger._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        pk = ledger._conn.execute("PRAGMA table_info(council_cycles)").fetchall()
    assert "council_cycles" in tables
    assert "idx_council_cycles_run_tick" in indexes
    pk_cols = [str(r["name"]) for r in pk if int(r["pk"]) > 0]
    assert pk_cols == ["run_id", "cycle_id"]
    ledger.close()
