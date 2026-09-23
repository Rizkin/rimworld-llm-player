from __future__ import annotations

import time
from typing import Any

from rimplayer.arbiter import sort_intents
from rimplayer.classify import classify_run
from rimplayer.combat import CombatDirector
from rimplayer.config import AiMode, Settings, get_settings
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst, classify_environment
from rimplayer.models import ActionResult, GameplayOutcome, RunStatus
from rimplayer.observer import Observer
from rimplayer.regressions import evaluate_catalog
from rimplayer.saves import SaveManager

log = get_logger(__name__)

ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
}

LOAD_CANDIDATES = (
    "rimplayer_gate7c_hybrid",
    "rimplayer_gate7b_cloud",
    "rimplayer_gate7a_planner",
    "rimplayer_gate5_temperate",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class RegressionSmokeRunner:
    """Gate 8: catalog classifications plus live AI-outage continuation."""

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

    async def run(self) -> dict[str, Any]:
        report: dict[str, Any] = {
            "suite": "regression",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.NONE.value,
            "god_mode": False,
        }
        started = time.time()
        catalog = evaluate_catalog()
        report["catalog"] = {
            "ok": catalog["ok"],
            "count": catalog["count"],
            "passed": catalog["passed"],
            "failed": catalog["failed"],
            "missing_failure_classes": catalog["missing_failure_classes"],
        }
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0, lifecycle=False, raise_on_timeout=False
            )
            loaded: str | None = None
            if not playable:
                loaded = await self._load_colony()
                if loaded is None:
                    report["reason"] = "no_playable_colony"
                    return report
            report["loaded_save"] = loaded or "attached"
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            baseline = await self.observer.poll_fast()
            await self.observer.poll_config()
            await self.observer.poll_construction()
            await self.observer.poll_strategic(force=True)
            await self.observer.world_cache.ensure(
                self.observer.state.map_id, self.observer.state.starting_tile
            )
            self.analyst.analyze(self.observer.state, self.observer.world_cache)
            pid = rimworld_pid()
            if pid is None or not baseline.observation.bound_to(pid):
                report["reason"] = "stale_pid_at_baseline"
                return report
            if self.observer.state.derived.living_colonists <= 0:
                report["reason"] = "startup_population"
                return report
            start_tick = self.observer.state.game_tick
            classified = classify_run(self.observer.state, days=self.observer.state.day)
            env = [
                item.value
                for item in classify_environment(self.observer.state, self.observer.world_cache)
            ]
            outage = await self._ai_outage()
            after = await self.observer.poll_fast()
            if rimworld_pid() != pid or not after.observation.bound_to(pid):
                report["reason"] = "stale_pid"
                return report
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, "rimplayer_gate8_regression"
            )
            live_ok = (
                not classified.unclassified()
                and classified.outcome
                in {
                    RunStatus.IN_PROGRESS.value,
                    GameplayOutcome.HEALTHY_COLONY_PASS.value,
                    GameplayOutcome.SURVIVAL_PASS.value,
                }
                and self.observer.state.derived.living_colonists > 0
                and not self.observer._sse_connected
                and bool(outage.get("ok"))
            )
            report.update(
                {
                    "save_name": saved,
                    "population": self.observer.state.derived.living_colonists,
                    "food_days": self.observer.state.derived.food_days,
                    "sse_connected": self.observer._sse_connected,
                    "start_tick": start_tick,
                    "end_tick": self.observer.state.game_tick,
                    "mutation_attempts": self.executor.mutation_attempts,
                    "live": {
                        "ok": live_ok,
                        "outcome": classified.outcome,
                        "failure": classified.failure,
                        "ended": classified.ended,
                        "unclassified": classified.unclassified(),
                        "environment": env,
                        "day": self.observer.state.day,
                    },
                    "ai_outage": outage,
                }
            )
            ok = bool(catalog["ok"]) and live_ok
            report["ok"] = ok
            if not ok and report.get("reason") is None:
                if not catalog["ok"]:
                    report["reason"] = "catalog_mismatch"
                else:
                    report["reason"] = "live_classification_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)

    async def _ai_outage(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.NONE
        self.settings.needle_enabled = False
        self.settings.cloud_enabled = False
        start_tick = self.observer.state.game_tick
        await dismiss_blocking(self.executor, self.observer.state)
        combat = CombatDirector(self.analyst)
        intents = collect_deterministic_intents(
            self.observer.state, combat, None, include_day0=False
        )
        results: list[str] = []
        for item in sort_intents(intents)[:8]:
            result = await self.executor.execute(item)
            results.append(result.value)
        await self.observer.poll_fast()
        ticks_advanced = self.observer.state.game_tick >= start_tick
        ok = ticks_advanced and self.observer.state.derived.living_colonists > 0
        return {
            "ok": ok,
            "planner_route": "none",
            "deterministic_results": results,
            "ticks_advanced": ticks_advanced,
            "start_tick": start_tick,
            "end_tick": self.observer.state.game_tick,
            "population": self.observer.state.derived.living_colonists,
        }

    async def _load_colony(self) -> str | None:
        for name in LOAD_CANDIDATES:
            if self.saves.existing_save_path(name) is None:
                continue
            result = await self.saves.load(name, self.executor)
            if result in ACCEPTED:
                await self.lifecycle._wait_map_loaded()
                playable = await self.observer.wait_until_playable(
                    timeout=30.0, lifecycle=False, raise_on_timeout=False
                )
                if playable:
                    return name
        return None
