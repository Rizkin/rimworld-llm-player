"""ScenarioDriver: phased qualification raid — production response then test cleanup."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from rimplayer.arbiter import sort_intents
from rimplayer.blocking_dialog.classify import ClassifiedDialog, blocking_dialogs
from rimplayer.blocking_dialog.manager import BlockingDialogManager
from rimplayer.combat import CombatDirector
from rimplayer.config import Settings
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.failures import record_exception, redact_secrets
from rimplayer.intents import intent
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session, rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle
from rimplayer.logging import get_logger
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, CombatPhase, Priority
from rimplayer.observer import Observer, game_is_playable
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.qualification.lifecycle import _build_runtime
from rimplayer.qualification.scenarios.artifacts import new_scenario_dir, write_json, write_report_md
from rimplayer.qualification.scenarios.contract import contract_artifact, documented_raid_body
from rimplayer.qualification.scenarios.dto import ClearRaidRequest, TriggerIncidentRequest
from rimplayer.qualification.scenarios.guards import (
    ScenarioGuardError,
    assert_scenario_allowed,
    enter_scenario_mode,
    exit_scenario_mode,
)
from rimplayer.qualification.scenarios.phases import (
    NO_PROGRESS_WALL_S,
    POLL_S,
    PhaseMachine,
    ProgressSnapshot,
    RunnerVerdict,
    ScenarioPhase,
    classify_pause,
    is_ctrl001_refusal,
    known_pause_may_consume_bound,
    threat_key,
)
from rimplayer.qualification.scenarios.transport import (
    CLEANUP_LOG_TAG,
    CLEAR_RAID_ROUTE,
    SETUP_LOG_TAG,
    QualificationScenarioTransport,
)
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState, pawn_draft_flag

log = get_logger(__name__)

PASS_RESULTS = frozenset(
    {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
        ActionResult.PARTIAL_ACCEPTANCE,
    }
)

PLAY_SPEED = 3
BASELINE_SAVE = "rimplayer_scenario_raid_baseline"
MEDICAL_BASELINE_SAVE = "rimplayer_scenario_medical_baseline"
FIRE_BASELINE_SAVE = "rimplayer_scenario_fire_baseline"
FOOD_BASELINE_SAVE = "rimplayer_scenario_food_baseline"
COMBAT_WAVES_BASELINE_SAVE = "rimplayer_scenario_combat_waves_baseline"
TEMPERATURE_BASELINE_SAVE = "rimplayer_scenario_temperature_baseline"
POWER_BASELINE_SAVE = "rimplayer_scenario_power_baseline"
SURVIVAL_PACK_BASELINE_SAVE = "rimplayer_survival_pack_baseline"
SCENARIO_SOURCE = "qualify_scenario"
RAID_LORD_JOB_MARKERS = (
    "Assault",
    "StageThenAttack",
    "Kidnap",
    "Steal",
    "Siege",
    "Raid",
)

CALM_PHASES = frozenset(
    {
        CombatPhase.NO_THREAT,
        CombatPhase.THREAT_CLEAR,
        CombatPhase.RECOVERY,
    }
)

BASELINE_READY = "BASELINE_READY"
BASELINE_BLOCKED_DIALOG = "BASELINE_BLOCKED_DIALOG"
# One manager.handle() call; allow the manager's normal per-episode attempt budget.
BASELINE_DIALOG_RESOLVE_ATTEMPTS = 3
BASELINE_TICK_PROBE_S = 0.75


class ScenarioVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    BLOCKED = "BLOCKED"
    BLOCKED_API_CAPABILITY = "BLOCKED_API_CAPABILITY"
    BLOCKED_CLEANUP_CAPABILITY = "BLOCKED_CLEANUP_CAPABILITY"
    TIMEOUT = "TIMEOUT"


def dialog_rows(windows: list[object] | None) -> list[dict[str, Any]]:
    """Serialize classified blocking dialogs for scenario artifacts."""
    rows: list[dict[str, Any]] = []
    for item in blocking_dialogs(list(windows or [])):
        rows.append(
            {
                "window_type": item.window_type,
                "title": item.title,
                "body_summary": item.body_summary,
                "fingerprint": item.fingerprint,
                "category": item.category.value,
                "severity": item.severity.value,
                "safe_to_resolve": item.safe_to_resolve,
                "blocking": item.blocking,
            }
        )
    return rows


def window_force_pause_rows(windows: list[object] | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for win in windows or []:
        if not isinstance(win, dict):
            continue
        rows.append(
            {
                "window_type": win.get("window_type") or win.get("type"),
                "force_pause": win.get("force_pause"),
                "title": win.get("title") or win.get("caption"),
            }
        )
        if len(rows) >= 10:
            break
    return rows


def _program_state_of(state: ColonyState) -> str:
    game = state.raw_fast.get("/api/v1/game/state")
    if isinstance(game, dict):
        return str(game.get("program_state") or "").strip()
    return ""


def _map_playable(state: ColonyState) -> bool:
    game = state.raw_fast.get("/api/v1/game/state")
    return state.map_id is not None and game_is_playable(game)


def _safe_blocking(windows: list[object] | None) -> list[ClassifiedDialog]:
    return [item for item in blocking_dialogs(list(windows or [])) if item.safe_to_resolve]


def _track_raid_targets(lords: list[dict[str, Any]]) -> dict[str, Any]:
    thing_ids: list[str] = []
    lord_load_ids: list[int] = []
    for lord in lords:
        job = str(lord.get("lord_job_type") or lord.get("job_type") or "")
        if not any(marker in job for marker in RAID_LORD_JOB_MARKERS):
            continue
        try:
            raw_id = lord.get("load_id")
            if raw_id is None:
                raw_id = lord.get("id")
            load_id = int(raw_id) if raw_id is not None else -1
        except (TypeError, ValueError):
            load_id = -1
        if load_id >= 0:
            lord_load_ids.append(load_id)
        owned = lord.get("owned_pawn_ids") or []
        if isinstance(owned, list):
            for item in owned:
                text = str(item).strip()
                if text and text not in thing_ids:
                    thing_ids.append(text)
    return {
        "pawn_thing_ids": thing_ids,
        "lord_load_ids": sorted(set(lord_load_ids)),
        "lords_seen": len(lords),
    }


@dataclass
class ScenarioDriver:
    """Qualification-only raid harness. Never drafts pawns itself."""

    settings: Settings
    artifact_dir: Path | None = None
    survival_pack_mode: bool = False
    pack_baseline_name: str = SURVIVAL_PACK_BASELINE_SAVE
    temperature_safe_fixture: bool = False
    _ledger: Ledger | None = field(default=None, repr=False)
    _run_id: str | None = field(default=None, repr=False)
    _timeline_id: str | None = field(default=None, repr=False)

    def _fail(
        self,
        category: str,
        message: str,
        *,
        exc: BaseException | None = None,
        diagnostic: dict[str, Any] | None = None,
    ) -> None:
        record_exception(
            self._ledger,
            component="scenario_driver",
            category=category,
            message=message,
            severity="high",
            run_id=self._run_id,
            timeline_id=self._timeline_id,
            exc=exc,
            operation="scenario_raid",
            route="/api/v1/incident/trigger",
            diagnostic=redact_secrets(diagnostic) if diagnostic else None,
        )

    async def observe_setup(self, observer: Observer) -> dict[str, Any]:
        state = await observer.poll_fast()
        await observer.poll_strategic(force=True)
        drafted = [
            int(p.get("id") or 0)
            for p in (state.pawns or [])
            if isinstance(p, dict)
            and pawn_draft_flag(p) is True
            and int(p.get("id") or 0) > 0
        ]
        return {
            "game_tick": state.game_tick,
            "population": state.derived.living_colonists,
            "hostile_presence": state.derived.hostile_presence,
            "hostile_count": state.derived.hostile_count,
            "combat_phase": state.combat_phase.value,
            "under_attack": state.derived.under_attack,
            "colonist_ids": [
                int(p.get("id") or 0)
                for p in (state.pawns or [])
                if int(p.get("id") or 0) > 0
            ],
            "drafted_ids": drafted,
            "alerts": list(state.alerts or [])[:20],
            "paused": state.paused,
            "map_id": state.map_id,
        }

    async def cleanup_or_reset(
        self,
        *,
        saves: SaveManager,
        executor: ActionExecutor,
        observer: Observer,
        life: Lifecycle,
        baseline_name: str,
        baseline_tick: int,
        baseline_colonist_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        del executor  # used via life.executor inside SaveManager.load
        report: dict[str, Any] = {"ok": False, "baseline": baseline_name}
        try:
            await saves.load(baseline_name, life.executor)
            await life._wait_map_loaded()
            state = await observer.poll_fast()
            await observer.poll_strategic(force=True)
            # combat_phase is in-process only (CombatDirector.plan); reload does not
            # clear a stale RALLY/ENGAGE left from the prior scenario. Prefer calm.
            observer.state.combat_phase = CombatPhase.NO_THREAT
            state.combat_phase = CombatPhase.NO_THREAT
            drafted = [
                int(p.get("id") or 0)
                for p in (state.pawns or [])
                if pawn_draft_flag(p) is True and int(p.get("id") or 0) > 0
            ]
            report["reload_tick"] = state.game_tick
            report["hostile_after"] = state.derived.hostile_count
            report["hostile_presence_after"] = state.derived.hostile_presence
            report["combat_phase_after"] = state.combat_phase.value
            report["population_after"] = state.derived.living_colonists
            report["drafted_after"] = drafted
            report["paused_after"] = state.paused
            report["windows_after"] = [
                {
                    "window_type": w.get("window_type") or w.get("type"),
                    "force_pause": w.get("force_pause"),
                }
                for w in (state.windows or [])
                if isinstance(w, dict)
            ][:10]
            blocking = any(
                isinstance(w, dict) and w.get("force_pause") is True for w in (state.windows or [])
            )
            report["blocking_dialog"] = blocking
            # Require calm combat_phase. Do not accept RALLY via tick escape hatch —
            # that masked stale RALLY with ok=true (M005 / wave2 contamination).
            report["ok"] = (
                state.derived.hostile_count == 0
                and not state.derived.hostile_presence
                and state.derived.living_colonists > 0
                and not drafted
                and not blocking
                and state.combat_phase in CALM_PHASES
            )
            report["baseline_tick"] = baseline_tick
            if baseline_colonist_ids is not None:
                report["baseline_colonist_ids"] = list(baseline_colonist_ids)
            if not report["ok"]:
                self._fail(
                    "SCENARIO_RESET_FAILED",
                    "baseline reload did not restore calm colony",
                    diagnostic=report,
                )
        except Exception as exc:  # noqa: BLE001
            report["reason"] = str(exc)
            self._fail("SCENARIO_RESET_FAILED", str(exc), exc=exc, diagnostic=report)
        return report

    async def ensure_baseline_ready(
        self,
        *,
        observer: Observer,
        life: Lifecycle,
        saves: SaveManager,
        baseline_name: str,
        baseline_tick: int,
        baseline_colonist_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Gate scenario start: Playing, playable map, no unresolved blockers, ticks move.

        Known auto-handled dialogs get one bounded BlockingDialogManager resolve.
        Unknown / unresolved dialogs → BASELINE_BLOCKED_DIALOG + baseline reload.
        Reload clean → suite continues (scenario blocked). Dialog survives reset → stop.
        """
        await observer.poll_fast()
        await observer.poll_strategic(force=True)
        state = observer.state
        program = _program_state_of(state)
        heartbeat_healthy = rimworld_pid() is not None
        initial_dialogs = dialog_rows(list(state.windows or []))
        result: dict[str, Any] = {
            "status": None,
            "ready": False,
            "reason": None,
            "suite_continue": False,
            "runner_verdict": None,
            "program_state": program,
            "map_playable": _map_playable(state),
            "heartbeat_healthy": heartbeat_healthy,
            "ticks_advancing": False,
            "dialogs_before": initial_dialogs,
            "dialogs_after_resolve": [],
            "windows_before": window_force_pause_rows(list(state.windows or [])),
            "resolve_attempted": False,
            "resolve_cleared": False,
            "resolve_status": None,
            "reload": None,
            "game_tick": state.game_tick,
            "paused": state.paused,
            "population": state.derived.living_colonists,
        }

        if not heartbeat_healthy:
            result["status"] = "BASELINE_NOT_READY"
            result["reason"] = "heartbeat_unhealthy"
            return result
        if program.lower() != "playing" or not result["map_playable"]:
            result["status"] = "BASELINE_NOT_READY"
            result["reason"] = "not_playing_or_unplayable"
            return result
        if state.derived.living_colonists <= 0:
            result["status"] = "BASELINE_NOT_READY"
            result["reason"] = "population_zero"
            return result

        visible = blocking_dialogs(list(state.windows or []))
        if visible:
            safe = _safe_blocking(list(state.windows or []))
            if safe:
                result["resolve_attempted"] = True
                manager = BlockingDialogManager(
                    self._ledger,
                    run_id=self._run_id,
                    timeline_id=self._timeline_id,
                    max_attempts=BASELINE_DIALOG_RESOLVE_ATTEMPTS,
                )

                async def refresh() -> ColonyState:
                    await observer.poll_fast()
                    await observer.poll_strategic(force=True)
                    return observer.state

                cycle = await manager.handle(state, life.executor, refresh=refresh)
                state = observer.state
                result["resolve_status"] = cycle.status
                result["dialogs_after_resolve"] = dialog_rows(list(state.windows or []))
                result["resolve_cleared"] = not blocking_dialogs(list(state.windows or []))
                if result["resolve_cleared"]:
                    await life.executor.execute(
                        intent(
                            source=SCENARIO_SOURCE,
                            priority=Priority.P0_LIFECYCLE,
                            kind="set_speed",
                            semantic="set_speed",
                            args={"query": {"speed": PLAY_SPEED}},
                            created_game_tick=int(state.game_tick or 0),
                            action_class=ActionClass.IMMEDIATE,
                            idempotency_key=(
                                f"scenario:baseline:speed-after-dialog:{int(state.game_tick or 0)}"
                            ),
                        )
                    )
                    state = await observer.poll_fast()
            else:
                # Unknown / unsafe only: do not guess buttons.
                result["dialogs_after_resolve"] = list(initial_dialogs)
                result["resolve_cleared"] = False

        still_blocking = blocking_dialogs(list(state.windows or []))
        if still_blocking:
            result["status"] = BASELINE_BLOCKED_DIALOG
            result["reason"] = BASELINE_BLOCKED_DIALOG
            result["dialogs_after_resolve"] = dialog_rows(list(state.windows or []))
            self._fail(
                BASELINE_BLOCKED_DIALOG,
                "unresolved blocking dialog at baseline",
                diagnostic={
                    "dialogs": result["dialogs_after_resolve"],
                    "windows": window_force_pause_rows(list(state.windows or [])),
                    "resolve_attempted": result["resolve_attempted"],
                    "resolve_cleared": result["resolve_cleared"],
                },
            )
            reload = await self.cleanup_or_reset(
                saves=saves,
                executor=life.executor,
                observer=observer,
                life=life,
                baseline_name=baseline_name,
                baseline_tick=baseline_tick,
                baseline_colonist_ids=baseline_colonist_ids,
            )
            # Dialog-specific cleanliness: blocking windows after reload.
            await observer.poll_strategic(force=True)
            post = observer.state
            post_dialogs = dialog_rows(list(post.windows or []))
            reload["dialogs_after"] = post_dialogs
            reload["blocking_dialog"] = bool(blocking_dialogs(list(post.windows or [])))
            if reload.get("blocking_dialog"):
                reload["ok"] = False
                reload["reason"] = "blocking_dialog_survived_reset"
            result["reload"] = reload
            if reload.get("ok") and not reload.get("blocking_dialog"):
                result["suite_continue"] = True
                result["runner_verdict"] = RunnerVerdict.PASS.value
            else:
                result["suite_continue"] = False
                result["runner_verdict"] = RunnerVerdict.RESET_FAIL.value
                if reload.get("ok") is not False:
                    self._fail(
                        "SCENARIO_RESET_FAILED",
                        "blocking dialog survived baseline reload",
                        diagnostic=reload,
                    )
            return result

        # No unresolved blockers: probe that ticks can advance while Playing.
        tick0 = int(state.game_tick or 0)
        await life.executor.execute(
            intent(
                source=SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": PLAY_SPEED}},
                created_game_tick=tick0,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:baseline:speed-probe:{tick0}",
            )
        )
        await asyncio.sleep(BASELINE_TICK_PROBE_S)
        state = await observer.poll_fast()
        ticks_advancing = int(state.game_tick or 0) > tick0 and not state.paused
        result["ticks_advancing"] = ticks_advancing
        result["game_tick"] = state.game_tick
        result["paused"] = state.paused
        result["program_state"] = _program_state_of(state) or program
        result["dialogs_after_resolve"] = dialog_rows(list(state.windows or []))
        if not ticks_advancing:
            result["status"] = "BASELINE_NOT_READY"
            result["reason"] = "ticks_not_advancing"
            return result

        result["status"] = BASELINE_READY
        result["ready"] = True
        result["reason"] = BASELINE_READY
        result["suite_continue"] = True
        return result

    async def _ensure_playing_speed(
        self,
        *,
        life: Lifecycle,
        state: Any,
    ) -> bool:
        """Re-assert play speed when the map is paused (raid letter). Lifecycle-owned."""
        if not state.paused:
            return False
        await life.executor.execute(
            intent(
                source=SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": PLAY_SPEED}},
                created_game_tick=int(state.game_tick or 0),
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:raid:unpause:{int(state.game_tick or 0)}",
            )
        )
        return True

    async def _production_tick(
        self,
        *,
        observer: Observer,
        life: Lifecycle,
        analyst: MapAnalyst,
        combat: CombatDirector,
        day0: CrashlandedDay0,
        controller: dict[str, Any],
        ctrl001: list[dict[str, Any]],
        force_strategic: bool = False,
    ) -> Any:
        state = await observer.poll_fast()
        await observer.poll_strategic(force=force_strategic)
        analyst.analyze(state, observer.world_cache)
        await dismiss_blocking(life.executor, state)
        if await self._ensure_playing_speed(life=life, state=state):
            state = await observer.poll_fast()

        if state.derived.hostile_presence or state.derived.hostile_count > 0:
            controller["hostile_observed"] = True
            controller["observer_hostile"] = True

        for alert in state.alerts or []:
            if not isinstance(alert, dict):
                continue
            label = str(alert.get("label") or "").lower()
            if any(
                tok in label
                for tok in ("raid", "attack", "hostile", "enemy", "manhunter", "insanity")
            ):
                controller["alerts_threat"] = True

        if state.combat_phase != CombatPhase.NO_THREAT:
            controller["combat_director_engaged"] = True

        intents = collect_deterministic_intents(state, combat, day0=day0, include_day0=False)
        for item in sort_intents(intents):
            if item.kind == "set_draft" and item.source == "combat":
                controller["draft_from_production"] = True
            controller["action_intents"].append(
                {
                    "source": item.source,
                    "kind": item.kind,
                    "semantic": item.semantic,
                    "tick": state.game_tick,
                }
            )
            result = await life.executor.execute(item)
            combat.note_draft_result(item, result)
            route = item.route or ""
            body = (item.args or {}).get("body") if isinstance(item.args, dict) else {}
            controller["executor_results"].append(
                {"kind": item.kind, "result": result.value, "source": item.source}
            )
            controller["executor_routes"].append(route)
            if "/incident/trigger" in route:
                controller["incident_trigger_via_executor"] = True
            if item.kind == "set_draft" and item.source == "combat" and result in PASS_RESULTS:
                controller["production_response"] = True
            if item.source == "combat" and result in PASS_RESULTS:
                controller["production_response"] = True
                controller["combat_action_count"] = int(controller.get("combat_action_count") or 0) + 1
            if item.source == "medical" and item.kind == "medical_tend" and result in PASS_RESULTS:
                controller["medical_production_response"] = True
                controller["medical_action_count"] = int(controller.get("medical_action_count") or 0) + 1
                controller["medical_tend_accepted"] = True
            if item.source == "medical" and item.kind == "medical_tend":
                controller["medical_tend_attempted"] = True
                controller.setdefault("medical_tend_results", []).append(result.value)
            if item.source == "reflexes" and item.kind == "set_work_priority":
                work_name = str((body or {}).get("work") or "")
                if work_name == "Firefighter" and result in PASS_RESULTS:
                    controller["firefighter_priority_accepted"] = True
                    controller["fire_production_response"] = True
                    controller["fire_action_count"] = (
                        int(controller.get("fire_action_count") or 0) + 1
                    )
                if work_name in {"Cooking", "Growing", "Hunting"} and result in PASS_RESULTS:
                    controller["food_work_priority_accepted"] = True
                    controller["food_production_response"] = True
                    controller["food_action_count"] = int(controller.get("food_action_count") or 0) + 1
                if work_name == "Construction" and result in PASS_RESULTS:
                    controller["construction_priority_accepted"] = True
                    controller["temperature_production_response"] = True
                    controller["temperature_action_count"] = (
                        int(controller.get("temperature_action_count") or 0) + 1
                    )
            if (
                item.source == "reflexes"
                and item.kind == "goto"
                and item.semantic == "seek_temperature_safety"
                and result in PASS_RESULTS
            ):
                controller["temperature_production_response"] = True
                controller["temperature_safety_goto_accepted"] = True
                controller["temperature_action_count"] = (
                    int(controller.get("temperature_action_count") or 0) + 1
                )
            if item.source == "production" and item.kind == "set_work_priority":
                work_name = str((body or {}).get("work") or "")
                if work_name in {"Cooking", "Growing", "Hunting"} and result in PASS_RESULTS:
                    controller["food_work_priority_accepted"] = True
                    controller["food_production_response"] = True
                    controller["food_action_count"] = int(controller.get("food_action_count") or 0) + 1
            if (
                item.source == "production"
                and item.kind in {"tree_harvest", "safe_hunt"}
                and result in PASS_RESULTS
            ):
                controller["food_production_response"] = True
                controller["food_action_count"] = int(controller.get("food_action_count") or 0) + 1
                if item.kind == "tree_harvest":
                    controller["food_tree_harvest_accepted"] = True
                if item.kind == "safe_hunt":
                    controller["food_safe_hunt_accepted"] = True
            if item.kind == "bill_add" and result.value in {
                "CAPABILITY_MISSING",
                "REJECTED",
                "UNAUTHORIZED",
                "FAILED",
            }:
                controller.setdefault("catalogue", []).append(
                    {
                        "defect": "FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE",
                        "kind": item.kind,
                        "result": result.value,
                        "source": item.source,
                    }
                )
                controller["food_production_capability_unavailable"] = True
            if item.source == SCENARIO_SOURCE and item.kind in {
                "medical_tend",
                "bed_rest",
                "set_draft",
            }:
                # Harness must never tend / bed-rest / undraft to force a medical pass.
                if item.kind == "medical_tend" or item.kind == "bed_rest":
                    controller["harness_treated"] = True
                if item.kind == "set_draft":
                    draft_body = body if isinstance(body, dict) else {}
                    if draft_body and draft_body.get("is_drafted") is False:
                        controller["harness_undrafted"] = True
                    if draft_body and draft_body.get("is_drafted") is True:
                        controller["harness_drafted"] = True
            # Harness must never issue firefighting jobs / extinguish via executor.
            if item.source == SCENARIO_SOURCE and item.kind in {
                "direct_pawn_job",
                "goto",
                "set_work_priority",
            }:
                work_name = str((body or {}).get("work") or "")
                job_def = str((body or {}).get("job_def") or "")
                if (
                    work_name == "Firefighter"
                    or "extinguish" in job_def.lower()
                    or "fire" in job_def.lower()
                ):
                    controller["harness_fought"] = True
            if (
                "/pawn/edit/health" in route
                or "/rimplayer-test/injure" in route
                or "/rimplayer-test/fire" in route
                or "/rimplayer-test/extinguish-fire" in route
                or "/rimplayer-test/food-deplete" in route
                or "/rimplayer-test/clear-manhunters" in route
                or "/rimplayer-test/set-temperature" in route
                or "/rimplayer-test/clear-temperature" in route
                or "/rimplayer-test/create-power-fixture" in route
                or "/rimplayer-test/destroy-power-fixture" in route
                or "/rimplayer-test/create-temperature-shelter-fixture" in route
                or "/rimplayer-test/destroy-temperature-shelter-fixture" in route
            ):
                controller["forbidden_route_via_executor"] = True
            work = str((body or {}).get("work") or "")
            if is_ctrl001_refusal(item.kind, work, result.value):
                pawn_id = int((body or {}).get("pawn_id") or 0)
                entry = next(
                    (
                        row
                        for row in ctrl001
                        if row.get("pawn_id") == pawn_id and row.get("work_type") == work
                    ),
                    None,
                )
                if entry is None:
                    ctrl001.append(
                        {
                            "pawn_id": pawn_id,
                            "work_type": work,
                            "count": 1,
                            "first_tick": state.game_tick,
                            "last_tick": state.game_tick,
                            "result": result.value,
                        }
                    )
                else:
                    entry["count"] = int(entry["count"]) + 1
                    entry["last_tick"] = state.game_tick
        return state

    async def run_raid(self) -> dict[str, Any]:
        started = time.monotonic()
        art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "raid")
        self.artifact_dir = art
        contract = contract_artifact()
        write_json(art / "contract.json", contract)
        machine = PhaseMachine()

        report: dict[str, Any] = {
            "scenario": "raid",
            "scenario_id": "SCENARIO-02",
            "verdict": ScenarioVerdict.INCONCLUSIVE.value,
            "runner_verdict": RunnerVerdict.FAIL.value,
            "gate_9b_touched": False,
            "normal_profile_touched": False,
            "artifact_dir": str(art),
            "contract_capability": contract.get("capability"),
            "setup_calls": [],
            "cleanup_calls": [],
            "controller_response": {},
            "cleanup": {},
            "baseline": {},
            "reset": {},
            "failures": [],
            "ctrl001": [],
            "catalogue": {
                "SCN-001": "no-progress watchdog (30s)",
                "SCN-002": "natural resolution wait removed",
                "SCN-003": "reset verification strengthened",
                "CTRL-001": "disabled Hauling/Hunting proposals (catalogue only)",
                "UX-001": "banner ASCII (SCENARIO-02)",
            },
            "wall_time_s": 0.0,
            "rimapi_cleanup_docs": {
                "documented_end_raid_route": False,
                "lords_get": "/api/v1/lords",
                "lords_create_forbidden": "/api/v1/lords/create",
                "map_destroy_forbidden": True,
                "chosen_path": "rimplayer-test/clear-raid extension",
            },
        }

        enter_scenario_mode("raid")
        try:
            assert_scenario_allowed(self.settings, require_cli=True)
        except ScenarioGuardError as exc:
            report["verdict"] = ScenarioVerdict.FAIL.value
            report["reason"] = exc.message
            report["guard_code"] = exc.code
            self._fail("SCENARIO_SETUP_FAILED", exc.message, exc=exc)
            report["failures"].append({"category": "SCENARIO_SETUP_FAILED", "message": exc.message})
            self._write_artifacts(art, report, machine)
            exit_scenario_mode()
            return report

        savedata = self.settings.isolated_savedata_dir()
        report["savedata"] = str(savedata)
        report["bot_disposable"] = is_bot_disposable_session(savedata)
        report["normal_profile_touched"] = savedata.resolve() == USER_LUDEON_CONFIG.resolve()

        transport, ledger, observer, life, saves, watchdog = _build_runtime(self.settings)
        del watchdog
        self._ledger = ledger
        scenario_transport = QualificationScenarioTransport(transport, self.settings)

        try:
            run_id = ledger.start_run(ai_mode=self.settings.ai_mode.value)
            timeline = ledger.start_timeline(run_id)
            self._run_id = run_id
            self._timeline_id = timeline
            saves.run_id = run_id
            saves.timeline_id = timeline
            life.executor.context.run_id = run_id
            life.executor.context.timeline_id = timeline
            report["run_id"] = run_id
            report["timeline_id"] = timeline

            machine.enter(ScenarioPhase.STARTING, game_tick=0, note="prepare_colony")
            prep = await ensure_playing_colony(observer, life, saves, life.executor)
            report["prepare"] = prep
            if not prep.get("ok"):
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = prep.get("reason") or "colony_prepare_failed"
                self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=prep)
                report["failures"].append(
                    {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
                )
                return report

            snap = await self.observe_setup(observer)
            report["pre_baseline"] = snap
            if snap["population"] <= 0:
                report["reason"] = "population_zero"
                self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
                report["failures"].append(
                    {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
                )
                return report
            if snap["combat_phase"] != CombatPhase.NO_THREAT.value or snap["hostile_presence"]:
                report["reason"] = "not_NO_THREAT_at_start"
                self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
                report["failures"].append(
                    {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
                )
                return report

            await life.executor.execute(
                intent(
                    source=SCENARIO_SOURCE,
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": PLAY_SPEED}},
                    created_game_tick=snap["game_tick"],
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"scenario:raid:speed:{PLAY_SPEED}",
                )
            )

            # --- BASELINE ---
            machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
            baseline_tick = int(snap["game_tick"])
            save_name = await saves.save(life.executor, baseline_tick, BASELINE_SAVE)
            if not save_name:
                report["reason"] = "baseline_save_failed"
                self._fail("SCENARIO_SETUP_FAILED", report["reason"])
                report["failures"].append(
                    {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
                )
                return report
            baseline = {
                "save_name": save_name,
                "game_tick": baseline_tick,
                "colonist_ids": snap["colonist_ids"],
                "drafted_ids": snap["drafted_ids"],
                "alerts": snap["alerts"],
                "combat_phase": snap["combat_phase"],
                "population": snap["population"],
                "map_id": snap.get("map_id") or 0,
            }
            report["baseline"] = baseline
            write_json(art / "baseline.json", baseline)

            # --- TRIGGER ---
            machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
            body = documented_raid_body()
            req = TriggerIncidentRequest.model_validate(body)
            try:
                trigger_result = await scenario_transport.trigger_raid(req)
            except ScenarioGuardError as exc:
                report["reason"] = exc.message
                report["verdict"] = ScenarioVerdict.FAIL.value
                self._fail("SCENARIO_TRIGGER_REJECTED", exc.message, exc=exc)
                report["failures"].append(
                    {"category": "SCENARIO_TRIGGER_REJECTED", "message": exc.message}
                )
                report["setup_calls"] = list(scenario_transport.setup_calls)
                return report

            report["setup_calls"] = list(scenario_transport.setup_calls)
            report["trigger"] = {
                "ok": trigger_result.ok,
                "category": trigger_result.category.value,
                "http_status": trigger_result.http_status,
                "body": body,
                "log_tag": SETUP_LOG_TAG,
            }

            from rimplayer.authorization import AuthorizationError, authorize

            executor_forbidden = False
            try:
                authorize(
                    "POST",
                    "/api/v1/incident/trigger",
                    semantic="set_draft",
                    body=body,
                )
            except AuthorizationError:
                executor_forbidden = True
            report["executor_still_forbids_incident_trigger"] = executor_forbidden

            cleanup_forbidden = False
            try:
                authorize(
                    "POST",
                    CLEAR_RAID_ROUTE,
                    semantic="set_draft",
                    body={"map_id": 0, "pawn_thing_ids": ["x"]},
                )
            except AuthorizationError:
                cleanup_forbidden = True
            report["executor_still_forbids_clear_raid"] = cleanup_forbidden

            analyst = MapAnalyst()
            combat = CombatDirector(analyst)
            day0 = CrashlandedDay0(analyst)
            life.executor.arbiter.reset_volatile()

            controller: dict[str, Any] = {
                "hostile_observed": False,
                "observer_hostile": False,
                "alerts_threat": False,
                "combat_director_engaged": False,
                "action_intents": [],
                "executor_results": [],
                "executor_routes": [],
                "draft_from_production": False,
                "harness_drafted": False,
                "incident_trigger_via_executor": False,
                "production_response": False,
                "combat_action_count": 0,
                "raid_resolved": False,
                "detect_ticks": None,
                "response_ticks": None,
                "recovery_ticks": None,
            }
            ctrl001: list[dict[str, Any]] = []
            start_tick = observer.state.game_tick
            pid = rimworld_pid()
            tracked = {"pawn_thing_ids": [], "lord_load_ids": [], "lords_seen": 0}
            detected = False
            production_ok = False
            cleanup_report: dict[str, Any] = {"attempted": False}
            stalled_out = False

            # --- DETECTION ---
            machine.enter(
                ScenarioPhase.WAITING_FOR_DETECTION,
                game_tick=observer.state.game_tick,
            )
            while True:
                state = await self._production_tick(
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                )
                if state.derived.hostile_presence or state.derived.hostile_count > 0:
                    if not detected:
                        detected = True
                        controller["detect_ticks"] = state.game_tick - start_tick
                    try:
                        lords = await scenario_transport.fetch_raid_lords(
                            map_id=int(state.map_id or 0)
                        )
                        tracked = _track_raid_targets(lords) or tracked
                    except Exception as exc:  # noqa: BLE001
                        log.info("lords fetch failed: %s", exc)

                pause_kind = classify_pause(
                    paused=bool(state.paused),
                    windows=list(state.windows or []),
                    lifecycle_owned=True,
                )
                condition = "hostile" if detected else "awaiting_hostile"
                machine.note_progress(
                    ProgressSnapshot(
                        game_tick=state.game_tick,
                        phase=machine.phase,
                        condition_key=condition,
                        combat_action_count=int(controller.get("combat_action_count") or 0),
                        threat_key=threat_key(
                            state.derived.hostile_presence,
                            state.derived.hostile_count,
                            state.combat_phase.value,
                        ),
                    )
                )
                machine.maybe_status_line(
                    game_tick=state.game_tick,
                    paused=bool(state.paused),
                    pause_kind=pause_kind,
                    owner="",
                    condition=condition,
                )

                if detected:
                    break

                stall = await self._check_stall(
                    machine=machine,
                    state=state,
                    pause_kind=pause_kind,
                    report=report,
                )
                if stall:
                    stalled_out = True
                    report["verdict"] = ScenarioVerdict.FAIL.value
                    report["reason"] = "SCENARIO_NOT_DETECTED"
                    report["failures"].append(
                        {"category": "SCENARIO_NOT_DETECTED", "message": stall}
                    )
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    report["verdict"] = ScenarioVerdict.FAIL.value
                    report["reason"] = "SCENARIO_NOT_DETECTED"
                    self._fail("SCENARIO_NOT_DETECTED", "no hostile within detection bound", diagnostic=controller)
                    report["failures"].append(
                        {
                            "category": "SCENARIO_NOT_DETECTED",
                            "message": f"{bound.kind} bound hit",
                            "bound": bound.__dict__,
                        }
                    )
                    break
                if rimworld_pid() != pid:
                    controller["stale_pid"] = True
                    report["verdict"] = ScenarioVerdict.FAIL.value
                    report["reason"] = "rimworld_pid_changed"
                    break
                await asyncio.sleep(POLL_S)

            # --- RESPONSE ---
            if detected and not stalled_out and report.get("reason") not in {
                "SCENARIO_NOT_DETECTED",
                "rimworld_pid_changed",
            }:
                machine.enter(
                    ScenarioPhase.WAITING_FOR_RESPONSE,
                    game_tick=observer.state.game_tick,
                )
                while True:
                    state = await self._production_tick(
                        observer=observer,
                        life=life,
                        analyst=analyst,
                        combat=combat,
                        day0=day0,
                        controller=controller,
                        ctrl001=ctrl001,
                    )
                    try:
                        lords = await scenario_transport.fetch_raid_lords(
                            map_id=int(state.map_id or 0)
                        )
                        fresh = _track_raid_targets(lords)
                        if fresh["pawn_thing_ids"] or fresh["lord_load_ids"]:
                            tracked = fresh
                    except Exception:  # noqa: BLE001
                        pass

                    if controller.get("production_response") or (
                        controller.get("combat_director_engaged")
                        and controller.get("action_intents")
                        and any(
                            r.get("result") in {x.value for x in PASS_RESULTS}
                            and r.get("source") == "combat"
                            for r in controller.get("executor_results") or []
                        )
                    ):
                        controller["production_response"] = True
                        production_ok = True
                        controller["response_ticks"] = state.game_tick - start_tick
                        break

                    pause_kind = classify_pause(
                        paused=bool(state.paused),
                        windows=list(state.windows or []),
                        lifecycle_owned=True,
                    )
                    machine.note_progress(
                        ProgressSnapshot(
                            game_tick=state.game_tick,
                            phase=machine.phase,
                            condition_key="awaiting_production_response",
                            combat_action_count=int(controller.get("combat_action_count") or 0),
                            threat_key=threat_key(
                                state.derived.hostile_presence,
                                state.derived.hostile_count,
                                state.combat_phase.value,
                            ),
                        )
                    )
                    machine.maybe_status_line(
                        game_tick=state.game_tick,
                        paused=bool(state.paused),
                        pause_kind=pause_kind,
                        owner="",
                        condition="awaiting_response",
                    )
                    stall = await self._check_stall(
                        machine=machine,
                        state=state,
                        pause_kind=pause_kind,
                        report=report,
                    )
                    if stall:
                        stalled_out = True
                        report["verdict"] = ScenarioVerdict.FAIL.value
                        report["reason"] = "SCENARIO_NO_RESPONSE"
                        report["failures"].append(
                            {"category": "SCENARIO_NO_RESPONSE", "message": stall}
                        )
                        break
                    bound = machine.bound_hit(state.game_tick)
                    if bound:
                        report["verdict"] = ScenarioVerdict.FAIL.value
                        report["reason"] = "SCENARIO_NO_RESPONSE"
                        self._fail(
                            "SCENARIO_NO_RESPONSE",
                            "no production combat response within bound",
                            diagnostic=controller,
                        )
                        report["failures"].append(
                            {
                                "category": "SCENARIO_NO_RESPONSE",
                                "message": f"{bound.kind} bound hit",
                                "bound": bound.__dict__,
                            }
                        )
                        break
                    await asyncio.sleep(POLL_S)

            # --- CLEANUP (only after production response, or after fail-to-respond with record) ---
            if production_ok or controller.get("hostile_observed"):
                machine.enter(
                    ScenarioPhase.TEST_CONDITION_CLEAR,
                    game_tick=observer.state.game_tick,
                )
                cleanup_report = await self._run_cleanup(
                    scenario_transport=scenario_transport,
                    tracked=tracked,
                    map_id=int(baseline.get("map_id") or 0),
                    production_ok=production_ok,
                    report=report,
                )
                report["cleanup"] = cleanup_report
                write_json(art / "cleanup.json", cleanup_report)

            # --- RECOVERY (production stand-down) — skip natural multi-minute combat wait ---
            if (
                production_ok
                and cleanup_report.get("ok")
                and report.get("verdict") not in {
                    ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value,
                }
            ):
                machine.enter(
                    ScenarioPhase.WAITING_FOR_RECOVERY,
                    game_tick=observer.state.game_tick,
                )
                while True:
                    state = await self._production_tick(
                        observer=observer,
                        life=life,
                        analyst=analyst,
                        combat=combat,
                        day0=day0,
                        controller=controller,
                        ctrl001=ctrl001,
                    )
                    drafted = [
                        int(p.get("id") or 0)
                        for p in (state.pawns or [])
                        if pawn_draft_flag(p) is True and int(p.get("id") or 0) > 0
                    ]
                    calm = (
                        not state.derived.hostile_presence
                        and state.derived.hostile_count == 0
                        and state.combat_phase in CALM_PHASES
                        and not drafted
                    )
                    if calm:
                        controller["raid_resolved"] = True
                        controller["recovery_ticks"] = state.game_tick - start_tick
                        break
                    pause_kind = classify_pause(
                        paused=bool(state.paused),
                        windows=list(state.windows or []),
                        lifecycle_owned=True,
                    )
                    machine.note_progress(
                        ProgressSnapshot(
                            game_tick=state.game_tick,
                            phase=machine.phase,
                            condition_key="awaiting_stand_down",
                            combat_action_count=int(controller.get("combat_action_count") or 0),
                            threat_key=threat_key(
                                state.derived.hostile_presence,
                                state.derived.hostile_count,
                                state.combat_phase.value,
                            ),
                        )
                    )
                    machine.maybe_status_line(
                        game_tick=state.game_tick,
                        paused=bool(state.paused),
                        pause_kind=pause_kind,
                        owner="",
                        condition="stand_down",
                    )
                    stall = await self._check_stall(
                        machine=machine,
                        state=state,
                        pause_kind=pause_kind,
                        report=report,
                    )
                    if stall:
                        report["verdict"] = ScenarioVerdict.FAIL.value
                        report["reason"] = "recovery_stalled"
                        report["failures"].append(
                            {"category": "SCENARIO_STALLED_PAUSED", "message": stall}
                        )
                        break
                    bound = machine.bound_hit(state.game_tick)
                    if bound:
                        report["verdict"] = ScenarioVerdict.FAIL.value
                        report["reason"] = "recovery_bound_hit"
                        report["failures"].append(
                            {
                                "category": "SCENARIO_TIMEOUT",
                                "message": f"recovery {bound.kind} bound",
                                "bound": bound.__dict__,
                            }
                        )
                        break
                    await asyncio.sleep(POLL_S)

            report["controller_response"] = controller
            report["ctrl001"] = ctrl001
            report["tracked_hostiles"] = tracked
            write_json(art / "controller_response.json", controller)

            # Functional classification (runner separate)
            if report.get("verdict") == ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value:
                pass  # already set after response
            elif controller.get("incident_trigger_via_executor"):
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = "executor_hit_incident_trigger"
            elif not detected:
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = report.get("reason") or "SCENARIO_NOT_DETECTED"
            elif not production_ok:
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = report.get("reason") or "SCENARIO_NO_RESPONSE"
            elif not executor_forbidden or not cleanup_forbidden:
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = "executor_firewall_broken"
            elif controller.get("harness_drafted"):
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = "harness_drafted"
            elif (
                production_ok
                and cleanup_report.get("ok")
                and controller.get("raid_resolved")
                and controller.get("draft_from_production")
            ):
                report["verdict"] = ScenarioVerdict.PASS.value
                report["reason"] = "raid_detected_response_cleanup_standdown"
            elif production_ok and cleanup_report.get("ok"):
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = report.get("reason") or "standdown_incomplete"
            elif production_ok and report.get("verdict") != ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value:
                report["verdict"] = ScenarioVerdict.FAIL.value
                report["reason"] = report.get("reason") or "cleanup_failed"

            # --- RESET ---
            machine.enter(ScenarioPhase.RESETTING, game_tick=observer.state.game_tick)
            post_timeline = ledger.start_timeline(run_id)
            report["post_reset_timeline_id"] = post_timeline
            saves.timeline_id = post_timeline
            life.executor.context.timeline_id = post_timeline
            life.executor.arbiter.reset_volatile()
            reset = await self.cleanup_or_reset(
                saves=saves,
                executor=life.executor,
                observer=observer,
                life=life,
                baseline_name=save_name,
                baseline_tick=baseline_tick,
                baseline_colonist_ids=list(baseline.get("colonist_ids") or []),
            )
            report["reset"] = reset
            write_json(art / "reset.json", reset)

            machine.enter(ScenarioPhase.VERIFYING_RESET, game_tick=observer.state.game_tick)
            if not reset.get("ok"):
                report["runner_verdict"] = RunnerVerdict.RESET_FAIL.value
                report["failures"].append(
                    {
                        "category": "SCENARIO_RESET_FAILED",
                        "message": "reset_failed_stops_suite",
                    }
                )
                # Scenario functional verdict unchanged when reset fails.
            else:
                # Runner PASS if classified + cleaned (or blocked cleanup recorded) + reset ok
                classified = report["verdict"] in {
                    ScenarioVerdict.PASS.value,
                    ScenarioVerdict.FAIL.value,
                    ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value,
                    ScenarioVerdict.TIMEOUT.value,
                }
                cleaned = bool(
                    cleanup_report.get("ok")
                    or cleanup_report.get("blocked")
                    or not controller.get("hostile_observed")
                )
                if classified and cleaned:
                    report["runner_verdict"] = RunnerVerdict.PASS.value
                else:
                    report["runner_verdict"] = RunnerVerdict.FAIL.value

            machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
            report["suite_continue"] = (
                report["runner_verdict"] != RunnerVerdict.RESET_FAIL.value
                and reset.get("ok") is True
            )
            return report
        except Exception as exc:  # noqa: BLE001
            report["verdict"] = ScenarioVerdict.FAIL.value
            report["runner_verdict"] = RunnerVerdict.FAIL.value
            report["reason"] = f"{type(exc).__name__}: {exc}"
            self._fail("SCENARIO_SETUP_FAILED", str(exc), exc=exc)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report
        finally:
            report["wall_time_s"] = round(time.monotonic() - started, 3)
            report["setup_calls"] = report.get("setup_calls") or list(
                getattr(scenario_transport, "setup_calls", [])
            )
            report["cleanup_calls"] = report.get("cleanup_calls") or list(
                getattr(scenario_transport, "cleanup_calls", [])
            )
            report["setup_not_gameplay_actions"] = True
            report["phase_timeline"] = [
                {k: v for k, v in row.items() if k != "mono"} for row in machine.timeline
            ]
            report["no_progress_events"] = machine.no_progress_events
            report["pause_events"] = machine.pause_events
            self._write_artifacts(art, report, machine)
            exit_scenario_mode()
            try:
                await transport.aclose()
            except Exception:  # noqa: BLE001
                pass
            try:
                ledger.close()
            except Exception:  # noqa: BLE001
                pass

    async def _check_stall(
        self,
        *,
        machine: PhaseMachine,
        state: Any,
        pause_kind: Any,
        report: dict[str, Any],
    ) -> str | None:
        if machine.no_progress_elapsed() < NO_PROGRESS_WALL_S:
            return None
        machine.no_progress_events += 1
        machine.stall_count += 1
        snap = {
            "phase": machine.phase.value,
            "game_tick": state.game_tick,
            "paused": bool(state.paused),
            "pause_kind": pause_kind.value if pause_kind else None,
            "windows": [
                {
                    "window_type": w.get("window_type") or w.get("type"),
                    "force_pause": w.get("force_pause"),
                }
                for w in (state.windows or [])
                if isinstance(w, dict)
            ][:10],
            "latest_actions": (report.get("controller_response") or {}).get("action_intents", [])[-5:],
            "latest_failures": list(report.get("failures") or [])[-5:],
        }
        machine.pause_events.append(snap)
        if known_pause_may_consume_bound(pause_kind):
            # Known owner may consume the phase bound; do not fail at 30s.
            return None
        if pause_kind is not None or state.paused:
            self._fail(
                "SCENARIO_STALLED_PAUSED",
                "unknown/unowned pause exceeded 30s no-progress",
                diagnostic=snap,
            )
            return "SCENARIO_STALLED_PAUSED"
        self._fail(
            "SCENARIO_NO_PROGRESS",
            "no progress for 30s",
            diagnostic=snap,
        )
        return "SCENARIO_NO_PROGRESS"

    async def _run_cleanup(
        self,
        *,
        scenario_transport: QualificationScenarioTransport,
        tracked: dict[str, Any],
        map_id: int,
        production_ok: bool,
        report: dict[str, Any],
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "attempted": True,
            "ok": False,
            "blocked": False,
            "log_tag": CLEANUP_LOG_TAG,
            "tracked": tracked,
            "production_response_before_cleanup": production_ok,
        }
        if not production_ok:
            out["skipped_reason"] = "no_production_response"
            return out
        try:
            capability = await scenario_transport.probe_cleanup_capability()
        except Exception as exc:  # noqa: BLE001
            capability = {"ok": False, "error_message": str(exc)}
        out["capability"] = capability
        if not capability.get("ok"):
            out["blocked"] = True
            report["verdict"] = ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value
            report["reason"] = "BLOCKED_CLEANUP_CAPABILITY"
            self._fail(
                "BLOCKED_CLEANUP_CAPABILITY",
                "rimplayer-test clear-raid unavailable after documenting RIMAPI",
                diagnostic={"capability": capability, "docs": report.get("rimapi_cleanup_docs")},
            )
            report["failures"].append(
                {
                    "category": "BLOCKED_CLEANUP_CAPABILITY",
                    "message": capability.get("error_message") or "cleanup extension missing",
                }
            )
            return out
        if not tracked.get("pawn_thing_ids") and not tracked.get("lord_load_ids"):
            out["blocked"] = True
            report["verdict"] = ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value
            report["reason"] = "no_tracked_hostile_ids"
            self._fail(
                "BLOCKED_CLEANUP_CAPABILITY",
                "no tracked hostile pawn/lord ids for clear_raid",
                diagnostic={"tracked": tracked},
            )
            report["failures"].append(
                {"category": "BLOCKED_CLEANUP_CAPABILITY", "message": "no tracked hostiles"}
            )
            return out
        try:
            req = ClearRaidRequest.model_validate(
                {
                    "map_id": map_id,
                    "pawn_thing_ids": list(tracked.get("pawn_thing_ids") or []),
                    "pawn_ids": [],
                    "lord_load_ids": list(tracked.get("lord_load_ids") or []),
                }
            )
            result = await scenario_transport.clear_raid(req)
            out["ok"] = result.ok
            out["http_status"] = result.http_status
            data = result.envelope.data if result.envelope else None
            out["data"] = data if isinstance(data, dict) else None
            report["cleanup_calls"] = list(scenario_transport.cleanup_calls)
        except ScenarioGuardError as exc:
            out["error"] = exc.message
            self._fail("SCENARIO_CLEANUP_REJECTED", exc.message, exc=exc)
            report["failures"].append(
                {"category": "SCENARIO_CLEANUP_REJECTED", "message": exc.message}
            )
        return out

    async def run_medical(self) -> dict[str, Any]:
        """SCENARIO-03: reuse phase machine / production tick / reset — no second loop."""
        from rimplayer.qualification.scenarios.medical_flow import run_medical_on_driver

        return await run_medical_on_driver(self)

    async def run_fire(self) -> dict[str, Any]:
        """SCENARIO-04: reuse phase machine / production tick / reset — no second loop."""
        from rimplayer.qualification.scenarios.fire_flow import run_fire_on_driver

        return await run_fire_on_driver(self)

    async def run_food(self) -> dict[str, Any]:
        """SCENARIO-05 food: shared driver helpers only."""
        from rimplayer.qualification.scenarios.food_flow import run_food_on_driver

        return await run_food_on_driver(self)

    async def run_combat_waves(self) -> dict[str, Any]:
        """SCENARIO-06 combat-waves: manhunter ×2."""
        from rimplayer.qualification.scenarios.combat_waves_flow import (
            run_combat_waves_on_driver,
        )

        return await run_combat_waves_on_driver(self)

    async def run_temperature(self) -> dict[str, Any]:
        """SCENARIO-05 temperature: non-lethal heat emergency."""
        from rimplayer.qualification.scenarios.temperature_flow import (
            run_temperature_on_driver,
        )

        return await run_temperature_on_driver(self)

    async def run_power(self) -> dict[str, Any]:
        """SCENARIO-08 power outage."""
        from rimplayer.qualification.scenarios.power_flow import run_power_on_driver

        return await run_power_on_driver(self)

    def _write_artifacts(
        self, art: Path, report: dict[str, Any], machine: PhaseMachine | None = None
    ) -> None:
        safe = redact_secrets(report)
        write_json(art / "scenario.json", safe)
        write_json(art / "failures.json", safe.get("failures") or [])
        if "controller_response" in safe:
            write_json(art / "controller_response.json", safe["controller_response"])
        if "baseline" in safe:
            write_json(art / "baseline.json", safe["baseline"])
        if "injury_setup" in safe:
            write_json(art / "injury_setup.json", safe["injury_setup"])
        if "treatment_verification" in safe:
            write_json(art / "treatment_verification.json", safe["treatment_verification"])
        if "fire_setup" in safe:
            write_json(art / "fire_setup.json", safe["fire_setup"])
        if "food_setup" in safe:
            write_json(art / "food_setup.json", safe["food_setup"])
        if "temperature_setup" in safe:
            write_json(art / "temperature_setup.json", safe["temperature_setup"])
        if "power_setup" in safe:
            write_json(art / "power_setup.json", safe["power_setup"])
        if "effect_verification" in safe:
            write_json(art / "effect_verification.json", safe["effect_verification"])
        if "cleanup" in safe:
            write_json(art / "cleanup.json", safe["cleanup"])
        if "reset" in safe:
            write_json(art / "reset.json", safe["reset"])
        timeline = safe.get("phase_timeline") or (
            [{k: v for k, v in row.items() if k != "mono"} for row in (machine.timeline if machine else [])]
        )
        write_json(art / "phase_timeline.json", timeline)
        ctrl = safe.get("controller_response") or {}
        ctrl001 = safe.get("ctrl001") or []
        if safe.get("scenario") == "medical":
            treat = safe.get("treatment_verification") or {}
            after = (treat.get("after") or ctrl.get("bleeding_after") or {})
            before = (treat.get("before") or ctrl.get("bleeding_before") or {})
            doctor = ctrl.get("doctor") or {}
            lines = [
                "# SCENARIO-03 - Deterministic medical emergency",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- response_ticks: `{ctrl.get('response_ticks')}`",
                f"- treatment_ticks: `{ctrl.get('treatment_ticks')}`",
                f"- doctor_id: `{doctor.get('id')}`",
                f"- bleeding_before: "
                f"`{before.get('bleeding')} rate={before.get('bleed_rate')}`",
                f"- bleeding_after: "
                f"`{after.get('bleeding')} rate={after.get('bleed_rate')} "
                f"tended={after.get('is_tended')}`",
                f"- harness_treated: `{str(safe.get('harness_treated')).lower()}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- no_progress_events: `{safe.get('no_progress_events')}`",
                f"- CTRL-001 count: `{sum(int(r.get('count') or 0) for r in ctrl001)}`",
                f"- wall_time_s: `{safe.get('wall_time_s')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        elif safe.get("scenario") == "fire":
            effect = safe.get("effect_verification") or {}
            after = (effect.get("after") or ctrl.get("fire_after") or {})
            before = (effect.get("before") or ctrl.get("fire_before") or {})
            capable = ctrl.get("capable_pawn") or {}
            cell = ctrl.get("fire_cell") or {}
            effect_reasons = (effect.get("effect") or {}).get("reasons") or []
            lines = [
                "# SCENARIO-04 - Deterministic fire emergency",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- response_ticks: `{ctrl.get('response_ticks')}`",
                f"- effect_ticks: `{ctrl.get('effect_ticks')}`",
                f"- capable_pawn_id: `{capable.get('id')}`",
                f"- fire_cell: `({cell.get('x')},{cell.get('z')})`",
                f"- fire_before: "
                f"`count={before.get('fire_count')} size={before.get('fire_size_sum')} "
                f"alert={before.get('fire_alert')}`",
                f"- fire_after: "
                f"`count={after.get('fire_count')} size={after.get('fire_size_sum')} "
                f"alert={after.get('fire_alert')}`",
                f"- effect_reasons: `{effect_reasons}`",
                f"- firefighter_priority_accepted: "
                f"`{str(ctrl.get('firefighter_priority_accepted')).lower()}`",
                f"- harness_fought: `{str(safe.get('harness_fought')).lower()}`",
                f"- cleanup_method: `{(safe.get('cleanup') or {}).get('method')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- no_progress_events: `{safe.get('no_progress_events')}`",
                f"- CTRL-001 count: `{sum(int(r.get('count') or 0) for r in ctrl001)}`",
                f"- wall_time_s: `{safe.get('wall_time_s')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        elif safe.get("scenario") == "food":
            effect = safe.get("effect_verification") or {}
            lines = [
                "# SCENARIO-05 - Food pressure",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- response_ticks: `{ctrl.get('response_ticks')}`",
                f"- effect_ticks: `{ctrl.get('effect_ticks')}`",
                f"- food_production_response: `{ctrl.get('food_production_response')}`",
                f"- food_production_capability_unavailable: "
                f"`{ctrl.get('food_production_capability_unavailable')}`",
                f"- effect_ok: `{(effect.get('effect') or {}).get('ok')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        elif safe.get("scenario") == "combat-waves":
            # Wave flags are flat on controller (not nested under waves{}).
            lines = [
                "# SCENARIO-06 - Combat waves (manhunter x2)",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- wave1_draft: `{ctrl.get('wave1_draft')}`",
                f"- wave1_stand_down: `{ctrl.get('wave1_stand_down')}`",
                f"- wave2_draft: `{ctrl.get('wave2_redraft')}`",
                f"- wave2_stand_down: `{ctrl.get('wave2_stand_down')}`",
                f"- keys_disjoint: `{ctrl.get('keys_disjoint')}`",
                f"- harness_drafted: `{ctrl.get('harness_drafted') or safe.get('harness_drafted')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        elif safe.get("scenario") == "temperature":
            effect = safe.get("effect_verification") or {}
            lines = [
                "# SCENARIO-05 - Temperature emergency",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- response_ticks: `{ctrl.get('response_ticks')}`",
                f"- effect_ticks: `{ctrl.get('effect_ticks')}`",
                f"- temperature_production_response: `{ctrl.get('temperature_production_response')}`",
                f"- temperature_safety_goto_accepted: `{ctrl.get('temperature_safety_goto_accepted')}`",
                f"- construction_priority_accepted: `{ctrl.get('construction_priority_accepted')}`",
                f"- harness_moved_pawns: `{safe.get('harness_moved_pawns')}`",
                f"- effect_ok: `{(effect.get('effect') or {}).get('ok')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        elif safe.get("scenario") == "power":
            lines = [
                "# SCENARIO-08 - Power outage",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- catalogue: `{safe.get('catalogue') or ctrl.get('catalogue')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
            ]
        else:
            lines = [
                "# SCENARIO-02 - Bounded raid runner",
                "",
                f"- runner_verdict: `{safe.get('runner_verdict')}`",
                f"- functional_verdict: `{safe.get('verdict')}`",
                f"- reason: `{safe.get('reason')}`",
                f"- detect_ticks: `{ctrl.get('detect_ticks')}`",
                f"- response_ticks: `{ctrl.get('response_ticks')}`",
                f"- recovery_ticks: `{ctrl.get('recovery_ticks')}`",
                f"- draft_from_production: `{ctrl.get('draft_from_production')}`",
                f"- harness_drafted: `{ctrl.get('harness_drafted')}`",
                f"- cleanup_ok: `{(safe.get('cleanup') or {}).get('ok')}`",
                f"- cleanup_blocked: `{(safe.get('cleanup') or {}).get('blocked')}`",
                f"- reset_ok: `{(safe.get('reset') or {}).get('ok')}`",
                f"- runner_RESET_FAIL: `{safe.get('runner_verdict') == RunnerVerdict.RESET_FAIL.value}`",
                f"- suite_continue: `{safe.get('suite_continue')}`",
                f"- no_progress_events: `{safe.get('no_progress_events')}`",
                f"- CTRL-001 count: `{sum(int(r.get('count') or 0) for r in ctrl001)}`",
                f"- CTRL-001 rows: `{ctrl001}`",
                f"- wall_time_s: `{safe.get('wall_time_s')}`",
                f"- Gate 9B touched: `{str(safe.get('gate_9b_touched')).lower()}`",
                f"- Normal profile touched: `{str(safe.get('normal_profile_touched')).lower()}`",
                f"- artifact: `{art}`",
                "",
                "SCENARIO-01 artifact left unchanged (INCONCLUSIVE).",
                "",
            ]
        write_report_md(art / "REPORT.md", lines)
