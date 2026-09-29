"""V2.1 Phase 4 StrategicDigest: bounded, deterministic, safety-preserving, semantic-only."""

from __future__ import annotations

import random

from rimplayer.config import Settings
from rimplayer.digest import (
    DIGEST_BYTE_BUDGET,
    ActionFact,
    AlertFact,
    CommitmentFact,
    DigestDomain,
    DigestInputs,
    DigestScalars,
    Level,
    MetricSample,
    MonitoringFact,
    build_strategic_digest,
)
from rimplayer.digest.live import digest_inputs_from_state
from rimplayer.digest.models import MAX_ALERTS, MAX_COMMITMENTS, MAX_TRENDS, semantic_text
from rimplayer.state import ColonyState


def _calm() -> DigestInputs:
    return DigestInputs(
        tick=120_000,
        day=2.0,
        scalars=DigestScalars(
            population=3,
            food_days=6.0,
            medicine=8,
            meals=12,
            raw_food=40,
            hostile_count=0,
            under_attack=False,
            downed=0,
            bleeding=0,
            starving=0,
            fire_emergency=False,
            temperature_emergency=False,
            outdoor_temp=14.0,
            research_project="Electricity",
            wealth=9000.0,
            beds=3,
            combat_capable=3,
        ),
    )


def _worst() -> DigestInputs:
    """Every list at far above its cap, long labels, every safety flag set."""
    alerts = [AlertFact(kind=f"KIND_{i}", severity=60 - (i % 5) * 10, label="x" * 300) for i in range(80)]
    alerts += [
        AlertFact(kind="FIRE_ACTIVE", severity=60, label="Fire!"),
        AlertFact(kind="RAID", severity=60, label="Raid"),
        AlertFact(kind="STARVATION", severity=60, label="Starvation"),
        AlertFact(kind="BLOCKING_DIALOG", severity=60, label="Dialog"),
    ]
    monitoring = [
        MonitoringFact(obligation_id=f"obl.{i}", domain="food", status="FRESH", severity="CRITICAL", signal="s" * 200)
        for i in range(40)
    ]
    commitments = [
        CommitmentFact(objective_id=f"food.stock_days:{i}", domain="food", status="ACTIVE", due_tick=130_000 + i)
        for i in range(50)
    ]
    history = [
        MetricSample(
            tick=60_000 + i * 500,
            food_days=10 - i * 0.05,
            population=3 + i % 3,
            medicine=i,
            meals=i,
            hostile_count=i % 7,
            downed=i % 2,
            wealth=1000.0 * i,
        )
        for i in range(120)
    ]
    actions = [
        ActionFact(tick=100_000 + i, source=f"src{i % 9}", kind=f"kind_{i % 11}:x", result="REJECTED")
        for i in range(500)
    ]
    return DigestInputs(
        tick=120_000,
        day=2.0,
        scalars=DigestScalars(
            population=3,
            food_days=0.2,
            hostile_count=9,
            under_attack=True,
            downed=2,
            bleeding=2,
            starving=2,
            fire_emergency=True,
            temperature_emergency=True,
        ),
        alerts=alerts,
        monitoring=monitoring,
        commitments=commitments,
        history=history,
        actions=actions,
        blocking_windows=2,
        engineering_terminal="LOOP_STALL on colony tick",
    )


def test_calm_digest_levels_and_budget() -> None:
    digest = build_strategic_digest(_calm())
    assert digest.packet_bytes() <= DIGEST_BYTE_BUDGET
    assert [row.domain for row in digest.domains] == list(DigestDomain)
    assert digest.domain(DigestDomain.SURVIVAL).level == Level.OK
    assert digest.domain(DigestDomain.SECURITY).level == Level.OK
    assert digest.threats == []
    assert not digest.safety.fire and digest.safety.hostiles == 0


def test_worst_case_stays_within_budget_and_keeps_safety() -> None:
    digest = build_strategic_digest(_worst())
    assert digest.packet_bytes() <= DIGEST_BYTE_BUDGET
    s = digest.safety
    assert s.fire and s.starvation and s.food_critical and s.medical_emergency
    assert s.hostiles == 9 and s.under_attack and s.temperature_emergency and s.blocking_dialog
    assert s.engineering_terminal
    kinds = {t.kind for t in digest.threats}
    assert {"FIRE", "HOSTILES", "STARVATION", "MEDICAL", "TEMPERATURE", "DIALOG", "TERMINAL"} <= kinds
    assert len(digest.alerts) <= MAX_ALERTS
    assert len(digest.commitments) <= MAX_COMMITMENTS
    assert len(digest.trends) <= MAX_TRENDS
    assert all(a.severity == "CRITICAL" for a in digest.alerts)
    assert digest.domain(DigestDomain.SURVIVAL).level == Level.CRITICAL
    assert digest.truncated


