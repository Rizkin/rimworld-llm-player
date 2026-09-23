"""SCENARIO-05 temperature flow on the shared ScenarioDriver (no second control loop).

Heat-only by default. Cold subcase only when set-temperature + baseline reload are
both available (see temperature_contract). Harness never moves pawns for the
controller. No production response = functional FAIL (catalogue); suite continues
if reset succeeds.

Transport / driver / bridge hooks are coordinator-owned — this module calls them
via hasattr and records BLOCKED_API_CAPABILITY when missing.
"""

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
from rimplayer.qualification.scenarios.temperature_contract import (
    CLEAR_TEMPERATURE_ROUTE,
    SET_TEMPERATURE_ROUTE,
    rimapi_has_documented_temperature_set,
    temperature_contract_artifact,
)
from rimplayer.qualification.scenarios.temperature_dto import (
    HEAT_EMERGENCY_C,
    ClearTemperatureRequest,
    CreateTemperatureShelterFixtureRequest,
    DestroyTemperatureShelterFixtureRequest,
    SetTemperatureRequest,
)
from rimplayer.qualification.scenarios.temperature_helpers import (
    classify_temperature_effect_miss,
    list_construction_capable,
    note_temperature_production_response,
    note_temperature_safety_blocked,
    shelter_fixture_ids_from_payload,
    temperature_detected,
    temperature_effect_observed,
    temperature_snapshot,
)
from rimplayer.qualification.scenarios.transport import (
    SETUP_LOG_TAG,
    QualificationScenarioTransport,
)
from rimplayer.state import compute_derived, pawn_draft_flag
from rimplayer.temperature_safety import TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION

TEMPERATURE_BASELINE_SAVE = "rimplayer_scenario_temperature_baseline"
SURVIVAL_PACK_BASELINE_SAVE = "rimplayer_survival_pack_baseline"


def _note_response_from_state(
    controller: dict[str, Any],
    *,
    baseline_prios: dict[Any, Any],
    snap: dict[str, Any],
) -> bool:
    """Observe Construction priority boost without requiring driver Construction tracking."""
    if note_temperature_production_response(controller):
        return True
    after_prios = snap.get("construction_priorities") or {}
    for pid, after_prio in after_prios.items():
        if after_prio is None:
            continue
        try:
            after_i = int(after_prio)
        except (TypeError, ValueError):
            continue
        before_raw = baseline_prios.get(pid)
        try:
            before_i = int(before_raw) if before_raw is not None else 0
        except (TypeError, ValueError):
            before_i = 0
        # RimWorld: 1 = highest. Reflexes set Construction to 1 on temperature_emergency.
        if after_i == 1 and before_i != 1:
            controller["temperature_production_response"] = True
            controller["construction_priority_accepted"] = True
            controller["temperature_response_kind"] = "set_work_priority"
            controller["temperature_response_source"] = "observed_state"
            controller["temperature_action_count"] = int(
                controller.get("temperature_action_count") or 0
            ) + 1
            return True
    return bool(controller.get("temperature_production_response"))


async def _probe_temperature_capability(scenario_transport: Any) -> dict[str, Any]:
    if hasattr(scenario_transport, "probe_temperature_capability"):
        result = await scenario_transport.probe_temperature_capability()
        return result if isinstance(result, dict) else {"ok": False, "error_message": "bad_probe"}
    return {
        "ok": False,
        "has_set_temperature": False,
        "has_clear_temperature": False,
        "error_message": "probe_temperature_capability not on QualificationScenarioTransport",
        "missing_shared_hook": True,
    }


async def _set_temperature(scenario_transport: Any, request: SetTemperatureRequest) -> Any:
    if hasattr(scenario_transport, "set_temperature"):
        return await scenario_transport.set_temperature(request)
    raise ScenarioGuardError(
        "BLOCKED_API_CAPABILITY",
        "set_temperature not on QualificationScenarioTransport (coordinator)",
    )


