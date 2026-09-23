"""SCENARIO-06 combat-waves flow on the shared ScenarioDriver (no second control loop).

Phases: manhunter → production draft → test clear → stand-down →
second threat → re-draft → clear → stand-down. Harness never drafts.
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
from rimplayer.models import ActionClass, CombatPhase, Priority
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.qualification.lifecycle import _build_runtime
from rimplayer.qualification.scenarios.artifacts import new_scenario_dir, write_json
from rimplayer.qualification.scenarios.combat_waves_contract import (
    CLEAR_MANHUNTERS_ROUTE,
    combat_waves_contract_artifact,
    documented_manhunter_body,
)
from rimplayer.qualification.scenarios.combat_waves_dto import ClearManhuntersRequest
from rimplayer.qualification.scenarios.combat_waves_helpers import (
    colony_is_calm,
    draft_on_keys_for_wave,
    empty_wave_controller,
    keys_disjoint,
    manhunter_animal_ids,
    production_draft_accepted,
    threat_detected,
)
from rimplayer.qualification.scenarios.dto import TriggerIncidentRequest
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

COMBAT_WAVES_BASELINE_SAVE = "rimplayer_scenario_combat_waves_baseline"


def _animals_raw(state: Any) -> Any:
    raw = getattr(state, "raw_strategic", None)
    if isinstance(raw, dict):
        return raw.get("/api/v1/map/animals")
    return None


def _mark_harness_draft(controller: dict[str, Any]) -> None:
    """Fail-closed: any SCENARIO_SOURCE draft-on recorded in intents → harness_drafted."""
    for row in controller.get("action_intents") or []:
        if not isinstance(row, dict):
            continue
        if row.get("source") == "qualify_scenario" and row.get("kind") == "set_draft":
            # Direction not always in intent summary; treat any harness set_draft as draft.
            controller["harness_drafted"] = True
            return


async def _clear_manhunters(
    scenario_transport: QualificationScenarioTransport,
    *,
    map_id: int,
    tracked: dict[str, Any],
) -> dict[str, Any]:
    """Call proposed clear-manhunters; BLOCKED if transport method missing."""
    clear_fn = getattr(scenario_transport, "clear_manhunters", None)
    out: dict[str, Any] = {
        "attempted": True,
        "ok": False,
        "blocked": False,
        "route": CLEAR_MANHUNTERS_ROUTE,
        "tracked": tracked,
    }
    if clear_fn is None:
        out["blocked"] = True
        out["reason"] = "clear_manhunters_transport_missing"
        out["capability"] = "BLOCKED_CLEANUP_CAPABILITY"
        return out
    req = ClearManhuntersRequest.model_validate(
        {
            "map_id": int(map_id),
            "pawn_thing_ids": list(tracked.get("pawn_thing_ids") or []),
            "pawn_ids": list(tracked.get("pawn_ids") or []),
        }
    )
    try:
        result = await clear_fn(req)
    except ScenarioGuardError as exc:
        out["error"] = exc.message
        out["ok"] = False
        return out
    out["ok"] = bool(getattr(result, "ok", False))
    out["http_status"] = getattr(result, "http_status", None)
    return out


async def _await_threat(
    self: Any,
    *,
    machine: PhaseMachine,
    observer: Any,
    life: Any,
    analyst: MapAnalyst,
    combat: CombatDirector,
    day0: CrashlandedDay0,
    controller: dict[str, Any],
    ctrl001: list[dict[str, Any]],
    report: dict[str, Any],
    start_tick: int,
    pid: int | None,
    wave: int,
    detect_key: str,
) -> tuple[bool, bool]:
    """Detection loop. Returns (detected, stalled_out)."""
    detected = False
    stalled_out = False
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
        )
        _mark_harness_draft(controller)
        if threat_detected(state):
            if not detected:
                detected = True
                controller[detect_key] = state.game_tick - start_tick
                controller["hostile_observed"] = True
            # Track manhunter ids when animals payload available.
            ids = manhunter_animal_ids(_animals_raw(state))
            if ids.get("pawn_thing_ids") or ids.get("pawn_ids"):
                controller.setdefault(f"tracked_wave{wave}", ids)
        pause_kind = classify_pause(
            paused=bool(state.paused),
            windows=list(state.windows or []),
            lifecycle_owned=True,
        )
        condition = "hostile" if detected else "awaiting_manhunter"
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
            machine=machine, state=state, pause_kind=pause_kind, report=report
        )
        if stall:
            stalled_out = True
            report["verdict"] = "FAIL"
            report["reason"] = "SCENARIO_NOT_DETECTED"
            report["failures"].append({"category": "SCENARIO_NOT_DETECTED", "message": stall})
            break
        bound = machine.bound_hit(state.game_tick)
        if bound:
            report["verdict"] = "FAIL"
            report["reason"] = "SCENARIO_NOT_DETECTED"
            self._fail(
                "SCENARIO_NOT_DETECTED",
                f"no manhunter threat within detection bound (wave{wave})",
                diagnostic=controller,
            )
            report["failures"].append(
                {
                    "category": "SCENARIO_NOT_DETECTED",
                    "message": f"{bound.kind} bound hit",
                    "bound": bound.__dict__,
                    "wave": wave,
                }
            )
            break
        if rimworld_pid() != pid:
            controller["stale_pid"] = True
            report["verdict"] = "FAIL"
            report["reason"] = "rimworld_pid_changed"
            stalled_out = True
            break
        await asyncio.sleep(POLL_S)
    return detected, stalled_out


async def _await_draft(
    self: Any,
    *,
    machine: PhaseMachine,
    observer: Any,
    life: Any,
    analyst: MapAnalyst,
    combat: CombatDirector,
    day0: CrashlandedDay0,
    controller: dict[str, Any],
    ctrl001: list[dict[str, Any]],
    report: dict[str, Any],
    start_tick: int,
    wave: int,
    draft_flag_key: str,
    response_ticks_key: str,
    keys_field: str,
) -> bool:
    """Wait for production draft. Returns True if draft accepted."""
    production_ok = False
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
        )
        _mark_harness_draft(controller)
        keys = draft_on_keys_for_wave(combat, state)
        if keys:
            controller[keys_field] = keys
        if production_draft_accepted(controller) or (
            controller.get("draft_from_production")
            and controller.get("combat_action_count", 0) > 0
        ):
            production_ok = True
            controller[draft_flag_key] = True
            controller[response_ticks_key] = state.game_tick - start_tick
            if keys:
                controller[keys_field] = keys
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
                condition_key="awaiting_draft",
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
            condition=f"awaiting_draft_w{wave}",
        )
        stall = await self._check_stall(
            machine=machine, state=state, pause_kind=pause_kind, report=report
        )
        if stall:
            report["verdict"] = "FAIL"
            report["reason"] = "SCENARIO_NO_RESPONSE"
            report["failures"].append(
                {"category": "SCENARIO_NO_RESPONSE", "message": stall, "wave": wave}
            )
            break
        bound = machine.bound_hit(state.game_tick)
        if bound:
            report["verdict"] = "FAIL"
            report["reason"] = "SCENARIO_NO_RESPONSE"
            self._fail(
                "SCENARIO_NO_RESPONSE",
                f"no production draft within bound (wave{wave})",
                diagnostic=controller,
            )
            report["failures"].append(
                {
                    "category": "SCENARIO_NO_RESPONSE",
                    "message": f"{bound.kind} bound hit",
                    "bound": bound.__dict__,
                    "wave": wave,
                }
            )
            break
        await asyncio.sleep(POLL_S)
    return production_ok


async def _await_stand_down(
    self: Any,
    *,
    machine: PhaseMachine,
    observer: Any,
    life: Any,
    analyst: MapAnalyst,
    combat: CombatDirector,
    day0: CrashlandedDay0,
    controller: dict[str, Any],
    ctrl001: list[dict[str, Any]],
    report: dict[str, Any],
    start_tick: int,
    wave: int,
    stand_down_key: str,
    recovery_ticks_key: str,
) -> bool:
    """Wait for production undraft after cleanup. Returns True if calm."""
    calm_ok = False
    machine.enter(ScenarioPhase.WAITING_FOR_RECOVERY, game_tick=observer.state.game_tick)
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
        _mark_harness_draft(controller)
        # colony_is_calm ignores sticky threat letters once animals/wounds are gone and
        # CombatDirector is on stand-down cooldown (see note_hostiles_cleared after clear).
        if colony_is_calm(state, combat):
            calm_ok = True
            controller[stand_down_key] = True
            controller[recovery_ticks_key] = state.game_tick - start_tick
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
            condition=f"stand_down_w{wave}",
        )
        stall = await self._check_stall(
            machine=machine, state=state, pause_kind=pause_kind, report=report
        )
        if stall:
            report["verdict"] = "FAIL"
            report["reason"] = "recovery_stalled"
            report["failures"].append(
                {"category": "SCENARIO_STALLED_PAUSED", "message": stall, "wave": wave}
            )
            break
        bound = machine.bound_hit(state.game_tick)
        if bound:
            report["verdict"] = "FAIL"
            report["reason"] = "recovery_bound_hit"
            report["failures"].append(
                {
                    "category": "SCENARIO_TIMEOUT",
                    "message": f"recovery {bound.kind} bound",
                    "bound": bound.__dict__,
                    "wave": wave,
                }
            )
            break
        await asyncio.sleep(POLL_S)
    return calm_ok


async def run_combat_waves_on_driver(self: Any) -> dict[str, Any]:
    """Two-wave manhunter scenario on shared ScenarioDriver helpers."""
    from rimplayer.qualification.scenarios import driver as driver_mod

    started = time.monotonic()
    art = self.artifact_dir or new_scenario_dir(self.settings.artifacts_dir, "combat")
    self.artifact_dir = art
    contract = combat_waves_contract_artifact()
    write_json(art / "contract.json", contract)
    machine = PhaseMachine()

    report: dict[str, Any] = {
        "scenario": "combat-waves",
        "scenario_id": "SCENARIO-06",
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
        "cleanup": {"waves": []},
        "baseline": {},
        "reset": {},
        "failures": [],
        "ctrl001": [],
        "catalogue": {
            "SCN-001": "no-progress watchdog (30s)",
            "C-11": "failed set_draft(true) must not block undraft (breaker on/off)",
            "CTRL-001": "disabled Hauling/Hunting proposals (catalogue only)",
            "UX-001": "banner ASCII (SCENARIO-06)",
        },
        "wall_time_s": 0.0,
        "harness_drafts": False,
        "c11_breaker_split": True,
    }

    enter_scenario_mode("combat-waves")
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
        if snap["combat_phase"] != CombatPhase.NO_THREAT.value or snap["hostile_presence"]:
            report["reason"] = "not_NO_THREAT_at_start"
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
                idempotency_key=f"scenario:combat-waves:speed:{driver_mod.PLAY_SPEED}",
            )
        )

        machine.enter(ScenarioPhase.BASELINE, game_tick=snap["game_tick"])
        baseline_tick = int(snap["game_tick"])
        save_label = COMBAT_WAVES_BASELINE_SAVE
        if getattr(self, "survival_pack_mode", False):
            save_label = getattr(self, "pack_baseline_name", None) or (
                "rimplayer_survival_pack_baseline"
            )
        save_name = await saves.save(life.executor, baseline_tick, save_label)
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

        # Executor firewall checks (deny-by-default / explicit forbid).
        trigger_forbidden = False
        try:
            authorize(
                "POST",
                "/api/v1/incident/trigger",
                semantic="set_draft",
                body=documented_manhunter_body(),
            )
        except AuthorizationError:
            trigger_forbidden = True
        clear_forbidden = False
        try:
            authorize(
                "POST",
                CLEAR_MANHUNTERS_ROUTE,
                semantic="set_draft",
                body={"map_id": 0},
            )
        except AuthorizationError:
            clear_forbidden = True
        report["executor_still_forbids_incident_trigger"] = trigger_forbidden
        report["executor_still_forbids_clear_manhunters"] = clear_forbidden

        analyst = MapAnalyst()
        combat = CombatDirector(analyst)
        day0 = CrashlandedDay0(analyst)
        life.executor.arbiter.reset_volatile()

        controller = empty_wave_controller()
        ctrl001: list[dict[str, Any]] = []
        start_tick = observer.state.game_tick
        pid = rimworld_pid()
        cleanup_waves: list[dict[str, Any]] = []
        body = documented_manhunter_body()

        # ========== WAVE 1 ==========
        machine.enter(ScenarioPhase.TRIGGERING, game_tick=baseline_tick)
        req = TriggerIncidentRequest.model_validate(body)
        try:
            trigger_result = await scenario_transport.trigger_raid(req)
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
        report["trigger_wave1"] = {
            "ok": trigger_result.ok,
            "category": trigger_result.category.value,
            "http_status": trigger_result.http_status,
            "body": body,
            "log_tag": SETUP_LOG_TAG,
        }

        detected1, stalled1 = await _await_threat(
            self,
            machine=machine,
            observer=observer,
            life=life,
            analyst=analyst,
            combat=combat,
            day0=day0,
            controller=controller,
            ctrl001=ctrl001,
            report=report,
            start_tick=start_tick,
            pid=pid,
            wave=1,
            detect_key="detect_ticks_wave1",
        )
        draft1 = False
        if detected1 and not stalled1:
            draft1 = await _await_draft(
                self,
                machine=machine,
                observer=observer,
                life=life,
                analyst=analyst,
                combat=combat,
                day0=day0,
                controller=controller,
                ctrl001=ctrl001,
                report=report,
                start_tick=start_tick,
                wave=1,
                draft_flag_key="wave1_draft",
                response_ticks_key="response_ticks_wave1",
                keys_field="draft_keys_wave1",
            )

        tracked1 = controller.get("tracked_wave1") or {"pawn_thing_ids": [], "pawn_ids": []}
        machine.enter(ScenarioPhase.TEST_CONDITION_CLEAR, game_tick=observer.state.game_tick)
        cleanup1 = await _clear_manhunters(
            scenario_transport,
            map_id=int(baseline.get("map_id") or 0),
            tracked=tracked1,
        )
        cleanup_waves.append({"wave": 1, **cleanup1})
        if cleanup1.get("ok") and not cleanup1.get("blocked"):
            # Animals gone; suppress sticky manhunter letters so stand-down can complete.
            combat.note_hostiles_cleared(int(observer.state.game_tick))
        if cleanup1.get("blocked"):
            report["verdict"] = driver_mod.ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value
            report["reason"] = "BLOCKED_CLEANUP_CAPABILITY"
            report["failures"].append(
                {
                    "category": "BLOCKED_CLEANUP_CAPABILITY",
                    "message": "clear-manhunters extension / transport missing",
                }
            )

        stand1 = False
        if draft1 and cleanup1.get("ok") and not cleanup1.get("blocked"):
            stand1 = await _await_stand_down(
                self,
                machine=machine,
                observer=observer,
                life=life,
                analyst=analyst,
                combat=combat,
                day0=day0,
                controller=controller,
                ctrl001=ctrl001,
                report=report,
                start_tick=start_tick,
                wave=1,
                stand_down_key="wave1_stand_down",
                recovery_ticks_key="recovery_ticks_wave1",
            )

        # ========== WAVE 2 (only after wave1 stand-down) ==========
        draft2 = False
        stand2 = False
        if stand1 and not cleanup1.get("blocked"):
            # Reset combat action counter for wave2 progress; keep draft keys.
            controller["combat_action_count"] = 0
            controller["draft_from_production"] = False
            controller["production_response"] = False
            # Cooldown from wave1 clear must not suppress alert-only wave2 engage.
            combat.arm_next_wave()
            machine.enter(ScenarioPhase.TRIGGERING, game_tick=observer.state.game_tick)
            req2 = TriggerIncidentRequest.model_validate(documented_manhunter_body())
            try:
                trigger2 = await scenario_transport.trigger_raid(req2)
            except ScenarioGuardError as exc:
                report["reason"] = exc.message
                report["failures"].append(
                    {
                        "category": "SCENARIO_TRIGGER_REJECTED",
                        "message": exc.message,
                        "wave": 2,
                    }
                )
                trigger2 = None
            if trigger2 is not None:
                report["trigger_wave2"] = {
                    "ok": trigger2.ok,
                    "http_status": trigger2.http_status,
                    "log_tag": SETUP_LOG_TAG,
                }
                report["setup_calls"] = list(scenario_transport.setup_calls)
                detected2, stalled2 = await _await_threat(
                    self,
                    machine=machine,
                    observer=observer,
                    life=life,
                    analyst=analyst,
                    combat=combat,
                    day0=day0,
                    controller=controller,
                    ctrl001=ctrl001,
                    report=report,
                    start_tick=start_tick,
                    pid=pid,
                    wave=2,
                    detect_key="detect_ticks_wave2",
                )
                if detected2 and not stalled2:
                    draft2 = await _await_draft(
                        self,
                        machine=machine,
                        observer=observer,
                        life=life,
                        analyst=analyst,
                        combat=combat,
                        day0=day0,
                        controller=controller,
                        ctrl001=ctrl001,
                        report=report,
                        start_tick=start_tick,
                        wave=2,
                        draft_flag_key="wave2_redraft",
                        response_ticks_key="response_ticks_wave2",
                        keys_field="draft_keys_wave2",
                    )
                tracked2 = controller.get("tracked_wave2") or {
                    "pawn_thing_ids": [],
                    "pawn_ids": [],
                }
                machine.enter(
                    ScenarioPhase.TEST_CONDITION_CLEAR,
                    game_tick=observer.state.game_tick,
                )
                cleanup2 = await _clear_manhunters(
                    scenario_transport,
                    map_id=int(baseline.get("map_id") or 0),
                    tracked=tracked2,
                )
                cleanup_waves.append({"wave": 2, **cleanup2})
                if cleanup2.get("ok") and not cleanup2.get("blocked"):
                    combat.note_hostiles_cleared(int(observer.state.game_tick))
                if draft2 and cleanup2.get("ok") and not cleanup2.get("blocked"):
                    stand2 = await _await_stand_down(
                        self,
                        machine=machine,
                        observer=observer,
                        life=life,
                        analyst=analyst,
                        combat=combat,
                        day0=day0,
                        controller=controller,
                        ctrl001=ctrl001,
                        report=report,
                        start_tick=start_tick,
                        wave=2,
                        stand_down_key="wave2_stand_down",
                        recovery_ticks_key="recovery_ticks_wave2",
                    )

        controller["keys_disjoint"] = keys_disjoint(
            list(controller.get("draft_keys_wave1") or []),
            list(controller.get("draft_keys_wave2") or []),
        )
        report["cleanup"] = {"waves": cleanup_waves}
        report["cleanup_calls"] = list(scenario_transport.cleanup_calls)
        write_json(art / "cleanup.json", report["cleanup"])
        report["controller_response"] = controller
        report["ctrl001"] = ctrl001
        write_json(art / "controller_response.json", controller)

        # Functional classification
        if controller.get("harness_drafted"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "harness_drafted"
        elif not trigger_forbidden or not clear_forbidden:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "executor_firewall_broken"
        elif report.get("verdict") == driver_mod.ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value:
            pass
        elif not detected1:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "SCENARIO_NOT_DETECTED"
        elif not draft1:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "SCENARIO_NO_RESPONSE"
        elif not stand1:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "wave1_standdown_incomplete"
        elif not draft2:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "wave2_redraft_incomplete"
        elif not controller.get("keys_disjoint"):
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = "prior_wave_idempotency_blocked_wave2"
        elif not stand2:
            report["verdict"] = driver_mod.ScenarioVerdict.FAIL.value
            report["reason"] = report.get("reason") or "wave2_standdown_incomplete"
        else:
            report["verdict"] = driver_mod.ScenarioVerdict.PASS.value
            report["reason"] = "manhunter_wave1_draft_standdown_wave2_redraft_standdown"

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
        else:
            classified = report["verdict"] in {
                driver_mod.ScenarioVerdict.PASS.value,
                driver_mod.ScenarioVerdict.FAIL.value,
                driver_mod.ScenarioVerdict.BLOCKED_CLEANUP_CAPABILITY.value,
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
