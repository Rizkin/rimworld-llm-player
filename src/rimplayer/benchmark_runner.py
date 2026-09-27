from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Any

from rimplayer.benchmark import (
    SUCCESS_CRITERIA,
    TILE_SELECTION_RULES,
    BenchmarkLock,
    BenchmarkResult,
    current_code_commit,
    load_lock,
    load_progress,
    lock_path,
    write_lock,
    write_progress,
    write_series_registration,
)
from rimplayer.classify import DiagnosticSignals, classify_run
from rimplayer.config import AiMode, Settings, get_settings
from rimplayer.council.status import publish_council_status, register_council_store
from rimplayer.day0_start import TICKS_PER_DAY, Day0StartRunner
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError, SimulationStalledError
from rimplayer.logging import get_logger
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import (
    ActionResult,
    EngineeringFailure,
    FoodBand,
    GameplayOutcome,
    RunStatus,
)
from rimplayer.observer import Observer
from rimplayer.pause_coordinator import PauseCoordinator
from rimplayer.saves import SaveManager
from rimplayer.terminal import stall_run_outcome
from rimplayer.tile_select import RANDOM_CLIMATES, pick_benchmark_assignments
from rimplayer.watchdog import Watchdog

log = get_logger(__name__)

ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
}

LOAD_CANDIDATES = (
    "rimplayer_gate9a_temperate",
    "rimplayer_gate8_regression",
    "rimplayer_gate7c_hybrid",
    "rimplayer_gate5_temperate",
    "rimplayer_A",
)

BENCHMARK_DAYS = 15
GATE9B_N = 12
GATE9C_MIN_N = 30
# Series 1+2 aborted; Series 3 immutable parent; Series 4 = overnight closeout.
GATE9B_SERIES = 4
GATE9B_PARENT_SERIES = 3

# Legacy Series-3 lock provenance. Do not use for runtime architecture selection.
_LEGACY_LOCK_AI_MODE = AiMode.NONE.value


