"""SCENARIO-08 power outage flow on the shared ScenarioDriver.

Detection required. If recovery unimplemented → POWER_RECOVERY_NOT_IMPLEMENTED
catalogue and continue (not RESET_FAIL). Setup via transport, never ActionExecutor.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.combat import CombatDirector
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.intents import intent
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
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
from rimplayer.qualification.scenarios.power_contract import (
    POWER_DETECTION_TIMEOUT,
    POWER_NO_SOURCE_ON_MAP,
    POWER_RECOVERY_NOT_IMPLEMENTED,
    POWER_SETUP_FAILED,
    power_contract_artifact,
    power_recovery_implemented,
)
from rimplayer.qualification.scenarios.power_dto import (
    CreatePowerFixtureRequest,
    DestroyPowerFixtureRequest,
    DisablePowerSourceRequest,
    RestorePowerSourceRequest,
)
from rimplayer.qualification.scenarios.power_helpers import (
    classify_power_outcome,
    consumer_powered_from_fixture_payload,
    empty_power_controller,
    fixture_ids_from_payload,
    note_power_production_response,
    pick_controlled_power_source,
    power_effect_observed,
    power_outage_detected,
    power_snapshot,
    reconcile_power_calm_reset,
    select_power_source_after_fixture,
)
from rimplayer.qualification.scenarios.transport import (
    SETUP_LOG_TAG,
    QualificationScenarioTransport,
)
from rimplayer.state import pawn_draft_flag

POWER_BASELINE_SAVE = "rimplayer_scenario_power_baseline"
SURVIVAL_PACK_BASELINE_SAVE = "rimplayer_survival_pack_baseline"


async def run_power_on_driver(self: Any) -> dict[str, Any]:
    """Phased power outage on shared ScenarioDriver helpers."""
    from rimplayer.qualification.scenarios import driver as driver_mod

    started = time.monotonic()
    art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "power")
    self.artifact_dir = art
    contract = power_contract_artifact()
    write_json(art / "contract.json", contract)
    machine = PhaseMachine()

    report: dict[str, Any] = {
        "scenario": "power",
        "scenario_id": "SCENARIO-08",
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
        "cleanup": {"ok": False, "method": None, "attempted": False},
        "baseline": {},
        "power_setup": {},
        "effect_verification": {},
        "reset": {},
        "failures": [],
        "ctrl001": [],
        "catalogue": [],
        "wall_time_s": 0.0,
    }

    enter_scenario_mode("power")
    scenario_transport: QualificationScenarioTransport | None = None
    transport = None
    ledger = None
    try:
        assert_scenario_allowed(self.settings, require_cli=True)
    except ScenarioGuardError as exc:
        report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
        report["reason"] = exc.message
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
        buildings = list(getattr(state0, "buildings", None) or [])
        picked = pick_controlled_power_source(buildings)

        fixture_meta: dict[str, Any] = {
            "attempted": False,
            "created": False,
            "ok": False,
            "consumer_powered": False,
            "source_building_id": None,
            "consumer_building_id": None,
        }
        # Crashlanded maps often have no generator — fixture is not a controller defect.
        if not picked.get("ok"):
            fixture_meta["attempted"] = True
            # Reset target must be the pre-fixture colony so reload removes the spawn.
            pre_fixture_save_label = (
                SURVIVAL_PACK_BASELINE_SAVE
                if getattr(self, "survival_pack_mode", False)
                else POWER_BASELINE_SAVE
            )
            if getattr(self, "survival_pack_mode", False) and getattr(
                self, "pack_baseline_name", None
            ):
                pre_fixture_save_label = str(self.pack_baseline_name)
            # Pack baseline already exists; do not overwrite with fixture state.
            pre_fixture_save: str | None
            if getattr(self, "survival_pack_mode", False):
                pre_fixture_save = pre_fixture_save_label
            else:
                pre_fixture_save = await saves.save(
                    life.executor, int(snap["game_tick"]), pre_fixture_save_label
                )
            try:
                create_req = CreatePowerFixtureRequest.model_validate(
                    {"map_id": int(snap.get("map_id") or state0.map_id or 0)}
                )
                create_result = await scenario_transport.create_power_fixture(create_req)
            except ScenarioGuardError as exc:
                report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
                report["reason"] = POWER_SETUP_FAILED
                report["failures"].append(
                    {"category": POWER_SETUP_FAILED, "message": exc.message}
                )
                report["catalogue"].append(
                    {"id": POWER_SETUP_FAILED, "severity": "P1", "count": 1}
                )
                report["power_setup"] = {**fixture_meta, "error": exc.message}
                report["setup_calls"] = list(scenario_transport.setup_calls)
                machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
                reset = {"ok": True, "skipped": True, "reason": "fixture_create_failed"}
                if pre_fixture_save:
                    reset = await self.cleanup_or_reset(
                        saves=saves,
                        executor=life.executor,
                        observer=observer,
                        life=life,
                        baseline_name=str(pre_fixture_save),
                        baseline_tick=int(snap["game_tick"]),
                        baseline_colonist_ids=list(snap.get("colonist_ids") or []),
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

            create_payload = (
                create_result.envelope.data if create_result.envelope else None
            )
            if not isinstance(create_payload, dict):
                create_payload = {}
            ids = fixture_ids_from_payload(create_payload)
            consumer_ok = consumer_powered_from_fixture_payload(create_payload)
            fixture_meta.update(
                {
                    "created": True,
                    "ok": bool(create_result.ok and consumer_ok),
                    "consumer_powered": consumer_ok,
                    "source_building_id": ids.get("source_building_id"),
                    "consumer_building_id": ids.get("consumer_building_id"),
                    "source_def_name": create_payload.get("source_def_name"),
                    "source_flickable": create_payload.get("source_flickable"),
                    "http_status": create_result.http_status,
                    "payload": create_payload,
                    "pre_fixture_save": pre_fixture_save,
                }
            )
            await observer.poll_strategic(force=True)
            state0 = observer.state
            buildings = list(getattr(state0, "buildings", None) or [])
            source_id = ids.get("source_building_id")
            # Fixture id + powered consumer is enough; do not require the
            # observer building list to already contain the spawned cell.
            # OUTAGE_INJECTION_TARGET must be flickable (never Vanometric).
            flick_raw = create_payload.get("source_flickable")
            if flick_raw is None:
                flick_raw = create_payload.get("outage_injection_target")
            source_flickable: bool | None
            if flick_raw is None:
                source_flickable = None
            else:
                source_flickable = bool(flick_raw)
            picked = select_power_source_after_fixture(
                source_building_id=source_id,
                source_def_name=(
                    str(create_payload.get("source_def_name"))
                    if create_payload.get("source_def_name")
                    else None
                ),
                consumer_powered=consumer_ok,
                buildings=buildings,
                source_flickable=source_flickable,
            )
            if not consumer_ok or not picked.get("ok"):
                # Non-flickable fixture → POWER_SETUP_FAILED; empty map → NO_SOURCE.
                if not consumer_ok:
                    reason = POWER_SETUP_FAILED
                    msg = "Power fixture consumer not powered"
                elif picked.get("defect") == POWER_SETUP_FAILED:
                    reason = POWER_SETUP_FAILED
                    msg = str(picked.get("reason") or "Fixture source is not flickable")
                else:
                    reason = POWER_NO_SOURCE_ON_MAP
                    msg = "Fixture created but no usable flickable outage target"
                report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
                report["reason"] = reason
                report["failures"].append({"category": reason, "message": msg})
                report["catalogue"].append(
                    {"id": reason, "severity": "P1", "count": 1}
                )
                report["power_setup"] = fixture_meta
                report["setup_calls"] = list(scenario_transport.setup_calls)
                try:
                    destroy_req = DestroyPowerFixtureRequest.model_validate(
                        {
                            "map_id": int(snap.get("map_id") or state0.map_id or 0),
                            "source_building_id": ids.get("source_building_id"),
                            "consumer_building_id": ids.get("consumer_building_id"),
                        }
                    )
                    await scenario_transport.destroy_power_fixture(destroy_req)
                except ScenarioGuardError:
                    pass
                machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
                reset = {"ok": True, "skipped": True, "reason": "fixture_verify_failed"}
                if pre_fixture_save:
                    reset = await self.cleanup_or_reset(
                        saves=saves,
                        executor=life.executor,
                        observer=observer,
                        life=life,
                        baseline_name=str(pre_fixture_save),
                        baseline_tick=int(snap["game_tick"]),
                        baseline_colonist_ids=list(snap.get("colonist_ids") or []),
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
            # Stash for cleanup; baseline save uses pre-fixture label below.
            report["_pre_fixture_save"] = pre_fixture_save

        pre_power = power_snapshot(state0)
        if not picked.get("ok"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
            report["reason"] = POWER_NO_SOURCE_ON_MAP
            report["failures"].append(
                {"category": POWER_NO_SOURCE_ON_MAP, "message": picked.get("reason")}
            )
            report["catalogue"].append(
                {"id": POWER_NO_SOURCE_ON_MAP, "severity": "P2", "count": 1}
            )
            # Still try to establish baseline + reset path for suite continue.
            machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
            save_label = (
                SURVIVAL_PACK_BASELINE_SAVE
                if getattr(self, "survival_pack_mode", False)
                else POWER_BASELINE_SAVE
            )
            if getattr(self, "survival_pack_mode", False) and getattr(
                self, "pack_baseline_name", None
            ):
                save_label = str(self.pack_baseline_name)
            save_name = await saves.save(life.executor, int(snap["game_tick"]), save_label)
            reset = {"ok": True, "skipped": True, "reason": "blocked_no_source"}
            if save_name:
                reset = await self.cleanup_or_reset(
                    saves=saves,
                    executor=life.executor,
                    observer=observer,
                    life=life,
                    baseline_name=save_name,
                    baseline_tick=int(snap["game_tick"]),
                    baseline_colonist_ids=list(snap.get("colonist_ids") or []),
                )
            report["reset"] = reset
            report["runner_verdict"] = (
                RunnerVerdict.RESET_FAIL.value if not reset.get("ok") else RunnerVerdict.PASS.value
            )
            report["suite_continue"] = reset.get("ok") is True
            machine.enter(ScenarioPhase.COMPLETE, game_tick=observer.state.game_tick)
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
                idempotency_key=f"scenario:power:speed:{driver_mod.PLAY_SPEED}",
            )
        )

        machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
        baseline_tick = int(snap["game_tick"])
        # Prefer pre-fixture save so reset removes spawned buildings.
        if report.get("_pre_fixture_save"):
            save_name = str(report.pop("_pre_fixture_save"))
        elif getattr(self, "survival_pack_mode", False) and getattr(
            self, "pack_baseline_name", None
        ):
            save_name = str(self.pack_baseline_name)
        else:
            save_label = (
                SURVIVAL_PACK_BASELINE_SAVE
                if getattr(self, "survival_pack_mode", False)
                else POWER_BASELINE_SAVE
            )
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
            "population": snap["population"],
            "hostile_count": int(snap.get("hostile_count") or 0),
            "hostile_presence": bool(snap.get("hostile_presence")),
            "map_id": snap.get("map_id") or state0.map_id or 0,
            "power": pre_power,
            "picked_source": {
                "building_id": picked.get("building_id"),
                "def_name": picked.get("def_name"),
                "role": picked.get("role") or "OUTAGE_INJECTION_TARGET",
                "flickable": picked.get("flickable", True),
                "power_source_id": picked.get("power_source_id") or picked.get("building_id"),
                "power_source_def_name": picked.get("power_source_def_name")
                or picked.get("def_name"),
            },
            "fixture": fixture_meta,
            "consumer_powered_before_cut": bool(
                fixture_meta.get("consumer_powered")
                or not fixture_meta.get("attempted")
            ),
        }
        report["baseline"] = baseline
        write_json(art / "baseline.json", baseline)

        machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
        disable_req = DisablePowerSourceRequest.model_validate(
            {
                "building_id": int(picked["building_id"]),
                "power_on": False,
                "map_id": int(baseline.get("map_id") or 0),
                "def_name": str(picked.get("def_name") or "") or None,
            }
        )
        try:
            disable_result = await scenario_transport.disable_power_source(disable_req)
        except ScenarioGuardError as exc:
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
            report["reason"] = POWER_SETUP_FAILED
            report["failures"].append({"category": POWER_SETUP_FAILED, "message": exc.message})
            report["catalogue"].append({"id": POWER_SETUP_FAILED, "severity": "P1", "count": 1})
            if fixture_meta.get("created"):
                try:
                    await scenario_transport.destroy_power_fixture(
                        DestroyPowerFixtureRequest.model_validate(
                            {
                                "map_id": int(baseline.get("map_id") or 0),
                                "source_building_id": fixture_meta.get("source_building_id"),
                                "consumer_building_id": fixture_meta.get(
                                    "consumer_building_id"
                                ),
                            }
                        )
                    )
                except ScenarioGuardError:
                    pass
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
        report["power_setup"] = {
            "ok": disable_result.ok,
            "http_status": disable_result.http_status,
            "query": disable_req.to_rimapi_query(),
            "building_id": int(picked["building_id"]),
            "def_name": picked.get("def_name"),
            "role": "OUTAGE_INJECTION_TARGET",
            "flickable": True,
            "log_tag": SETUP_LOG_TAG,
            "fixture": fixture_meta,
        }
        write_json(art / "power_setup.json", report["power_setup"])

        if not disable_result.ok:
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED.value
            report["reason"] = POWER_SETUP_FAILED
            report["failures"].append(
                {
                    "category": POWER_SETUP_FAILED,
                    "message": disable_result.error_message
                    or "disable_power_source returned not ok",
                }
            )
            report["catalogue"].append(
                {"id": POWER_SETUP_FAILED, "severity": "P1", "count": 1}
            )
            if fixture_meta.get("created"):
                try:
                    await scenario_transport.destroy_power_fixture(
                        DestroyPowerFixtureRequest.model_validate(
                            {
                                "map_id": int(baseline.get("map_id") or 0),
                                "source_building_id": fixture_meta.get("source_building_id"),
                                "consumer_building_id": fixture_meta.get(
                                    "consumer_building_id"
                                ),
                            }
                        )
                    )
                except ScenarioGuardError:
                    pass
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

        await life.executor.execute(
            intent(
                source=driver_mod.SCENARIO_SOURCE,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=int(observer.state.game_tick or 0),
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"scenario:power:speed:1:{int(observer.state.game_tick or 0)}",
            )
        )
        await observer.poll_strategic(force=True)

        analyst = MapAnalyst()
        combat = CombatDirector(analyst)
        day0 = CrashlandedDay0(analyst)
        life.executor.arbiter.reset_volatile()

        controller = empty_power_controller()
        controller["disabled_building_id"] = int(picked["building_id"])
        controller["disabled_def_name"] = picked.get("def_name")
        ctrl001: list[dict[str, Any]] = []
        start_tick = observer.state.game_tick
        detected = False
        production_ok = False
        effect_ok = False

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
            note_power_production_response(controller)
            psnap = power_snapshot(state)
            if power_outage_detected(psnap, baseline=pre_power, source_disabled=True):
                if not detected:
                    detected = True
                    controller["outage_observed"] = True
                    controller["detect_ticks"] = state.game_tick - start_tick
            pause_kind = classify_pause(
                paused=bool(state.paused),
                windows=list(state.windows or []),
                lifecycle_owned=True,
            )
            machine.note_progress(
                ProgressSnapshot(
                    game_tick=state.game_tick,
                    phase=machine.phase,
                    condition_key="power_outage" if detected else "awaiting_outage",
                    combat_action_count=int(controller.get("power_action_count") or 0),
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
                condition="outage" if detected else "awaiting_outage",
            )
            if detected:
                break
            stall = await self._check_stall(
                machine=machine, state=state, pause_kind=pause_kind, report=report
            )
            if stall:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = POWER_DETECTION_TIMEOUT
                report["failures"].append(
                    {"category": POWER_DETECTION_TIMEOUT, "message": stall}
                )
                break
            bound = machine.bound_hit(state.game_tick)
            if bound:
                report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
                report["reason"] = POWER_DETECTION_TIMEOUT
                report["failures"].append(
                    {
                        "category": POWER_DETECTION_TIMEOUT,
                        "message": f"{bound.kind} bound hit",
                        "bound": bound.__dict__,
                    }
                )
                break
            await asyncio.sleep(POLL_S)

        outage_snap: dict[str, Any] | None = None
        if detected:
            outage_snap = power_snapshot(observer.state)

        if detected and power_recovery_implemented():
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
                if note_power_production_response(controller):
                    production_ok = True
                    controller["response_ticks"] = state.game_tick - start_tick
                    break
                pause_kind = classify_pause(
                    paused=bool(state.paused),
                    windows=list(state.windows or []),
                    lifecycle_owned=True,
                )
                stall = await self._check_stall(
                    machine=machine, state=state, pause_kind=pause_kind, report=report
                )
                if stall or machine.bound_hit(state.game_tick):
                    break
                await asyncio.sleep(POLL_S)

            if production_ok:
                machine.enter(
                    ScenarioPhase.WAITING_FOR_RECOVERY, game_tick=observer.state.game_tick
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
                    note_power_production_response(controller)
                    after_snap = power_snapshot(state)
                    effect = power_effect_observed(
                        outage_snap or {},
                        after_snap,
                    )
                    report["effect_verification"] = effect
                    if effect.get("ok"):
                        effect_ok = True
                        controller["recovery_ticks"] = state.game_tick - start_tick
                        break
                    pause_kind = classify_pause(
                        paused=bool(state.paused),
                        windows=list(state.windows or []),
                        lifecycle_owned=True,
                    )
                    stall = await self._check_stall(
                        machine=machine, state=state, pause_kind=pause_kind, report=report
                    )
                    if stall or machine.bound_hit(state.game_tick):
                        break
                    await asyncio.sleep(POLL_S)

        outcome = classify_power_outcome(
            detected=detected,
            response=bool(controller.get("power_production_response")) or production_ok,
            effect=effect_ok,
            setup_ok=True,
            source_available=True,
            recovery_implemented=power_recovery_implemented(),
        )
        report["power_outcome"] = outcome
        if outcome.get("defect"):
            report["catalogue"].append(
                {
                    "id": outcome["defect"],
                    "severity": "P2",
                    "count": 1,
                    "functional": outcome.get("functional"),
                    "note": outcome.get("note"),
                }
            )
            controller.setdefault("catalogue", []).append(outcome["defect"])

        report["controller_response"] = controller
        report["ctrl001"] = ctrl001
        write_json(art / "controller_response.json", controller)
        if report.get("effect_verification"):
            write_json(art / "effect_verification.json", report["effect_verification"])

        machine.enter(ScenarioPhase.TEST_CONDITION_CLEAR, game_tick=observer.state.game_tick)
        cleanup_report: dict[str, Any] = {
            "attempted": True,
            "ok": False,
            "method": None,
            "controller_success": False,
        }
        try:
            restore_req = RestorePowerSourceRequest.model_validate(
                {
                    "building_id": int(picked["building_id"]),
                    "power_on": True,
                    "map_id": int(baseline.get("map_id") or 0),
                }
            )
            restore_result = await scenario_transport.restore_power_source(restore_req)
            cleanup_report["method"] = "restore_power_source"
            cleanup_report["ok"] = restore_result.ok
            cleanup_report["http_status"] = restore_result.http_status
        except ScenarioGuardError as exc:
            cleanup_report["method"] = "baseline_reload_deferred"
            cleanup_report["ok"] = True
            cleanup_report["error"] = exc.message

        if fixture_meta.get("created"):
            try:
                destroy_req = DestroyPowerFixtureRequest.model_validate(
                    {
                        "map_id": int(baseline.get("map_id") or 0),
                        "source_building_id": fixture_meta.get("source_building_id"),
                        "consumer_building_id": fixture_meta.get("consumer_building_id"),
                    }
                )
                destroy_result = await scenario_transport.destroy_power_fixture(destroy_req)
                cleanup_report["destroy_fixture"] = {
                    "ok": destroy_result.ok,
                    "http_status": destroy_result.http_status,
                    "method": "destroy_power_fixture",
                }
                cleanup_report["ok"] = bool(cleanup_report.get("ok")) and destroy_result.ok
                if cleanup_report.get("method"):
                    cleanup_report["method"] = (
                        f"{cleanup_report['method']}+destroy_power_fixture"
                    )
                else:
                    cleanup_report["method"] = "destroy_power_fixture"
            except ScenarioGuardError as exc:
                cleanup_report["destroy_fixture"] = {
                    "ok": False,
                    "error": exc.message,
                    "fallback": "baseline_reload",
                }

        report["cleanup"] = cleanup_report
        report["cleanup_calls"] = list(scenario_transport.cleanup_calls)
        write_json(art / "cleanup.json", cleanup_report)

        if outcome.get("defect") == POWER_RECOVERY_NOT_IMPLEMENTED and detected:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = POWER_RECOVERY_NOT_IMPLEMENTED
        elif not detected:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or POWER_DETECTION_TIMEOUT
        elif production_ok and effect_ok:
            report["verdict"] = driver_mod.ScenarioVerdict.PASS.value
            report["reason"] = "power_outage_detected_recovered"
        else:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = outcome.get("defect") or report.get("reason") or "POWER_FAIL"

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
        reset["baseline_hostile_count"] = int(baseline.get("hostile_count") or 0)
        reset["baseline_hostile_presence"] = bool(baseline.get("hostile_presence"))
        reset = reconcile_power_calm_reset(reset)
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
