"""SCENARIO-05 food flow on the shared ScenarioDriver (no second control loop).

Harness never cooks/hunts/grows/restores meals. Cleanup = baseline reload only.
Food effect bound is 90s / 15000 ticks via PhaseMachine.bound_override.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.combat import CombatDirector
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.intents import intent
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, Priority
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.production import food_candidate_feasibility
from rimplayer.qualification.lifecycle import _build_runtime
from rimplayer.qualification.scenarios.artifacts import new_scenario_dir, write_json
from rimplayer.qualification.scenarios.food_contract import (
    FOOD_DEPLETE_ROUTE,
    FOOD_EFFECT_TICKS,
    FOOD_EFFECT_WALL_S,
    FoodDepleteRequest,
    food_contract_artifact,
    rimapi_has_documented_food_deplete,
)
from rimplayer.qualification.scenarios.food_helpers import (
    classify_food_effect_miss,
    food_effect_observed,
    food_pressure_detected,
    food_response_observed,
    food_snapshot,
    list_food_capable,
)
from rimplayer.qualification.scenarios.guards import (
    ScenarioGuardError,
    assert_scenario_allowed,
    enter_scenario_mode,
    exit_scenario_mode,
)
from rimplayer.qualification.scenarios.phases import (
    POLL_S,
    PhaseMachine,
    ProgressSnapshot,
    RunnerVerdict,
    ScenarioPhase,
    classify_pause,
    threat_key,
)
from rimplayer.qualification.scenarios.transport import (
    SETUP_LOG_TAG,
    QualificationScenarioTransport,
)
from rimplayer.state import pawn_draft_flag

FOOD_BASELINE_SAVE = "rimplayer_scenario_food_baseline"
SURVIVAL_PACK_BASELINE_SAVE = "rimplayer_survival_pack_baseline"


async def run_food_on_driver(self: Any) -> dict[str, Any]:
    """Phased food pressure on shared ScenarioDriver helpers."""
    from rimplayer.qualification.scenarios import driver as driver_mod

    started = time.monotonic()
    art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "food")
    self.artifact_dir = art
    contract = food_contract_artifact()
    write_json(art / "contract.json", contract)
    machine = PhaseMachine()

    report: dict[str, Any] = {
        "scenario": "food",
        "scenario_id": "SCENARIO-05",
        "verdict": driver_mod.ScenarioVerdict.INCONCLUSIVE.value,
        "runner_verdict": RunnerVerdict.FAIL.value,
        "gate_9b_touched": False,
        "normal_profile_touched": False,
        "artifact_dir": str(art),
        "contract_capability": contract.get("capability"),
        "harness_capability": contract.get("harness_capability"),
        "setup_calls": [],
        "cleanup_calls": [],
        "controller_response": {},
        "cleanup": {
            "ok": False,
            "method": "baseline_reload",
            "attempted": False,
            "note": "No admin meal restore; reset is checkpoint reload.",
        },
        "baseline": {},
        "food_setup": {},
        "effect_verification": {},
        "reset": {},
        "failures": [],
        "ctrl001": [],
        # Real defects only (list). A legend dict was ingested as FOOD_NOT_DETECTED /
        # FOOD_NO_RESPONSE / SCENARIO_RESET_FAILED despite reset_ok=true.
        "catalogue": [],
        "catalogue_legend": {
            "FOOD_NOT_DETECTED": "no pressure within detection bound",
            "FOOD_NO_RESPONSE": "no cook/grow/hunt priority within response bound",
            "FOOD_NO_EFFECT": "no food_days/meal/hunger/job effect within 90s/15000",
            "FOOD_ACTION_SPAM_NO_JOB": (
                "priority SUCCESS without tree_harvest/safe_hunt/food job/inventory/hunger progress"
            ),
            "FOOD_BLOCKED_NO_FEASIBLE_SOURCE": (
                "no feasible harvest/hunt/cook/grow path — not an infinite priority loop"
            ),
            "FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE": "bill_add CAPABILITY_MISSING",
            "SCENARIO_RESET_FAILED": "baseline reload failed — stop suite",
        },
        "wall_time_s": 0.0,
    }

    enter_scenario_mode("food")
    scenario_transport: QualificationScenarioTransport | None = None
    transport = None
    ledger = None
    try:
        assert_scenario_allowed(self.settings, require_cli=True)
    except ScenarioGuardError as exc:
        report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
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
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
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

        await observer.poll_strategic(force=True)
        state0 = observer.state
        pre_food = food_snapshot(state0)
        capable = list_food_capable(list(state0.pawns or []))
        if not capable:
            report["reason"] = "no_food_capable_pawn"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report

        await life.executor.execute(
            intent(
                source=driver_mod.SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": driver_mod.PLAY_SPEED}},
                created_game_tick=snap["game_tick"],
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:food:speed:{driver_mod.PLAY_SPEED}",
            )
        )

        machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
        baseline_tick = int(snap["game_tick"])
        save_label = (
            SURVIVAL_PACK_BASELINE_SAVE
            if getattr(self, "survival_pack_mode", False)
            else FOOD_BASELINE_SAVE
        )
        if getattr(self, "survival_pack_mode", False) and getattr(
            self, "pack_baseline_name", None
        ):
            save_label = str(self.pack_baseline_name)
        save_name = await saves.save(life.executor, baseline_tick, save_label)
        if not save_name:
            report["reason"] = "baseline_save_failed"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"])
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report

        drafted = [
            int(p.get("id") or 0)
            for p in (state0.pawns or [])
            if isinstance(p, dict) and pawn_draft_flag(p) is True and int(p.get("id") or 0) > 0
        ]
        baseline = {
            "save_name": save_name,
            "game_tick": baseline_tick,
            "colonist_ids": snap["colonist_ids"],
            "drafted_ids": drafted,
            "alerts": snap["alerts"],
            "population": snap["population"],
            "map_id": snap.get("map_id") or state0.map_id or 0,
            "food": pre_food,
            "food_capable": capable,
            "program_state": "Playing",
            "heartbeat_healthy": True,
        }
        report["baseline"] = baseline
        write_json(art / "baseline.json", baseline)
        pawns_before_setup = [p for p in (state0.pawns or []) if isinstance(p, dict)]

        machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
        if rimapi_has_documented_food_deplete():
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "unexpected_rimapi_food_deplete"
            return report

        capability = await scenario_transport.probe_food_capability()
        report["food_capability"] = capability
        if not capability.get("ok"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "BLOCKED_API_CAPABILITY"
            self._fail(
                "BLOCKED_API_CAPABILITY",
                "rimplayer-test food-deplete unavailable",
                diagnostic=capability,
            )
            report["failures"].append(
                {"category": "BLOCKED_API_CAPABILITY", "message": "food-deplete missing"}
            )
            machine.enter(ScenarioPhase.RESETTING, game_tick=observer.state.game_tick)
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
            report["runner_verdict"] = (
                RunnerVerdict.RESET_FAIL.value if not reset.get("ok") else RunnerVerdict.PASS.value
            )
            report["suite_continue"] = reset.get("ok") is True
            machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
            return report

        deplete_req = FoodDepleteRequest.model_validate(
            {
                "map_id": int(baseline.get("map_id") or 0),
                "remove_meals": True,
                "keep_raw": True,
            }
        )
        try:
            deplete_result = await scenario_transport.deplete_food(deplete_req)
        except ScenarioGuardError as exc:
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = exc.message
            report["failures"].append(
                {"category": "BLOCKED_API_CAPABILITY", "message": exc.message}
            )
            machine.enter(ScenarioPhase.RESETTING, game_tick=observer.state.game_tick)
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
            report["runner_verdict"] = (
                RunnerVerdict.RESET_FAIL.value if not reset.get("ok") else RunnerVerdict.PASS.value
            )
            report["suite_continue"] = reset.get("ok") is True
            machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
            return report

        report["setup_calls"] = list(scenario_transport.setup_calls)
        deplete_data = (
            deplete_result.envelope.data
            if deplete_result.envelope and isinstance(deplete_result.envelope.data, dict)
            else {}
        )
        report["food_setup"] = {
            "ok": deplete_result.ok,
            "http_status": deplete_result.http_status,
            "body": deplete_req.to_rimapi_body(),
            "response": deplete_data,
            "log_tag": SETUP_LOG_TAG,
        }
        write_json(art / "food_setup.json", report["food_setup"])

        await life.executor.execute(
            intent(
                source=driver_mod.SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=int(observer.state.game_tick or 0),
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:food:speed:1:{int(observer.state.game_tick or 0)}",
            )
        )
        await observer.poll_strategic(force=True)

        food_forbidden = False
        try:
            authorize(
                "POST",
                FOOD_DEPLETE_ROUTE,
                semantic="set_draft",
                body={"map_id": 0, "remove_meals": True, "keep_raw": True, "hunger_level": 0.35},
            )
        except AuthorizationError:
            food_forbidden = True
        report["executor_still_forbids_food_deplete"] = food_forbidden

        analyst = MapAnalyst()
        combat = CombatDirector(analyst)
        day0 = CrashlandedDay0(analyst)
        life.executor.arbiter.reset_volatile()

        controller: dict[str, Any] = {
            "food_detected": False,
            "food_production_response": False,
            "food_work_priority_accepted": False,
            "food_production_capability_unavailable": False,
            "food_action_count": 0,
            "action_intents": [],
            "executor_results": [],
            "executor_routes": [],
            "catalogue": [],
            "forbidden_route_via_executor": False,
            "detect_ticks": None,
            "response_ticks": None,
            "effect_ticks": None,
            "food_before": pre_food,
            "capable_pawn": capable[0] if capable else None,
        }
        ctrl001: list[dict[str, Any]] = []
        start_tick = observer.state.game_tick
        detected = False
        production_ok = False
        effect_ok = False
        stalled_out = False
        food_at_detect: dict[str, Any] | None = None
        food_at_response: dict[str, Any] | None = None
        pawns_at_response: list[dict[str, Any]] = []

        machine.enter(ScenarioPhase.WAITING_FOR_DETECTION, game_tick=observer.state.game_tick)
        while True:
            state = await self._production_tick(
                observer=observer,
                life=life,
                analyst=analyst,
                combat=combat,
                day0=day0,
                controller=controller,
                ctrl001=ctrl001,
                force_strategic=True,
            )
            fsnap = food_snapshot(state)
            if food_pressure_detected(fsnap, baseline=pre_food):
                if not detected:
                    detected = True
                    controller["food_detected"] = True
                    controller["detect_ticks"] = state.game_tick - start_tick
                    food_at_detect = fsnap
            pause_kind = classify_pause(
                paused=bool(state.paused),
                windows=list(state.windows or []),
                lifecycle_owned=True,
            )
            machine.note_progress(
                ProgressSnapshot(
                    game_tick=state.game_tick,
                    phase=machine.phase,
                    condition_key="food" if detected else "awaiting_food",
                    combat_action_count=int(controller.get("food_action_count") or 0),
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
                condition="food" if detected else "awaiting_food",
            )
            if detected:
                break
            stall = await self._check_stall(
                machine=machine, state=state, pause_kind=pause_kind, report=report
            )
            if stall:
                stalled_out = True
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "FOOD_NOT_DETECTED"
                report["failures"].append({"category": "FOOD_NOT_DETECTED", "message": stall})
                break
            bound = machine.bound_hit(state.game_tick)
            if bound:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "FOOD_NOT_DETECTED"
                report["failures"].append(
                    {
                        "category": "FOOD_NOT_DETECTED",
                        "message": f"{bound.kind} bound hit",
                        "bound": bound.__dict__,
                    }
                )
                break
            await asyncio.sleep(POLL_S)

        if detected and not stalled_out:
            machine.enter(ScenarioPhase.WAITING_FOR_RESPONSE, game_tick=observer.state.game_tick)
            while True:
                state = await self._production_tick(
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                    force_strategic=True,
                )
                pawns_after = [p for p in (state.pawns or []) if isinstance(p, dict)]
                response = food_response_observed(
                    pawns_before=pawns_before_setup,
                    pawns_after=pawns_after,
                    executor_results=list(controller.get("executor_results") or []),
                )
                if response.get("catalogue"):
                    controller["catalogue"].extend(response["catalogue"])
                    controller["food_production_capability_unavailable"] = True
                if controller.get("food_production_response") or response.get("ok"):
                    production_ok = True
                    controller["food_production_response"] = True
                    controller["response_ticks"] = state.game_tick - start_tick
                    food_at_response = food_snapshot(state)
                    pawns_at_response = pawns_after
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
                        condition_key="awaiting_food_response",
                        combat_action_count=int(controller.get("food_action_count") or 0),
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
                    machine=machine, state=state, pause_kind=pause_kind, report=report
                )
                if stall:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "FOOD_NO_RESPONSE"
                    report["failures"].append({"category": "FOOD_NO_RESPONSE", "message": stall})
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "FOOD_NO_RESPONSE"
                    report["failures"].append(
                        {
                            "category": "FOOD_NO_RESPONSE",
                            "message": f"{bound.kind} bound hit",
                            "bound": bound.__dict__,
                        }
                    )
                    break
                await asyncio.sleep(POLL_S)

        effect_report: dict[str, Any] = {
            "ok": False,
            "accepted_action_result_alone_not_pass": True,
        }
        if production_ok and not stalled_out:
            machine.enter(
                ScenarioPhase.WAITING_FOR_RECOVERY,
                game_tick=observer.state.game_tick,
                bound_override=(FOOD_EFFECT_WALL_S, FOOD_EFFECT_TICKS),
            )
            before = food_at_response or food_at_detect or pre_food
            pawns_before = pawns_at_response or pawns_before_setup
            while True:
                state = await self._production_tick(
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                    force_strategic=True,
                )
                after = food_snapshot(state)
                pawns_after = [p for p in (state.pawns or []) if isinstance(p, dict)]
                effect = food_effect_observed(
                    before,
                    after,
                    pawns_before=pawns_before,
                    pawns_after=pawns_after,
                    executor_results=list(controller.get("executor_results") or []),
                )
                if effect.get("ok"):
                    effect_ok = True
                    controller["effect_ticks"] = state.game_tick - start_tick
                    effect_report = {
                        "ok": True,
                        "before": before,
                        "after": after,
                        "effect": effect,
                        "accepted_action_result_alone_not_pass": True,
                    }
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
                        condition_key="awaiting_food_effect",
                        combat_action_count=int(controller.get("food_action_count") or 0),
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
                    condition="awaiting_effect",
                )
                stall = await self._check_stall(
                    machine=machine, state=state, pause_kind=pause_kind, report=report
                )
                if stall:
                    miss = classify_food_effect_miss(
                        effect=effect,
                        executor_results=list(controller.get("executor_results") or []),
                        action_intents=list(controller.get("action_intents") or []),
                        food_action_count=int(controller.get("food_action_count") or 0),
                        feasibility=food_candidate_feasibility(state),
                    )
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "FOOD_NO_EFFECT"
                    report["failures"].append(
                        {
                            "category": "FOOD_NO_EFFECT",
                            "classification": miss["classification"],
                            "message": stall,
                        }
                    )
                    effect_report = {
                        "ok": False,
                        "before": before,
                        "after": after,
                        "effect": effect,
                        "classification": miss,
                        "accepted_action_result_alone_not_pass": True,
                    }
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    miss = classify_food_effect_miss(
                        effect=effect,
                        executor_results=list(controller.get("executor_results") or []),
                        action_intents=list(controller.get("action_intents") or []),
                        food_action_count=int(controller.get("food_action_count") or 0),
                        feasibility=food_candidate_feasibility(state),
                    )
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "FOOD_NO_EFFECT"
                    report["failures"].append(
                        {
                            "category": "FOOD_NO_EFFECT",
                            "classification": miss["classification"],
                            "message": f"{bound.kind} bound hit",
                            "bound": bound.__dict__,
                        }
                    )
                    effect_report = {
                        "ok": False,
                        "before": before,
                        "after": after,
                        "effect": effect,
                        "classification": miss,
                        "accepted_action_result_alone_not_pass": True,
                    }
                    break
                await asyncio.sleep(POLL_S)

        report["effect_verification"] = effect_report
        write_json(art / "effect_verification.json", effect_report)
        report["controller_response"] = controller
        report["ctrl001"] = ctrl001
        write_json(art / "controller_response.json", controller)

        machine.enter(ScenarioPhase.TEST_CONDITION_CLEAR, game_tick=observer.state.game_tick)
        cleanup_report: dict[str, Any] = {
            "attempted": True,
            "ok": True,
            "method": "baseline_reload_deferred",
            "controller_success": False,
            "note": "No admin meal restore",
        }
        report["cleanup"] = cleanup_report
        write_json(art / "cleanup.json", cleanup_report)

        if controller.get("forbidden_route_via_executor") or not food_forbidden:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "executor_firewall_broken"
        elif not detected:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "FOOD_NOT_DETECTED"
        elif not production_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "FOOD_NO_RESPONSE"
        elif not effect_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "FOOD_NO_EFFECT"
        else:
            report["verdict"] = driver_mod.ScenarioVerdict.PASS.value
            report["reason"] = "food_detected_response_effect"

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
                {"category": "SCENARIO_RESET_FAILED", "message": "reset_failed_stops_suite"}
            )
        else:
            report["runner_verdict"] = RunnerVerdict.PASS.value
        machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
        report["suite_continue"] = (
            report["runner_verdict"] != RunnerVerdict.RESET_FAIL.value
            and reset.get("ok") is True
        )
        return report
    except Exception as exc:  # noqa: BLE001
        report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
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
            getattr(scenario_transport, "setup_calls", []) if scenario_transport else []
        )
        report["cleanup_calls"] = report.get("cleanup_calls") or list(
            getattr(scenario_transport, "cleanup_calls", []) if scenario_transport else []
        )
        report["phase_timeline"] = [
            {k: v for k, v in row.items() if k != "mono"} for row in machine.timeline
        ]
        report["no_progress_events"] = machine.no_progress_events
        report["pause_events"] = machine.pause_events
        self._write_artifacts(art, report, machine)
        exit_scenario_mode()
        try:
            if transport is not None:
                await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        try:
            if ledger is not None:
                ledger.close()
        except Exception:  # noqa: BLE001
            pass
