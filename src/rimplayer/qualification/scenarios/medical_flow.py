"""SCENARIO-03 medical flow on the shared ScenarioDriver (no second control loop)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.combat import CombatDirector
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.intents import intent
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session, rimworld_pid
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, Priority
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.qualification.lifecycle import _build_runtime
from rimplayer.qualification.scenarios.artifacts import new_scenario_dir, write_json
from rimplayer.qualification.scenarios.dto import InjureRequest
from rimplayer.qualification.scenarios.guards import (
    ScenarioGuardError,
    assert_scenario_allowed,
    enter_scenario_mode,
    exit_scenario_mode,
)
from rimplayer.qualification.scenarios.injury_contract import (
    INJURE_ROUTE,
    PAWN_EDIT_HEALTH_ROUTE,
    injury_contract_artifact,
)
from rimplayer.qualification.scenarios.medical_helpers import (
    list_doctors,
    medical_detected,
    patient_snapshot,
    pick_patient,
    treatment_effect_observed,
    urgent_medical_alerts,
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


async def run_medical_on_driver(self: Any) -> dict[str, Any]:
    """Phased medical emergency on the shared ScenarioDriver helpers."""
    from rimplayer.qualification.scenarios import driver as driver_mod

    started = time.monotonic()
    art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "medical")
    self.artifact_dir = art
    contract = injury_contract_artifact()
    write_json(art / "contract.json", contract)
    machine = PhaseMachine()

    report: dict[str, Any] = {
        "scenario": "medical",
        "scenario_id": "SCENARIO-03",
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
            "ok": True,
            "method": "baseline_reload_only",
            "attempted": False,
            "note": "medical cleanup is baseline checkpoint reload, not admin heal",
        },
        "baseline": {},
        "injury_setup": {},
        "treatment_verification": {},
        "reset": {},
        "failures": [],
        "ctrl001": [],
        "harness_treated": False,
        "catalogue": {
            "SCN-001": "no-progress watchdog (30s)",
            "CTRL-001": "disabled Hauling/Hunting proposals (catalogue only)",
            "UX-001": "banner ASCII (SCENARIO-03)",
        },
        "wall_time_s": 0.0,
        "injury_docs": {
            "rimapi_edit_health_can_injure": False,
            "chosen_path": contract.get("chosen_path"),
            "edit_health_route": PAWN_EDIT_HEALTH_ROUTE,
            "injure_route": INJURE_ROUTE,
        },
    }

    enter_scenario_mode("medical")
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

        state0 = observer.state
        await observer.poll_strategic(force=True)
        state0 = observer.state
        patient = pick_patient(list(state0.pawns or []))
        if patient is None:
            report["reason"] = "no_eligible_patient"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report
        patient_id = int(patient.get("id") or patient.get("pawn_id") or 0)
        pre_patient = patient_snapshot(state0, patient_id)
        if (
            pre_patient.get("bleeding")
            or pre_patient.get("downed")
            or pre_patient.get("urgent_medical_alert")
        ):
            report["reason"] = "patient_not_healthy_at_baseline"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=pre_patient)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report
        if urgent_medical_alerts(list(state0.alerts or [])):
            report["reason"] = "urgent_medical_alert_at_baseline"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report
        baseline_gate = await self.ensure_baseline_ready(
            observer=observer,
            life=life,
            saves=saves,
            baseline_name=driver_mod.MEDICAL_BASELINE_SAVE,
            baseline_tick=int(snap["game_tick"]),
            baseline_colonist_ids=list(snap.get("colonist_ids") or []),
        )
        report["baseline_ready"] = baseline_gate
        write_json(art / "baseline_ready.json", baseline_gate)
        if not baseline_gate.get("ready"):
            reason = str(baseline_gate.get("reason") or "baseline_not_ready")
            report["reason"] = reason
            if reason == driver_mod.BASELINE_BLOCKED_DIALOG:
                report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
                report["failures"].append(
                    {"category": driver_mod.BASELINE_BLOCKED_DIALOG, "message": reason}
                )
            else:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                self._fail("SCENARIO_SETUP_FAILED", reason, diagnostic=baseline_gate)
                report["failures"].append(
                    {"category": "SCENARIO_SETUP_FAILED", "message": reason}
                )
            report["runner_verdict"] = baseline_gate.get("runner_verdict") or (
                RunnerVerdict.PASS.value
                if baseline_gate.get("suite_continue")
                else RunnerVerdict.FAIL.value
            )
            report["suite_continue"] = bool(baseline_gate.get("suite_continue"))
            report["reset"] = baseline_gate.get("reload") or {}
            if report["reset"]:
                write_json(art / "reset.json", report["reset"])
            return report

        state0 = observer.state
        doctors = list_doctors(list(state0.pawns or []), patient_id)

        machine.enter(ScenarioPhase.BASELINE, game_tick=int(state0.game_tick or snap["game_tick"]))
        baseline_tick = int(state0.game_tick or snap["game_tick"])
        save_name = await saves.save(
            life.executor, baseline_tick, driver_mod.MEDICAL_BASELINE_SAVE
        )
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
            "population": snap["population"],
            "map_id": snap.get("map_id") or 0,
            "patient_id": patient_id,
            "patient": pre_patient,
            "doctors": doctors,
            "program_state": baseline_gate.get("program_state") or "Playing",
            "heartbeat_healthy": bool(baseline_gate.get("heartbeat_healthy")),
            "ticks_advancing": bool(baseline_gate.get("ticks_advancing")),
            "baseline_ready_status": baseline_gate.get("status"),
        }
        report["baseline"] = baseline
        write_json(art / "baseline.json", baseline)

        # --- INJURE (qualification transport only) ---
        machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
        if contract.get("rimapi_edit_health", {}).get("can_add_bleed"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "unexpected_edit_health_can_injure"
            return report

        capability = await scenario_transport.probe_injure_capability()
        report["injure_capability"] = capability
        if not capability.get("ok"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "BLOCKED_API_CAPABILITY"
            self._fail(
                "BLOCKED_API_CAPABILITY",
                "rimplayer-test injure unavailable after documenting edit/health heal-only",
                diagnostic=capability,
            )
            report["failures"].append(
                {
                    "category": "BLOCKED_API_CAPABILITY",
                    "message": "injure extension missing",
                }
            )
            # Still reset below via finally-path reset attempt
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
            if not reset.get("ok"):
                report["runner_verdict"] = RunnerVerdict.RESET_FAIL.value
            else:
                report["runner_verdict"] = RunnerVerdict.PASS.value
            report["suite_continue"] = reset.get("ok") is True
            machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
            return report

        injure_req = InjureRequest.model_validate(
            {"pawn_id": patient_id, "map_id": int(baseline.get("map_id") or 0)}
        )
        try:
            injure_result = await scenario_transport.injure_colonist(injure_req)
        except ScenarioGuardError as exc:
            report["reason"] = exc.message
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            self._fail("SCENARIO_TRIGGER_REJECTED", exc.message, exc=exc)
            report["failures"].append(
                {"category": "SCENARIO_TRIGGER_REJECTED", "message": exc.message}
            )
            report["setup_calls"] = list(scenario_transport.setup_calls)
            return report

        report["setup_calls"] = list(scenario_transport.setup_calls)
        injure_data = (
            injure_result.envelope.data
            if injure_result.envelope and isinstance(injure_result.envelope.data, dict)
            else {}
        )
        report["injury_setup"] = {
            "ok": injure_result.ok,
            "http_status": injure_result.http_status,
            "body": injure_req.to_rimapi_body(),
            "response": injure_data,
            "log_tag": SETUP_LOG_TAG,
            "harness_treated": False,
        }
        write_json(art / "injury_setup.json", report["injury_setup"])
        # Hediffs live in strategic colonist rows; force refresh so detection sees the bleed
        # before the 5000-tick bound (strategic throttle is otherwise 20s / 3000 ticks).
        # Drop to speed 1: a forced strategic poll (includes /map/things) can take ~15s wall,
        # which at speed 3 burns the detection tick budget before the first observe returns.
        await life.executor.execute(
            intent(
                source=driver_mod.SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=int(observer.state.game_tick or 0),
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:medical:speed:1:{int(observer.state.game_tick or 0)}",
            )
        )
        await observer.poll_strategic(force=True)

        edit_health_forbidden = False
        try:
            authorize(
                "POST",
                PAWN_EDIT_HEALTH_ROUTE,
                semantic="set_draft",
                body={"pawn_id": patient_id, "heal_all_injuries": True},
            )
        except AuthorizationError:
            edit_health_forbidden = True
        injure_forbidden = False
        try:
            authorize(
                "POST",
                INJURE_ROUTE,
                semantic="set_draft",
                body={"pawn_id": patient_id, "map_id": 0},
            )
        except AuthorizationError:
            injure_forbidden = True
        report["executor_still_forbids_edit_health"] = edit_health_forbidden
        report["executor_still_forbids_injure"] = injure_forbidden

        analyst = MapAnalyst()
        combat = CombatDirector(analyst)
        day0 = CrashlandedDay0(analyst)
        life.executor.arbiter.reset_volatile()

        controller: dict[str, Any] = {
            "medical_detected": False,
            "medical_production_response": False,
            "medical_tend_accepted": False,
            "medical_tend_attempted": False,
            "medical_action_count": 0,
            "action_intents": [],
            "executor_results": [],
            "executor_routes": [],
            "harness_treated": False,
            "harness_undrafted": False,
            "forbidden_route_via_executor": False,
            "detect_ticks": None,
            "response_ticks": None,
            "treatment_ticks": None,
            "bleeding_before": None,
            "bleeding_after": None,
            "doctor": doctors[0] if doctors else None,
        }
        ctrl001: list[dict[str, Any]] = []
        start_tick = observer.state.game_tick
        pid = rimworld_pid()
        detected = False
        production_ok = False
        treatment_ok = False
        stalled_out = False
        bleeding_at_detect: dict[str, Any] | None = None
        bleeding_at_response: dict[str, Any] | None = None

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
                force_strategic=True,
            )
            med = patient_snapshot(state, patient_id)
            if medical_detected(med):
                if not detected:
                    detected = True
                    controller["medical_detected"] = True
                    controller["detect_ticks"] = state.game_tick - start_tick
                    bleeding_at_detect = med
                    controller["bleeding_before"] = {
                        "bleeding": med.get("bleeding"),
                        "bleed_rate": med.get("bleed_rate"),
                    }

            pause_kind = classify_pause(
                paused=bool(state.paused),
                windows=list(state.windows or []),
                lifecycle_owned=True,
            )
            condition = "bleeding" if detected else "awaiting_bleed"
            machine.note_progress(
                ProgressSnapshot(
                    game_tick=state.game_tick,
                    phase=machine.phase,
                    condition_key=condition,
                    combat_action_count=int(controller.get("medical_action_count") or 0),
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
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "MEDICAL_NOT_DETECTED"
                report["failures"].append(
                    {"category": "MEDICAL_NOT_DETECTED", "message": stall}
                )
                break
            bound = machine.bound_hit(state.game_tick)
            if bound:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "MEDICAL_NOT_DETECTED"
                self._fail(
                    "MEDICAL_NOT_DETECTED",
                    "no bleeding/medical alert within detection bound",
                    diagnostic=controller,
                )
                report["failures"].append(
                    {
                        "category": "MEDICAL_NOT_DETECTED",
                        "message": f"{bound.kind} bound hit",
                        "bound": bound.__dict__,
                    }
                )
                break
            if rimworld_pid() != pid:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "rimworld_pid_changed"
                break
            await asyncio.sleep(POLL_S)

        # --- RESPONSE (production medical_tend only) ---
        if detected and not stalled_out and report.get("reason") not in {
            "MEDICAL_NOT_DETECTED",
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
                    force_strategic=True,
                )
                if controller.get("medical_production_response") and controller.get(
                    "medical_tend_accepted"
                ):
                    production_ok = True
                    controller["response_ticks"] = state.game_tick - start_tick
                    bleeding_at_response = patient_snapshot(state, patient_id)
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
                        condition_key="awaiting_medical_tend",
                        combat_action_count=int(controller.get("medical_action_count") or 0),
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
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "MEDICAL_NO_RESPONSE"
                    report["failures"].append(
                        {"category": "MEDICAL_NO_RESPONSE", "message": stall}
                    )
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "MEDICAL_NO_RESPONSE"
                    self._fail(
                        "MEDICAL_NO_RESPONSE",
                        "no production medical_tend within bound",
                        diagnostic=controller,
                    )
                    report["failures"].append(
                        {
                            "category": "MEDICAL_NO_RESPONSE",
                            "message": f"{bound.kind} bound hit",
                            "bound": bound.__dict__,
                        }
                    )
                    break
                await asyncio.sleep(POLL_S)

        # --- TREATMENT OBSERVATION (accepted action alone is not PASS) ---
        treatment_report: dict[str, Any] = {"ok": False}
        if production_ok and not stalled_out:
            machine.enter(
                ScenarioPhase.WAITING_FOR_RECOVERY,
                game_tick=observer.state.game_tick,
            )
            before = bleeding_at_response or bleeding_at_detect or pre_patient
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
                after = patient_snapshot(state, patient_id)
                effect = treatment_effect_observed(before, after)
                if effect.get("ok"):
                    treatment_ok = True
                    controller["treatment_ticks"] = state.game_tick - start_tick
                    controller["bleeding_after"] = {
                        "bleeding": after.get("bleeding"),
                        "bleed_rate": after.get("bleed_rate"),
                        "is_tended": after.get("is_tended"),
                    }
                    treatment_report = {
                        "ok": True,
                        "before": before,
                        "after": after,
                        "effect": effect,
                        "accepted_action_alone_not_pass": True,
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
                        condition_key=f"treat:{after.get('bleed_rate')}:{after.get('is_tended')}",
                        combat_action_count=int(controller.get("medical_action_count") or 0),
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
                    condition="treatment_observe",
                )
                stall = await self._check_stall(
                    machine=machine,
                    state=state,
                    pause_kind=pause_kind,
                    report=report,
                )
                if stall:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "MEDICAL_NO_TREATMENT_EFFECT"
                    report["failures"].append(
                        {"category": "MEDICAL_NO_TREATMENT_EFFECT", "message": stall}
                    )
                    treatment_report = {
                        "ok": False,
                        "before": before,
                        "after": after,
                        "effect": effect,
                        "stall": stall,
                    }
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = "MEDICAL_NO_TREATMENT_EFFECT"
                    self._fail(
                        "MEDICAL_NO_TREATMENT_EFFECT",
                        "no fresh treatment effect within observation bound",
                        diagnostic={"before": before, "after": after, "effect": effect},
                    )
                    report["failures"].append(
                        {
                            "category": "MEDICAL_NO_TREATMENT_EFFECT",
                            "message": f"{bound.kind} bound hit",
                            "bound": bound.__dict__,
                        }
                    )
                    treatment_report = {
                        "ok": False,
                        "before": before,
                        "after": after,
                        "effect": effect,
                    }
                    break
                await asyncio.sleep(POLL_S)

        report["treatment_verification"] = treatment_report
        write_json(art / "treatment_verification.json", treatment_report)
        report["controller_response"] = controller
        report["ctrl001"] = ctrl001
        report["harness_treated"] = bool(controller.get("harness_treated"))
        write_json(art / "controller_response.json", controller)

        # Functional classification (runner separate)
        if controller.get("forbidden_route_via_executor"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "executor_hit_forbidden_injury_route"
        elif controller.get("harness_treated") or controller.get("harness_undrafted"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "harness_forced_treatment"
        elif not edit_health_forbidden or not injure_forbidden:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "executor_firewall_broken"
        elif not detected:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "MEDICAL_NOT_DETECTED"
        elif not production_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "MEDICAL_NO_RESPONSE"
        elif not treatment_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "MEDICAL_NO_TREATMENT_EFFECT"
        else:
            report["verdict"] = driver_mod.ScenarioVerdict.PASS.value
            report["reason"] = "medical_detected_response_treatment_verified"

        # --- RESET (baseline reload; not admin heal) ---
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
        # Strengthen medical reset: patient must not be bleeding after reload.
        if reset.get("ok"):
            post = await observer.poll_fast()
            await observer.poll_strategic(force=True)
            post = observer.state
            post_patient = patient_snapshot(post, patient_id)
            reset["patient_after"] = post_patient
            if post_patient.get("bleeding") or post_patient.get("urgent_medical_alert"):
                reset["ok"] = False
                reset["reason"] = "patient_still_injured_after_reload"
                self._fail(
                    "SCENARIO_RESET_FAILED",
                    "baseline reload left patient injured",
                    diagnostic=post_patient,
                )
            drafted = [
                int(p.get("id") or 0)
                for p in (post.pawns or [])
                if pawn_draft_flag(p) is True and int(p.get("id") or 0) > 0
            ]
            reset["drafted_after"] = drafted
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
        else:
            classified = report["verdict"] in {
                driver_mod.ScenarioVerdict.PASS.value,
                driver_mod.ScenarioVerdict.FAIL.value,
                driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value,
                driver_mod.ScenarioVerdict.TIMEOUT.value,
            }
            report["runner_verdict"] = (
                RunnerVerdict.PASS.value if classified else RunnerVerdict.FAIL.value
            )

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
        if scenario_transport is not None:
            report["setup_calls"] = report.get("setup_calls") or list(
                scenario_transport.setup_calls
            )
            report["cleanup_calls"] = report.get("cleanup_calls") or list(
                scenario_transport.cleanup_calls
            )
        report["setup_not_gameplay_actions"] = True
        report["phase_timeline"] = [
            {k: v for k, v in row.items() if k != "mono"} for row in machine.timeline
        ]
        report["no_progress_events"] = machine.no_progress_events
        report["pause_events"] = machine.pause_events
        report["harness_treated"] = bool(
            report.get("harness_treated")
            or (report.get("controller_response") or {}).get("harness_treated")
        )
        self._write_artifacts(art, report, machine)
        exit_scenario_mode()
        if transport is not None:
            try:
                await transport.aclose()
            except Exception:  # noqa: BLE001
                pass
        if ledger is not None:
            try:
                ledger.close()
            except Exception:  # noqa: BLE001
                pass
