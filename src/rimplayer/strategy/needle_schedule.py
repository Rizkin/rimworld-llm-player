"""Async Needle schedule. Needle never pauses RimWorld; GameLoop owns execution."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.grand_strategy.cadence import (
    MIN_NEEDLE_EVENT_REPLAN_TICKS,
    NEEDLE_COALESCE_WINDOW_TICKS,
    NEEDLE_INTERVAL_HOURS,
    advance_due_tick,
    needle_interval_ticks,
)


class NeedleScheduleStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_calls: int = 0
    event_calls: int = 0
    coalesced_events: int = 0
    skipped_duplicates: int = 0
    skipped_cooldown: int = 0
    missed_boundary_count: int = 0


class NeedleDue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    due: bool
    reason: str = ""  # scheduled | event reason | coalesced | ""
    tick: int = Field(ge=0, default=0)


class NeedleScheduler:
    """Track scheduled and event-driven Needle inferences without pausing.

    Snapshot T → infer while the game continues → stale check → execute if valid.
    P0/P1 reflexes never wait for Needle (enforced by GameLoop, not here).
    """

    def __init__(
        self,
        *,
        interval_ticks: int = needle_interval_ticks(NEEDLE_INTERVAL_HOURS),
        coalesce_window_ticks: int = NEEDLE_COALESCE_WINDOW_TICKS,
        event_cooldown_ticks: int = MIN_NEEDLE_EVENT_REPLAN_TICKS,
    ) -> None:
        if interval_ticks < 1:
            raise ValueError("needle interval must be positive")
        self.interval_ticks = interval_ticks
        self.coalesce_window_ticks = coalesce_window_ticks
        self.event_cooldown_ticks = event_cooldown_ticks
        self.next_scheduled_tick: int | None = None
        self.needle_next_due_tick: int | None = None
        self.last_scheduled_needle_tick: int | None = None
        self.last_inference_tick: int | None = None
        self._pending_event_tick: int | None = None
        self._pending_event_reason: str | None = None
        self._consumed_scheduled: set[int] = set()
        self.stats = NeedleScheduleStats()

    def arm(self, tick: int) -> None:
        """Set the next scheduled inference to tick + interval (no retro from run start)."""
        self.next_scheduled_tick = tick + self.interval_ticks
        self.needle_next_due_tick = self.next_scheduled_tick

    def set_interval(self, tick: int, interval_ticks: int) -> None:
        """Mid-run cadence change: next scheduled = T + new_interval."""
        if interval_ticks < 1:
            raise ValueError("needle interval must be positive")
        self.interval_ticks = interval_ticks
        self.next_scheduled_tick = tick + interval_ticks
        self.needle_next_due_tick = self.next_scheduled_tick

    def note_event(
        self,
        tick: int,
        *,
        bypass_cooldown: bool = False,
        reason: str = "event",
    ) -> bool:
        """Queue an event wake. Returns False when cooldown blocks or it coalesces."""
        if self._pending_event_tick is not None:
            if abs(tick - self._pending_event_tick) <= self.coalesce_window_ticks:
                self.stats.coalesced_events += 1
                return False
        if (
            not bypass_cooldown
            and self.last_inference_tick is not None
            and tick - self.last_inference_tick < self.event_cooldown_ticks
        ):
            self.stats.skipped_cooldown += 1
            return False
        if (
            not bypass_cooldown
            and self.next_scheduled_tick is not None
            and tick == self.next_scheduled_tick
        ):
            # Same window as the scheduled inference — do not double-fire.
            self.stats.skipped_duplicates += 1
            return False
        if (
            not bypass_cooldown
            and
            self.last_scheduled_needle_tick is not None
            and abs(tick - self.last_scheduled_needle_tick) <= self.coalesce_window_ticks
        ):
            self.stats.skipped_duplicates += 1
            return False
        if self._pending_event_tick is None:
            self._pending_event_tick = tick
            self._pending_event_reason = reason
            return True
        self._pending_event_tick = tick
        self._pending_event_reason = reason
        return True

    def due(self, tick: int) -> NeedleDue:
        """Whether Needle should run at this tick. Exact scheduled tick only (not early)."""
        if self.next_scheduled_tick is not None and tick == self.next_scheduled_tick:
            if tick in self._consumed_scheduled:
                self.stats.skipped_duplicates += 1
                return NeedleDue(due=False)
            return NeedleDue(due=True, reason="scheduled", tick=tick)
        if self.next_scheduled_tick is not None and tick > self.next_scheduled_tick:
            # Missed exact poll — still fire once, then advance from the due tick.
            due_tick = self.next_scheduled_tick
            if due_tick in self._consumed_scheduled:
                self.stats.skipped_duplicates += 1
                return NeedleDue(due=False)
            return NeedleDue(due=True, reason="scheduled", tick=due_tick)
        if self._pending_event_tick is not None:
            pending = self._pending_event_tick
            if tick >= pending:
                coalesced = (
                    self.stats.coalesced_events
                    and tick - pending <= self.coalesce_window_ticks
                )
                reason = "coalesced" if coalesced else (self._pending_event_reason or "event")
                return NeedleDue(due=True, reason=reason, tick=pending)
        return NeedleDue(due=False)

    def mark_started(self, tick: int, reason: str, *, current_tick: int | None = None) -> None:
        """Record that an inference began. Prevents duplicate scheduled+event in the same window."""
        self.last_inference_tick = tick
        self._pending_event_tick = None
        self._pending_event_reason = None
        if reason == "scheduled":
            self.last_scheduled_needle_tick = tick
            self._consumed_scheduled.add(tick)
            self.stats.scheduled_calls += 1
            observed = tick if current_tick is None else current_tick
            self.next_scheduled_tick, missed = advance_due_tick(
                tick,
                observed,
                self.interval_ticks,
            )
            self.needle_next_due_tick = self.next_scheduled_tick
            self.stats.missed_boundary_count += missed
        elif reason != "scheduled":
            self.stats.event_calls += 1
            # Do not move the scheduled rail for pure event wakes.
