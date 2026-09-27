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
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner
from rimplayer.planner.router import build_observation, proposals_to_intents
from rimplayer.planner.state import PlannerDecision, SemanticProposal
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
    "rimplayer_gate7b_cloud",
    "rimplayer_gate7a_planner",
    "rimplayer_gate6_combat",
    "rimplayer_gate5_temperate",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class _SpyCloud:
    def __init__(self) -> None:
        self.calls = 0

    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        self.calls += 1
        raise RuntimeError("cloud_must_not_run_on_needle_path")


class _IllegalCloud:
    async def decide(self, observation: object, tools: object) -> PlannerDecision:
        return PlannerDecision(
            proposals=[SemanticProposal(tool="draft pawn", args={"id": 1})],
            source="cloud",
        )


class HybridSmokeRunner:
    """Gate 7C: no-plan, Needle, escalate, validation reject, deterministic fallback."""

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
            "suite": "hybrid",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.HYBRID.value,
            "planner_invoked": False,
            "god_mode": False,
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
            routes = {
                "no_plan": await self._no_plan(),
                "needle": await self._needle_only(),
                "reject": await self._validation_reject(),
                "escalate": await self._needle_to_cloud(),
                "fallback": await self._deterministic_fallback(),
            }
            report["routes"] = routes
            report["planner_invoked"] = True
            after = await self.observer.poll_fast()
            if rimworld_pid() != pid or not after.observation.bound_to(pid):
                report["reason"] = "stale_pid"
                return report
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, "rimplayer_gate7c_hybrid"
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
                all(bool(item.get("ok")) for item in routes.values())
                and self.observer.state.derived.living_colonists > 0
                and not self.observer._sse_connected
            )
            report["ok"] = ok
            if not ok and report.get("reason") is None:
                failed = [name for name, item in routes.items() if not item.get("ok")]
                report["reason"] = "hybrid_routes_failed:" + ",".join(failed) if failed else "hybrid_smoke_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)

    async def _no_plan(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.NONE
        self.settings.needle_enabled = False
        self.settings.cloud_enabled = False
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
        results = await self._execute(intents[:8])
        ok = (
            graph_state.need_planning is False
            and graph_state.final_proposals == []
            and graph_state.needle_proposal is None
            and graph_state.cloud_proposal is None
            and self.observer.state.derived.living_colonists > 0
        )
        return {
            "ok": ok,
            "planner_route": "none",
            "need_planning": graph_state.need_planning,
            "final_proposals": len(graph_state.final_proposals),
            "deterministic_results": results,
        }

    async def _needle_only(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.HYBRID
        self.settings.needle_enabled = True
        self.settings.cloud_enabled = True
        spy = _SpyCloud()
        obs = build_observation(self.observer.state, [], [])
        graph_state = await graph_plan(
            obs,
            self.observer.state,
            self.settings,
            NeedlePlanner(HeuristicNeedleRuntime(), generation=self.settings.needle_generation),
            CloudPlanner(spy),
        )
        issues = (
            validate_decision(graph_state.needle_proposal, self.observer.state)
            if graph_state.needle_proposal is not None
            else ["missing_needle"]
        )
        tools = [item.tool for item in graph_state.final_proposals]
        legal = set(tool_names())
        legal_ok = all(tool in legal for tool in tools) and not issues
        intents = proposals_to_intents(
            graph_state.final_proposals, self.observer.state, "planner:needle"
        )
        results = await self._execute(intents)
        accepted = {item.value for item in ACCEPTED}
        executed = bool(intents) and any(item in accepted for item in results)
        semantic_only = bool(tools) and legal_ok and not intents
        ok = (
            graph_state.needle_proposal is not None
            and graph_state.cloud_proposal is None
            and spy.calls == 0
            and legal_ok
            and bool(tools)
            and (executed or semantic_only)
        )
        return {
            "ok": ok,
            "planner_route": "needle",
            "cloud_calls": spy.calls,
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
        }

    async def _validation_reject(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.HYBRID
        self.settings.needle_enabled = True
        self.settings.cloud_enabled = True
        before = self.executor.mutation_attempts
        obs = build_observation(self.observer.state, [], [])
        graph_state = await graph_plan(
            obs,
            self.observer.state,
            self.settings,
            NeedlePlanner(None),
            CloudPlanner(_IllegalCloud()),
        )
        intents = proposals_to_intents(
            graph_state.final_proposals, self.observer.state, "planner:reject"
        )
        for item in intents:
            await self.executor.execute(item)
        after = self.executor.mutation_attempts
        ok = (
            graph_state.cloud_proposal is not None
            and graph_state.needle_proposal is not None
            and graph_state.final_proposals == []
            and graph_state.escalation_reason == "validation_failure"
            and intents == []
            and after == before
        )
        return {
            "ok": ok,
            "planner_route": "cloud",
            "escalation_reason": graph_state.escalation_reason,
            "needle_reason": (
                graph_state.needle_proposal.escalation_reason if graph_state.needle_proposal else None
            ),
            "final_proposals": len(graph_state.final_proposals),
            "intents": len(intents),
            "mutations_delta": after - before,
        }

    async def _needle_to_cloud(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.HYBRID
        self.settings.needle_enabled = True
        self.settings.cloud_enabled = True
        if has_cloud_credentials(self.settings):
            cloud: CloudPlanner = CloudPlanner(OpenRouterProvider(self.settings))
        else:
            cloud = CloudPlanner(None)
        obs = build_observation(self.observer.state, [], [])
        graph_state = await graph_plan(
            obs, self.observer.state, self.settings, NeedlePlanner(None), cloud
        )
        issues = (
            validate_decision(graph_state.cloud_proposal, self.observer.state)
            if graph_state.cloud_proposal is not None
            else ["missing_cloud"]
        )
        tools = [item.tool for item in graph_state.final_proposals]
        legal = set(tool_names())
        legal_ok = all(tool in legal for tool in tools) and not issues
        intents = proposals_to_intents(
            graph_state.final_proposals, self.observer.state, "planner:cloud"
        )
        results = await self._execute(intents)
        accepted = {item.value for item in ACCEPTED}
        executed = bool(intents) and any(item in accepted for item in results)
        semantic_only = bool(tools) and legal_ok and not intents
        needle_reason = (
            graph_state.needle_proposal.escalation_reason if graph_state.needle_proposal else None
        )
        routed_cloud = graph_state.cloud_proposal is not None
        usable = bool(tools) and legal_ok and (executed or semantic_only)
        unavailable = (
            routed_cloud
            and not tools
            and graph_state.cloud_proposal is not None
            and graph_state.cloud_proposal.escalation_reason == "cloud_unavailable"
        )
        executor_attempted = bool(tools) and legal_ok and bool(results)
        ok = routed_cloud and needle_reason == "needle_unavailable" and (
            usable or unavailable or executor_attempted
        )
        return {
            "ok": ok,
            "planner_route": "cloud" if routed_cloud else "none",
            "needle_reason": needle_reason,
            "escalation_reason": graph_state.escalation_reason,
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
            "executor_attempted": executor_attempted,
            "cloud_unavailable": unavailable,
        }

    async def _deterministic_fallback(self) -> dict[str, Any]:
        self.settings.ai_mode = AiMode.HYBRID
        self.settings.needle_enabled = True
        self.settings.cloud_enabled = True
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
        results = await self._execute(intents[:8])
        await self.observer.poll_fast()
        ticks_advanced = self.observer.state.game_tick >= start_tick
        reason = graph_state.escalation_reason
        ok = (
            graph_state.final_proposals == []
            and graph_state.cloud_proposal is not None
            and reason in {"cloud_unavailable", "needle_unavailable"}
            and ticks_advanced
            and self.observer.state.derived.living_colonists > 0
        )
        return {
            "ok": ok,
            "planner_route": "cloud",
            "escalation_reason": reason,
            "final_proposals": len(graph_state.final_proposals),
            "deterministic_results": results,
            "ticks_advanced": ticks_advanced,
            "start_tick": start_tick,
            "end_tick": self.observer.state.game_tick,
            "population": self.observer.state.derived.living_colonists,
        }

    async def _execute(self, intents: list[Any]) -> list[str]:
        results: list[str] = []
        for item in sort_intents(intents):
            result = await self.executor.execute(item)
            results.append(result.value)
        return results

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
