"""Elapsed-tick arithmetic for the 50-day soak (I009–I010).

Stop condition is elapsed ticks from soak start, never absolute ``game_tick``.
"""

from __future__ import annotations

from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.qualification.soak.constants import DEFAULT_TARGET_DAYS, TARGET_ELAPSED_TICKS


def elapsed_ticks(*, current_tick: int, start_tick: int) -> int:
    """Non-negative elapsed game ticks since soak origin."""
    if current_tick < start_tick:
        return 0
    return int(current_tick) - int(start_tick)


def elapsed_days(*, current_tick: int, start_tick: int) -> float:
    """Elapsed in-game days from tick delta (not calendar day number)."""
    return elapsed_ticks(current_tick=current_tick, start_tick=start_tick) / float(TICKS_PER_DAY)


def target_reached(
    *,
    current_tick: int,
    start_tick: int,
    target_ticks: int = TARGET_ELAPSED_TICKS,
) -> bool:
    """True when elapsed ticks meet or exceed the soak target (default 3_000_000)."""
    return elapsed_ticks(current_tick=current_tick, start_tick=start_tick) >= int(target_ticks)


def ticks_for_days(days: int | float) -> int:
    return int(float(days) * TICKS_PER_DAY)


def days_for_ticks(ticks: int) -> float:
    return int(ticks) / float(TICKS_PER_DAY)


def resolve_target_ticks(days: int | None) -> int:
    """Map CLI ``--days`` to elapsed-tick target. Default 50 → 3_000_000."""
    if days is None:
        return TARGET_ELAPSED_TICKS
    if days < 1:
        raise ValueError("days must be >= 1")
    return ticks_for_days(days)


def resolve_target_days(days: int | None) -> int:
    if days is None:
        return DEFAULT_TARGET_DAYS
    if days < 1:
        raise ValueError("days must be >= 1")
    return int(days)


def checkpoint_day_reached(*, elapsed_day: float, checkpoint_day: int) -> bool:
    """True once elapsed days reach a checkpoint milestone (inclusive)."""
    return elapsed_day + 1e-9 >= float(checkpoint_day)
