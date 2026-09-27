"""Tick arithmetic for grand-strategy boundaries. This module does not call RIMAPI."""

from __future__ import annotations

TICKS_PER_DAY = 60_000
TICKS_PER_HOUR = 2_500

# Production defaults (historical: Grand 120d / Strategist 20d).
DEFAULT_GRAND_STRATEGY_DAYS = 10
DEFAULT_COMMANDER_EPOCH_DAYS = 2
STRATEGIC_EPOCH_DAYS = DEFAULT_COMMANDER_EPOCH_DAYS
NEEDLE_INTERVAL_HOURS = 6

# Guardian Council replaces Grand+Commander on the live loop (5-day directive).
COUNCIL_DAYS = 5

GRAND_INPUT_TARGET_TOKENS = 500_000
GRAND_INPUT_CEILING_TOKENS = 750_000
GRAND_MAX_OUTPUT_TOKENS = 16_000

# Needle async schedule (does not pause the game).
MIN_NEEDLE_EVENT_REPLAN_TICKS = 2_500  # ~1 in-game hour
NEEDLE_COALESCE_WINDOW_TICKS = 750  # coalesce events ~500–1000 ticks apart


def grand_strategy_ticks(days: float = DEFAULT_GRAND_STRATEGY_DAYS) -> int:
    """RimWorld ticks in one grand cycle. Production 10 days is 600_000 ticks."""
    if days <= 0:
        raise ValueError("grand strategy days must be positive")
    return int(days * TICKS_PER_DAY)


def strategic_epoch_ticks(days: float = STRATEGIC_EPOCH_DAYS) -> int:
    """RimWorld ticks in one Strategist/Commander epoch. Production 2 days is 120_000 ticks."""
    if days <= 0:
        raise ValueError("strategic epoch days must be positive")
    return int(days * TICKS_PER_DAY)


def needle_interval_ticks(hours: float = NEEDLE_INTERVAL_HOURS) -> int:
    """RimWorld ticks between scheduled Needle inferences. Production 6h is 15_000 ticks."""
    if hours <= 0:
        raise ValueError("needle interval hours must be positive")
    return int(hours * TICKS_PER_HOUR)


GRAND_STRATEGY_TICKS = grand_strategy_ticks(DEFAULT_GRAND_STRATEGY_DAYS)
STRATEGIC_EPOCH_TICKS = strategic_epoch_ticks(STRATEGIC_EPOCH_DAYS)
NEEDLE_INTERVAL_TICKS = needle_interval_ticks(NEEDLE_INTERVAL_HOURS)
COUNCIL_INTERVAL_TICKS = TICKS_PER_DAY * COUNCIL_DAYS


def council_interval_ticks(days: float = COUNCIL_DAYS) -> int:
    """RimWorld ticks in one Guardian Council cycle. Production 5 days is 300_000 ticks."""
    if days <= 0:
        raise ValueError("council days must be positive")
    return int(days * TICKS_PER_DAY)


def council_over_needle_ok(*, council_days: float = COUNCIL_DAYS, needle_hours: float = NEEDLE_INTERVAL_HOURS) -> bool:
    """Council interval must be strictly greater than the Needle interval."""
    return council_interval_ticks(council_days) > needle_interval_ticks(needle_hours)


def phase_count(grand_days: float, epoch_days: float) -> int:
    """How many commander-sized phases fit in one grand cycle. Production 10/2 is 5."""
    if grand_days <= 0 or epoch_days <= 0:
        raise ValueError("cadence days must be positive")
    ratio = grand_days / epoch_days
    count = int(ratio)
    if abs(ratio - count) > 1e-9:
        count += 1
    return max(1, count)


def phase_windows(grand_days: float, epoch_days: float) -> list[tuple[int, int, int]]:
    """Contiguous (index, start_day, end_day) windows covering one grand cycle.

    Production 10 days with a 2-day commander epoch is five windows. The last window
    ends on the grand cadence day. Guidance is directional; the commander still plans.
    """
    count = phase_count(grand_days, epoch_days)
    windows: list[tuple[int, int, int]] = []
    start_f = 0.0
    for index in range(1, count + 1):
        end_f = float(grand_days) if index == count else min(float(grand_days), start_f + float(epoch_days))
        if end_f <= start_f:
            end_f = min(float(grand_days), start_f + min(float(epoch_days), 1.0))
        start_i = int(start_f)
        end_i = int(end_f) if abs(end_f - int(end_f)) < 1e-9 else max(start_i + 1, int(end_f))
        windows.append((index, start_i, end_i))
        start_f = end_f
    return windows


