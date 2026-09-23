from __future__ import annotations

import time
from typing import Any

from rimplayer.config import AiMode, Settings, get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult
from rimplayer.observer import Observer
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.graph import plan as graph_plan
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner
from rimplayer.planner.router import build_observation, proposals_to_intents
from rimplayer.planner.tools import tool_names
from rimplayer.planner.validators import validate_decision
from rimplayer.saves import SaveManager

log = get_logger(__name__)

ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
}

LOAD_CANDIDATES = (
    "rimplayer_gate6_combat",
    "rimplayer_gate5_temperate",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class PlannerSmokeRunner:
    """Gate 7A live: one Needle semantic decision, executed only via ActionExecutor."""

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
            "suite": "planner",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.NEEDLE.value,
            "planner_invoked": False,
            "god_mode": False,
            "cloud_invoked": False,
        }
        started = time.time()
        try:
            self.settings.ai_mode = AiMode.NEEDLE
            self.settings.needle_enabled = True
            self.settings.cloud_enabled = False
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0,
                lifecycle=False,
                raise_on_timeout=False,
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
            obs = build_observation(self.observer.state, [], [])
            needle = NeedlePlanner(
                HeuristicNeedleRuntime(), generation=self.settings.needle_generation
            )
            graph_state = await graph_plan(
                obs, self.observer.state, self.settings, needle, CloudPlanner(None)
            )
            report["planner_invoked"] = True
            report["planner_route"] = (
                "needle"
                if graph_state.needle_proposal
                else ("cloud" if graph_state.cloud_proposal else "none")
            )
            report["needle_confidence"] = graph_state.needle_confidence
            report["proposals"] = [
                {"tool": item.tool, "args": item.args, "rationale": item.rationale}
                for item in graph_state.final_proposals
            ]
            issues: list[str] = []
            if graph_state.needle_proposal is not None:
                issues = validate_decision(graph_state.needle_proposal, self.observer.state)
            report["validation_issues"] = issues
            legal = set(tool_names())
            tools = [item.tool for item in graph_state.final_proposals]
            report["legal_tools"] = all(tool in legal for tool in tools) and not issues
            if graph_state.cloud_proposal is not None:
                report["cloud_invoked"] = True
                report["reason"] = "cloud_invoked"
                return report
            intents = proposals_to_intents(
                graph_state.final_proposals, self.observer.state, "planner:needle"
            )
            report["intent_kinds"] = [item.kind for item in intents]
            results: list[str] = []
            for item in intents:
                result = await self.executor.execute(item)
                results.append(result.value)
            report["results"] = results
            report["mutation_attempts"] = self.executor.mutation_attempts
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, "rimplayer_gate7a_planner"
            )
            report["save_name"] = saved
            report["population"] = self.observer.state.derived.living_colonists
            report["food_days"] = self.observer.state.derived.food_days
            report["sse_connected"] = self.observer._sse_connected
            accepted_values = {item.value for item in ACCEPTED}
            executed = bool(intents) and any(item in accepted_values for item in results)
            semantic_only = bool(tools) and bool(report["legal_tools"]) and not intents
            ok = (
                report["planner_invoked"] is True
                and report["planner_route"] == "needle"
                and report["cloud_invoked"] is False
                and report["legal_tools"] is True
                and bool(tools)
                and (executed or semantic_only)
                and self.observer.state.derived.living_colonists > 0
                and not self.observer._sse_connected
            )
            report["ok"] = ok
            report["executed"] = executed
            report["semantic_only"] = semantic_only
            if not ok and report.get("reason") is None:
                report["reason"] = "planner_smoke_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)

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
