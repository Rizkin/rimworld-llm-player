"""Wall-clock (monotonic) simulation progress detector.

T0 = last verified tick increase. Detection and the hard ceiling are measured
from T0. Recovery does not start a fresh 180s budget.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

NO_PROGRESS_DETECTION_BOUND_SECONDS = 60.0
TOTAL_UNRESOLVED_NO_PROGRESS_BOUND_SECONDS = 180.0
# Frozen qualification threshold: candidate at most 3s after it is due (60s -> 63s).
CANDIDATE_SCHEDULING_TOLERANCE_SECONDS = 3.0

# Finite grace for known temporary conditions. Does not reset T0.
EXCLUSION_GRACE_SECONDS: dict[str, float] = {
    "CONTROLLER_OWNED_PAUSE": 30.0,
    "BLOCKING_DIALOG": 30.0,
    "LIFECYCLE_EXCLUSIVE": 45.0,
    "MAP_TRANSITION": 45.0,
}


class ExclusionType(StrEnum):
    CONTROLLER_OWNED_PAUSE = "CONTROLLER_OWNED_PAUSE"
    # Native force-pause window: not a controller pause, never owned by a lease.
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
    LIFECYCLE_EXCLUSIVE = "LIFECYCLE_EXCLUSIVE"
    MAP_TRANSITION = "MAP_TRANSITION"
    NONE = "NONE"


@dataclass
class ProgressObservation:
    """One GameLoop sample of simulation progress."""

    game_tick: int
    monotonic: float
    utc: str
    paused: bool = False
    pause_owner: str | None = None
    pause_lease: bool = False
    lifecycle_exclusive: bool = False
    program_state: str | None = None
    force_pause_dialog: bool = False


@dataclass
class StallDiagnosis:
    """When the detector decides diagnosis/recovery must begin."""

    should_diagnose: bool
    last_progress_monotonic: float | None
    last_progress_utc: str | None
    first_same_tick_observed_utc: str | None
    stall_candidate_created_utc: str | None
    global_deadline_monotonic: float | None
    last_progress_to_first_repeat_ms: float | None
    last_progress_to_candidate_ms: float | None
    exclusion_type: str | None
    exclusion_started: str | None
    exclusion_grace_ms: float | None
    exclusion_expired: bool
    reason: str


@dataclass
class ProgressDetector:
    """Track last verified tick advance and enforce end-to-end no-progress bounds."""

    detection_bound_s: float = NO_PROGRESS_DETECTION_BOUND_SECONDS
    total_bound_s: float = TOTAL_UNRESOLVED_NO_PROGRESS_BOUND_SECONDS
    last_progress_monotonic: float | None = None
    last_progress_utc: str | None = None
    last_tick: int | None = None
    first_same_tick_observed_utc: str | None = None
    first_same_tick_monotonic: float | None = None
    stall_candidate_created_utc: str | None = None
    stall_candidate_monotonic: float | None = None
    candidate_tolerance_s: float = CANDIDATE_SCHEDULING_TOLERANCE_SECONDS
    _exclusion_type: str | None = None
    _exclusion_started_mono: float | None = None
    _exclusion_started_utc: str | None = None
    _last_obs: ProgressObservation | None = None
    # A listener-seen advance the GameLoop has not yet reported as tick_advanced.
    _advance_unreported: bool = False
    monotonic_clock: Callable[[], float] = field(default=time.monotonic)

    def _mono(self, now: float | None = None) -> float:
        return self.monotonic_clock() if now is None else now

    def reset(self) -> None:
        self.last_progress_monotonic = None
        self.last_progress_utc = None
        self.last_tick = None
        self.first_same_tick_observed_utc = None
        self.first_same_tick_monotonic = None
        self.stall_candidate_created_utc = None
        self.stall_candidate_monotonic = None
        self._last_obs = None
        self._advance_unreported = False
        self._clear_exclusion()

    def _clear_exclusion(self) -> None:
        self._exclusion_type = None
        self._exclusion_started_mono = None
        self._exclusion_started_utc = None

    @staticmethod
    def _now_utc() -> str:
        return datetime.now(UTC).isoformat()

    def note_progress(self, tick: int, *, now: float | None = None, utc: str | None = None) -> None:
        mono = self._mono(now)
        stamp = utc or self._now_utc()
        self.last_tick = tick
        self.last_progress_monotonic = mono
        self.last_progress_utc = stamp
        self.first_same_tick_observed_utc = None
        self.first_same_tick_monotonic = None
        self.stall_candidate_created_utc = None
        self.stall_candidate_monotonic = None
        self._clear_exclusion()

    def note_tick(self, tick: int, *, now: float | None = None) -> bool:
        """Verified advance seen by any existing observer read. Never starts or delays a stall."""
        if self.last_tick is None or tick <= self.last_tick:
            return False
        self.note_progress(tick, now=now)
        self._advance_unreported = True
        return True

    def global_deadline_monotonic(self) -> float | None:
        if self.last_progress_monotonic is None:
            return None
        return self.last_progress_monotonic + self.total_bound_s

    def candidate_due_monotonic(self) -> float | None:
        """Earliest moment the contract requires a candidate: T0+60, or grace end, never past T0+180."""
        if self.last_progress_monotonic is None:
            return None
        due = self.last_progress_monotonic + self.detection_bound_s
        if self._exclusion_type is not None and self._exclusion_started_mono is not None:
            grace = EXCLUSION_GRACE_SECONDS.get(self._exclusion_type, 30.0)
            due = max(due, self._exclusion_started_mono + grace)
        return min(due, self.last_progress_monotonic + self.total_bound_s)

    def check_timer(self, *, now: float | None = None, utc: str | None = None) -> StallDiagnosis | None:
        """Evaluate the last observation at ``now`` without I/O, so candidate creation does not
        wait for the next GameLoop pass. Returns None before the first observation."""
        last = self._last_obs
        if last is None or self.last_tick is None or self.last_progress_monotonic is None:
            return None
        mono = self._mono(now)
        return self._no_progress(
            replace(last, game_tick=self.last_tick, monotonic=mono, utc=utc or self._now_utc()),
            from_timer=True,
        )

    def remaining_budget_s(self, *, now: float | None = None) -> float | None:
        deadline = self.global_deadline_monotonic()
        if deadline is None:
            return None
        mono = self._mono(now)
        return max(0.0, deadline - mono)

    def _classify_exclusion(self, obs: ProgressObservation) -> ExclusionType | None:
        if obs.lifecycle_exclusive:
            return ExclusionType.LIFECYCLE_EXCLUSIVE
        program = (obs.program_state or "").strip().lower()
        if program and program not in {"playing", ""}:
            return ExclusionType.MAP_TRANSITION
        if obs.force_pause_dialog:
            return ExclusionType.BLOCKING_DIALOG
        owner = str(obs.pause_owner or "").strip().upper()
        if obs.pause_lease or owner in {
            "COMMANDER_REVIEW",
            "GRAND_STRATEGY_REVIEW",
            "BLOCKING_DIALOG",
            "LIFECYCLE",
            "QUALIFICATION",
            "OPERATOR",
        }:
            return ExclusionType.CONTROLLER_OWNED_PAUSE
        return None

    def _exclusion_active(self, *, now: float) -> tuple[bool, bool, str | None, float | None]:
        """Return (suppress_diagnosis, expired, type, grace_ms)."""
        if self._exclusion_type is None or self._exclusion_started_mono is None:
            return False, False, None, None
        grace = EXCLUSION_GRACE_SECONDS.get(self._exclusion_type, 30.0)
        age = now - self._exclusion_started_mono
        if age < grace:
            return True, False, self._exclusion_type, grace * 1000.0
        return False, True, self._exclusion_type, grace * 1000.0

    def observe(self, obs: ProgressObservation) -> StallDiagnosis:
        now = obs.monotonic
        utc = obs.utc
        self._last_obs = obs

        if self.last_tick is None or self.last_progress_monotonic is None:
            self.note_progress(obs.game_tick, now=now, utc=utc)
            return StallDiagnosis(
                should_diagnose=False,
                last_progress_monotonic=self.last_progress_monotonic,
                last_progress_utc=self.last_progress_utc,
                first_same_tick_observed_utc=None,
                stall_candidate_created_utc=None,
                global_deadline_monotonic=self.global_deadline_monotonic(),
                last_progress_to_first_repeat_ms=None,
                last_progress_to_candidate_ms=None,
                exclusion_type=None,
                exclusion_started=None,
                exclusion_grace_ms=None,
                exclusion_expired=False,
                reason="initialized",
            )

        advanced = obs.game_tick > self.last_tick
        if advanced or (self._advance_unreported and obs.game_tick == self.last_tick):
            if advanced:
                self.note_progress(obs.game_tick, now=now, utc=utc)
            self._advance_unreported = False
            return StallDiagnosis(
                should_diagnose=False,
                last_progress_monotonic=self.last_progress_monotonic,
                last_progress_utc=self.last_progress_utc,
                first_same_tick_observed_utc=None,
                stall_candidate_created_utc=None,
                global_deadline_monotonic=self.global_deadline_monotonic(),
                last_progress_to_first_repeat_ms=None,
                last_progress_to_candidate_ms=None,
                exclusion_type=None,
                exclusion_started=None,
                exclusion_grace_ms=None,
                exclusion_expired=False,
                reason="tick_advanced",
            )
        return self._no_progress(obs, from_timer=False)

    def _no_progress(self, obs: ProgressObservation, *, from_timer: bool) -> StallDiagnosis:
        """Same or regressing tick. Timer evaluations never create observation evidence."""
        now = obs.monotonic
        utc = obs.utc
        assert self.last_progress_monotonic is not None
        if self.first_same_tick_observed_utc is None and not from_timer:
            self.first_same_tick_observed_utc = utc
            self.first_same_tick_monotonic = now

        excl = self._classify_exclusion(obs)
        if excl is not None and not from_timer:
            # Start grace once; re-entry must not reset the clock or T0.
            if self._exclusion_type is None:
                self._exclusion_type = excl.value
                self._exclusion_started_mono = now
                self._exclusion_started_utc = utc
        # If exclusion cleared naturally, keep expired flag from prior grace.
        suppress, expired, excl_type, grace_ms = self._exclusion_active(now=now)

        age_s = now - self.last_progress_monotonic
        deadline = self.global_deadline_monotonic()
        assert deadline is not None

        first_repeat_ms = None
        if self.first_same_tick_monotonic is not None:
            first_repeat_ms = (self.first_same_tick_monotonic - self.last_progress_monotonic) * 1000.0

        if suppress and age_s < self.total_bound_s:
            return StallDiagnosis(
                should_diagnose=False,
                last_progress_monotonic=self.last_progress_monotonic,
                last_progress_utc=self.last_progress_utc,
                first_same_tick_observed_utc=self.first_same_tick_observed_utc,
                stall_candidate_created_utc=self.stall_candidate_created_utc,
                global_deadline_monotonic=deadline,
                last_progress_to_first_repeat_ms=first_repeat_ms,
                last_progress_to_candidate_ms=None,
                exclusion_type=excl_type,
                exclusion_started=self._exclusion_started_utc,
                exclusion_grace_ms=grace_ms,
                exclusion_expired=False,
                reason="exclusion_grace",
            )

        # Diagnosis at detection bound, or immediately if global deadline already hit.
        past_detection = age_s >= self.detection_bound_s
        past_total = now >= deadline
        if not past_detection and not past_total:
            return StallDiagnosis(
                should_diagnose=False,
                last_progress_monotonic=self.last_progress_monotonic,
                last_progress_utc=self.last_progress_utc,
                first_same_tick_observed_utc=self.first_same_tick_observed_utc,
                stall_candidate_created_utc=self.stall_candidate_created_utc,
                global_deadline_monotonic=deadline,
                last_progress_to_first_repeat_ms=first_repeat_ms,
                last_progress_to_candidate_ms=None,
                exclusion_type=excl_type if expired else None,
                exclusion_started=self._exclusion_started_utc if expired else None,
                exclusion_grace_ms=grace_ms if expired else None,
                exclusion_expired=expired,
                reason="waiting_detection_bound",
            )

        if self.stall_candidate_created_utc is None:
            self.stall_candidate_created_utc = utc
            self.stall_candidate_monotonic = now

        candidate_ms = None
        if self.stall_candidate_monotonic is not None:
            candidate_ms = (self.stall_candidate_monotonic - self.last_progress_monotonic) * 1000.0

        return StallDiagnosis(
            should_diagnose=True,
            last_progress_monotonic=self.last_progress_monotonic,
            last_progress_utc=self.last_progress_utc,
            first_same_tick_observed_utc=self.first_same_tick_observed_utc,
            stall_candidate_created_utc=self.stall_candidate_created_utc,
            global_deadline_monotonic=deadline,
            last_progress_to_first_repeat_ms=first_repeat_ms,
            last_progress_to_candidate_ms=candidate_ms,
            exclusion_type=excl_type,
            exclusion_started=self._exclusion_started_utc,
            exclusion_grace_ms=grace_ms,
            exclusion_expired=expired or (excl is None and self._exclusion_type is not None),
            reason="detection_bound" if past_detection else "total_bound",
        )

    def timing_fields(self, *, now: float | None = None) -> dict[str, Any]:
        """Snapshot for INCIDENT.json (UTC + durations)."""
        mono = self._mono(now)
        violation = False
        deadline = self.global_deadline_monotonic()
        if deadline is not None and mono > deadline:
            violation = True
        candidate_age_ms = None
        if self.stall_candidate_monotonic is not None:
            candidate_age_ms = (mono - self.stall_candidate_monotonic) * 1000.0
        first_repeat_ms = None
        if (
            self.first_same_tick_monotonic is not None
            and self.last_progress_monotonic is not None
        ):
            first_repeat_ms = (
                self.first_same_tick_monotonic - self.last_progress_monotonic
            ) * 1000.0
        to_candidate_ms = None
        if (
            self.stall_candidate_monotonic is not None
            and self.last_progress_monotonic is not None
        ):
            to_candidate_ms = (
                self.stall_candidate_monotonic - self.last_progress_monotonic
            ) * 1000.0
        grace_ms = None
        if self._exclusion_type is not None:
            grace_ms = EXCLUSION_GRACE_SECONDS.get(self._exclusion_type, 30.0) * 1000.0
        due = self.candidate_due_monotonic()
        over_due_ms = None
        if due is not None and self.stall_candidate_monotonic is not None:
            over_due_ms = (self.stall_candidate_monotonic - due) * 1000.0
        return {
            "last_tick_advance_utc": self.last_progress_utc,
            "last_tick_advance_monotonic": self.last_progress_monotonic,
            "first_same_tick_observed_utc": self.first_same_tick_observed_utc,
            "stall_candidate_created_utc": self.stall_candidate_created_utc,
            "stall_candidate_age_ms": candidate_age_ms,
            "last_progress_to_first_repeat_ms": first_repeat_ms,
            "last_progress_to_candidate_ms": to_candidate_ms,
            "DETECTOR_BOUND_VIOLATED": violation,
            "TOTAL_DEADLINE_BOUND_VIOLATED": violation,
            "candidate_due_monotonic": due,
            "candidate_over_due_ms": over_due_ms,
            "candidate_tolerance_ms": self.candidate_tolerance_s * 1000.0,
            "CANDIDATE_BOUND_VIOLATED": (
                over_due_ms is not None and over_due_ms > self.candidate_tolerance_s * 1000.0
            ),
            "exclusion_type": self._exclusion_type,
            "exclusion_started": self._exclusion_started_utc,
            "exclusion_grace_ms": grace_ms,
            "exclusion_expired": (
                self._exclusion_type is not None
                and self._exclusion_started_mono is not None
                and (mono - self._exclusion_started_mono)
                >= EXCLUSION_GRACE_SECONDS.get(self._exclusion_type, 30.0)
            ),
        }
