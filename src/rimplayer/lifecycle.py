from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar, cast

from rimplayer.blocking_dialog.classify import blocking_dialogs
from rimplayer.config import Settings, difficulty_def_name_for_start, get_settings
from rimplayer.dialogs import (
    blocking_startup_windows,
    confirmable_startup_types,
    dismiss_blocking,
    window_content,
    window_type_name,
)
from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.launcher import (
    IsolatedSession,
    Launcher,
    focus_rimworld_window,
    isolated_prefs_path,
    read_prefs_values,
    rimworld_pid,
    rimworld_pids,
)
from rimplayer.logging import get_logger
from rimplayer.models import (
    ActionClass,
    ActionResult,
    LifecyclePhase,
    Priority,
    SessionProvenance,
    TransportResult,
)
from rimplayer.observer import Observer
from rimplayer.queue_health import QueueHealthState
from rimplayer.saves import SaveManager, save_file_fingerprint
from rimplayer.stall_incident import (
    StallIncidentRecorder,
    capture_forensic_sequence,
    inspect_rimworld_window_state,
    write_stall_log_tail,
)
from rimplayer.transport import Transport

log = get_logger(__name__)


def start_game_bounced(seen: list[str], *, playable: bool, tile_ok: bool) -> bool:
    """Live: start_game can return Playing on the wrong tile without MapInitializing."""
    if not playable or tile_ok:
        return False
    return "mapinitializing" not in {item.lower() for item in seen}

API_WAIT_SECONDS = 90.0
START_WAIT_SECONDS = 180.0
TICK_ADVANCE_SECONDS = 45.0
# Soft recovery may probe tick progress a few times; never treat /version alone as recovered.
SOFT_NO_PROGRESS_MAX = 3
STRONG_RECOVERY_MAX = 1
FROZEN_TICK_CEILING_SECONDS = 180.0
SOFT_TICK_VERIFY_SECONDS = 12.0
TRANSITION_WAIT_SECONDS = 20.0
ENGINEERING_SIMULATION_STALLED = "ENGINEERING_SIMULATION_STALLED"
STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE = "STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE"
GLOBAL_RECOVERY_DEADLINE_EXCEEDED = "GLOBAL_RECOVERY_DEADLINE_EXCEEDED"
DEADLINE_MUTATION_OUTCOME_AMBIGUOUS = "AMBIGUOUS"
DEADLINE_RESERVE_SECONDS = 2.0
SCHEDULER_TOLERANCE_SECONDS = 1.0
# Budget kept for one strong restart/load (live 20260927_155205 / 20260926_225321: stop ~7s,
# launch+PID <1s, wait-API 16-28s, load/playable >15s, verify ~5s). Soft cycles may not use it.
STRONG_RECOVERY_RESERVE_SECONDS = 70.0
# Observed wall time of one soft cycle at GameLoop cadence (live spacing 25.6s).
SOFT_CYCLE_COST_SECONDS = 26.0
# A BLOCKING_DIALOG hold returns to the GameLoop, which re-checks the T0 deadline only on
# its next recover() call one cycle later (Gate B 20260927_234603: up to 2.6s slip). Inside
# the final cycle the hold waits in place so the terminal lands at the deadline.
BLOCKING_DIALOG_FINAL_HOLD_SECONDS = SOFT_CYCLE_COST_SECONDS
# Matches the 1s progress-detector timer.
BLOCKING_DIALOG_HOLD_POLL_SECONDS = 1.0

# Absolute-deadline stage tags for INCIDENT / telemetry.
STOP_WAIT_API = "STOP_WAIT_API"
STOP_QUIT = "STOP_QUIT"
STOP_WAIT_EXIT = "STOP_WAIT_EXIT"
STOP_FORCE_TERMINATE = "STOP_FORCE_TERMINATE"
START_LAUNCH = "START_LAUNCH"
START_WAIT_PID = "START_WAIT_PID"
START_WAIT_API = "START_WAIT_API"
START_WAIT_PLAYABLE = "START_WAIT_PLAYABLE"
LOAD_SAVE = "LOAD_SAVE"
WAIT_MAP = "WAIT_MAP"
VERIFY_TICK = "VERIFY_TICK"
QUEUE_BACKOFF = "QUEUE_BACKOFF"
QUEUE_VERSION_PROBE = "QUEUE_VERSION_PROBE"
MAP_RELOAD = "MAP_RELOAD"
TRANSITION_WAIT = "TRANSITION_WAIT"
BLOCKING_DIALOG_WAIT = "BLOCKING_DIALOG_WAIT"

# Incident classes distinct from a simulation stall; restart does not clear them.
INCIDENT_BLOCKING_DIALOG = "BLOCKING_DIALOG"
INCIDENT_OPERATOR_PAUSE = "OPERATOR_PAUSE"

_T = TypeVar("_T")


class LifecycleError(RuntimeError):
    pass


class SimulationStalledError(LifecycleError):
    """Frozen tick exhausted soft+strong recovery; attempt must end."""

    def __init__(
        self,
        message: str = ENGINEERING_SIMULATION_STALLED,
        *,
        subreason: str | None = None,
        deadline_stage: str | None = None,
        incident_class: str | None = None,
    ) -> None:
        super().__init__(message)
        self.subreason = subreason
        self.deadline_stage = deadline_stage
        self.incident_class = incident_class


def _is_randy(storyteller: object) -> bool:
    return "randy" in str(storyteller or "").lower()


def _is_adventure(difficulty: object) -> bool:
    text = str(difficulty or "").strip().lower()
    if not text:
        return False
    if "adventure" in text:
        return True
    # Core DifficultyDef Medium label is "adventure story".
    return text == "medium"


def _normalize_storyteller(storyteller: object) -> str | None:
    text = str(storyteller or "").strip().lower()
    if not text:
        return None
    if "randy" in text:
        return "randy"
    if "phoebe" in text:
        return "phoebe"
    if "cassandra" in text:
        return "cassandra"
    return text


def _normalize_difficulty(difficulty: object) -> str | None:
    text = str(difficulty or "").strip().lower()
    if not text:
        return None
    if "adventure" in text or text == "medium":
        return "adventure story"
    return text