async def _clear_temperature(scenario_transport: Any, request: ClearTemperatureRequest) -> Any:
    if hasattr(scenario_transport, "clear_temperature"):
        return await scenario_transport.clear_temperature(request)
    raise ScenarioGuardError(
        "BLOCKED_API_CAPABILITY",
        "clear_temperature not on QualificationScenarioTransport (coordinator)",
    )


async def _create_temperature_shelter_fixture(
    scenario_transport: Any, request: CreateTemperatureShelterFixtureRequest
) -> Any:
    if hasattr(scenario_transport, "create_temperature_shelter_fixture"):
        return await scenario_transport.create_temperature_shelter_fixture(request)
    raise ScenarioGuardError(
        "BLOCKED_API_CAPABILITY",
        "create_temperature_shelter_fixture not on QualificationScenarioTransport",
    )


async def _destroy_temperature_shelter_fixture(
    scenario_transport: Any, request: DestroyTemperatureShelterFixtureRequest
) -> Any:
    if hasattr(scenario_transport, "destroy_temperature_shelter_fixture"):
        return await scenario_transport.destroy_temperature_shelter_fixture(request)
    raise ScenarioGuardError(
        "BLOCKED_API_CAPABILITY",
        "destroy_temperature_shelter_fixture not on QualificationScenarioTransport",
    )


