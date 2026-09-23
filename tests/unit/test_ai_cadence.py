"""Production AI cadence arithmetic and Needle async schedule (offline)."""

from __future__ import annotations

from rimplayer.cli import _apply_run_flags, build_parser
from rimplayer.config import Settings
from rimplayer.grand_strategy.cadence import (
    DEFAULT_COMMANDER_EPOCH_DAYS,
    DEFAULT_GRAND_STRATEGY_DAYS,
    GRAND_STRATEGY_TICKS,
    NEEDLE_INTERVAL_HOURS,
    NEEDLE_INTERVAL_TICKS,
    STRATEGIC_EPOCH_TICKS,
    TICKS_PER_DAY,
    TICKS_PER_HOUR,
    grand_strategy_ticks,
    needle_interval_ticks,
    needles_per_grand,
    needles_per_strategist,
    next_schedule_ticks,
    phase_count,
    scheduled_boundaries,
    strategic_epoch_ticks,
    strategists_per_grand,
)
from rimplayer.strategy.needle_schedule import NeedleScheduler


def test_production_tick_math() -> None:
    assert TICKS_PER_DAY == 60_000
    assert TICKS_PER_HOUR == 2_500
    assert DEFAULT_GRAND_STRATEGY_DAYS == 10
    assert DEFAULT_COMMANDER_EPOCH_DAYS == 2
    assert NEEDLE_INTERVAL_HOURS == 6
    assert grand_strategy_ticks(10) == 600_000
    assert GRAND_STRATEGY_TICKS == 600_000
    assert strategic_epoch_ticks(2) == 120_000
    assert STRATEGIC_EPOCH_TICKS == 120_000
    assert needle_interval_ticks(6) == 15_000
    assert NEEDLE_INTERVAL_TICKS == 15_000
    assert strategists_per_grand(10, 2) == 5
    assert needles_per_strategist(2, 6) == 8
    assert needles_per_grand(10, 6) == 40
    assert phase_count(10, 2) == 5


def test_historical_120_day_math_still_computes() -> None:
    """Old 120/20 cadence remains valid tick math for historical artifacts."""
    assert grand_strategy_ticks(120) == 7_200_000
    assert strategic_epoch_ticks(20) == 1_200_000
    assert phase_count(120, 20) == 6
    assert scheduled_boundaries(tick=7_200_000, origin_tick=0, grand_days=120, epoch_days=20) == (True, True)


def test_schedule_from_tick_10000() -> None:
    rail = next_schedule_ticks(from_tick=10_000)
    assert rail == {"needle": 25_000, "strategist": 130_000, "grand": 610_000}


def test_cli_production_const_is_10() -> None:
    parser = build_parser()
    bare = parser.parse_args(["run", "--grand-strategy-days"])
    assert bare.grand_strategy_days == 10
    settings = _apply_run_flags(bare, Settings(grand_strategy_days=None, strategic_epoch_days=None))
    assert settings.grand_strategy_days == 10
    assert settings.strategic_epoch_days == 2
    names = parser.parse_args(["run", "--grand-strategy-days", "2", "--strategic-epoch-days", "1"])
    compressed = _apply_run_flags(names, Settings(grand_strategy_days=None, strategic_epoch_days=None))
    assert compressed.grand_strategy_days == 2
    assert compressed.strategic_epoch_days == 1


def test_needle_due_exact_tick_and_no_duplicate() -> None:
    scheduler = NeedleScheduler(interval_ticks=15_000)
    scheduler.next_scheduled_tick = 115_000
    assert scheduler.due(114_999).due is False
    due = scheduler.due(115_000)
    assert due.due is True
    assert due.reason == "scheduled"
    scheduler.mark_started(115_000, "scheduled")
    assert scheduler.next_scheduled_tick == 130_000
    assert scheduler.last_scheduled_needle_tick == 115_000
    assert scheduler.due(115_001).due is False
    assert scheduler.stats.scheduled_calls == 1
    assert scheduler.stats.skipped_duplicates >= 0


def test_event_coalesce_one_inference() -> None:
    scheduler = NeedleScheduler(interval_ticks=15_000, coalesce_window_ticks=750)
    scheduler.next_scheduled_tick = 200_000
    assert scheduler.note_event(115_000) is True
    assert scheduler.note_event(115_020) is False
    assert scheduler.stats.coalesced_events == 1
    due = scheduler.due(115_020)
    assert due.due is True
    assert due.reason in {"event", "coalesced"}
    scheduler.mark_started(115_020, due.reason)
    assert scheduler.stats.event_calls == 1
    assert scheduler.due(115_021).due is False


def test_mid_run_cadence_change_is_forward_only() -> None:
    scheduler = NeedleScheduler(interval_ticks=15_000)
    scheduler.arm(10_000)
    assert scheduler.next_scheduled_tick == 25_000
    scheduler.set_interval(40_000, 7_500)
    assert scheduler.next_scheduled_tick == 47_500
