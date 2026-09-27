from __future__ import annotations

import time
from typing import Any

from rimplayer.arbiter import sort_intents
from rimplayer.combat import CombatDirector
from rimplayer.config import AiMode, Settings, get_settings
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult
from rimplayer.observer import Observer
from rimplayer.planner.cloud import CloudPlanner, OpenRouterProvider, has_cloud_credentials
from rimplayer.planner.graph import plan as graph_plan
from rimplayer.planner.needle import NeedlePlanner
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
    "rimplayer_gate7a_planner",
    "rimplayer_gate6_combat",
    "rimplayer_gate5_temperate",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class CloudSmokeRunner:
    """Gate 7B: one cloud decision if credentials exist; outage must not stop play."""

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
            "suite": "cloud",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.CLOUD.value,
            "planner_invoked": False,
            "god_mode": False,
            "cloud_invoked": False,
        }
        started = time.time()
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
            outage = await self._outage_phase()
            report["outage"] = outage
            decision = await self._decision_phase()
            report["decision"] = decision
            report["planner_invoked"] = True
            report["cloud_invoked"] = bool(decision.get("called"))
            after = await self.observer.poll_fast()
            if rimworld_pid() != pid or not after.observation.bound_to(pid):
                report["reason"] = "stale_pid"
                return report
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, "rimplayer_gate7b_cloud"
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
                }
            )
            ok = (
                bool(outage.get("ok"))
                and bool(decision.get("ok"))
                and self.observer.state.derived.living_colonists > 0
                and not self.observer._sse_connected
            )
            report["ok"] = ok
            if not ok and report.get("reason") is None:
                if not decision.get("ok"):
                    report["reason"] = str(decision.get("reason") or "cloud_decision_failed")
                else:
                    report["reason"] = "cloud_smoke_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)

    async def _outage_phase(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.CLOUD
        self.settings.cloud_enabled = True
        self.settings.needle_enabled = False
        start_tick = self.observer.state.game_tick
        obs = build_observation(self.observer.state, [], [])
        graph_state = await graph_plan(
            obs,
            self.observer.state,
            self.settings,
            NeedlePlanner(None),
            CloudPlanner(None),
        )
        await dismiss_blocking(self.executor, self.observer.state)
        combat = CombatDirector(self.analyst)
        intents = collect_deterministic_intents(
            self.observer.state, combat, None, include_day0=False
        )
        executed = 0
        results: list[str] = []
        for item in sort_intents(intents)[:8]:
            result = await self.executor.execute(item)
            results.append(result.value)
            executed += 1
        await self.observer.poll_fast()
        ticks_advanced = self.observer.state.game_tick >= start_tick
        reason = None
        if graph_state.cloud_proposal is not None:
            reason = graph_state.cloud_proposal.escalation_reason
        elif graph_state.escalation_reason:
            reason = graph_state.escalation_reason
        else:
            reason = "cloud_unavailable"
        ok = (
            graph_state.final_proposals == []
            and reason == "cloud_unavailable"
            and ticks_advanced
            and self.observer.state.derived.living_colonists > 0
        )
        return {
            "ok": ok,
            "escalation_reason": reason,
            "planner_route": "cloud" if graph_state.cloud_proposal else "none",
            "final_proposals": len(graph_state.final_proposals),
            "deterministic_executed": executed,
            "results": results,
            "ticks_advanced": ticks_advanced,
            "start_tick": start_tick,
            "end_tick": self.observer.state.game_tick,
            "population": self.observer.state.derived.living_colonists,
        }

    async def _decision_phase(self) -> dict[str, Any]:
        if not has_cloud_credentials(self.settings):
            return {
                "ok": False,
                "called": False,
                "reason": "missing_openrouter_api_key",
            }
        self.settings.ai_mode = AiMode.CLOUD
        self.settings.cloud_enabled = True
        self.settings.needle_enabled = False
        obs = build_observation(self.observer.state, [], [])
        cloud = CloudPlanner(OpenRouterProvider(self.settings))
        graph_state = await graph_plan(
            obs, self.observer.state, self.settings, NeedlePlanner(None), cloud
        )
        tools = [item.tool for item in graph_state.final_proposals]
        issues: list[str] = []
        if graph_state.cloud_proposal is not None:
            issues = validate_decision(graph_state.cloud_proposal, self.observer.state)
        legal = set(tool_names())
        legal_ok = all(tool in legal for tool in tools) and not issues
        intents = proposals_to_intents(
            graph_state.final_proposals, self.observer.state, "planner:cloud"
        )
        results: list[str] = []
        for item in intents:
            result = await self.executor.execute(item)
            results.append(result.value)
        accepted_values = {item.value for item in ACCEPTED}
        executed = bool(intents) and any(item in accepted_values for item in results)
        semantic_only = bool(tools) and legal_ok and not intents
        ok = (
            graph_state.cloud_proposal is not None
            and legal_ok
            and bool(tools)
            and (executed or semantic_only)
            and (graph_state.cloud_proposal.escalation_reason != "cloud_unavailable")
        )
        return {
            "ok": ok,
            "called": True,
            "planner_route": "cloud" if graph_state.cloud_proposal else "none",
            "proposals": [
                {"tool": item.tool, "args": item.args, "rationale": item.rationale}
                for item in graph_state.final_proposals
            ],
            "validation_issues": issues,
            "legal_tools": legal_ok,
            "intent_kinds": [item.kind for item in intents],
            "results": results,
            "executed": executed,
            "semantic_only": semantic_only,
            "escalation_reason": (
                graph_state.cloud_proposal.escalation_reason if graph_state.cloud_proposal else None
            ),
            "reason": None if ok else "cloud_decision_failed",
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