def test_tight_budget_never_drops_safety_or_domains() -> None:
    digest = build_strategic_digest(_worst(), byte_budget=600)
    assert len(digest.domains) == len(DigestDomain)
    assert digest.safety.fire
    assert {t.kind for t in digest.threats} >= {"FIRE", "HOSTILES"}
    assert "trends" in digest.truncated


def test_deterministic_and_order_insensitive() -> None:
    inputs = _worst()
    first = build_strategic_digest(inputs)
    shuffled = inputs.model_copy(deep=True)
    rng = random.Random(7)
    for field in ("alerts", "monitoring", "commitments", "history", "actions"):
        rows = list(getattr(shuffled, field))
        rng.shuffle(rows)
        setattr(shuffled, field, rows)
    second = build_strategic_digest(shuffled)
    assert first.packet_json() == second.packet_json()
    assert first.digest_hash() == build_strategic_digest(inputs).digest_hash()


def test_trends_and_execution_summary() -> None:
    inputs = _calm()
    inputs.history = [
        MetricSample(tick=70_000, food_days=8.0, population=3),
        MetricSample(tick=110_000, food_days=5.0, population=4),
    ]
    inputs.actions = [
        ActionFact(
            tick=100_000, source="needle", kind="set_work_priority", result="SUCCESS", outcome_class="VERIFIED_EFFECT"
        ),
        *[
            ActionFact(
                tick=100_001 + i, source="reflex", kind="forbid_toggle", result="SUCCESS", outcome_class="UNCHANGED"
            )
            for i in range(4)
        ],
        ActionFact(tick=10, source="old", kind="ignored", result="SUCCESS"),
    ]
    digest = build_strategic_digest(inputs)
    by_metric = {t.metric: t for t in digest.trends}
    assert by_metric["food_days"].direction == "DOWN" and by_metric["food_days"].delta == -3.0
    assert by_metric["population"].direction == "UP"
    assert digest.execution.total == 5
    assert digest.execution.by_outcome == {"VERIFIED_EFFECT": 1, "UNCHANGED": 4}
    assert digest.execution.repeats == ["forbid_toggle UNCHANGED x4"]
    assert digest.execution.last_verified == "set_work_priority"


def test_commitment_counts_and_due() -> None:
    inputs = _calm()
    inputs.commitments = [
        CommitmentFact(objective_id="food.stock_days", domain="food", status="ACTIVE", due_tick=125_000),
        CommitmentFact(objective_id="research.complete", domain="research", status="BLOCKED"),
        CommitmentFact(objective_id="medical.stock", domain="medical", status="DONE", closed_tick=100_000),
        CommitmentFact(objective_id="x.y", domain="food", status="EXPIRED"),
    ]
    digest = build_strategic_digest(inputs)
    c = digest.commitment_counts
    assert (c.open, c.blocked, c.done, c.expired) == (2, 1, 1, 1)
    assert digest.commitments[0].objective_id == "food.stock_days"
    assert digest.commitments[0].due_in_h == 2.0


def test_semantic_text_strips_ids_coordinates_routes() -> None:
    text = semantic_text("pawn 12345 at (101, 0, 77) via /api/v1/map/things now", 80)
    assert "12345" not in text and "101" not in text and "/api/" not in text
    digest = build_strategic_digest(_worst())
    blob = digest.packet_json() + "\n".join(digest.needle_lines())
    assert "/api/" not in blob


def test_needle_lines_bounded() -> None:
    lines = build_strategic_digest(_worst()).needle_lines()
    assert 1 <= len(lines) <= 2
    assert all(len(line) <= 160 and line.startswith("DIGEST") for line in lines)


def test_unknown_when_unobserved() -> None:
    digest = build_strategic_digest(DigestInputs(tick=0))
    assert set(digest.safety.unknown) >= {"hostiles", "food", "medical"}
    assert digest.domain(DigestDomain.SURVIVAL).level == Level.UNKNOWN


def test_phase4_flags_default_off() -> None:
    fields = Settings.model_fields
    assert fields["strategic_digest_enabled"].default is False
    assert fields["scene_graph_enabled"].default is False


def test_live_adapter_from_colony_state() -> None:
    state = ColonyState(
        game_tick=180_000,
        pawns=[{"id": 1, "name": "A"}, {"id": 2, "name": "B"}],
        alerts=[{"label": "Fire!", "priority": "High", "targets": [555]}],
        windows=[{"window_type": "Dialog_NodeTree", "force_pause": True}],
    )
    state.derived.living_colonists = 2
    state.derived.hostile_count = 3
    state.derived.under_attack = True
    inputs = digest_inputs_from_state(state)
    assert inputs.tick == 180_000 and inputs.day == 3.0
    assert inputs.blocking_windows == 1
    assert inputs.scalars.food_days is None
    digest = build_strategic_digest(inputs)
    assert digest.safety.fire and digest.safety.hostiles == 3 and digest.safety.blocking_dialog
    assert "555" not in digest.packet_json()