def phase_index_for_elapsed_day(elapsed_day: int, grand_days: float, epoch_days: float) -> int:
    """Phase inside the current grand cycle. An exact multiple starts phase 1."""
    if grand_days <= 0:
        raise ValueError("grand strategy days must be positive")
    cycle = max(1, int(grand_days))
    day = elapsed_day % cycle
    for index, start, end in phase_windows(grand_days, epoch_days):
        if start <= day < end:
            return index
    return phase_windows(grand_days, epoch_days)[-1][0]


def scheduled_boundaries(
    *,
    tick: int,
    origin_tick: int,
    grand_days: float,
    epoch_days: float,
) -> tuple[bool, bool]:
    """Return (grand_due, commander_due) using tick arithmetic from an origin.

    Day 0 (elapsed 0) is due for both. Later boundaries are exact multiples.
    """
    elapsed = tick - origin_tick
    if elapsed < 0:
        return False, False
    if elapsed == 0:
        return True, True
    grand_due = elapsed % grand_strategy_ticks(grand_days) == 0
    commander_due = elapsed % strategic_epoch_ticks(epoch_days) == 0
    return grand_due, commander_due


def next_schedule_ticks(
    *,
    from_tick: int,
    grand_days: float = DEFAULT_GRAND_STRATEGY_DAYS,
    epoch_days: float = STRATEGIC_EPOCH_DAYS,
    needle_hours: float = NEEDLE_INTERVAL_HOURS,
) -> dict[str, int]:
    """Next scheduled ticks from ``from_tick`` using current intervals (no retro).

    Example: from_tick=10_000 → needle 25_000, strategist 130_000, grand 610_000.
    """
    return {
        "needle": from_tick + needle_interval_ticks(needle_hours),
        "strategist": from_tick + strategic_epoch_ticks(epoch_days),
        "grand": from_tick + grand_strategy_ticks(grand_days),
    }


def advance_due_tick(next_due_tick: int, current_tick: int, interval_ticks: int) -> tuple[int, int]:
    """Advance a cadence rail from its scheduled boundary.

    Returns ``(next_due, missed_boundary_count)``. Callers perform one catch-up
    review regardless of how many boundaries were crossed.
    """
    if interval_ticks < 1:
        raise ValueError("interval_ticks must be positive")
    missed = 0
    while next_due_tick <= current_tick:
        if next_due_tick < current_tick:
            missed += 1
        next_due_tick += interval_ticks
    return next_due_tick, missed


def cadence_ordering_ok(
    *,
    grand_days: float,
    epoch_days: float,
    needle_hours: float,
) -> bool:
    """Grand > Strategist > Needle and Grand≥2×Strategist, Strategist≥2×Needle."""
    needle_days = needle_hours / 24.0
    if not (grand_days > epoch_days > needle_days > 0):
        return False
    if grand_days < 2 * epoch_days:
        return False
    if epoch_days < 2 * needle_days:
        return False
    return True


def strategists_per_grand(grand_days: float, epoch_days: float) -> int:
    """Production 10/2 → 5 Strategist reviews per Grand cycle."""
    return phase_count(grand_days, epoch_days)


def needles_per_strategist(epoch_days: float, needle_hours: float = NEEDLE_INTERVAL_HOURS) -> int:
    """Production 2d / 6h → 8 scheduled Needle windows per Strategist epoch."""
    return max(1, strategic_epoch_ticks(epoch_days) // needle_interval_ticks(needle_hours))


def needles_per_grand(
    grand_days: float = DEFAULT_GRAND_STRATEGY_DAYS,
    needle_hours: float = NEEDLE_INTERVAL_HOURS,
) -> int:
    """Production 10d / 6h → 40 scheduled Needle windows per Grand cycle."""
    return max(1, grand_strategy_ticks(grand_days) // needle_interval_ticks(needle_hours))
