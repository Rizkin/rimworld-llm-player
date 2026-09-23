"""Scenario phase machine: dual bounds, no-progress watchdog, pause classification."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ScenarioPhase(StrEnum):
    STARTING = "STARTING"
    BASELINE = "BASELINE"
    TRIGGERING = "TRIGGERING"
    WAITING_FOR_DETECTION = "WAITING_FOR_DETECTION"
    WAITING_FOR_RESPONSE = "WAITING_FOR_RESPONSE"
    TEST_CONDITION_CLEAR = "TEST_CONDITION_CLEAR"
    WAITING_FOR_RECOVERY = "WAITING_FOR_RECOVERY"
    RESETTING = "RESETTING"
    VERIFYING_RESET = "VERIFYING_RESET"
    COMPLETE = "COMPLETE"


class RunnerVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    RESET_FAIL = "RESET_FAIL"
    BLOCKED = "BLOCKED"


class PauseKind(StrEnum):
    EXPECTED_PAUSE = "EXPECTED_PAUSE"
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
    AI_REVIEW_PAUSE = "AI_REVIEW_PAUSE"
    LIFECYCLE_PAUSE = "LIFECYCLE_PAUSE"
    UNKNOWN_PAUSE = "UNKNOWN_PAUSE"
    UNOWNED_PAUSE = "UNOWNED_PAUSE"


# Per-phase wall / tick ceilings after Playing. First bound hit ends the phase.
PHASE_BOUNDS: dict[ScenarioPhase, tuple[float, int | None]] = {
    ScenarioPhase.STARTING: (600.0, None),  # launch keeps existing outer bound
    ScenarioPhase.BASELINE: (30.0, None),
    ScenarioPhase.TRIGGERING: (15.0, None),
    ScenarioPhase.WAITING_FOR_DETECTION: (30.0, 5000),
    ScenarioPhase.WAITING_FOR_RESPONSE: (60.0, 10000),
    ScenarioPhase.TEST_CONDITION_CLEAR: (30.0, None),
    ScenarioPhase.WAITING_FOR_RECOVERY: (60.0, 10000),
    ScenarioPhase.RESETTING: (120.0, None),
    ScenarioPhase.VERIFYING_RESET: (30.0, None),
    ScenarioPhase.COMPLETE: (0.0, None),
}

NO_PROGRESS_WALL_S = 30.0
STATUS_LINE_EVERY_S = 12.0
POLL_S = 2.0

# Work types catalogued as CTRL-001 when refused; never counted as progress.
CTRL001_WORK_TYPES = frozenset({"Hauling", "Hunting"})


@dataclass
class PhaseBoundHit:
    kind: str  # wall | ticks | no_progress | stall_pause
    phase: ScenarioPhase
    wall_s: float
    tick_delta: int | None = None
    pause_kind: PauseKind | None = None


@dataclass
class ProgressSnapshot:
    game_tick: int
    phase: ScenarioPhase
    condition_key: str
    combat_action_count: int
    threat_key: str


@dataclass
class PhaseMachine:
    """Tracks phase transitions, dual bounds, and a 30s no-progress watchdog."""

    phase: ScenarioPhase = ScenarioPhase.STARTING
    timeline: list[dict[str, Any]] = field(default_factory=list)
    phase_started_mono: float = field(default_factory=time.monotonic)
    phase_started_tick: int = 0
    last_progress: ProgressSnapshot | None = None
    last_progress_mono: float = field(default_factory=time.monotonic)
    last_status_mono: float = 0.0
    no_progress_events: int = 0
    pause_events: list[dict[str, Any]] = field(default_factory=list)
    stall_count: int = 0
    # Optional per-enter override (e.g. food effect 90s/15000). Cleared on next enter.
    _bound_override: tuple[float, int | None] | None = None

    def enter(
        self,
        phase: ScenarioPhase,
        *,
        game_tick: int,
        note: str = "",
        bound_override: tuple[float, int | None] | None = None,
    ) -> None:
        prev = self.phase
        now = time.monotonic()
        self.phase = phase
        self.phase_started_mono = now
        self.phase_started_tick = game_tick
        self.last_progress_mono = now
        self._bound_override = bound_override
        entry: dict[str, Any] = {
            "from": prev.value,
            "to": phase.value,
            "game_tick": game_tick,
            "wall_s": round(now - (self.timeline[-1]["mono"] if self.timeline else now), 3)
            if self.timeline
            else 0.0,
            "mono": now,
            "note": note,
        }
        if bound_override is not None:
            entry["bound_override"] = {
                "wall_s": bound_override[0],
                "ticks": bound_override[1],
            }
        self.timeline.append(entry)
        print(
            f"PHASE {prev.value} -> {phase.value} tick={game_tick} "
            f"wall={entry['wall_s']:.1f}s {note}".rstrip(),
            flush=True,
        )

    def wall_elapsed(self) -> float:
        return time.monotonic() - self.phase_started_mono

    def tick_delta(self, game_tick: int) -> int:
        return max(0, int(game_tick) - int(self.phase_started_tick))

    def bounds(self) -> tuple[float, int | None]:
        if self._bound_override is not None:
            return self._bound_override
        return PHASE_BOUNDS[self.phase]

    def bound_hit(self, game_tick: int) -> PhaseBoundHit | None:
        wall_max, tick_max = self.bounds()
        wall = self.wall_elapsed()
        if wall_max > 0 and wall >= wall_max:
            return PhaseBoundHit(
                kind="wall",
                phase=self.phase,
                wall_s=wall,
                tick_delta=self.tick_delta(game_tick),
            )
        if tick_max is not None and self.tick_delta(game_tick) >= tick_max:
            return PhaseBoundHit(
                kind="ticks",
                phase=self.phase,
                wall_s=wall,
                tick_delta=self.tick_delta(game_tick),
            )
        return None

    def note_progress(self, snap: ProgressSnapshot) -> bool:
        """Return True when something counts as progress (resets 30s watchdog)."""
        prev = self.last_progress
        advanced = False
        if prev is None:
            advanced = True
        elif snap.game_tick > prev.game_tick:
            advanced = True
        elif snap.phase != prev.phase:
            advanced = True
        elif snap.condition_key != prev.condition_key:
            advanced = True
        elif snap.combat_action_count > prev.combat_action_count:
            advanced = True
        elif snap.threat_key != prev.threat_key:
            advanced = True
        self.last_progress = snap
        if advanced:
            self.last_progress_mono = time.monotonic()
        return advanced

    def no_progress_elapsed(self) -> float:
        return time.monotonic() - self.last_progress_mono

    def maybe_status_line(
        self,
        *,
        game_tick: int,
        paused: bool,
        pause_kind: PauseKind | None,
        owner: str,
        condition: str,
    ) -> None:
        now = time.monotonic()
        if self.last_status_mono and now - self.last_status_mono < STATUS_LINE_EVERY_S:
            return
        self.last_status_mono = now
        print(
            f"  status phase={self.phase.value} tick={game_tick} "
            f"dTick={self.tick_delta(game_tick)} wall={self.wall_elapsed():.1f}s "
            f"paused={paused} owner={owner or '-'} pause={pause_kind.value if pause_kind else '-'} "
            f"cond={condition}",
            flush=True,
        )


def classify_pause(
    *,
    paused: bool,
    windows: list[dict[str, Any]] | None,
    pause_owner: str | None = None,
    lifecycle_owned: bool = False,
    ai_review_owned: bool = False,
) -> PauseKind | None:
    if not paused:
        return None
    for win in windows or []:
        if not isinstance(win, dict):
            continue
        if win.get("force_pause") is True:
            return PauseKind.BLOCKING_DIALOG
        wtype = str(win.get("window_type") or win.get("type") or "")
        if wtype.startswith("Dialog_"):
            return PauseKind.BLOCKING_DIALOG
    if ai_review_owned or (pause_owner or "").upper() in {
        "AI_REVIEW",
        "COMMANDER_REVIEW",
        "GRAND_STRATEGY_REVIEW",
    }:
        return PauseKind.AI_REVIEW_PAUSE
    if lifecycle_owned or (pause_owner or "").upper() == "LIFECYCLE":
        return PauseKind.LIFECYCLE_PAUSE
    if pause_owner:
        return PauseKind.EXPECTED_PAUSE
    if paused:
        return PauseKind.UNOWNED_PAUSE
    return PauseKind.UNKNOWN_PAUSE


def known_pause_may_consume_bound(kind: PauseKind | None) -> bool:
    """Known owners may consume the phase wall/tick bound instead of failing at 30s."""
    return kind in {
        PauseKind.EXPECTED_PAUSE,
        PauseKind.LIFECYCLE_PAUSE,
        PauseKind.AI_REVIEW_PAUSE,
        PauseKind.BLOCKING_DIALOG,
    }


def is_ctrl001_refusal(kind: str, work: str, result: str) -> bool:
    if kind != "set_work_priority":
        return False
    if work not in CTRL001_WORK_TYPES:
        return False
    return result in {
        "REJECTED",
        "CAPABILITY_MISSING",
        "FAILED_VERIFIED",
        "UNKNOWN_RESULT",
    }


def threat_key(hostile_presence: bool, hostile_count: int, combat_phase: str) -> str:
    return f"{int(hostile_presence)}:{hostile_count}:{combat_phase}"
