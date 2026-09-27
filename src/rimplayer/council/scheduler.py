"""Council boundary scheduler using advance_due_tick (not modulo equality)."""

from __future__ import annotations

from dataclasses import dataclass, field

from rimplayer.grand_strategy.cadence import (
    COUNCIL_DAYS,
    COUNCIL_INTERVAL_TICKS,
    NEEDLE_INTERVAL_TICKS,
    advance_due_tick,
    council_over_needle_ok,
)


@dataclass
class CouncilScheduler:
    """Persist next_due_tick so restart does not re-fire the same boundary."""

    interval_ticks: int = COUNCIL_INTERVAL_TICKS
    origin_tick: int | None = None
    next_due_tick: int | None = None
    completed_boundaries: set[int] = field(default_factory=set)
    missed_boundary_count: int = 0
    cycles_completed: int = 0

    def prepare(self, tick: int) -> None:
        if self.origin_tick is None:
            self.origin_tick = tick
        if self.next_due_tick is None:
            self.next_due_tick = self.origin_tick

    def due(self, tick: int) -> bool:
        self.prepare(tick)
        assert self.next_due_tick is not None
        if tick < self.next_due_tick:
            return False
        # Same boundary cannot duplicate once marked complete.
        if self.next_due_tick in self.completed_boundaries and tick < self.next_due_tick + self.interval_ticks:
            # Already advanced past this boundary.
            return False
        return True

    def mark_completed(self, tick: int) -> None:
        """Advance past the due boundary after one catch-up review."""
        self.prepare(tick)
        assert self.next_due_tick is not None
        due = self.next_due_tick
        self.completed_boundaries.add(due)
        self.next_due_tick, missed = advance_due_tick(due, tick, self.interval_ticks)
        self.missed_boundary_count += missed
        self.cycles_completed += 1

    def restore(self, *, next_due_tick: int, completed: list[int] | None = None) -> None:
        """Reload persisted schedule so restart does not repeat a cycle."""
        self.next_due_tick = next_due_tick
        if completed:
            self.completed_boundaries = set(completed)

    def state_dict(self) -> dict[str, object]:
        return {
            "interval_ticks": self.interval_ticks,
            "origin_tick": self.origin_tick,
            "next_due_tick": self.next_due_tick,
            "completed_boundaries": sorted(self.completed_boundaries),
            "missed_boundary_count": self.missed_boundary_count,
            "cycles_completed": self.cycles_completed,
        }


def assert_council_cadence_ok() -> None:
    if COUNCIL_INTERVAL_TICKS != 300_000:
        raise AssertionError("COUNCIL_INTERVAL_TICKS must be 300_000")
    if COUNCIL_DAYS != 5:
        raise AssertionError("COUNCIL_DAYS must be 5")
    if not council_over_needle_ok():
        raise AssertionError("council interval must exceed needle interval")
    if COUNCIL_INTERVAL_TICKS <= NEEDLE_INTERVAL_TICKS:
        raise AssertionError("council must cover multiple needle cycles")
