from __future__ import annotations

import random
import time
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
from rimplayer.day0_start import TICKS_PER_DAY, Day0StartRunner
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import (
    ActionResult,
    EngineeringFailure,
    FoodBand,
    GameplayOutcome,
    RunStatus,
)
from rimplayer.observer import Observer
from rimplayer.saves import SaveManager
from rimplayer.tile_select import RANDOM_CLIMATES, pick_benchmark_assignments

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
# Series 1+2 aborted; next Gate 9B registration is series 3.
GATE9B_SERIES = 3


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
    ) -> None:
        self.observer = observer
        self.lifecycle = lifecycle
        self.executor = executor
        self.saves = saves
        self.ledger = ledger
        self.analyst = analyst
        self.settings = settings or get_settings()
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
        report: dict[str, Any] = {
            "suite": "benchmark",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.NONE.value,
            "god_mode": False,
            "locked": False,
            "register_only": register_only,
            "n": max(1, runs),
        }
        started = time.time()
        seed_used = int(rng_seed if rng_seed is not None else random.SystemRandom().randrange(1, 2**31))
        rng = random.Random(seed_used)
        report["rng_seed"] = seed_used
        self.settings.ai_mode = AiMode.NONE
        self.day0.autopilot = True
        run_id = self.ledger.start_run(ai_mode=AiMode.NONE.value, extra={"suite": "benchmark", "n": runs})
        report["run_id"] = run_id
        self.day0.run_id = run_id
        context = getattr(self.executor, "context", None)
        if context is not None:
            context.run_id = run_id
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
            assignments = self._locked_or_new_assignments(
                payload, rng, n, random_tiles=random_tiles, world_seed=world_seed, seed_used=seed_used
            )
            if len(assignments) < n:
                report["reason"] = f"missing_tiles:need_{n}_got_{len(assignments)}"
                return report
            report["locked"] = True
            report["assignments"] = assignments
            lock = self._lock_from_report(report, n=n, random_tiles=random_tiles)
            written_lock = write_lock(lock, self.settings)
            report["lock_path"] = str(written_lock)
            series_meta = self._register_series_metadata(report, lock=lock, n=n)
            report["series"] = series_meta.get("series")
            report["series_path"] = series_meta.get("series_path")
            result = BenchmarkResult(lock=lock)
            if register_only:
                snapshot = self._snapshot(report, result, lock)
                snapshot["ok"] = True
                snapshot["register_only"] = True
                snapshot["reason"] = "registered_not_started"
                snapshot["elapsed_s"] = round(time.time() - started, 3)
                write_progress(snapshot, self.settings)
                return snapshot
            completed = self._restore_progress(result, assignments)
            for item in assignments[completed:]:
                if not await self._ensure_game_alive(result):
                    # Stop instead of spending locked attempts on a dead game.
                    snapshot = self._snapshot(report, result, lock)
                    snapshot["reason"] = "rimworld_unrecoverable"
                    snapshot["elapsed_s"] = round(time.time() - started, 3)
                    write_progress(snapshot, self.settings)
                    return snapshot
                # Mark the attempt before it runs. If RimWorld or the controller dies
                # mid-run, resume counts it as a failure instead of rerolling it.
                in_flight = self._snapshot(report, result, lock)
                in_flight["in_flight"] = {
                    "index": int(item["index"]),
                    "climate": item.get("climate"),
                    "tile_id": item.get("tile_id"),
                }
                write_progress(in_flight, self.settings)
                row = await self._attempt(item, world_seed, days, ticks_per_day, play_speed, poll_seconds)
                result.runs.append(row)
                self._record_row(result, row)
                snapshot = self._snapshot(report, result, lock)
                write_progress(snapshot, self.settings)
                log.info(
                    "benchmark run %s/%s outcome=%s tile=%s",
                    result.attempts,
                    n,
                    row.get("outcome"),
                    item.get("tile_id"),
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
            write_progress(snapshot, self.settings)
            return snapshot
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            report["elapsed_s"] = round(time.time() - started, 3)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)
            report["sse_connected"] = self.observer._sse_connected

    def _register_series_metadata(
        self, report: dict[str, Any], *, lock: BenchmarkLock, n: int
    ) -> dict[str, Any]:
        from datetime import UTC, datetime

        series = GATE9B_SERIES if n == GATE9B_N else None
        gate = "9B" if n == GATE9B_N else ("9C" if n >= GATE9C_MIN_N else "unknown")
        assignments = report.get("assignments") or []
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
            "ai_mode": AiMode.NONE.value,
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
    ) -> list[dict[str, Any]]:
        existing = load_lock(self.settings)
        if existing is not None:
            previous = existing.get("configuration") or {}
            locked = previous.get("assignments")
            if (
                isinstance(locked, list)
                and len(locked) == n
                and existing.get("n") == n
                and existing.get("ai_mode") == AiMode.NONE.value
            ):
                log.info("resuming pre-registered benchmark lock n=%s", n)
                return [item for item in locked if isinstance(item, dict)]
        if not random_tiles:
            return []
        return pick_benchmark_assignments(grid, rng, n)

    def _lock_from_report(self, report: dict[str, Any], *, n: int, random_tiles: bool) -> BenchmarkLock:
        return BenchmarkLock(
            code_commit=current_code_commit(),
            configuration={
                "ai_mode": AiMode.NONE.value,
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
            ai_mode=AiMode.NONE.value,
            needle_version=str(self.settings.needle_generation),
            needle_weights=self.settings.needle_weights or "heuristic-runtime",
            cloud_model=self.settings.openai_model or None,
            storyteller=self.settings.storyteller,
            difficulty=self.settings.difficulty_def_name or "Medium",
            tile_selection_rules=TILE_SELECTION_RULES,
            success_criteria=dict(SUCCESS_CRITERIA),
            n=n,
        )

    def _restore_progress(
        self, result: BenchmarkResult, assignments: list[dict[str, Any]]
    ) -> int:
        previous = load_progress(self.settings)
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

    async def _attempt(
        self,
        item: dict[str, Any],
        world_seed: str,
        days: int,
        ticks_per_day: int,
        play_speed: int,
        poll_seconds: float,
    ) -> dict[str, Any]:
        index = int(item["index"])
        climate = str(item["climate"])
        tile_id = str(item["tile_id"])
        save_name = f"rimplayer_gate9b_{index:02d}"
        self.day0.autopilot = True
        if self.day0.combat is None:
            from rimplayer.combat import CombatDirector

            self.day0.combat = CombatDirector(self.analyst)
        row = await self.day0._run_climate(
            climate=climate,
            tile={
                "id": tile_id,
                "biome": item.get("biome"),
                "temperature": item.get("temperature"),
                "rainfall": item.get("rainfall"),
                "hilliness": item.get("hilliness"),
            },
            world_seed=world_seed,
            days=days,
            poll_seconds=poll_seconds,
            ticks_per_day=ticks_per_day,
            play_speed=play_speed,
            start_new=True,
            save_name=save_name,
        )
        row["index"] = index
        row["requested_seed"] = world_seed
        row["tile_id"] = tile_id
        row["match"] = item.get("match")
        derived = self.observer.state.derived
        alive = row.get("last_alive")
        if not isinstance(alive, dict):
            alive = {}
        signals = DiagnosticSignals(
            lifecycle_block=row.get("reason") in {"start_game_failed", "start_game_dialog", "wall_timeout"},
            rimworld_dead=row.get("reason") in {"stale_pid", "stale_pid_at_baseline"},
            api_wedged=row.get("reason") == "tick_stalled",
            last_hostiles=bool(alive.get("hostiles", derived.hostile_presence)),
            last_bleeding=bool(alive.get("bleeding", derived.bleeding_count)),
            last_food_critical=(
                str(alive.get("food_band", derived.food_band.value)) == FoodBand.CRITICAL.value
            ),
            last_starving=int(alive.get("starving", derived.starving_colonists) or 0) > 0,
            last_temp_emergency=bool(
                alive.get("temperature_emergency", derived.temperature_emergency)
            ),
        )
        ticks = int(row.get("ticks_observed") or 0)
        day = max(int(self.observer.state.day), ticks // max(1, ticks_per_day))
        if row.get("reason") in {"start_game_failed", "start_game_dialog"}:
            classified = classify_run(self.observer.state, days=0, signals=signals)
        else:
            classified = classify_run(self.observer.state, days=day, signals=signals)
        row["outcome"] = classified.label
        row["classified_outcome"] = classified.outcome
        row["failure"] = classified.failure
        row["ended"] = classified.ended
        row["unclassified"] = classified.unclassified()
        row["day"] = day
        row["population"] = int(self.observer.state.derived.living_colonists)
        row["food_days"] = float(self.observer.state.derived.food_days)
        row["sse_connected"] = self.observer._sse_connected
        row["pid"] = rimworld_pid()
        research = self.observer.state.research or {}
        progress = research.get("progress") or research.get("current") or research.get("project")
        if progress:
            row["research"] = str(progress)
        return row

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
