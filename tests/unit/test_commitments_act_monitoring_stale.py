from __future__ import annotations

from typing import Any

from rimplayer.monitoring.metrics import monitoring_metrics
from rimplayer.monitoring.obligations import OBLIGATIONS
from rimplayer.monitoring.scheduler import MonitoringScheduler
from tests.unit.test_monitoring_scheduler import _state

MAX_STALE = {ob.obligation_id: ob.max_staleness_ticks for ob, _ in OBLIGATIONS}
CRITICAL = ("hostiles.presence", "fire.alert")
HOSTILES = "hostiles.presence"


def _by_id(evaluations: list[Any]) -> dict[str, Any]:
    return {ev.obligation_id: ev for ev in evaluations}


def _scheduler_polled_at(tick: int) -> tuple[MonitoringScheduler, dict[str, Any]]:
    scheduler = MonitoringScheduler(include_ledger_sources=False)
    first = _by_id(scheduler.run(_state(tick), strategic_tick=tick).evaluations)
    return scheduler, first


def test_critical_obligations_use_one_cadence_staleness_budget() -> None:
    assert all(MAX_STALE[oid] == 2_500 for oid in CRITICAL)


def test_between_polls_value_is_carried_forward_with_data_age() -> None:
    scheduler, first = _scheduler_polled_at(11_000)
    assert first[HOSTILES].carried_forward is False and first[HOSTILES].staleness_ticks == 0
    # SSE heartbeat opens slot 5 while no poll has happened since tick 11000.
    ev = _by_id(scheduler.run(_state(11_000), strategic_tick=11_000, now_tick=12_600).evaluations)[HOSTILES]
    assert ev.status == "FRESH" and ev.carried_forward
    assert ev.tick == 12_600 and ev.source_tick == 11_000 and ev.staleness_ticks == 1_600
    assert ev.value == first[HOSTILES].value
    row = ev.row("r")
    assert row["carried_forward"] is True and row["staleness_ticks"] == 1_600


def test_stale_only_when_data_age_exceeds_max_staleness() -> None:
    limit = MAX_STALE[HOSTILES]
    at_limit, _ = _scheduler_polled_at(11_000)
    edge = _by_id(at_limit.run(_state(11_000), strategic_tick=11_000, now_tick=11_000 + limit).evaluations)
    assert edge[HOSTILES].status == "FRESH" and edge[HOSTILES].staleness_ticks == limit

    over, first = _scheduler_polled_at(11_000)
    late = _by_id(over.run(_state(11_000), strategic_tick=11_000, now_tick=11_000 + limit + 1).evaluations)
    assert late[HOSTILES].status == "STALE" and late[HOSTILES].staleness_ticks == limit + 1
    assert late[HOSTILES].carried_forward and late[HOSTILES].value == first[HOSTILES].value


def test_missing_source_after_a_reading_is_carried_forward_not_unavailable() -> None:
    scheduler, first = _scheduler_polled_at(11_000)
    missing = _state(12_600, fast=False)
    ev = _by_id(scheduler.run(missing, strategic_tick=11_000).evaluations)[HOSTILES]
    assert ev.status == "FRESH" and ev.carried_forward
    assert ev.source_tick == 11_000 and ev.staleness_ticks == 1_600 and ev.value == first[HOSTILES].value
    later = _by_id(scheduler.run(_state(15_100, fast=False), strategic_tick=11_000).evaluations)[HOSTILES]
    assert later.status == "STALE" and later.staleness_ticks == 4_100


def test_source_never_observed_stays_unavailable() -> None:
    scheduler = MonitoringScheduler(include_ledger_sources=False)
    ev = _by_id(scheduler.run(_state(11_000, fast=False), strategic_tick=11_000).evaluations)[HOSTILES]
    assert ev.status == "UNAVAILABLE" and ev.source_tick is None and not ev.carried_forward


def test_newer_poll_replaces_the_carried_reading() -> None:
    scheduler, _ = _scheduler_polled_at(11_000)
    scheduler.run(_state(13_000), strategic_tick=11_000)
    ev = _by_id(scheduler.run(_state(13_000), strategic_tick=11_000, now_tick=15_100).evaluations)[HOSTILES]
    assert ev.source_tick == 13_000 and ev.staleness_ticks == 2_100 and ev.status == "FRESH"


def test_critical_stale_rate_uses_final_status_per_slot() -> None:
    scheduler, first = _scheduler_polled_at(10_000)
    rows = [ev.row("r") for ev in first.values()]
    stale = scheduler.run(_state(10_000), strategic_tick=10_000, now_tick=15_000).evaluations
    refreshed = scheduler.run(_state(15_200), strategic_tick=10_000).evaluations
    rows += [ev.row("r") for ev in stale] + [ev.row("r") for ev in refreshed]
    metrics = monitoring_metrics(rows, [], now_tick=15_200)
    # Slot 4 FRESH; slot 6 STALE then refreshed FRESH in the same slot.
    assert metrics["critical_slots"] == 4 and metrics["critical_unhealthy_slots"] == 0
    assert metrics["critical_signal_stale_rate"] == 0.0
    assert metrics["critical_signal_stale_rate_per_evaluation"] == round(2 / 6, 4)
    assert metrics["carried_forward_stale"] >= 2


def _fake_clock(polls: list[int], heartbeats: list[int]) -> list[dict[str, Any]]:
    scheduler = MonitoringScheduler(include_ledger_sources=False)
    rows: list[dict[str, Any]] = []
    last_poll = 0
    for tick, kind in sorted([(t, "poll") for t in polls] + [(t, "beat") for t in heartbeats]):
        if kind == "poll":
            last_poll = tick
            report = scheduler.run(_state(tick), strategic_tick=tick)
        elif last_poll and tick > last_poll:
            report = scheduler.run(_state(last_poll), strategic_tick=last_poll, now_tick=tick)
        else:
            continue
        rows.extend(ev.row("r") for ev in report.evaluations)
    return rows


def test_fake_clock_regular_polls_with_heartbeats_have_no_critical_staleness() -> None:
    polls = list(range(100_000, 150_000, 2_000))
    beats = list(range(100_300, 150_000, 700))
    rows = _fake_clock(polls, beats)
    metrics = monitoring_metrics(rows, [], now_tick=149_900)
    assert metrics["critical_signal_stale_rate"] == 0.0
    assert metrics["carried_forward_evaluations"] > 0 and metrics["carried_forward_stale"] == 0
    assert metrics["monitoring_coverage_rate"] is not None and metrics["monitoring_coverage_rate"] >= 0.95


def test_fake_clock_poll_gap_marks_only_slots_whose_data_is_too_old() -> None:
    polls = [100_000, 102_000, 104_000, 116_000, 118_000]  # no poll for 12000 ticks
    beats = list(range(100_300, 119_000, 700))
    rows = _fake_clock(polls, beats)
    stale = [r for r in rows if r["obligation_id"] == HOSTILES and r["status"] == "STALE"]
    assert stale, "a 12000-tick gap must surface as STALE"
    assert all(int(r["staleness_ticks"]) > MAX_STALE[HOSTILES] for r in stale)
    assert all(int(r["source_tick"]) == 104_000 for r in stale)
    fresh_carried = [
        r for r in rows if r["obligation_id"] == HOSTILES and r["status"] == "FRESH" and r["carried_forward"]
    ]
    assert all(int(r["staleness_ticks"]) <= MAX_STALE[HOSTILES] for r in fresh_carried)
    final = monitoring_metrics(rows, [], now_tick=118_900)
    assert 0.0 < final["critical_signal_stale_rate"] < 1.0