async def run_temperature_on_driver(self: Any) -> dict[str, Any]:
    """Phased non-lethal heat emergency on the shared ScenarioDriver helpers."""
    from rimplayer.qualification.scenarios import driver as driver_mod

    started = time.monotonic()
    art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "temperature")
    self.artifact_dir = art
    contract = temperature_contract_artifact()
    write_json(art / "contract.json", contract)
    machine = PhaseMachine()

    report: dict[str, Any] = {
        "scenario": "temperature",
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
            "method": None,
            "attempted": False,
            "note": "clear-temperature if available, else baseline reload; not controller success",
        },
        "baseline": {},
        "temperature_setup": {},
        "effect_verification": {},
        "reset": {},
        "failures": [],
        "ctrl001": [],
        "harness_moved_pawns": False,
        "subcases": {"heat": True, "cold": False},
        "catalogue": {
            "SCN-001": "no-progress watchdog (30s)",
            "TEMP-NOT-DETECTED": "heat emergency not observed within detection bound",
            "TEMP-NO-RESPONSE": "no production temperature response (FAIL catalogue)",
            "TEMP-NO-EFFECT": "response accepted but no colony effect observed",
            "CTRL-001": "disabled Hauling/Hunting proposals (catalogue only)",
            "UX-001": "banner ASCII (SCENARIO-05 temperature)",
        },
        "wall_time_s": 0.0,
        "temperature_docs": {
            "rimapi_has_documented_temperature_set": rimapi_has_documented_temperature_set(),
            "chosen_path": contract.get("chosen_path"),
            "set_route": SET_TEMPERATURE_ROUTE,
            "clear_route": CLEAR_TEMPERATURE_ROUTE,
            "heat_c": HEAT_EMERGENCY_C,
        },
    }

    enter_scenario_mode("temperature")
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
        pre_temp = temperature_snapshot(state0)
        if temperature_detected(pre_temp):
            report["reason"] = "temperature_emergency_at_baseline"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=pre_temp)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report

        save_label = (
            SURVIVAL_PACK_BASELINE_SAVE
            if getattr(self, "survival_pack_mode", False)
            else TEMPERATURE_BASELINE_SAVE
        )
        baseline_gate = await self.ensure_baseline_ready(
            observer=observer,
            life=life,
            saves=saves,
            baseline_name=save_label,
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
        capable = list_construction_capable(list(state0.pawns or []))
        if not capable:
            report["reason"] = "no_construction_capable_pawn"
            self._fail("SCENARIO_SETUP_FAILED", report["reason"], diagnostic=snap)
            report["failures"].append(
                {"category": "SCENARIO_SETUP_FAILED", "message": report["reason"]}
            )
            return report

        machine.enter(ScenarioPhase.BASELINE, game_tick=int(state0.game_tick or snap["game_tick"]))
        baseline_tick = int(state0.game_tick or snap["game_tick"])
        # Prefer survival-pack shared baseline name when coordinator pack is active.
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
            "temperature": pre_temp,
            "construction_capable": capable,
            "combat_phase": state0.combat_phase.value,
            "program_state": baseline_gate.get("program_state") or "Playing",
            "heartbeat_healthy": bool(baseline_gate.get("heartbeat_healthy")),
            "ticks_advancing": bool(baseline_gate.get("ticks_advancing")),
            "baseline_ready_status": baseline_gate.get("status"),
        }
        report["baseline"] = baseline
        write_json(art / "baseline.json", baseline)
        baseline_prios = dict(pre_temp.get("construction_priorities") or {})

        # --- SET HEAT ---
        machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
        if rimapi_has_documented_temperature_set():
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "unexpected_rimapi_temperature_set"
            return report

        capability = await _probe_temperature_capability(scenario_transport)
        report["temperature_capability"] = capability
        if not capability.get("ok"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
            report["reason"] = "BLOCKED_API_CAPABILITY"
            self._fail(
                "BLOCKED_API_CAPABILITY",
                "rimplayer-test set-temperature unavailable (no RIMAPI °C setter)",
                diagnostic=capability,
            )
            report["failures"].append(
                {
                    "category": "BLOCKED_API_CAPABILITY",
                    "message": "set-temperature extension missing",
                }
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

        # Optional PRE50 safe-fixture path (C029). Default off preserves blocked classification.
        shelter_meta: dict[str, Any] = {
            "attempted": False,
            "created": False,
            "enabled": bool(getattr(self, "temperature_safe_fixture", False)),
        }
        report["temperature_shelter_fixture"] = shelter_meta
        if shelter_meta["enabled"]:
            shelter_meta["attempted"] = True
            if not capability.get("has_temperature_shelter_fixture"):
                report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value
                report["reason"] = "temperature_shelter_fixture_unavailable"
                report["failures"].append(
                    {
                        "category": "BLOCKED_API_CAPABILITY",
                        "message": "create-temperature-shelter-fixture missing",
                    }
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
                    RunnerVerdict.RESET_FAIL.value
                    if not reset.get("ok")
                    else RunnerVerdict.PASS.value
                )
                report["suite_continue"] = reset.get("ok") is True
                machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
                return report
            try:
                shelter_req = CreateTemperatureShelterFixtureRequest.model_validate(
                    {"map_id": int(baseline.get("map_id") or 0)}
                )
                shelter_result = await _create_temperature_shelter_fixture(
                    scenario_transport, shelter_req
                )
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
                    RunnerVerdict.RESET_FAIL.value
                    if not reset.get("ok")
                    else RunnerVerdict.PASS.value
                )
                report["suite_continue"] = reset.get("ok") is True
                machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
                return report
            shelter_data = (
                shelter_result.envelope.data
                if getattr(shelter_result, "envelope", None)
                and isinstance(shelter_result.envelope.data, dict)
                else {}
            )
            ids = shelter_fixture_ids_from_payload(shelter_data)
            shelter_meta.update(
                {
                    "created": bool(getattr(shelter_result, "ok", False) and ids.get("safe_x") is not None),
                    "response": shelter_data,
                    **ids,
                }
            )
            report["temperature_shelter_fixture"] = shelter_meta
            write_json(art / "temperature_shelter_fixture.json", shelter_meta)
            await observer.poll_strategic(force=True)

        set_req = SetTemperatureRequest.model_validate(
            {
                "map_id": int(baseline.get("map_id") or 0),
                "temperature_c": HEAT_EMERGENCY_C,
                "mode": "heat",
            }
        )
        try:
            set_result = await _set_temperature(scenario_transport, set_req)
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

        report["setup_calls"] = list(getattr(scenario_transport, "setup_calls", []) or [])
        set_data = (
            set_result.envelope.data
            if getattr(set_result, "envelope", None)
            and isinstance(set_result.envelope.data, dict)
            else {}
        )
        report["temperature_setup"] = {
            "ok": bool(getattr(set_result, "ok", False)),
            "http_status": getattr(set_result, "http_status", None),
            "body": set_req.to_rimapi_body(),
            "response": set_data,
            "mode": "heat",
            "temperature_c": HEAT_EMERGENCY_C,
            "log_tag": SETUP_LOG_TAG,
            "harness_moved_pawns": False,
        }
        write_json(art / "temperature_setup.json", report["temperature_setup"])

        await life.executor.execute(
            intent(
                source=driver_mod.SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=int(observer.state.game_tick or 0),
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:temperature:speed:1:{int(observer.state.game_tick or 0)}",
            )
        )
        await observer.poll_strategic(force=True)
        # Recompute derived in case weather overlay landed.
        observer.state.derived = compute_derived(observer.state)

        set_forbidden = False
        try:
            authorize(
                "POST",
                SET_TEMPERATURE_ROUTE,
                semantic="set_draft",
                body={"map_id": 0, "temperature_c": 55.0, "mode": "heat"},
            )
        except AuthorizationError:
            set_forbidden = True
        clear_forbidden = False
        try:
            authorize(
                "POST",
                CLEAR_TEMPERATURE_ROUTE,
                semantic="set_draft",
                body={"map_id": 0, "temperature_c": 21.0},
            )
        except AuthorizationError:
            clear_forbidden = True
        # Until coordinator registers FORBIDDEN_ROUTES, treat missing forbid as shared gap.
        report["executor_still_forbids_set_temperature"] = set_forbidden
        report["executor_still_forbids_clear_temperature"] = clear_forbidden
        report["forbidden_routes_pending_coordinator"] = not (set_forbidden and clear_forbidden)

        analyst = MapAnalyst()
        combat = CombatDirector(analyst)
        day0 = CrashlandedDay0(analyst)
        life.executor.arbiter.reset_volatile()

        controller: dict[str, Any] = {
            "temperature_detected": False,
            "temperature_production_response": False,
            "construction_priority_accepted": False,
            "temperature_action_count": 0,
            "action_intents": [],
            "executor_results": [],
            "executor_routes": [],
            "harness_moved_pawns": False,
            "forbidden_route_via_executor": False,
            "detect_ticks": None,
            "response_ticks": None,
            "effect_ticks": None,
            "temperature_before": None,
            "temperature_after": None,
            "capable_pawn": capable[0] if capable else None,
            "mode": "heat",
        }
        ctrl001: list[dict[str, Any]] = []
        start_tick = observer.state.game_tick
        pid = rimworld_pid()
        detected = False
        production_ok = False
        effect_ok = False
        stalled_out = False
        temp_at_detect: dict[str, Any] | None = None
        temp_at_response: dict[str, Any] | None = None
        pawns_at_response: list[dict[str, Any]] = []

        async def production_tick_temp(**kwargs: Any) -> Any:
            state = await self._production_tick(**kwargs)
            # Ensure derived reflects weather temperature for detection/reflexes.
            state.derived = compute_derived(state)
            snap_now = temperature_snapshot(state)
            _note_response_from_state(
                kwargs["controller"],
                baseline_prios=baseline_prios,
                snap=snap_now,
            )
            # Flag harness pawn movement if scenario source moved pawns.
            for row in kwargs["controller"].get("action_intents") or []:
                if (
                    isinstance(row, dict)
                    and row.get("source") == driver_mod.SCENARIO_SOURCE
                    and row.get("kind") in {"goto", "direct_pawn_job", "set_draft"}
                ):
                    kwargs["controller"]["harness_moved_pawns"] = True
            for route in kwargs["controller"].get("executor_routes") or []:
                if "set-temperature" in str(route) or "clear-temperature" in str(route):
                    kwargs["controller"]["forbidden_route_via_executor"] = True
            return state

        # --- DETECTION ---
        machine.enter(
            ScenarioPhase.WAITING_FOR_DETECTION,
            game_tick=observer.state.game_tick,
        )
        while True:
            state = await production_tick_temp(
                observer=observer,
                life=life,
                analyst=analyst,
                combat=combat,
                day0=day0,
                controller=controller,
                ctrl001=ctrl001,
                force_strategic=True,
            )
            tsnap = temperature_snapshot(state)
            if temperature_detected(tsnap):
                if not detected:
                    detected = True
                    controller["temperature_detected"] = True
                    controller["detect_ticks"] = state.game_tick - start_tick
                    temp_at_detect = tsnap
                    controller["temperature_before"] = {
                        "temperature_c": tsnap.get("temperature_c"),
                        "temperature_emergency": tsnap.get("temperature_emergency"),
                        "mode": tsnap.get("mode"),
                    }

            pause_kind = classify_pause(
                paused=bool(state.paused),
                windows=list(state.windows or []),
                lifecycle_owned=True,
            )
            condition = "heat" if detected else "awaiting_heat"
            machine.note_progress(
                ProgressSnapshot(
                    game_tick=state.game_tick,
                    phase=machine.phase,
                    condition_key=condition,
                    combat_action_count=int(controller.get("temperature_action_count") or 0),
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
                report["reason"] = "TEMP_NOT_DETECTED"
                report["failures"].append({"category": "TEMP_NOT_DETECTED", "message": stall})
                break
            bound = machine.bound_hit(state.game_tick)
            if bound:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = "TEMP_NOT_DETECTED"
                self._fail(
                    "TEMP_NOT_DETECTED",
                    "no temperature emergency within detection bound",
                    diagnostic=controller,
                )
                report["failures"].append(
                    {
                        "category": "TEMP_NOT_DETECTED",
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

        # --- RESPONSE (any production path; no response = FAIL catalogue) ---
        if detected and not stalled_out and report.get("reason") not in {
            "TEMP_NOT_DETECTED",
            "rimworld_pid_changed",
        }:
            machine.enter(
                ScenarioPhase.WAITING_FOR_RESPONSE,
                game_tick=observer.state.game_tick,
            )
            while True:
                state = await production_tick_temp(
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                    force_strategic=True,
                )
                tsnap = temperature_snapshot(state)
                note_temperature_safety_blocked(controller, tsnap, state=state)
                if _note_response_from_state(
                    controller, baseline_prios=baseline_prios, snap=tsnap
                ):
                    production_ok = True
                    controller["response_ticks"] = state.game_tick - start_tick
                    temp_at_response = tsnap
                    pawns_at_response = [p for p in (state.pawns or []) if isinstance(p, dict)]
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
                        condition_key="awaiting_temperature_response",
                        combat_action_count=int(controller.get("temperature_action_count") or 0),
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
                    if (
                        controller.get("temperature_safety_blocked")
                        == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                        and not controller.get("temperature_production_response")
                    ):
                        report["reason"] = TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                        report["failures"].append(
                            {
                                "category": TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
                                "message": stall,
                            }
                        )
                    else:
                        report["reason"] = "TEMP_NO_RESPONSE"
                        report["failures"].append(
                            {"category": "TEMP_NO_RESPONSE", "message": stall}
                        )
                    break
                bound = machine.bound_hit(state.game_tick)
                if bound:
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    if (
                        controller.get("temperature_safety_blocked")
                        == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                        and not controller.get("temperature_production_response")
                    ):
                        report["reason"] = TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                        self._fail(
                            TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
                            "no resolvable safer cell within response bound "
                            "(FAIL catalogue; not TEMP_NO_RESPONSE)",
                            diagnostic=controller,
                        )
                        report["failures"].append(
                            {
                                "category": TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
                                "message": f"{bound.kind} bound hit",
                                "bound": bound.__dict__,
                            }
                        )
                    else:
                        report["reason"] = "TEMP_NO_RESPONSE"
                        self._fail(
                            "TEMP_NO_RESPONSE",
                            "no production temperature response within bound (FAIL catalogue)",
                            diagnostic=controller,
                        )
                        report["failures"].append(
                            {
                                "category": "TEMP_NO_RESPONSE",
                                "message": f"{bound.kind} bound hit",
                                "bound": bound.__dict__,
                            }
                        )
                    break
                await asyncio.sleep(POLL_S)

        # --- EFFECT (ActionResult alone is not PASS) ---
        effect_report: dict[str, Any] = {
            "ok": False,
            "accepted_action_result_alone_not_pass": True,
        }
        if production_ok and not stalled_out:
            machine.enter(
                ScenarioPhase.WAITING_FOR_RECOVERY,
                game_tick=observer.state.game_tick,
            )
            before = temp_at_response or temp_at_detect or pre_temp
            pawns_before = pawns_at_response or [
                p for p in (observer.state.pawns or []) if isinstance(p, dict)
            ]
            while True:
                state = await production_tick_temp(
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                    force_strategic=True,
                )
                after = temperature_snapshot(state)
                pawns_after = [p for p in (state.pawns or []) if isinstance(p, dict)]
                effect = temperature_effect_observed(
                    before,
                    after,
                    pawns_before=pawns_before,
                    pawns_after=pawns_after,
                )
                if effect.get("ok"):
                    effect_ok = True
                    controller["effect_ticks"] = state.game_tick - start_tick
                    controller["temperature_after"] = {
                        "temperature_c": after.get("temperature_c"),
                        "temperature_emergency": after.get("temperature_emergency"),
                        "mode": after.get("mode"),
                        "construction_priorities": after.get("construction_priorities"),
                    }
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
                        condition_key="awaiting_temperature_effect",
                        combat_action_count=int(controller.get("temperature_action_count") or 0),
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
                    machine=machine,
                    state=state,
                    pause_kind=pause_kind,
                    report=report,
                )
                if stall:
                    miss = classify_temperature_effect_miss(
                        effect=effect, controller=controller
                    )
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = miss["classification"]
                    report["failures"].append(
                        {
                            "category": miss["classification"],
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
                    miss = classify_temperature_effect_miss(
                        effect=effect, controller=controller
                    )
                    report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                    report["reason"] = miss["classification"]
                    self._fail(
                        miss["classification"],
                        "temperature response seen but no observed colony effect",
                        diagnostic={"controller": controller, "effect": effect},
                    )
                    report["failures"].append(
                        {
                            "category": miss["classification"],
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
        report["harness_moved_pawns"] = bool(controller.get("harness_moved_pawns"))
        write_json(art / "controller_response.json", controller)

        # --- CLEANUP (not controller success) ---
        machine.enter(ScenarioPhase.TEST_CONDITION_CLEAR, game_tick=observer.state.game_tick)
        cleanup_report: dict[str, Any] = {
            "attempted": True,
            "ok": False,
            "method": None,
            "controller_success": False,
        }
        if capability.get("has_clear_temperature"):
            try:
                clear_req = ClearTemperatureRequest.model_validate(
                    {"map_id": int(baseline.get("map_id") or 0)}
                )
                clear_result = await _clear_temperature(scenario_transport, clear_req)
                cleanup_report["method"] = "clear-temperature"
                cleanup_report["ok"] = bool(getattr(clear_result, "ok", False))
                cleanup_report["http_status"] = getattr(clear_result, "http_status", None)
            except ScenarioGuardError as exc:
                cleanup_report["method"] = "clear-temperature"
                cleanup_report["error"] = exc.message
                cleanup_report["ok"] = False
        else:
            cleanup_report["method"] = "baseline_reload_deferred"
            cleanup_report["ok"] = True
            cleanup_report["note"] = "no clear-temperature; reset performs baseline reload"
        if shelter_meta.get("created"):
            try:
                destroy_req = DestroyTemperatureShelterFixtureRequest.model_validate(
                    {
                        "map_id": int(baseline.get("map_id") or 0),
                        "bed_building_id": shelter_meta.get("bed_building_id"),
                    }
                )
                destroy_result = await _destroy_temperature_shelter_fixture(
                    scenario_transport, destroy_req
                )
                cleanup_report["destroy_shelter_fixture"] = {
                    "ok": bool(getattr(destroy_result, "ok", False)),
                    "method": "destroy_temperature_shelter_fixture",
                    "http_status": getattr(destroy_result, "http_status", None),
                }
                if cleanup_report.get("method"):
                    cleanup_report["method"] = (
                        f"{cleanup_report['method']}+destroy_temperature_shelter_fixture"
                    )
                else:
                    cleanup_report["method"] = "destroy_temperature_shelter_fixture"
            except ScenarioGuardError as exc:
                cleanup_report["destroy_shelter_fixture"] = {
                    "ok": False,
                    "error": exc.message,
                }
        report["cleanup"] = cleanup_report
        report["cleanup_calls"] = list(getattr(scenario_transport, "cleanup_calls", []) or [])
        write_json(art / "cleanup.json", cleanup_report)

        # Functional classification — no response is FAIL catalogue, not suite stop.
        if controller.get("harness_moved_pawns"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "harness_moved_pawns"
        elif controller.get("forbidden_route_via_executor"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "executor_hit_temperature_route"
        elif not detected:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "TEMP_NOT_DETECTED"
        elif not production_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            if (
                controller.get("temperature_safety_blocked")
                == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                and not controller.get("temperature_production_response")
            ):
                report["reason"] = (
                    report.get("reason") or TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
                )
            else:
                report["reason"] = report.get("reason") or "TEMP_NO_RESPONSE"
        elif not effect_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "TEMP_NO_EFFECT"
        elif production_ok and effect_ok and not controller.get("harness_moved_pawns"):
            report["verdict"] = driver_mod.ScenarioVerdict.PASS.value
            report["reason"] = "heat_detected_response_effect"

        # Persist safety-blocked diagnostics on REPORT even when response/effect paths differ.
        report["temperature_safety_blocked"] = controller.get("temperature_safety_blocked")
        report["temperature_candidate_count"] = controller.get("temperature_candidate_count")
        report["temperature_unresolvable_indoor_rooms"] = controller.get(
            "temperature_unresolvable_indoor_rooms"
        )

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
        await observer.poll_strategic(force=True)
        observer.state.derived = compute_derived(observer.state)
        post_temp = temperature_snapshot(observer.state)
        reset["temperature_after_reload"] = post_temp
        if reset.get("ok") and temperature_detected(post_temp):
            reset["ok"] = False
            reset["reason"] = "temperature_emergency_still_present_after_reload"
            self._fail(
                "SCENARIO_RESET_FAILED",
                "baseline reload left temperature emergency",
                diagnostic=post_temp,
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
        else:
            classified = report["verdict"] in {
                driver_mod.ScenarioVerdict.PASS.value,
                driver_mod.ScenarioVerdict.FAIL.value,
                driver_mod.ScenarioVerdict.BLOCKED_API_CAPABILITY.value,
                driver_mod.ScenarioVerdict.TIMEOUT.value,
                driver_mod.ScenarioVerdict.BLOCKED.value,
            }
            cleaned = bool(cleanup_report.get("ok") or cleanup_report.get("method"))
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
        report["setup_not_gameplay_actions"] = True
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