class BenchmarkRunner:
    """Gate 9B/9C: pre-registered unattended runs. Every attempt counts. No rerolls."""

    def __init__(
        self,
        observer: Observer,
        lifecycle: Lifecycle,
        executor: ActionExecutor,
        saves: SaveManager,
        ledger: Ledger,
        analyst: MapAnalyst,
        settings: Settings | None = None,
        watchdog: Watchdog | None = None,
    ) -> None:
        self.observer = observer
        self.lifecycle = lifecycle
        self.executor = executor
        self.saves = saves
        self.ledger = ledger
        self.analyst = analyst
        self.settings = settings or get_settings()
        self.watchdog = watchdog
        self.day0 = Day0StartRunner(
            observer, lifecycle, executor, saves, ledger, analyst, self.settings
        )

    async def run(
        self,
        *,
        runs: int,
        random_tiles: bool = True,
        rng_seed: int | None = None,
        days: int = BENCHMARK_DAYS,
        ticks_per_day: int = TICKS_PER_DAY,
        play_speed: int = 3,
        poll_seconds: float = 2.0,
        register_only: bool = False,
    ) -> dict[str, Any]:
        del ticks_per_day, poll_seconds  # lifetime owned by production GameLoop
        runtime_ai = self.settings.ai_mode
        if runtime_ai == AiMode.NONE:
            return {
                "suite": "benchmark",
                "ok": False,
                "reason": "production_ai_mode_is_none",
                "ai_mode": runtime_ai.value,
                "runtime_strategy_system": "GUARDIAN_COUNCIL",
                "legacy_lock_architecture_override_ignored": True,
                "n": max(1, runs),
            }
        report: dict[str, Any] = {
            "suite": "benchmark",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": runtime_ai.value,
            "runtime_ai_mode": runtime_ai.value,
            "runtime_strategy_system": "GUARDIAN_COUNCIL",
            "legacy_lock_architecture_override_ignored": True,
            "uses_production_gameloop": True,
            "long_running_loop_expected": True,
            "benchmark_horizon_days": days,
            "benchmark_termination_owner": "GameLoop.max_days",
            "day0_setup_preserved": True,
            "per_run_cleanup_present": True,
            "god_mode": False,
            "locked": False,
            "register_only": register_only,
            "n": max(1, runs),
        }
        started = time.time()
        seed_used = int(rng_seed if rng_seed is not None else random.SystemRandom().randrange(1, 2**31))
        rng = random.Random(seed_used)
        report["rng_seed"] = seed_used
        # Never force AiMode.NONE. Gate 9B consumes ordinary production Settings.
        self.day0.autopilot = False
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0, lifecycle=False, raise_on_timeout=False
            )
            if not playable:
                loaded = await self._load_world()
                if loaded is None:
                    report["reason"] = "no_playable_colony"
                    return report
                report["grid_save"] = loaded
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            await self.observer.poll_fast()
            await self.observer.poll_config()
            world_seed = self.observer.state.world_seed
            if not world_seed:
                report["reason"] = "missing_world_seed"
                return report
            report["world_seed"] = world_seed
            grid = await self.observer.transport.request("GET", "/api/v1/world/grid")
            payload = grid.envelope.data if grid.envelope else None
            n = max(1, runs)
            assignments, resumed_lock = self._locked_or_new_assignments(
                payload, rng, n, random_tiles=random_tiles, world_seed=world_seed, seed_used=seed_used
            )
            if len(assignments) < n:
                report["reason"] = f"missing_tiles:need_{n}_got_{len(assignments)}"
                return report
            report["locked"] = True
            report["assignments"] = assignments
            if resumed_lock is not None:
                lock = resumed_lock
                report["lock_path"] = str(lock_path(self.settings, series=GATE9B_SERIES if n == GATE9B_N else None))
                report["lock_resumed"] = True
                report["lock_rewritten"] = False
                report["lock_ai_mode"] = lock.ai_mode
                report["effective_series"] = GATE9B_SERIES if n == GATE9B_N else None
                report["parent_series"] = GATE9B_PARENT_SERIES if n == GATE9B_N else None
            else:
                lock = self._lock_from_report(report, n=n, random_tiles=random_tiles)
                written_lock = write_lock(
                    lock,
                    self.settings,
                    series=GATE9B_SERIES if n == GATE9B_N else None,
                )
                report["lock_path"] = str(written_lock)
                report["lock_resumed"] = False
                report["lock_rewritten"] = True
                report["lock_ai_mode"] = lock.ai_mode
                report["effective_series"] = GATE9B_SERIES if n == GATE9B_N else None
                report["parent_series"] = GATE9B_PARENT_SERIES if n == GATE9B_N else None
            series_meta = self._register_series_metadata(
                report, lock=lock, n=n, resumed=resumed_lock is not None
            )
            report["series"] = series_meta.get("series")
            report["series_path"] = series_meta.get("series_path")
            result = BenchmarkResult(lock=lock)
            if register_only:
                snapshot = self._snapshot(report, result, lock)
                snapshot["ok"] = True
                snapshot["register_only"] = True
                snapshot["reason"] = "registered_not_started"
                snapshot["elapsed_s"] = round(time.time() - started, 3)
                write_progress(
                    snapshot,
                    self.settings,
                    series=GATE9B_SERIES if n == GATE9B_N else None,
                )
                return snapshot
            completed = self._restore_progress(result, assignments, n=n)
            for item in assignments[completed:]:
                if not await self._ensure_game_alive(result):
                    # Stop instead of spending locked attempts on a dead game.
                    snapshot = self._snapshot(report, result, lock)
                    snapshot["reason"] = "rimworld_unrecoverable"
                    snapshot["elapsed_s"] = round(time.time() - started, 3)
                    write_progress(
                        snapshot,
                        self.settings,
                        series=GATE9B_SERIES if n == GATE9B_N else None,
                    )
                    return snapshot
                # Mark the attempt before it runs. If RimWorld or the controller dies
                # mid-run, resume counts it as a failure instead of rerolling it.
                in_flight = self._snapshot(report, result, lock)
                in_flight["in_flight"] = {
                    "index": int(item["index"]),
                    "climate": item.get("climate"),
                    "tile_id": item.get("tile_id"),
                }
                write_progress(
                    in_flight,
                    self.settings,
                    series=GATE9B_SERIES if n == GATE9B_N else None,
                )
                row = await self._attempt(item, world_seed, days, play_speed)
                result.runs.append(row)
                self._record_row(result, row)
                snapshot = self._snapshot(report, result, lock)
                write_progress(
                    snapshot,
                    self.settings,
                    series=GATE9B_SERIES if n == GATE9B_N else None,
                )
                log.info(
                    "benchmark run %s/%s outcome=%s tile=%s run_id=%s",
                    result.attempts,
                    n,
                    row.get("outcome"),
                    item.get("tile_id"),
                    row.get("run_id"),
                )
            snapshot = self._snapshot(report, result, lock)
            snapshot["ok"] = (
                result.attempts == n
                and not self.observer._sse_connected
                and snapshot.get("god_mode") is False
            )
            if not snapshot["ok"] and snapshot.get("reason") is None:
                snapshot["reason"] = "benchmark_incomplete"
            snapshot["elapsed_s"] = round(time.time() - started, 3)
            write_progress(
                snapshot,
                self.settings,
                series=GATE9B_SERIES if n == GATE9B_N else None,
            )
            return snapshot
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            report["elapsed_s"] = round(time.time() - started, 3)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)
            report["sse_connected"] = self.observer._sse_connected

    def _register_series_metadata(
        self,
        report: dict[str, Any],
        *,
        lock: BenchmarkLock,
        n: int,
        resumed: bool,
    ) -> dict[str, Any]:
        from datetime import UTC, datetime

        series = GATE9B_SERIES if n == GATE9B_N else None
        gate = "9B" if n == GATE9B_N else ("9C" if n >= GATE9C_MIN_N else "unknown")
        assignments = report.get("assignments") or []
        if series is not None and resumed:
            existing_path = (
                Path(self.settings.artifacts_dir) / "runs" / f"series{series}" / "SERIES.json"
            )
            if existing_path.is_file():
                import json

                try:
                    existing_series = json.loads(existing_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    existing_series = None
                if isinstance(existing_series, dict) and existing_series.get("n") == n:
                    reused: dict[str, Any] = dict(existing_series)
                    reused["series_path"] = str(existing_path)
                    reused["lock_resumed"] = True
                    reused["series_rewritten"] = False
                    return reused
        payload: dict[str, Any] = {
            "status": "REGISTERED",
            "series": series,
            "gate": gate,
            "registered_at": datetime.now(UTC).isoformat(),
            "n": n,
            "days_per_run": BENCHMARK_DAYS,
            "no_rerolls": True,
            "every_attempt_counted": True,
            "climate_resource_stratified": True,
            "controller_defects_separated": True,
            "rng_seed": report.get("rng_seed"),
            "world_seed": report.get("world_seed"),
            # Provenance only when registering a brand-new series. Runtime ignores this.
            "ai_mode": lock.ai_mode,
            "runtime_ai_mode": self.settings.ai_mode.value,
            "runtime_strategy_system": "GUARDIAN_COUNCIL",
            "legacy_lock_architecture_override_ignored": True,
            "code_commit": lock.code_commit,
            "lock_path": str(lock_path(self.settings)),
            "readiness_artifact": "artifacts/qualification/20260922T224448Z/GATE9B_READINESS.json",
            "ready_for_gate_9b": True,
            "prior_series": {
                "series1": "artifacts/runs/series1_aborted",
                "series2": "artifacts/runs/series2_aborted",
            },
            "assignments": assignments,
            "first_tiles": [
                {
                    "index": item.get("index"),
                    "climate": item.get("climate"),
                    "tile_id": item.get("tile_id"),
                }
                for item in assignments[:4]
                if isinstance(item, dict)
            ],
            "start_command": (
                f"python -m rimplayer benchmark --runs {n} --random-tiles"
            ),
            "runs_started": False,
            "series_rewritten": True,
        }
        if series is None:
            # Gate 9C has no fixed series folder convention yet; keep metadata on the lock only.
            report["series_metadata"] = payload
            return payload
        path = write_series_registration(payload, series=series, settings=self.settings)
        payload["series_path"] = str(path)
        return payload

    def _locked_or_new_assignments(
        self,
        grid: object,
        rng: random.Random,
        n: int,
        *,
        random_tiles: bool,
        world_seed: str,
        seed_used: int,
    ) -> tuple[list[dict[str, Any]], BenchmarkLock | None]:
        del world_seed, seed_used
        series = GATE9B_SERIES if n == GATE9B_N else None
        existing = load_lock(self.settings, series=series)
        if existing is not None:
            previous = existing.get("configuration") or {}
            locked = previous.get("assignments")
            lock_ai = str(existing.get("ai_mode") or "")
            # Series-4 (hybrid) resume OR legacy Series-3 (none) provenance resume.
            resumable = (
                isinstance(locked, list)
                and len(locked) == n
                and existing.get("n") == n
                and (
                    (series == GATE9B_SERIES and lock_ai == self.settings.ai_mode.value)
                    or (series == GATE9B_SERIES and lock_ai == "hybrid")
                    or (series == GATE9B_SERIES and lock_ai == _LEGACY_LOCK_AI_MODE)
                    or (series is None and lock_ai == _LEGACY_LOCK_AI_MODE)
                )
            )
            if resumable:
                log.info(
                    "resuming pre-registered benchmark lock n=%s series=%s ai_mode=%s",
                    n,
                    series,
                    lock_ai,
                )
                resumed = BenchmarkLock(
                    code_commit=str(existing.get("code_commit") or current_code_commit()),
                    configuration=dict(previous) if isinstance(previous, dict) else {},
                    ai_mode=str(existing.get("ai_mode") or self.settings.ai_mode.value),
                    needle_version=(
                        None
                        if existing.get("needle_version") is None
                        else str(existing.get("needle_version"))
                    ),
                    needle_weights=(
                        None
                        if existing.get("needle_weights") is None
                        else str(existing.get("needle_weights"))
                    ),
                    cloud_model=(
                        None
                        if existing.get("cloud_model") is None
                        else str(existing.get("cloud_model"))
                    ),
                    storyteller=str(existing.get("storyteller") or self.settings.storyteller),
                    difficulty=str(
                        existing.get("difficulty") or self.settings.difficulty_def_name or "Medium"
                    ),
                    tile_selection_rules=str(
                        existing.get("tile_selection_rules") or TILE_SELECTION_RULES
                    ),
                    success_criteria=(
                        dict(existing["success_criteria"])
                        if isinstance(existing.get("success_criteria"), dict)
                        else dict(SUCCESS_CRITERIA)
                    ),
                    n=n,
                )
                return [item for item in locked if isinstance(item, dict)], resumed
        if not random_tiles:
            return [], None
        return pick_benchmark_assignments(grid, rng, n), None

    def _lock_from_report(self, report: dict[str, Any], *, n: int, random_tiles: bool) -> BenchmarkLock:
        # New locks record production ai_mode. Series-3 resume never reaches here.
        return BenchmarkLock(
            code_commit=current_code_commit(),
            configuration={
                "ai_mode": self.settings.ai_mode.value,
                "days": BENCHMARK_DAYS,
                "play_speed": 3,
                "sse": False,
                "god_mode": False,
                "rng_seed": report.get("rng_seed"),
                "world_seed": report.get("world_seed"),
                "random_tiles": random_tiles,
                "climates": list(RANDOM_CLIMATES),
                "assignments": report.get("assignments") or [],
            },
            ai_mode=self.settings.ai_mode.value,
            needle_version=str(self.settings.needle_generation),
            needle_weights=self.settings.needle_weights or "heuristic-runtime",
            cloud_model=self.settings.openrouter_model or None,
            storyteller=self.settings.storyteller,
            difficulty=self.settings.difficulty_def_name or "Medium",
            tile_selection_rules=TILE_SELECTION_RULES,
            success_criteria=dict(SUCCESS_CRITERIA),
            n=n,
        )

    def _restore_progress(
        self,
        result: BenchmarkResult,
        assignments: list[dict[str, Any]],
        *,
        n: int | None = None,
    ) -> int:
        series = GATE9B_SERIES if n == GATE9B_N else None
        previous = load_progress(self.settings, series=series)
        if not previous:
            return 0
        rows = previous.get("runs")
        if not isinstance(rows, list):
            return 0
        restored = 0
        for row, expected in zip(rows, assignments, strict=False):
            if not isinstance(row, dict):
                break
            if str(row.get("tile_id")) != str(expected.get("tile_id")):
                break
            result.runs.append(row)
            self._record_row(result, row)
            restored += 1
        pending = previous.get("in_flight")
        if isinstance(pending, dict) and int(pending.get("index", -1)) == restored:
            interrupted = self._interrupted_row(pending)
            result.runs.append(interrupted)
            self._record_row(result, interrupted)
            restored += 1
            log.info(
                "attempt %s was interrupted before it finished; counted as %s",
                pending.get("index"),
                interrupted["failure"],
            )
        if restored:
            log.info("resumed %s completed benchmark attempts; no rerolls", restored)
        return restored

    async def _ensure_game_alive(self, result: BenchmarkResult) -> bool:
        """Cold start once if RimWorld died. Bounded: one recovery per attempt."""
        if rimworld_pid() is not None:
            return True
        log.info("RimWorld is not running; cold starting before the next attempt")
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
        except (LifecycleError, TimeoutError) as exc:
            log.warning("could not recover RimWorld: %s", exc)
            return False
        if rimworld_pid() is None:
            return False
        result.restarts += 1
        return True

    def _interrupted_row(self, pending: dict[str, Any]) -> dict[str, Any]:
        """An attempt that started but never reported. Counted, never rerolled."""
        return {
            "ok": False,
            "index": int(pending.get("index", 0)),
            "climate": pending.get("climate"),
            "tile_id": pending.get("tile_id"),
            "reason": "interrupted_before_completion",
            "outcome": EngineeringFailure.OTHER_CLASSIFIED.value,
            "classified_outcome": RunStatus.IN_PROGRESS.value,
            "failure": EngineeringFailure.OTHER_CLASSIFIED.value,
            "ended": True,
            "unclassified": False,
            "day": 0,
            "population": 0,
            "food_days": 0.0,
        }

    def _require_watchdog(self) -> Watchdog:
        if self.watchdog is None:
            raise RuntimeError("BenchmarkRunner requires Watchdog for production GameLoop")
        return self.watchdog

    async def _cleanup_attempt(self, *, timeline_id: str | None, loop: GameLoop | None) -> None:
        """Drop shared controller state before the next of 12 attempts."""
        if timeline_id:
            self.ledger.invalidate_future_state(timeline_id)
        self.executor.arbiter.reset_volatile()
        self.executor.mutation_attempts = 0
        context = getattr(self.executor, "context", None)
        if context is not None:
            context.run_id = None
            context.timeline_id = None
            if hasattr(context, "pause_coordinator"):
                context.pause_coordinator = PauseCoordinator()
        self.observer.run_id = None
        self.observer.timeline_id = None
        self.saves.run_id = None
        self.saves.timeline_id = None
        publish_council_status(
            {
                "enabled_setting": bool(self.settings.council_enabled),
                "status_label": "INACTIVE",
                "coverage": [],
                "top_risk": None,
                "top_candidate": None,
                "arbiter": {"conflicts": None, "tiers": None},
                "directive_id": None,
                "amendment_id": None,
                "run_id": None,
            }
        )
        register_council_store(None)
        if loop is not None:
            # Drop attempt-local Council / Needle / combat handles. Next attempt
            # constructs a fresh GameLoop (new run_id, timeline, Council, Needle).
            loop._council = None
            loop.run_id = None
            if loop.combat is not None:
                loop.combat.reset()
        from rimplayer.dashboard.broadcaster import broadcaster

        broadcaster.ledger = None
        broadcaster.run_id = None
        broadcaster.timeline_id = None

    async def _attempt(
        self,
        item: dict[str, Any],
        world_seed: str,
        days: int,
        play_speed: int,
    ) -> dict[str, Any]:
        index = int(item["index"])
        climate = str(item["climate"])
        tile_id = str(item["tile_id"])
        save_name = f"rimplayer_gate9b_{index:02d}"
        self.day0.autopilot = False
        timeline_id: str | None = None
        loop: GameLoop | None = None
        row: dict[str, Any] = {
            "ok": False,
            "index": index,
            "climate": climate,
            "tile_id": tile_id,
            "uses_production_gameloop": True,
            "long_running_loop_expected": True,
            "day0_setup_preserved": True,
            "benchmark_horizon_days": days,
            "benchmark_termination_owner": "GameLoop.max_days",
        }
        try:
            prepared = await self.day0.prepare_climate_colony(
                climate=climate,
                tile={
                    "id": tile_id,
                    "biome": item.get("biome"),
                    "temperature": item.get("temperature"),
                    "rainfall": item.get("rainfall"),
                    "hilliness": item.get("hilliness"),
                },
                world_seed=world_seed,
                play_speed=play_speed,
                start_new=True,
                speed_source="gate9b",
            )
            row.update({k: v for k, v in prepared.items() if k not in {"ok"}})
            row["prepared_ok"] = bool(prepared.get("ok"))
            if not prepared.get("ok"):
                row["reason"] = prepared.get("reason") or "prepare_failed"
                return row

            loop = GameLoop(
                self.observer,
                self.executor,
                self.lifecycle,
                self.saves,
                self.ledger,
                self._require_watchdog(),
                self.analyst,
                self.settings,
            )
            payload = await loop.run(max_days=days)
            timeline_id = str(payload.get("timeline_id") or "") or None
            run_id = str(payload.get("run_id") or "") or None
            row["run_id"] = run_id
            row["timeline_id"] = timeline_id
            council_stats: dict[str, Any] | None = None
            if loop._council is not None and getattr(loop._council, "stats", None) is not None:
                stats = loop._council.stats
                council_stats = dict(getattr(stats, "__dict__", {}) or {})
            row["loop_payload"] = {
                "day": payload.get("day"),
                "start_day": payload.get("start_day"),
                "max_days": payload.get("max_days"),
                "population": payload.get("population"),
                "food_days": payload.get("food_days"),
                "council": council_stats,
                "needle_schedule": payload.get("needle_schedule"),
                "grand_strategy": payload.get("grand_strategy"),
                "strategic_epochs": payload.get("strategic_epochs"),
            }
            row["council_constructed"] = loop._council is not None
            row["grand_constructed"] = payload.get("grand_strategy") is not None
            row["commander_constructed"] = payload.get("strategic_epochs") is not None
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, save_name
            )
            row["save_name"] = saved
            derived = self.observer.state.derived
            alive = {
                "hostiles": derived.hostile_presence,
                "bleeding": derived.bleeding_count,
                "food_band": derived.food_band.value,
                "starving": derived.starving_colonists,
                "temperature_emergency": derived.temperature_emergency,
            }
            row["last_alive"] = alive
            signals = DiagnosticSignals(
                lifecycle_block=False,
                rimworld_dead=rimworld_pid() is None,
                api_wedged=False,
                last_hostiles=bool(alive.get("hostiles")),
                last_bleeding=bool(alive.get("bleeding")),
                last_food_critical=str(alive.get("food_band")) == FoodBand.CRITICAL.value,
                last_starving=int(alive.get("starving") or 0) > 0,
                last_temp_emergency=bool(alive.get("temperature_emergency")),
            )
            day = int(payload.get("day") or self.observer.state.day)
            classified = classify_run(self.observer.state, days=day, signals=signals)
            row["outcome"] = classified.label
            row["classified_outcome"] = classified.outcome
            row["failure"] = classified.failure
            row["ended"] = classified.ended
            row["unclassified"] = classified.unclassified()
            row["day"] = day
            row["population"] = int(derived.living_colonists)
            row["food_days"] = float(derived.food_days)
            row["sse_connected"] = self.observer._sse_connected
            row["pid"] = rimworld_pid()
            row["ok"] = bool(
                classified.ended
                and classified.outcome
                in {
                    GameplayOutcome.HEALTHY_COLONY_PASS.value,
                    GameplayOutcome.SURVIVAL_PASS.value,
                    GameplayOutcome.COLONY_WIPE.value,
                }
            )
            row["requested_seed"] = world_seed
            row["match"] = item.get("match")
            research = self.observer.state.research or {}
            progress = research.get("progress") or research.get("current") or research.get("project")
            if progress:
                row["research"] = str(progress)
            return row
        except Exception as exc:  # noqa: BLE001 — count the attempt; never reroll
            row["reason"] = f"{type(exc).__name__}: {exc}"[:500]
            if isinstance(exc, SimulationStalledError):
                # Tick-progress stall only; harness status ENGINEERING (not IN_PROGRESS).
                row["outcome"] = RunStatus.ENGINEERING.value
                row["classified_outcome"] = RunStatus.ENGINEERING.value
                row["failure"] = (
                    EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value
                    if exc.incident_class is None
                    else stall_run_outcome(exc)
                )
                row["subreason"] = exc.subreason
                row["deadline_stage"] = exc.deadline_stage
                row["incident_class"] = exc.incident_class
            else:
                row["outcome"] = EngineeringFailure.OTHER_CLASSIFIED.value
                row["classified_outcome"] = RunStatus.IN_PROGRESS.value
                row["failure"] = EngineeringFailure.OTHER_CLASSIFIED.value
            row["ended"] = True
            row["unclassified"] = False
            row["day"] = int(self.observer.state.day)
            row["population"] = int(self.observer.state.derived.living_colonists)
            row["food_days"] = float(self.observer.state.derived.food_days)
            return row
        finally:
            await self._cleanup_attempt(timeline_id=timeline_id, loop=loop)

    def _record_row(self, result: BenchmarkResult, row: dict[str, Any]) -> None:
        outcome = str(row.get("classified_outcome") or row.get("outcome") or "")
        if row.get("reason") in {"start_game_failed", "start_game_dialog"}:
            outcome = str(row.get("failure") or outcome)
        if row.get("ended") and outcome in {
            GameplayOutcome.HEALTHY_COLONY_PASS.value,
            GameplayOutcome.SURVIVAL_PASS.value,
            GameplayOutcome.COLONY_WIPE.value,
        }:
            result.record(
                outcome,
                int(row.get("population") or 0),
                float(row.get("food_days") or 0.0),
            )
        else:
            result.record(
                str(row.get("failure") or outcome or "IN_PROGRESS"),
                int(row.get("population") or 0),
                float(row.get("food_days") or 0.0),
            )
        if row.get("reason") in {"start_game_failed", "start_game_dialog", "tick_stalled"}:
            result.api_failures += 1
        research = row.get("research")
        if isinstance(research, str) and research and research not in result.research:
            result.research.append(research)

    def _snapshot(
        self, report: dict[str, Any], result: BenchmarkResult, lock: BenchmarkLock
    ) -> dict[str, Any]:
        payload = dict(report)
        payload["lock"] = {
            "code_commit": lock.code_commit,
            "ai_mode": lock.ai_mode,
            "needle_version": lock.needle_version,
            "needle_weights": lock.needle_weights,
            "cloud_model": lock.cloud_model,
            "storyteller": lock.storyteller,
            "difficulty": lock.difficulty,
            "tile_selection_rules": lock.tile_selection_rules,
            "success_criteria": lock.success_criteria,
            "n": lock.n,
        }
        payload["lock_ai_mode"] = lock.ai_mode
        payload["runtime_ai_mode"] = self.settings.ai_mode.value
        payload["runtime_strategy_system"] = "GUARDIAN_COUNCIL"
        payload["legacy_lock_architecture_override_ignored"] = True
        payload["runs"] = result.runs
        payload.update(result.summary())
        payload["sse_connected"] = self.observer._sse_connected
        return payload

    async def _load_world(self) -> str | None:
        for name in LOAD_CANDIDATES:
            if self.saves.existing_save_path(name) is None:
                continue
            loaded = await self.saves.load(name, self.executor)
            if loaded in ACCEPTED:
                await self.lifecycle._wait_map_loaded()
                playable = await self.observer.wait_until_playable(
                    timeout=30.0, lifecycle=False, raise_on_timeout=False
                )
                if playable:
                    return name
        return None