class Lifecycle:
    def __init__(
        self,
        transport: Transport,
        observer: Observer,
        executor: ActionExecutor,
        launcher: Launcher,
        saves: SaveManager,
        settings: Settings | None = None,
        *,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        self.transport = transport
        self.observer = observer
        self.executor = executor
        self.launcher = launcher
        self.saves = saves
        self.settings = settings or get_settings()
        self._monotonic_clock: Callable[[], float] = monotonic_clock or time.monotonic
        self.session: IsolatedSession | None = None
        self.relaunch_attempts = 0
        self.last_window_policy: dict[str, Any] | None = None
        self._stall_tick: int | None = None
        self._stall_since: float | None = None
        self._soft_no_progress: int = 0
        self._strong_attempts: int = 0
        self._recovery_gate: bool = False
        # End-to-end bound from last verified tick advance (not recovery start).
        self._progress_origin_monotonic: float | None = None
        self._global_deadline_monotonic: float | None = None
        self._detector_timing: dict[str, object] = {}
        self._recovery_stage_timeline: list[dict[str, object]] = []
        self._terminalized: bool = False
        self._terminalized_monotonic: float | None = None
        self._cleanup_started_monotonic: float | None = None
        self._cleanup_finished_monotonic: float | None = None
        self._deadline_stage: str | None = None
        self._deadline_slip_ms: float | None = None
        self._post_terminal_mutations: int = 0
        self._deadline_mutation_outcome: str | None = None
        self._stages_started_after_terminal: int = 0
        self._incident_class: str | None = None
        self.last_recovery_telemetry: dict[str, object] = {}
        self.run_id: str | None = None
        self.stall_recorder: StallIncidentRecorder | None = StallIncidentRecorder(
            Path(self.settings.artifacts_dir) / "stall_incidents"
        )
        self.last_stall_visual_failed: bool = False

    def _now(self) -> float:
        """Shared monotonic clock — never mix with asyncio loop time for deadlines."""
        return self._monotonic_clock()

    def _reset_stall_tracking(self) -> None:
        self._stall_tick = None
        self._stall_since = None
        self._soft_no_progress = 0
        self._strong_attempts = 0
        self._progress_origin_monotonic = None
        self._global_deadline_monotonic = None
        self._detector_timing = {}
        self._recovery_stage_timeline = []
        self._terminalized = False
        self._terminalized_monotonic = None
        self._cleanup_started_monotonic = None
        self._cleanup_finished_monotonic = None
        self._deadline_stage = None
        self._deadline_slip_ms = None
        self._post_terminal_mutations = 0
        self._deadline_mutation_outcome = None
        self._stages_started_after_terminal = 0
        self._incident_class = None

    @property
    def incident_class(self) -> str | None:
        return self._incident_class

    def _default_deadline_stage(self) -> str:
        if self._incident_class == INCIDENT_BLOCKING_DIALOG:
            return BLOCKING_DIALOG_WAIT
        return VERIFY_TICK

    def note_external_progress(self, tick: int) -> None:
        """Tick advanced outside recover(): close the open stall episode so a later
        episode binds a fresh T0 instead of inheriting this one's deadline."""
        if self._terminalized or not self.stall_active:
            return
        self._finish_stall_blackbox(tick_after=tick, recovered=True)
        self._reset_stall_tracking()

    def bind_progress_deadline(
        self,
        *,
        progress_origin_monotonic: float,
        global_deadline_monotonic: float,
        detector_timing: dict[str, object] | None = None,
    ) -> None:
        """Authoritative stall origin is last tick advance — not recover() start."""
        # Repeated recover must not move an already-bound deadline.
        if self._progress_origin_monotonic is None:
            self._progress_origin_monotonic = progress_origin_monotonic
        if self._global_deadline_monotonic is None:
            self._global_deadline_monotonic = global_deadline_monotonic
        # Ceiling uses T0; do not refresh to "now" when recovery begins.
        if self._stall_since is None or self._stall_since > self._progress_origin_monotonic:
            self._stall_since = self._progress_origin_monotonic
        if detector_timing:
            self._detector_timing = dict(detector_timing)

    def _remaining_global_budget_s(self, *, now: float | None = None) -> float | None:
        if self._global_deadline_monotonic is None:
            return None
        mono = self._now() if now is None else now
        return max(0.0, self._global_deadline_monotonic - mono)

    def _bounded_timeout(self, requested: float, *, stage: str) -> float:
        """Clip requested wait to remaining global budget minus terminalization reserve."""
        del stage  # stage recorded by caller; kept for call-site clarity
        rem = self._remaining_global_budget_s()
        if rem is None:
            return requested
        available = max(0.0, rem - DEADLINE_RESERVE_SECONDS)
        return min(requested, available)

    def _soft_budget_s(self) -> float | None:
        """Seconds soft recovery may spend without touching the strong-recovery reserve.

        None when no reserve applies: no bound deadline, strong already used, or no verified
        save (strong impossible, so soft may use the whole budget).
        """
        rem = self._remaining_global_budget_s()
        if rem is None or self._strong_attempts >= STRONG_RECOVERY_MAX:
            return None
        if self.saves is None or self.saves.latest_verified() is None:
            return None
        return rem - DEADLINE_RESERVE_SECONDS - STRONG_RECOVERY_RESERVE_SECONDS

    def _soft_timeout(self, requested: float) -> float:
        budget = self._soft_budget_s()
        if budget is None:
            return requested
        return max(0.0, min(requested, budget))

    def _deadline_active(self) -> bool:
        return self._global_deadline_monotonic is not None

    def _assert_not_terminal(self, stage: str) -> None:
        if self._terminalized:
            self._stages_started_after_terminal += 1
            raise SimulationStalledError(
                ENGINEERING_SIMULATION_STALLED,
                subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
                deadline_stage=self._deadline_stage or stage,
                incident_class=self._incident_class,
            )

    def _append_stage_timeline(
        self,
        *,
        stage: str,
        remaining_at_start: float | None,
        requested_timeout: float,
        effective_timeout: float,
        duration: float,
        outcome: str,
        remaining_at_end: float | None,
    ) -> None:
        entry: dict[str, object] = {
            "stage": stage,
            "utc": datetime.now(UTC).isoformat(),
            "remaining_at_start_s": remaining_at_start,
            "requested_timeout_s": requested_timeout,
            "effective_timeout_s": effective_timeout,
            "duration_s": duration,
            "outcome": outcome,
            "remaining_at_end_s": remaining_at_end,
        }
        if self._progress_origin_monotonic is not None:
            entry["last_progress_to_strong_start_ms"] = (
                (self._now() - self._progress_origin_monotonic) * 1000.0
            )
        entry["global_deadline_ms"] = 180_000.0
        self._recovery_stage_timeline.append(entry)
        recorder = self.stall_recorder
        if recorder is not None and recorder.active is not None:
            timeline = recorder.active.incident.setdefault("recovery_stage_timeline", [])
            if isinstance(timeline, list):
                timeline.append(entry)

    def _terminalize_deadline(self, stage: str, *, tick_after: int | None = None) -> None:
        """Mark attempt terminal at or before global deadline. Cleanup is separate."""
        if self._terminalized:
            return
        now = self._now()
        self._terminalized = True
        self._terminalized_monotonic = now
        self._deadline_stage = stage
        if self._global_deadline_monotonic is not None:
            self._deadline_slip_ms = max(
                0.0, (now - self._global_deadline_monotonic) * 1000.0
            )
        else:
            self._deadline_slip_ms = 0.0
        tick = tick_after
        if tick is None and self.observer is not None:
            tick = int(self.observer.state.game_tick)
        if tick is None:
            tick = 0
        telemetry = self._emit_recovery_telemetry(
            recovery_level="engineering",
            restart_attempted=self._strong_attempts > 0,
            save_loaded=False,
            tick_before=self._stall_tick if self._stall_tick is not None else tick,
            tick_after=tick,
            verified_progress=False,
            reason=ENGINEERING_SIMULATION_STALLED,
            subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
            deadline_stage=stage,
            deadline_slip_ms=self._deadline_slip_ms,
            terminalized_monotonic=self._terminalized_monotonic,
            global_deadline_ms=180_000.0,
            DEADLINE_MUTATION_OUTCOME=self._deadline_mutation_outcome,
            recovery_stage_timeline=list(self._recovery_stage_timeline),
            incident_class=self._incident_class,
        )
        recorder = self.stall_recorder
        if recorder is not None and recorder.active is not None:
            for key in (
                "incident_class",
                "subreason",
                "deadline_stage",
                "deadline_slip_ms",
                "terminalized_monotonic",
                "global_deadline_ms",
                "DEADLINE_MUTATION_OUTCOME",
                "recovery_stage_timeline",
            ):
                val = telemetry.get(key)
                if val is not None:
                    recorder.active.incident[key] = val
            recorder.active.incident["cleanup_started_monotonic"] = None
        self._finish_stall_blackbox(
            tick_after=tick,
            recovered=False,
            reason=ENGINEERING_SIMULATION_STALLED,
        )
        # Best-effort exclusivity release; does not resume recovery.
        try:
            self.end_exclusive()
        except Exception:  # noqa: BLE001 — cleanup must not change terminal outcome
            log.warning("end_exclusive during deadline terminalization failed", exc_info=True)

    def _raise_deadline(self, stage: str, *, tick_after: int | None = None) -> None:
        self._terminalize_deadline(stage, tick_after=tick_after)
        raise SimulationStalledError(
            ENGINEERING_SIMULATION_STALLED,
            subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
            deadline_stage=stage,
            incident_class=self._incident_class,
        )

    async def _await_deadline_stage(
        self,
        stage: str,
        requested: float,
        factory: Callable[[float], Awaitable[_T]],
        *,
        mutation: bool = False,
        mutation_meta: dict[str, object] | None = None,
    ) -> _T:
        """Cooperative stage timeout + absolute outer tripwire when deadline bound."""
        self._assert_not_terminal(stage)
        now = self._now()
        remaining_start = self._remaining_global_budget_s(now=now)
        if remaining_start is not None and remaining_start <= 0:
            self._raise_deadline(stage)
        if remaining_start is not None:
            effective = self._bounded_timeout(requested, stage=stage)
            if effective <= 0:
                self._raise_deadline(stage)
        else:
            effective = requested
        started = self._now()
        outcome = "ok"
        try:
            if self._deadline_active() and self._global_deadline_monotonic is not None:
                coro = cast(Coroutine[Any, Any, _T], factory(effective))
                task: asyncio.Task[_T] = asyncio.create_task(coro)
                try:
                    while not task.done():
                        if self._now() >= self._global_deadline_monotonic:
                            outcome = "deadline"
                            task.cancel()
                            try:
                                await task
                            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                                pass
                            if mutation:
                                self._deadline_mutation_outcome = (
                                    DEADLINE_MUTATION_OUTCOME_AMBIGUOUS
                                )
                                if (
                                    mutation_meta
                                    and self.stall_recorder
                                    and self.stall_recorder.active
                                ):
                                    self.stall_recorder.active.incident[
                                        "deadline_mutation"
                                    ] = dict(mutation_meta)
                                    self.stall_recorder.active.incident[
                                        "DEADLINE_MUTATION_OUTCOME"
                                    ] = DEADLINE_MUTATION_OUTCOME_AMBIGUOUS
                            self._raise_deadline(stage)
                        stage_elapsed = self._now() - started
                        if stage_elapsed >= effective:
                            outcome = "deadline"
                            task.cancel()
                            try:
                                await task
                            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                                pass
                            if mutation:
                                self._deadline_mutation_outcome = (
                                    DEADLINE_MUTATION_OUTCOME_AMBIGUOUS
                                )
                            self._raise_deadline(stage)
                        await asyncio.sleep(0.05)
                    return task.result()
                except SimulationStalledError:
                    outcome = "deadline"
                    raise
            return await factory(effective)
        except SimulationStalledError:
            outcome = "deadline"
            raise
        except Exception:
            outcome = "error"
            raise
        finally:
            ended = self._now()
            self._append_stage_timeline(
                stage=stage,
                remaining_at_start=remaining_start,
                requested_timeout=requested,
                effective_timeout=effective,
                duration=ended - started,
                outcome=outcome,
                remaining_at_end=self._remaining_global_budget_s(now=ended),
            )

    async def _absolute_tripwire(
        self,
        stage_on_timeout: str,
        awaitable: Awaitable[_T],
    ) -> _T:
        """Outer absolute-deadline tripwire. Does not replace cooperative stage control."""
        if not self._deadline_active() or self._global_deadline_monotonic is None:
            return await awaitable
        rem = self._remaining_global_budget_s()
        if rem is None or rem <= 0:
            self._raise_deadline(stage_on_timeout)
        coro = cast(Coroutine[Any, Any, _T], awaitable)
        task: asyncio.Task[_T] = asyncio.create_task(coro)
        try:
            while not task.done():
                if self._now() >= self._global_deadline_monotonic:
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):  # noqa: BLE001
                        pass
                    self._raise_deadline(stage_on_timeout)
                await asyncio.sleep(0.05)
            return task.result()
        except SimulationStalledError:
            raise
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
        # Unreachable — _raise_deadline always raises.
        raise AssertionError("absolute tripwire exited without result")

    def _stall_context_ids(self) -> dict[str, object | None]:
        """Cheap refs for INCIDENT.json — never copy council/action log bodies."""
        last_action = None
        last_verified = None
        council_cycle = None
        needle = None
        reflex = None
        ctx = getattr(self.executor, "context", None) if self.executor is not None else None
        if ctx is not None:
            last_action = getattr(ctx, "last_action_id", None)
            last_verified = getattr(ctx, "last_verified_action_id", None)
        return {
            "last_action_id": str(last_action) if last_action else None,
            "last_verified_action_id": str(last_verified) if last_verified else None,
            "latest_council_cycle": council_cycle,
            "latest_needle_decision": needle,
            "latest_reflex_id": reflex,
        }

    def _begin_stall_blackbox(self, ctx: dict[str, object], tick: int) -> None:
        recorder = self.stall_recorder
        if recorder is None:
            return
        if recorder.active is not None and recorder.active.tick_before == tick:
            return
        ids = self._stall_context_ids()
        health = {
            "queue_recovery_attempted": bool(self.transport.queue_health.recovery_attempted),
            "last_method": self.transport.queue_health.last_method,
            "last_route": self.transport.queue_health.last_route,
        }
        windows = list(self.observer.state.windows) if self.observer is not None else []
        timing = dict(self._detector_timing)
        now = self._now()
        if self._progress_origin_monotonic is not None:
            timing.setdefault("last_tick_advance_monotonic", self._progress_origin_monotonic)
            timing.setdefault(
                "last_progress_to_recovery_start_ms",
                (now - self._progress_origin_monotonic) * 1000.0,
            )
        timing.setdefault("recovery_started_utc", timing.get("recovery_started_utc"))
        timing["recovery_started_utc"] = datetime.now(UTC).isoformat()
        living_raw = ctx.get("living_colonists")
        living = int(living_raw) if isinstance(living_raw, int) else None
        pause_owner = ctx.get("pause_owner")
        window_types = ctx.get("window_types")
        types_list = (
            [str(x) for x in window_types] if isinstance(window_types, list) else None
        )
        iconic = ctx.get("window_iconic")
        foreground = ctx.get("window_foreground")
        bg = ctx.get("run_in_background")
        recorder.begin(
            run_id=self.run_id,
            tick_before=tick,
            pause=bool(ctx.get("paused")) if ctx.get("paused") is not None else None,
            speed=(
                int(speed_val)
                if isinstance((speed_val := ctx.get("speed")), int)
                else None
            ),
            lifecycle_state=str(ctx.get("program_state") or ctx.get("controller_phase") or ""),
            transport_health=health,
            last_action_id=ids["last_action_id"] if isinstance(ids["last_action_id"], str) else None,
            last_verified_action_id=(
                ids["last_verified_action_id"]
                if isinstance(ids["last_verified_action_id"], str)
                else None
            ),
            latest_council_cycle=None,
            latest_needle_decision=None,
            latest_reflex_id=None,
            windows=windows,
            program_state=str(ctx.get("program_state") or "") or None,
            detector_timing=timing,
            run_in_background=bg if isinstance(bg, (bool, str)) else None,
            window_iconic=iconic if isinstance(iconic, bool) else None,
            window_foreground=foreground if isinstance(foreground, bool) else None,
            living_colonists=living,
            pause_owner=str(pause_owner) if isinstance(pause_owner, str) else None,
            window_types=types_list,
        )
        if recorder.last_visual_failed:
            self.last_stall_visual_failed = True

    async def run_stall_visual_forensics(self) -> dict[str, object] | None:
        """Passive forensic sequence before recover mutations. Deadline already bound.

        Never resets/extends T0. No focus/restore/SendInput. Watchdog-only recover
        must not call this — loop gates on diagnosis.should_diagnose.
        """
        if self._progress_origin_monotonic is None or self._global_deadline_monotonic is None:
            log.warning("stall_forensics_skipped reason=deadline_unbound")
            return None
        recorder = self.stall_recorder
        if recorder is None:
            return None
        ctx = await self._snapshot_stall_context()
        tick_raw = ctx.get("game_tick")
        tick = int(tick_raw) if isinstance(tick_raw, int) else 0
        if recorder.active is None or recorder.active.tick_before != tick:
            self._begin_stall_blackbox(ctx, tick)
        bundle = recorder.active
        if bundle is None:
            return None

        async def _snapshot() -> dict[str, Any]:
            # Bounded by wait_for in capture_forensic_sequence; never hang recovery.
            if self.observer is not None:
                await self.observer.poll_fast(lifecycle=True)
            snap = await self._snapshot_stall_context()
            return {
                "program_state": snap.get("program_state"),
                "living_colonists": snap.get("living_colonists"),
                "pause_owner": snap.get("pause_owner"),
                "windows": snap.get("windows") or [],
                "window_types": snap.get("window_types") or [],
            }

        clock = self._monotonic_clock
        origin = self._progress_origin_monotonic
        deadline = self._global_deadline_monotonic
        sequence = await capture_forensic_sequence(
            bundle.dir,
            progress_origin_monotonic=origin,
            global_deadline_monotonic=deadline,
            monotonic_clock=clock,
            snapshot_fn=_snapshot,
            capture_fn=recorder.capture_fn,
        )
        log_meta = write_stall_log_tail(bundle.dir / "LOG_TAIL.txt")
        sequence["log_tail"] = log_meta
        hwnd = inspect_rimworld_window_state()
        sequence["hwnd_pre_sequence"] = hwnd
        (bundle.dir / "VISUAL_SEQUENCE.json").write_text(
            json.dumps(sequence, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        bundle.incident["FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"] = sequence.get(
            "FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"
        )
        bundle.incident["forensic_machine_class"] = sequence.get("machine_class")
        bundle.incident["forensic_visual_class"] = sequence.get("visual_class")
        bundle.incident["IMAGE_ANALYSIS_PERFORMED"] = False
        (bundle.dir / "INCIDENT.json").write_text(
            json.dumps(bundle.incident, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        log.info(
            "stall_visual_forensics frames=%s truncated=%s machine=%s",
            len(sequence.get("frames") or []),
            sequence.get("FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"),
            sequence.get("machine_class"),
        )
        return sequence

    def _finish_stall_blackbox(
        self,
        *,
        tick_after: int,
        recovered: bool,
        reason: str | None = None,
    ) -> None:
        recorder = self.stall_recorder
        if recorder is None or recorder.active is None:
            return
        now = self._now()
        resolution_ms = None
        violated = False
        if self._progress_origin_monotonic is not None:
            resolution_ms = (now - self._progress_origin_monotonic) * 1000.0
        if self._global_deadline_monotonic is not None:
            violated = now > self._global_deadline_monotonic
        extra: dict[str, object] = {}
        if self._deadline_stage is not None:
            extra["deadline_stage"] = self._deadline_stage
        if self._deadline_slip_ms is not None:
            extra["deadline_slip_ms"] = self._deadline_slip_ms
        if self._terminalized_monotonic is not None:
            extra["terminalized_monotonic"] = self._terminalized_monotonic
        if self._cleanup_started_monotonic is not None:
            extra["cleanup_started_monotonic"] = self._cleanup_started_monotonic
        if self._recovery_stage_timeline:
            extra["recovery_stage_timeline"] = list(self._recovery_stage_timeline)
        if self._deadline_mutation_outcome is not None:
            extra["DEADLINE_MUTATION_OUTCOME"] = self._deadline_mutation_outcome
        if reason == ENGINEERING_SIMULATION_STALLED and self._deadline_stage:
            extra["subreason"] = GLOBAL_RECOVERY_DEADLINE_EXCEEDED
        recorder.finish(
            tick_after=tick_after,
            recovered=recovered,
            reason=reason,
            last_progress_to_resolution_ms=resolution_ms,
            detector_bound_violated=violated,
            extra_incident=extra or None,
        )
        if recorder.last_visual_failed:
            self.last_stall_visual_failed = True

    @property
    def stall_active(self) -> bool:
        return (
            self._soft_no_progress > 0
            or self._strong_attempts > 0
            or self._stall_since is not None
            or self._progress_origin_monotonic is not None
        )

    @property
    def recovery_in_progress(self) -> bool:
        return bool(self._recovery_gate)

    @property
    def provider_calls_blocked(self) -> bool:
        """Council / OpenRouter must not run while recovery queued or stall active."""
        return self.recovery_in_progress or self.stall_active

    def _record_lifecycle_failure(
        self,
        *,
        category: str,
        operation: str,
        exc: BaseException,
        message: str | None = None,
    ) -> None:
        from rimplayer.failures import record_exception

        ledger = getattr(self.saves, "ledger", None) or getattr(self.executor, "ledger", None)
        ctx = getattr(self.executor, "context", None)
        record_exception(
            ledger,
            component="lifecycle",
            category=category,
            message=message or f"{type(exc).__name__}: {exc}",
            run_id=getattr(ctx, "run_id", None) or getattr(self.saves, "run_id", None),
            timeline_id=getattr(ctx, "timeline_id", None) or getattr(self.saves, "timeline_id", None),
            game_tick=self.observer.state.game_tick if self.observer is not None else None,
            exc=exc,
            operation=operation,
            recoverable=True,
        )

    def _phase(self, cycle: int | None, phase: str, **fields: object) -> None:
        extras = " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)
        if cycle is None:
            log.info("phase=%s %s", phase, extras.strip())
            return
        log.info("cycle=%s phase=%s %s", cycle, phase, extras.strip())

    def begin_exclusive(self) -> None:
        if self.transport is not None:
            self.transport.lifecycle_exclusive = True
            self.transport.queue_health.reset()
        if self.observer is not None:
            self.observer.pause()

    def end_exclusive(self) -> None:
        if self.observer is not None:
            self.observer.resume()
        if self.transport is not None:
            self.transport.lifecycle_exclusive = False

    def _lifecycle_poll(self) -> bool:
        return bool(self.transport is not None and self.transport.lifecycle_exclusive)

    async def wait_for_api(self, timeout: float = API_WAIT_SECONDS) -> None:
        exclusive = self._lifecycle_poll()
        if self._deadline_active():
            timeout = self._bounded_timeout(timeout, stage=START_WAIT_API)
            if timeout <= 0:
                self._raise_deadline(START_WAIT_API)
        deadline = self._now() + timeout
        while self._now() < deadline:
            if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                self._raise_deadline(START_WAIT_API)
            health = self.transport.queue_health
            if not exclusive and not health.allows_traffic(health_probe=True):
                await asyncio.sleep(min(1.0, health.remaining_backoff() or 1.0))
                continue
            result = await self.transport.request(
                "GET",
                "/api/v1/version",
                timeout=5.0,
                max_read_retries=0,
                health_probe=True,
                lifecycle=True,
                quiet_network=True,
            )
            if result.ok:
                return
            if not exclusive and health.state == QueueHealthState.SUSPECTED_WEDGED:
                if health.health_probes_since_wedge >= 1 and health.remaining_backoff() == 0:
                    raise LifecycleError("RIMAPI queue suspected wedged")
                await asyncio.sleep(health.remaining_backoff() or health.backoff_seconds)
                continue
            await asyncio.sleep(1.5)
        raise LifecycleError("timed out waiting for RIMAPI")

    def classify_phase(self) -> LifecyclePhase:
        session = self.session
        if session is None or not self.launcher.process_running(session):
            api_guess = self.observer.state.raw_fast.get("/api/v1/version")
            if api_guess:
                return LifecyclePhase.API_HUNG
            return LifecyclePhase.PROCESS_ABSENT
        if self.observer.state.raw_fast.get("/api/v1/game/state"):
            return LifecyclePhase.MAP_LOADED
        windows = self.observer.state.windows
        if any("world" in str(item).lower() for item in windows):
            return LifecyclePhase.WORLD_GENERATION
        if self.observer.state.raw_fast.get("/api/v1/version") is not None:
            return LifecyclePhase.MAIN_MENU
        return LifecyclePhase.PROCESS_PRESENT_API_ABSENT

    def _window_policy(self, session: IsolatedSession | None) -> dict[str, Any]:
        """Record RimWorld window state passively; foreground it only without runInBackground=True.

        RIMAPI drains on the Unity main thread, which only keeps updating unfocused when the
        isolated Prefs pin runInBackground=True (enforced at launch for disposable sessions).
        """
        rib: str | None = None
        if session is not None:
            rib = read_prefs_values(isolated_prefs_path(session.savedata), ("runInBackground",)).get(
                "runInBackground"
            )
        enforced = rib == "True"
        try:
            window_state: dict[str, Any] | None = inspect_rimworld_window_state()
        except Exception as exc:
            window_state = {"error": f"{type(exc).__name__}: {exc}"}
        focused = False if enforced else focus_rimworld_window()
        record: dict[str, Any] = {
            "run_in_background": rib,
            "run_in_background_enforced": enforced,
            "focus_called": not enforced,
            "focused": focused,
            "window_state": window_state,
        }
        self.last_window_policy = record
        log.info(
            "window policy run_in_background=%s focus_called=%s foreground=%s",
            rib,
            not enforced,
            (window_state or {}).get("window_foreground"),
        )
        return record

    async def attach_or_cold_start(
        self,
        provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST,
    ) -> IsolatedSession:
        try:
            session = self.launcher.create_session(provenance)
            self.session = session
            if self.launcher.process_running(session):
                log.info("attaching to running RimWorld process")
                session.pid = rimworld_pid()
                self._window_policy(session)
                await self.wait_for_api()
                playable = await self.observer.wait_until_playable(
                    timeout=8.0,
                    lifecycle=self._lifecycle_poll(),
                    raise_on_timeout=False,
                )
                if playable:
                    await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
                return session
            return await self.cold_start(provenance)
        except Exception as exc:
            self._record_lifecycle_failure(
                category="LIFECYCLE_LAUNCH",
                operation="launch",
                exc=exc,
            )
            raise

    async def cold_start(
        self,
        provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST,
    ) -> IsolatedSession:
        session = self.launcher.create_session(provenance)
        self.session = session

        async def _launch(_timeout: float) -> None:
            self.launcher.launch(session)

        if self._deadline_active():
            await self._await_deadline_stage(START_LAUNCH, 0.01, _launch)
        else:
            self.launcher.launch(session)

        async def _pid(timeout: float) -> int | None:
            return await self._wait_new_pid(session, timeout=timeout)

        if self._deadline_active():
            await self._await_deadline_stage(START_WAIT_PID, 30.0, _pid)
        else:
            await self._wait_new_pid(session)
        self._window_policy(session)

        async def _api(timeout: float) -> None:
            await self.wait_for_api(timeout=timeout)

        if self._deadline_active():
            await self._await_deadline_stage(START_WAIT_API, API_WAIT_SECONDS, _api)
        else:
            await self.wait_for_api()

        async def _playable(timeout: float) -> bool:
            return await self.observer.wait_until_playable(
                timeout=timeout,
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=False,
            )

        if self._deadline_active():
            playable = await self._await_deadline_stage(
                START_WAIT_PLAYABLE, 8.0, _playable
            )
        else:
            playable = await self.observer.wait_until_playable(
                timeout=8.0,
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=False,
            )
        if playable:
            await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
        return session

    async def _wait_new_pid(self, session: IsolatedSession, timeout: float = 30.0) -> int | None:
        if self._deadline_active():
            timeout = self._bounded_timeout(timeout, stage=START_WAIT_PID)
            if timeout <= 0:
                self._raise_deadline(START_WAIT_PID)
        deadline = self._now() + timeout
        while self._now() < deadline:
            if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                self._raise_deadline(START_WAIT_PID)
            pid = rimworld_pid()
            if pid is not None:
                session.pid = pid
                return pid
            await asyncio.sleep(0.5)
        session.pid = rimworld_pid()
        return session.pid

    async def start_or_load_colony(self, save_name: str | None = None) -> None:
        if save_name:
            await self.saves.load(save_name, self.executor)
            await self._wait_map_loaded()
            path = self.saves.existing_save_path(save_name)
            if path is not None:
                self.observer.bind_save_config(path)
            return
        settings = self.settings
        difficulty = difficulty_def_name_for_start(settings)
        await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={
                    "body": {
                        "storyteller_name": settings.storyteller,
                        "difficulty_name": difficulty,
                        "map_size": settings.map_size,
                        "permadeath": False,
                    }
                },
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
            )
        )
        await self._wait_map_loaded()

    async def start_new_colony(
        self,
        *,
        world_seed: str,
        starting_tile: str,
        planet_coverage: float = 0.3,
    ) -> ActionResult:
        """Start a Crashlanded game from the main menu. Never uses devquick.

        Live: POST /game/start while Playing left program_state=NotInitialized with no map.
        Go to main menu first, then start, then wait for Playing.
        """
        settings = self.settings
        difficulty = difficulty_def_name_for_start(settings)
        body = {
            "storyteller_name": settings.storyteller,
            "difficulty_name": difficulty,
            "map_size": settings.map_size,
            "permadeath": False,
            "planet_coverage": planet_coverage,
            "world_seed": world_seed,
            "starting_tile": str(starting_tile),
            # Documented POST /game/start example. Live InitGameFromConfiguration
            # Int32.Parse(null) when this string is omitted.
            "starting_season": "2",
            "overall_rainfall": 2,
            "overall_temperature": 2,
            "overall_population": 2,
            "landmark_density": 2,
        }
        program = (await self._current_program_state()).lower()
        seen = [program] if program else []
        if program == "playing":
            await self.executor.execute(
                intent(
                    source="lifecycle",
                    priority=Priority.P0_LIFECYCLE,
                    kind="main_menu",
                    semantic="main_menu",
                    args={},
                    created_game_tick=0,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"main-menu:{world_seed}:{starting_tile}",
                )
            )
            menu_state = await self._wait_until_not_playing()
            log.info("main menu program_state=%s before start_game tile=%s", menu_state, starting_tile)
            seen.append(menu_state.lower())
        posted = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={"body": body},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"start:{world_seed}:{starting_tile}",
            )
        )
        log.info(
            "start_game tile=%s posted=%s difficulty_name=%s error=%s",
            starting_tile,
            posted,
            difficulty,
            self.executor.last_api_error,
        )
        if posted not in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
            return posted
        verified = await self._wait_new_game_ready(
            expected_tile=str(starting_tile),
            seen=seen,
            timeout=300.0,
        )
        if verified:
            return ActionResult.SUCCESS
        retry_menu = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="main_menu",
                semantic="main_menu",
                args={},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"main-menu-retry:{world_seed}:{starting_tile}",
            )
        )
        log.info("start_game retry main_menu result=%s tile=%s", retry_menu, starting_tile)
        await self._wait_until_not_playing()
        posted = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={"body": body},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"start-retry:{world_seed}:{starting_tile}",
            )
        )
        log.info(
            "start_game retry tile=%s posted=%s error=%s",
            starting_tile,
            posted,
            self.executor.last_api_error,
        )
        if posted not in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
            return posted
        verified = await self._wait_new_game_ready(
            expected_tile=str(starting_tile),
            seen=[(await self._current_program_state()).lower()],
            timeout=300.0,
        )
        if not verified:
            return ActionResult.FAILED_VERIFIED
        return ActionResult.SUCCESS

    async def _list_windows(self) -> list[dict[str, object]]:
        windows = await self.transport.request(
            "GET",
            "/api/v1/ui/windows",
            lifecycle=self._lifecycle_poll(),
        )
        data = windows.envelope.data if windows.envelope else None
        rows = data if isinstance(data, list) else []
        return [item for item in rows if isinstance(item, dict)]

    async def _confirm_startup_dialogs(self, windows: list[dict[str, object]]) -> None:
        types = confirmable_startup_types(windows)
        if not types:
            return
        await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="close_window",
                semantic="close_window",
                args={"body": {"window_types": types, "force_pause_only": True}},
                created_game_tick=self.observer.state.game_tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"start-confirm:{self.observer.state.game_tick}:{','.join(types)}",
            )
        )

    async def _wait_new_game_ready(
        self,
        *,
        expected_tile: str,
        seen: list[str],
        timeout: float,
    ) -> bool:
        """ACCEPTED_PENDING is not success. Require NotInitialized → (MapInitializing) → Playing + tile."""
        deadline = asyncio.get_event_loop().time() + timeout
        self.observer.world_cache.invalidate()
        while asyncio.get_event_loop().time() < deadline:
            windows = await self._list_windows()
            blocked = blocking_startup_windows(windows)
            if blocked:
                sample = blocked[0]
                log.warning(
                    "start_game blocked by %s content=%s tile=%s",
                    window_type_name(sample),
                    window_content(sample) or "<no text fields on /ui/windows>",
                    expected_tile,
                )
                return False
            await self._confirm_startup_dialogs(windows)
            playable = await self.observer.wait_until_playable(
                timeout=min(12.0, max(1.0, deadline - asyncio.get_event_loop().time())),
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=False,
            )
            game = self.observer.state.raw_fast.get("/api/v1/game/state")
            program = ""
            if isinstance(game, dict):
                program = str(game.get("program_state") or "").strip().lower()
            if program and (not seen or seen[-1] != program):
                seen.append(program)
            if not playable:
                continue
            await self.observer.poll_config(lifecycle=self._lifecycle_poll())
            actual_tile = str(self.observer.state.starting_tile or "")
            map_ok = self.observer.state.map_id is not None
            tile_ok = actual_tile == str(expected_tile)
            log.info(
                "start_game states=%s tile_expected=%s tile_actual=%s map_id=%s",
                seen,
                expected_tile,
                actual_tile,
                self.observer.state.map_id,
            )
            if start_game_bounced(seen, playable=True, tile_ok=tile_ok):
                log.warning(
                    "start_game bounced without MapInitializing tile_expected=%s tile_actual=%s",
                    expected_tile,
                    actual_tile,
                )
                return False
            if map_ok and tile_ok and "playing" in seen:
                try:
                    await self._wait_map_loaded(
                        timeout=min(60.0, max(5.0, deadline - asyncio.get_event_loop().time()))
                    )
                except LifecycleError as exc:
                    log.warning("start_game playable but map load failed: %s", exc)
                    return False
                return True
        log.warning("start_game never reached Playing+tile states=%s tile=%s", seen, expected_tile)
        return False

    async def _current_program_state(self) -> str:
        result = await self.transport.request(
            "GET",
            "/api/v1/game/state",
            lifecycle=self._lifecycle_poll(),
            quiet_network=True,
        )
        data = result.envelope.data if result.envelope else None
        if isinstance(data, dict):
            return str(data.get("program_state") or "")
        return ""

    async def _wait_until_not_playing(self, timeout: float = 45.0) -> str:
        deadline = asyncio.get_event_loop().time() + timeout
        latest = await self._current_program_state()
        while asyncio.get_event_loop().time() < deadline:
            latest = await self._current_program_state()
            if latest.strip().lower() not in {"", "playing"}:
                return latest
            await asyncio.sleep(1.0)
        return latest

    async def _wait_map_loaded(self, timeout: float = START_WAIT_SECONDS) -> None:
        if self._deadline_active():
            timeout = self._bounded_timeout(timeout, stage=WAIT_MAP)
            if timeout <= 0:
                self._raise_deadline(WAIT_MAP)
        try:
            await self.observer.wait_until_playable(
                timeout=timeout,
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=True,
            )
        except TimeoutError as exc:
            if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                self._raise_deadline(WAIT_MAP)
            raise LifecycleError(str(exc)) from exc
        await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
        if self.observer.state.derived.living_colonists > 0:
            return
        raise LifecycleError("timed out waiting for map load")

    async def verify_startup(
        self,
        *,
        lifecycle: bool = False,
        required_pid: int | None = None,
        min_tick: int | None = None,
    ) -> dict[str, object]:
        state = await self.observer.poll_fast(lifecycle=lifecycle or self._lifecycle_poll())
        await self.observer.poll_config(lifecycle=lifecycle or self._lifecycle_poll())
        state = self.observer.state
        if not lifecycle:
            await self.observer.poll_strategic(force=True, lifecycle=self._lifecycle_poll())
        observation = state.observation
        pid_ok = required_pid is None or observation.bound_to(
            required_pid, min_tick=min_tick or 0
        )
        report: dict[str, object] = {
            "player_map": state.map_id is not None or bool(state.raw_fast.get("/api/v1/game/state")),
            "starting_population_viable": state.derived.living_colonists > 0,
            "storyteller": state.storyteller,
            "difficulty": state.difficulty,
            "world_seed": state.world_seed,
            "world_seed_source": state.world_seed_source,
            "tile": state.starting_tile,
            "difficulty_source": state.difficulty_source,
            "fresh": observation.fresh,
            "observation_pid": observation.process_pid,
            "observation_tick": observation.observed_game_tick,
            "pid_bound": pid_ok,
            "blocking_dialog": any(
                item.get("force_pause") for item in state.windows if isinstance(item, dict)
            ),
        }
        if required_pid is not None and not pid_ok:
            report["stale_observation"] = True
        return report

    async def restart_and_load(self, save_name: str) -> None:
        if self.relaunch_attempts >= self.settings.max_rimworld_relaunch_attempts:
            raise LifecycleError("relaunch attempts exhausted")
        held = self._lifecycle_poll()
        if not held:
            self.begin_exclusive()
        try:
            try:
                if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                    self._raise_deadline(STOP_WAIT_API)
                await self._stop_rimworld()
                if self._terminalized:
                    raise SimulationStalledError(
                        ENGINEERING_SIMULATION_STALLED,
                        subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
                        deadline_stage=self._deadline_stage,
                    )
                self.relaunch_attempts += 1
                if self.observer is not None:
                    self.observer.invalidate()
                await self.cold_start(
                    self.session.provenance if self.session else SessionProvenance.BOT_DISPOSABLE_TEST
                )

                async def _load(timeout: float) -> None:
                    del timeout
                    await self.saves.load(save_name, self.executor)

                if self._deadline_active():
                    rem = self._remaining_global_budget_s() or 0.0
                    await self._await_deadline_stage(
                        LOAD_SAVE,
                        max(rem, 0.01),
                        _load,
                        mutation=True,
                        mutation_meta={
                            "action": "load_game",
                            "intent": "load_game",
                            "save_name": save_name,
                            "remote_outcome": "UNKNOWN",
                        },
                    )
                else:
                    await self.saves.load(save_name, self.executor)
                path = self.saves.existing_save_path(save_name)
                if path is not None:
                    self.observer.bind_save_config(path)

                async def _map(timeout: float) -> None:
                    await self._wait_map_loaded(timeout=timeout)

                if self._deadline_active():
                    await self._await_deadline_stage(
                        WAIT_MAP, START_WAIT_SECONDS, _map
                    )
                else:
                    await self._wait_map_loaded()
            except SimulationStalledError:
                raise
            except Exception as exc:
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RESTART",
                    operation="restart",
                    exc=exc,
                )
                raise
        finally:
            if not held and not self._terminalized:
                self.end_exclusive()

    async def _stop_rimworld(self) -> None:
        session = self.session
        if session is None or not self.launcher.process_running(session):
            return

        async def _api(timeout: float) -> None:
            try:
                await self.wait_for_api(timeout=timeout)
            except LifecycleError:
                log.warning("API not ready after save; posting quit anyway")

        if self._deadline_active():
            await self._await_deadline_stage(STOP_WAIT_API, 60.0, _api)
        else:
            try:
                await self.wait_for_api(timeout=60.0)
            except LifecycleError:
                log.warning("API not ready after save; posting quit anyway")

        quit_intent = intent(
            source="lifecycle",
            priority=Priority.P0_LIFECYCLE,
            kind="quit_game",
            semantic="quit_game",
            args={"body": {}},
            created_game_tick=self.observer.state.game_tick,
            action_class=ActionClass.LIFECYCLE,
            idempotency_key=f"quit:{self.observer.state.game_tick}",
        )

        async def _quit(timeout: float) -> ActionResult:
            del timeout
            if self._terminalized:
                self._post_terminal_mutations += 1
                return ActionResult.UNKNOWN_RESULT
            return await self.executor.execute(quit_intent)

        if self._deadline_active():
            rem = self._remaining_global_budget_s() or 0.0
            await self._await_deadline_stage(
                STOP_QUIT,
                max(rem, 0.01),
                _quit,
                mutation=True,
                mutation_meta={
                    "action": "quit_game",
                    "intent": "quit_game",
                    "idempotency_key": quit_intent.idempotency_key,
                    "remote_outcome": "UNKNOWN",
                },
            )
        else:
            await self.executor.execute(quit_intent)

        async def _wait_exit(timeout: float) -> None:
            deadline = self._now() + timeout
            while self._now() < deadline:
                if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                    self._raise_deadline(STOP_WAIT_EXIT)
                if not self.launcher.process_running(session) and not rimworld_pids():
                    await asyncio.sleep(min(2.0, max(0.0, deadline - self._now())))
                    return
                await asyncio.sleep(0.5)
            self.launcher.terminate(session)

        if self._deadline_active():
            await self._await_deadline_stage(STOP_WAIT_EXIT, 90.0, _wait_exit)
        else:
            await _wait_exit(90.0)

        async def _force(timeout: float) -> None:
            # Cleanup after terminalization is best-effort and must not resume recovery.
            if self._terminalized and self._cleanup_started_monotonic is None:
                self._cleanup_started_monotonic = self._now()
            extra = self._now() + timeout
            while self._now() < extra:
                if (
                    self._deadline_active()
                    and not self._terminalized
                    and self._frozen_ceiling_exceeded(now=self._now())
                ):
                    self._raise_deadline(STOP_FORCE_TERMINATE)
                if not self.launcher.process_running(session) and not rimworld_pids():
                    await asyncio.sleep(min(2.0, max(0.0, extra - self._now())))
                    return
                await asyncio.sleep(0.5)
            raise LifecycleError("could not stop RimWorld process")

        if self._deadline_active():
            rem_force = self._remaining_global_budget_s()
            if rem_force is not None and rem_force <= 0:
                self._raise_deadline(STOP_FORCE_TERMINATE)
            await self._await_deadline_stage(STOP_FORCE_TERMINATE, 15.0, _force)
        else:
            await _force(15.0)

    async def recover(
        self,
        *,
        progress_origin_monotonic: float | None = None,
        global_deadline_monotonic: float | None = None,
        detector_timing: dict[str, object] | None = None,
        require_verified_save: bool = True,
    ) -> None:
        if progress_origin_monotonic is not None and global_deadline_monotonic is not None:
            self.bind_progress_deadline(
                progress_origin_monotonic=progress_origin_monotonic,
                global_deadline_monotonic=global_deadline_monotonic,
                detector_timing=detector_timing,
            )
        now = self._now()
        if self._frozen_ceiling_exceeded(now=now):
            stage = self._deadline_stage or self._default_deadline_stage()
            if self._deadline_active():
                self._raise_deadline(stage)
            self._finish_stall_blackbox(
                tick_after=int(self.observer.state.game_tick) if self.observer else 0,
                recovered=False,
                reason=ENGINEERING_SIMULATION_STALLED,
            )
            raise SimulationStalledError(incident_class=self._incident_class)
        health = self.transport.queue_health
        if not health.recovery_attempted:
            try:
                outcome = await self.recover_queue()
            except SimulationStalledError:
                raise
            except Exception as exc:
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RECOVER",
                    operation="recover",
                    exc=exc,
                )
                raise
            if outcome in {"healthy", "recovered", "reloaded"}:
                return
            if outcome in {"paused_unknown", "blocking_dialog", "operator_pause"}:
                return
            if outcome == "transition_wait":
                return
            if outcome == ENGINEERING_SIMULATION_STALLED:
                raise SimulationStalledError()
            if outcome == STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE:
                # Pure zero-progress: missing save is not indefinite freeze.
                if self._frozen_ceiling_exceeded(now=self._now()):
                    if self._deadline_active():
                        self._raise_deadline(VERIFY_TICK)
                    raise SimulationStalledError()
                return
            if outcome == "failed_no_save":
                if not require_verified_save:
                    if self._frozen_ceiling_exceeded(now=self._now()):
                        if self._deadline_active():
                            self._raise_deadline(VERIFY_TICK)
                        raise SimulationStalledError()
                    return
                err = LifecycleError("no verified save for queue recovery")
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RECOVER",
                    operation="recover",
                    exc=err,
                )
                raise err
            if outcome == "simulation_still_stalled":
                # Soft path already counted; loop may call again until caps/ceiling.
                return
        verified = self.saves.latest_verified()
        if verified is None:
            self._emit_recovery_telemetry(
                recovery_level="engineering",
                restart_attempted=False,
                save_loaded=False,
                reason=STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE,
            )
            if not require_verified_save or self._progress_origin_monotonic is not None:
                if self._frozen_ceiling_exceeded(now=self._now()):
                    if self._deadline_active():
                        self._raise_deadline(VERIFY_TICK)
                    self._finish_stall_blackbox(
                        tick_after=int(self.observer.state.game_tick) if self.observer else 0,
                        recovered=False,
                        reason=ENGINEERING_SIMULATION_STALLED,
                    )
                    raise SimulationStalledError()
                return
            err = LifecycleError("no verified save for recovery")
            self._record_lifecycle_failure(
                category="LIFECYCLE_RECOVER",
                operation="recover",
                exc=err,
            )
            raise err
        if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
            self._raise_deadline(STOP_WAIT_API)
        await self.restart_and_load(verified)

    def _controller_pause_owned(self, ctx: dict[str, object]) -> bool:
        """Controller-held pause lifecycle may release. A native force-pause window is
        not controller-owned, and an OPERATOR lease is never auto-resumed."""
        if ctx.get("lifecycle_exclusive"):
            return True
        owner = str(ctx.get("pause_owner") or "").strip().upper()
        if owner == "OPERATOR":
            return False
        if ctx.get("pause_lease"):
            return True
        return owner in {
            "COMMANDER_REVIEW",
            "GRAND_STRATEGY_REVIEW",
            "BLOCKING_DIALOG",
            "LIFECYCLE",
            "QUALIFICATION",
        }

    def _transition_in_progress(self, ctx: dict[str, object]) -> bool:
        if ctx.get("save_load_restart"):
            return True
        program = str(ctx.get("program_state") or "").strip().lower()
        if program and program not in {"playing", ""}:
            return True
        return False

    async def _snapshot_stall_context(self) -> dict[str, object]:
        state = self.observer.state if self.observer is not None else None
        game = state.raw_fast.get("/api/v1/game/state") if state is not None else None
        program = ""
        if isinstance(game, dict):
            program = str(game.get("program_state") or "")
        windows = list(state.windows) if state is not None else []
        force_pause = any(
            isinstance(item, dict) and item.get("force_pause") for item in windows
        )
        pause_owner = None
        pause_lease = False
        ctx = getattr(self.executor, "context", None) if self.executor is not None else None
        if ctx is not None:
            pause_owner = getattr(ctx, "pause_owner", None)
            pause_lease = getattr(ctx, "pause_lease", None) is not None
        living = None
        if state is not None and state.derived is not None:
            living = int(state.derived.living_colonists)
        hwnd = inspect_rimworld_window_state()
        window_types = [
            str(item.get("type") or item.get("window_type") or "")
            for item in windows
            if isinstance(item, dict)
            and str(item.get("type") or item.get("window_type") or "")
        ]
        blocking_types = [
            item.window_type or "unknown" for item in blocking_dialogs(list(windows))
        ]
        return {
            "paused": bool(state.paused) if state is not None else None,
            "speed": int(state.speed) if state is not None else None,
            "game_tick": int(state.game_tick) if state is not None else None,
            "program_state": program or None,
            "pause_owner": str(pause_owner) if pause_owner is not None else None,
            "pause_lease": pause_lease,
            "force_pause_dialog": force_pause,
            "blocking_dialog_types": blocking_types,
            "lifecycle_exclusive": self._lifecycle_poll(),
            "save_load_restart": bool(self._lifecycle_poll() and self.relaunch_attempts > 0),
            "controller_phase": (
                self.classify_phase().value if self.session is not None else None
            ),
            "living_colonists": living,
            "window_types": window_types,
            "windows": windows,
            "window_iconic": hwnd.get("window_iconic"),
            "window_foreground": hwnd.get("window_foreground"),
            "run_in_background": hwnd.get("run_in_background"),
            "hwnd": hwnd.get("hwnd"),
        }

    def _note_frozen_tick(self, tick: int, *, now: float) -> None:
        if self._stall_tick != tick:
            self._stall_tick = tick
            # Prefer global T0 from last tick advance; never start a fresh 180s clock.
            if self._progress_origin_monotonic is not None:
                self._stall_since = self._progress_origin_monotonic
            elif self._stall_since is None:
                self._stall_since = now
            self._soft_no_progress = 0
            self._strong_attempts = 0

    def _frozen_ceiling_exceeded(self, *, now: float) -> bool:
        if self._global_deadline_monotonic is not None:
            return now >= self._global_deadline_monotonic
        if self._stall_since is None:
            return False
        return (now - self._stall_since) >= FROZEN_TICK_CEILING_SECONDS

    def _emit_recovery_telemetry(self, **fields: object) -> dict[str, object]:
        payload = dict(fields)
        self.last_recovery_telemetry = payload
        log.info(
            "recovery_telemetry %s",
            " ".join(f"{key}={value}" for key, value in payload.items()),
        )
        return payload

    async def _release_controller_pause(self, tick: int) -> bool:
        if self.executor is None:
            return False
        result = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=tick,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"recover-unpause:{tick}",
            )
        )
        return result in {
            ActionResult.SUCCESS,
            ActionResult.ACCEPTED_PENDING,
            ActionResult.ALREADY_SATISFIED,
        }

    async def _verify_tick_progress(
        self,
        start_tick: int,
        *,
        timeout: float,
    ) -> tuple[bool, int]:
        now = self._now()
        budget = self._remaining_global_budget_s(now=now)
        if budget is not None:
            if budget <= 0:
                return False, start_tick
            timeout = min(timeout, self._bounded_timeout(timeout, stage=VERIFY_TICK))
            if timeout <= 0:
                return False, start_tick
        deadline = now + timeout
        latest = start_tick
        while self._now() < deadline:
            if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
                return False, latest
            if self.observer is None:
                break
            state = await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
            latest = int(state.game_tick)
            if latest > start_tick:
                return True, latest
            remaining = deadline - self._now()
            if remaining <= 0:
                break
            await asyncio.sleep(min(1.0, remaining))
        return False, latest

    async def _handle_version_ok_simulation(self) -> str:
        """/version alone is never RECOVERED. Require tick progress or classify stall."""
        now = self._now()
        if self.observer is not None:
            await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
        ctx = await self._snapshot_stall_context()
        tick_raw = ctx.get("game_tick")
        tick = int(tick_raw) if isinstance(tick_raw, int) else 0
        prior_soft = self._soft_no_progress
        prior_strong = self._strong_attempts
        self._note_frozen_tick(tick, now=now)
        # Black-box once per stall episode, before soft/strong recovery actions.
        if prior_soft == 0 and prior_strong == 0 and (
            self.stall_recorder is None or self.stall_recorder.active is None
        ):
            self._begin_stall_blackbox(ctx, tick)

        if self._frozen_ceiling_exceeded(now=now):
            self._emit_recovery_telemetry(
                recovery_level="engineering",
                restart_attempted=self._strong_attempts > 0,
                save_loaded=False,
                tick_before=tick,
                tick_after=tick,
                verified_progress=False,
                reason=ENGINEERING_SIMULATION_STALLED,
                frozen_s=round(now - (self._stall_since or now), 1),
                incident_class=self._incident_class,
                **{k: ctx[k] for k in ("paused", "speed", "pause_owner", "program_state")},
            )
            if self._deadline_active():
                self._raise_deadline(self._default_deadline_stage(), tick_after=tick)
            self._finish_stall_blackbox(
                tick_after=tick, recovered=False, reason=ENGINEERING_SIMULATION_STALLED
            )
            raise SimulationStalledError(incident_class=self._incident_class)

        speed_raw = ctx.get("speed")
        speed_val = int(speed_raw) if isinstance(speed_raw, int) else 0
        paused = bool(ctx.get("paused")) or speed_val == 0
        blocking_types = ctx.get("blocking_dialog_types")
        hold = paused and (
            (isinstance(blocking_types, list) and bool(blocking_types))
            or str(ctx.get("pause_owner") or "").upper() == "OPERATOR"
        )
        soft_budget = self._soft_budget_s()
        if not hold and soft_budget is not None and soft_budget < SOFT_CYCLE_COST_SECONDS:
            self._emit_recovery_telemetry(
                recovery_level="reserve_escalation",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=tick,
                verified_progress=False,
                soft_no_progress=self._soft_no_progress,
                soft_budget_s=round(soft_budget, 1),
                strong_reserve_s=STRONG_RECOVERY_RESERVE_SECONDS,
                remaining_s=round(self._remaining_global_budget_s() or 0.0, 1),
            )
            return await self._escalate_strong_or_engineering(tick)

        if self._transition_in_progress(ctx):
            wait_s = self._soft_timeout(TRANSITION_WAIT_SECONDS)
            budget = self._remaining_global_budget_s(now=self._now())
            if budget is not None:
                if budget <= 0:
                    self._raise_deadline(TRANSITION_WAIT, tick_after=tick)
                wait_s = min(wait_s, self._bounded_timeout(wait_s, stage=TRANSITION_WAIT))
            async def _transition_sleep(timeout: float) -> None:
                await asyncio.sleep(timeout)

            if self._deadline_active():
                await self._await_deadline_stage(TRANSITION_WAIT, wait_s, _transition_sleep)
            else:
                await asyncio.sleep(wait_s)
            advanced, after = await self._verify_tick_progress(
                tick, timeout=self._soft_timeout(SOFT_TICK_VERIFY_SECONDS)
            )
            self._emit_recovery_telemetry(
                recovery_level="transition_wait",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=after,
                verified_progress=advanced,
                paused=ctx.get("paused"),
                speed=ctx.get("speed"),
                pause_owner=ctx.get("pause_owner"),
                program_state=ctx.get("program_state"),
            )
            if advanced:
                self._finish_stall_blackbox(tick_after=after, recovered=True)
                self._reset_stall_tracking()
                return "recovered"
            # Fall through as stall after one bounded wait.

        if paused and isinstance(blocking_types, list) and blocking_types:
            outcome = self._hold_incident(INCIDENT_BLOCKING_DIALOG, ctx, tick)
            return await self._final_blocking_dialog_hold(
                outcome, tick, [str(item) for item in blocking_types]
            )
        if paused and str(ctx.get("pause_owner") or "").upper() == "OPERATOR":
            return self._hold_incident(INCIDENT_OPERATOR_PAUSE, ctx, tick)
        if paused and self._controller_pause_owned(ctx):
            await self._release_controller_pause(tick)
            advanced, after = await self._verify_tick_progress(
                tick, timeout=self._soft_timeout(SOFT_TICK_VERIFY_SECONDS)
            )
            self._emit_recovery_telemetry(
                recovery_level="soft_unpause",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=after,
                verified_progress=advanced,
                pause_owner=ctx.get("pause_owner"),
            )
            if advanced:
                self._finish_stall_blackbox(tick_after=after, recovered=True)
                self._reset_stall_tracking()
                return "recovered"
            self._soft_no_progress += 1
            if self.stall_recorder is not None:
                self.stall_recorder.capture_soft(self._soft_no_progress)
        elif paused and not self._controller_pause_owned(ctx):
            self._soft_no_progress += 1
            self._emit_recovery_telemetry(
                recovery_level="paused_unknown",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=tick,
                verified_progress=False,
                paused=True,
                speed=ctx.get("speed"),
                pause_owner=ctx.get("pause_owner"),
                soft_no_progress=self._soft_no_progress,
            )
            if self.stall_recorder is not None:
                self.stall_recorder.capture_soft(self._soft_no_progress)
            if self._soft_no_progress >= SOFT_NO_PROGRESS_MAX:
                return await self._escalate_strong_or_engineering(tick)
            return "paused_unknown"
        else:
            advanced, after = await self._verify_tick_progress(
                tick, timeout=self._soft_timeout(SOFT_TICK_VERIFY_SECONDS)
            )
            if advanced:
                self._emit_recovery_telemetry(
                    recovery_level="soft_verify",
                    restart_attempted=False,
                    save_loaded=False,
                    tick_before=tick,
                    tick_after=after,
                    verified_progress=True,
                )
                self._finish_stall_blackbox(tick_after=after, recovered=True)
                self._reset_stall_tracking()
                return "recovered"
            self._soft_no_progress += 1
            self._emit_recovery_telemetry(
                recovery_level="soft",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=after,
                verified_progress=False,
                soft_no_progress=self._soft_no_progress,
                paused=ctx.get("paused"),
                speed=ctx.get("speed"),
                pause_owner=ctx.get("pause_owner"),
                program_state=ctx.get("program_state"),
            )
            if self.stall_recorder is not None:
                self.stall_recorder.capture_soft(self._soft_no_progress)

        if self._soft_no_progress >= SOFT_NO_PROGRESS_MAX:
            return await self._escalate_strong_or_engineering(tick)
        return "simulation_still_stalled"

    def _hold_incident(self, incident_class: str, ctx: dict[str, object], tick: int) -> str:
        """Pause is not a simulation stall: no mutation, no soft counter, no restart.
        The T0 deadline still bounds the episode (terminal carries incident_class)."""
        self._incident_class = incident_class
        self._emit_recovery_telemetry(
            recovery_level=incident_class.lower(),
            incident_class=incident_class,
            restart_attempted=False,
            save_loaded=False,
            tick_before=tick,
            tick_after=tick,
            verified_progress=False,
            paused=True,
            speed=ctx.get("speed"),
            pause_owner=ctx.get("pause_owner"),
            blocking_dialog_types=ctx.get("blocking_dialog_types"),
        )
        recorder = self.stall_recorder
        if recorder is not None and recorder.active is not None:
            recorder.active.incident["incident_class"] = incident_class
            recorder.active.incident["blocking_dialog_types"] = ctx.get("blocking_dialog_types")
        return incident_class.lower()

    async def _final_blocking_dialog_hold(
        self, outcome: str, tick: int, held_types: list[str]
    ) -> str:
        """Read-only hold in place when the next GameLoop recover() would land past T0+180.

        Ends on tick progress (recovered), a changed blocking-window set (back to the loop so
        the dialog manager sees it), or the deadline (terminal). No mutation.
        """
        rem = self._remaining_global_budget_s()
        observer = self.observer
        if rem is None or rem > BLOCKING_DIALOG_FINAL_HOLD_SECONDS or observer is None:
            return outcome
        held = sorted(held_types)

        async def _hold(timeout: float) -> tuple[str, int]:
            end = self._now() + timeout
            latest = tick
            for _ in range(int(timeout / BLOCKING_DIALOG_HOLD_POLL_SECONDS) + 2):
                state = await observer.poll_fast(lifecycle=self._lifecycle_poll())
                latest = int(state.game_tick)
                if latest > tick:
                    return "advanced", latest
                current = sorted(
                    item.window_type or "unknown"
                    for item in blocking_dialogs(list(state.windows))
                )
                if current != held:
                    return "dialog_changed", latest
                remaining = end - self._now()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(BLOCKING_DIALOG_HOLD_POLL_SECONDS, remaining))
            return "expired", latest

        result, latest = await self._await_deadline_stage(BLOCKING_DIALOG_WAIT, rem, _hold)
        if result == "advanced":
            self._emit_recovery_telemetry(
                recovery_level="blocking_dialog_hold",
                incident_class=self._incident_class,
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=latest,
                verified_progress=True,
            )
            self._finish_stall_blackbox(tick_after=latest, recovered=True)
            self._reset_stall_tracking()
            return "recovered"
        if result == "dialog_changed":
            return outcome
        self._raise_deadline(BLOCKING_DIALOG_WAIT, tick_after=latest)
        raise AssertionError("unreachable: _raise_deadline always raises")

    async def _escalate_strong_or_engineering(self, tick: int) -> str:
        if self._strong_attempts >= STRONG_RECOVERY_MAX:
            self._emit_recovery_telemetry(
                recovery_level="engineering",
                restart_attempted=True,
                save_loaded=self._strong_attempts > 0,
                tick_before=tick,
                tick_after=tick,
                verified_progress=False,
                reason=ENGINEERING_SIMULATION_STALLED,
                soft_no_progress=self._soft_no_progress,
                strong_attempts=self._strong_attempts,
            )
            self._finish_stall_blackbox(
                tick_after=tick, recovered=False, reason=ENGINEERING_SIMULATION_STALLED
            )
            raise SimulationStalledError()
        verified = self.saves.latest_verified() if self.saves is not None else None
        if verified is None:
            self._emit_recovery_telemetry(
                recovery_level="engineering",
                restart_attempted=False,
                save_loaded=False,
                tick_before=tick,
                tick_after=tick,
                verified_progress=False,
                reason=STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE,
            )
            if self.stall_recorder is not None and self.stall_recorder.active is not None:
                self.stall_recorder.active.incident["strong_recovery"] = (
                    STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE
                )
            now = self._now()
            if self._frozen_ceiling_exceeded(now=now):
                if self._deadline_active():
                    self._raise_deadline(VERIFY_TICK, tick_after=tick)
                self._finish_stall_blackbox(
                    tick_after=tick, recovered=False, reason=ENGINEERING_SIMULATION_STALLED
                )
                raise SimulationStalledError()
            self._finish_stall_blackbox(
                tick_after=tick,
                recovered=False,
                reason=STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE,
            )
            return STRONG_RECOVERY_UNAVAILABLE_NO_VERIFIED_SAVE
        if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
            self._raise_deadline(STOP_WAIT_API, tick_after=tick)
        self._strong_attempts += 1
        self.transport.queue_health.recovery_attempted = True
        log.warning(
            "simulation still stalled tick=%s soft=%s; strong restart/load (%s/%s)",
            tick,
            self._soft_no_progress,
            self._strong_attempts,
            STRONG_RECOVERY_MAX,
        )

        async def _restart(timeout: float) -> None:
            del timeout
            await self.restart_and_load(verified)

        if self._deadline_active():
            await self._absolute_tripwire(STOP_WAIT_API, _restart(0.0))
        else:
            await self.restart_and_load(verified)

        if self._terminalized:
            raise SimulationStalledError(
                ENGINEERING_SIMULATION_STALLED,
                subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
                deadline_stage=self._deadline_stage,
            )

        after_state = (
            await self.observer.poll_fast(lifecycle=True)
            if self.observer is not None
            else None
        )
        after_tick = int(after_state.game_tick) if after_state is not None else tick

        async def _verify(timeout: float) -> tuple[bool, int]:
            return await self._verify_tick_progress(after_tick, timeout=timeout)

        if self._deadline_active():
            advanced, verified_tick = await self._await_deadline_stage(
                VERIFY_TICK, TICK_ADVANCE_SECONDS, _verify
            )
        else:
            advanced, verified_tick = await self._verify_tick_progress(
                after_tick, timeout=TICK_ADVANCE_SECONDS
            )
        if self.stall_recorder is not None:
            self.stall_recorder.capture_stage("after_strong")
        self._emit_recovery_telemetry(
            recovery_level="strong",
            restart_attempted=True,
            save_loaded=True,
            tick_before=tick,
            tick_after=verified_tick,
            verified_progress=advanced,
            soft_no_progress=self._soft_no_progress,
            strong_attempts=self._strong_attempts,
        )
        if advanced:
            self._finish_stall_blackbox(tick_after=verified_tick, recovered=True)
            self._reset_stall_tracking()
            self.transport.queue_health.reset()
            return "recovered"
        if self._deadline_active() and self._frozen_ceiling_exceeded(now=self._now()):
            self._raise_deadline(VERIFY_TICK, tick_after=verified_tick)
        self._emit_recovery_telemetry(
            recovery_level="engineering",
            restart_attempted=True,
            save_loaded=True,
            tick_before=tick,
            tick_after=verified_tick,
            verified_progress=False,
            reason=ENGINEERING_SIMULATION_STALLED,
        )
        self._finish_stall_blackbox(
            tick_after=verified_tick,
            recovered=False,
            reason=ENGINEERING_SIMULATION_STALLED,
        )
        raise SimulationStalledError()

    async def recover_queue(self) -> str:
        """Backoff, version probe, then simulation-progress recovery (never /version alone)."""
        health = self.transport.queue_health
        wait = health.remaining_backoff()
        log.info(
            "queue recovery backoff %.1fs last=%s %s mutation=%s",
            wait,
            health.last_method,
            health.last_route,
            health.last_was_mutation,
        )
        self._recovery_gate = True
        try:
            if wait > 0:
                async def _backoff(timeout: float) -> None:
                    await asyncio.sleep(timeout)

                if self._deadline_active():
                    clipped = self._bounded_timeout(wait, stage=QUEUE_BACKOFF)
                    if clipped <= 0:
                        self._raise_deadline(QUEUE_BACKOFF)
                    await self._await_deadline_stage(QUEUE_BACKOFF, wait, _backoff)
                else:
                    await asyncio.sleep(wait)

            async def _probe(timeout: float) -> TransportResult:
                return await self.transport.request(
                    "GET",
                    "/api/v1/version",
                    timeout=min(5.0, timeout) if timeout > 0 else 5.0,
                    max_read_retries=0,
                    health_probe=True,
                    lifecycle=self._lifecycle_poll(),
                )

            if self._deadline_active():
                probe = await self._await_deadline_stage(
                    QUEUE_VERSION_PROBE, 5.0, _probe
                )
            else:
                probe = await self.transport.request(
                    "GET",
                    "/api/v1/version",
                    timeout=5.0,
                    max_read_retries=0,
                    health_probe=True,
                    lifecycle=self._lifecycle_poll(),
                )
            if probe.ok:
                # API reachable ≠ simulation progress. Classify pause/transition/stall.
                return await self._handle_version_ok_simulation()
            health.recovery_attempted = True
            verified = self.saves.latest_verified()
            process_up = self.session is not None and self.launcher.process_running(self.session)
            if verified and process_up:
                async def _reload(timeout: float) -> bool:
                    del timeout
                    return await self._try_map_reload(verified)

                if self._deadline_active():
                    rem = self._remaining_global_budget_s() or 0.0
                    reloaded = await self._await_deadline_stage(
                        MAP_RELOAD,
                        max(rem, 0.01),
                        _reload,
                        mutation=True,
                        mutation_meta={
                            "action": "load_game",
                            "intent": "load_game",
                            "save_name": verified,
                            "remote_outcome": "UNKNOWN",
                        },
                    )
                else:
                    reloaded = await self._try_map_reload(verified)
                if reloaded:
                    try:
                        async def _api(timeout: float) -> None:
                            await self.wait_for_api(timeout=timeout)

                        if self._deadline_active():
                            await self._await_deadline_stage(
                                START_WAIT_API, 30.0, _api
                            )
                        else:
                            await self.wait_for_api(timeout=30.0)
                        return "reloaded"
                    except SimulationStalledError:
                        raise
                    except LifecycleError:
                        log.warning("map reload did not restore RIMAPI")
                return "failed_restart"
            if not verified:
                log.warning("queue wedged with no verified save; not restarting RimWorld")
                return "failed_no_save"
            return "failed_restart"
        finally:
            self._recovery_gate = False

    async def _try_map_reload(self, save_name: str) -> bool:
        self.transport.queue_health.allow_next_recovery_request()
        result = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="load_game",
                semantic="load_game",
                args={"body": {"file_name": save_name, "skip_mod_mismatch": True}},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"queue-reload:{save_name}",
            )
        )
        return result in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}

    async def _wait_tick_advance(self, pid: int, start_tick: int) -> int:
        if self.observer.state.paused:
            await self.executor.execute(
                intent(
                    source="lifecycle",
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": 1}},
                    created_game_tick=start_tick,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"unpause:{pid}:{start_tick}",
                )
            )
        deadline = asyncio.get_event_loop().time() + TICK_ADVANCE_SECONDS
        latest = start_tick
        while asyncio.get_event_loop().time() < deadline:
            state = await self.observer.poll_fast(lifecycle=True)
            if not state.observation.bound_to(pid):
                await asyncio.sleep(1.0)
                continue
            latest = state.game_tick
            if latest > start_tick:
                return latest
            await asyncio.sleep(1.0)
        raise LifecycleError(
            f"game tick did not advance after recovery (pid={pid} tick={latest} start={start_tick})"
        )

    def _configuration_accepted(
        self,
        before: dict[str, object],
        after: dict[str, object],
    ) -> bool:
        after_story = after.get("storyteller")
        after_diff = after.get("difficulty")
        after_seed = after.get("world_seed")
        after_tile = after.get("tile")
        return (
            _is_randy(after_story)
            and _is_adventure(after_diff)
            and bool(after_seed)
            and after_tile is not None
            and _normalize_storyteller(after_story) == _normalize_storyteller(before.get("storyteller"))
            and _normalize_difficulty(after_diff) == _normalize_difficulty(before.get("difficulty"))
            and after_seed == before.get("world_seed")
            and str(after_tile) == str(before.get("tile"))
        )

    async def run_gate1_cycle(self, *, cycle: int) -> dict[str, object]:
        """cold/attach -> colony -> verified save -> restart -> load -> continue."""
        report: dict[str, object] = {
            "cycle": cycle,
            "ok": False,
            "mechanism_ok": False,
            "configuration_accepted": False,
        }
        if self.launcher is not None and hasattr(self.launcher, "assert_unattended_executable"):
            self.launcher.assert_unattended_executable()
        await self.attach_or_cold_start()
        old_pid = rimworld_pid()
        if self.session is not None:
            self.session.pid = old_pid
        report["old_pid"] = old_pid
        state = self.observer.state
        await dismiss_blocking(self.executor, state)
        phase = self.classify_phase()
        report["phase_before"] = phase.value
        if phase != LifecyclePhase.MAP_LOADED or state.derived.living_colonists <= 0:
            await self.start_or_load_colony(self.saves.latest_verified())
            await dismiss_blocking(self.executor, self.observer.state)
        startup = await self.verify_startup()
        report["startup"] = startup
        if not startup.get("starting_population_viable"):
            report["reason"] = "startup_population"
            return report
        checkpoint_tick = self.observer.state.game_tick
        report["checkpoint_tick"] = checkpoint_tick
        self._phase(cycle, "PRE_SAVE", pid=old_pid, tick=checkpoint_tick)
        self.begin_exclusive()
        observers_resumed = False
        try:
            self._phase(cycle, "QUIESCE_OBSERVERS")
            save_name = await self.saves.save(self.executor, checkpoint_tick)
            report["save"] = save_name
            if not save_name:
                report["reason"] = "save_not_verified"
                return report
            checkpoint_path = self.saves.existing_save_path(save_name)
            if checkpoint_path is None:
                report["reason"] = "save_not_verified"
                return report
            self.observer.bind_save_config(checkpoint_path)
            fingerprint = save_file_fingerprint(checkpoint_path)
            report.update(fingerprint)
            startup = await self.verify_startup(lifecycle=True)
            report["startup"] = startup
            self._phase(cycle, "SAVE_VERIFIED", tick=checkpoint_tick)
            self._phase(cycle, "PROCESS_STOPPING", pid=old_pid)
            await self._stop_rimworld()
            if rimworld_pids():
                raise LifecycleError("old RimWorld PID still present after stop")
            self._phase(cycle, "PROCESS_EXIT_CONFIRMED", pid=old_pid)
            if self.observer is not None:
                self.observer.invalidate()
            if self.relaunch_attempts >= self.settings.max_rimworld_relaunch_attempts:
                raise LifecycleError("relaunch attempts exhausted")
            self._phase(cycle, "LAUNCHING_NEW_PROCESS")
            self.relaunch_attempts += 1
            provenance = (
                self.session.provenance if self.session else SessionProvenance.BOT_DISPOSABLE_TEST
            )
            session = self.launcher.create_session(provenance)
            self.session = session
            self.launcher.launch(session)
            new_pid = await self._wait_new_pid(session)
            report["new_pid"] = new_pid
            self._phase(cycle, "NEW_PID", pid=new_pid)
            if new_pid is None or new_pid == old_pid:
                raise LifecycleError(f"new PID {new_pid} is not distinct from old PID {old_pid}")
            self._phase(cycle, "WAITING_FOR_WINDOW")
            window = self._window_policy(session)
            report["window_focused"] = window["focused"]
            report["window_policy"] = window
            self._phase(cycle, "WAITING_FOR_API")
            await self.wait_for_api()
            version = await self.transport.request(
                "GET",
                "/api/v1/version",
                timeout=5.0,
                max_read_retries=0,
                health_probe=True,
                lifecycle=True,
            )
            if not version.ok:
                raise LifecycleError("fresh /version failed after new PID launched")
            self._phase(cycle, "API_READY")
            report["fresh_version"] = True
            await self.saves.load(save_name, self.executor)
            self.observer.bind_save_config(checkpoint_path)
            await self._wait_map_loaded()
            self._phase(cycle, "SAVE_LOADED")
            after = await self.verify_startup(
                lifecycle=True,
                required_pid=new_pid,
                min_tick=checkpoint_tick,
            )
            report["after_restart"] = after
            if after.get("stale_observation"):
                report["reason"] = "stale_post_restart_observation"
                return report
            if not after.get("fresh") or not after.get("pid_bound"):
                report["reason"] = "stale_post_restart_observation"
                return report
            if not after.get("starting_population_viable"):
                report["reason"] = "load_population"
                return report
            raw_tick = after.get("observation_tick")
            fresh_tick = raw_tick if isinstance(raw_tick, int) else 0
            if fresh_tick < checkpoint_tick:
                report["reason"] = "fresh_tick_before_checkpoint"
                return report
            self._phase(cycle, "FRESH_STATE_VERIFIED", tick=fresh_tick)
            continued_tick = await self._wait_tick_advance(new_pid, fresh_tick)
            report["continue_tick"] = continued_tick
            self._phase(cycle, "TICK_ADVANCE_VERIFIED", tick=continued_tick)
            mechanism_ok = (
                bool(save_name)
                and old_pid is not None
                and new_pid != old_pid
                and bool(report.get("fresh_version"))
                and bool(after.get("player_map"))
                and bool(after.get("starting_population_viable"))
                and continued_tick > fresh_tick
            )
            report["mechanism_ok"] = mechanism_ok
            report["configuration_accepted"] = self._configuration_accepted(startup, after)
            report["ok"] = mechanism_ok
            if not mechanism_ok:
                report["reason"] = "mechanism_incomplete"
                return report
            self._phase(cycle, "PASS")
            return report
        finally:
            self.end_exclusive()
            observers_resumed = self.observer is None or not self.observer.paused
            report["observers_resumed"] = observers_resumed
            if self.executor is not None and self.observer is not None:
                await dismiss_blocking(self.executor, self.observer.state)
