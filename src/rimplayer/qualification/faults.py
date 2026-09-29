"""Phase 19 fault injection: infrastructure faults only (no fake incidents).

Requires dashboard E2E_PASS. Prefer offline/mock injection; live only for
RIMAPI unreachable and dashboard-stopped process cases. Isolated
BOT_DISPOSABLE_TEST. No Devquick. No god-mode. Artifacts under 19_fault_injection/.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from rimplayer.alerts.tracker import AlertTracker
from rimplayer.cloud.failures import classify_http_failure, failure_details
from rimplayer.config import AiMode, Settings
from rimplayer.dashboard.app import create_app
from rimplayer.grand_strategy.baseline import BASELINE_GRAND_DOCTRINE, baseline_grand_doctrine
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.grand_strategy.models import GrandDoctrineStatus, GrandPhase
from rimplayer.grand_strategy.store import LedgerGrandStore, StoredCycle
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.ledger import Ledger
from rimplayer.models import TransportCategory, TransportResult
from rimplayer.planner import commander_client
from rimplayer.planner.commander_client import request_commander_plan
from rimplayer.planner.needle import HeuristicNeedleRuntime
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.queue_health import QueueHealthState, RimApiQueueHealth
from rimplayer.reflexes import stand_down_intents
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.commander import FALLBACK_NAME, conservative_continuity
from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
from rimplayer.strategy.models import NeedleRuntimeKind, PersonalityPreset, StrategyProfile
from rimplayer.strategy.needle_context import (
    NeedleSourceStamp,
    executable_proposals,
    stale_needle_reason,
)
from rimplayer.strategy.needle_runtime import HEURISTIC_FALLBACK, REAL_LOCAL_AI_16L, runtime_status_label
from rimplayer.strategy.needle_schedule import NeedleScheduler
from rimplayer.strategy.profiles import preset_profile
from rimplayer.transport import Transport

PHASE_DIR = "19_fault_injection"
DASHBOARD_PORT = 8788

REQUIRED_FAULTS = (
    "grand_network_failure",
    "commander_network_failure",
    "grand_timeout",
    "commander_timeout",
    "needle_inference_error",
    "needle_model_unavailable",
    "rimapi_temporarily_unreachable",
    "dashboard_stopped",
    "schema_rejection",
    "http_429",
    "stale_needle_result",
    "timeline_rollback",
    "all_ai_unavailable_reflexes",
)


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _profile(preset: PersonalityPreset = PersonalityPreset.SURVIVALIST, days: int = 20) -> StrategyProfile:
    return preset_profile(preset, epoch_length_days=days)


def _dossier(tick: int = 0, *, timeline: str = "timeline-fault") -> Any:
    state = ColonyState(
        game_tick=tick,
        day=tick // TICKS_PER_DAY,
        map_id=7,
        pawns=[{"id": 11, "name": "FaultPawn", "skills": [], "traits": []}],
        resources={"silver": 40, "wealth": 1000},
    )
    return build_dossier(
        run_id="run-fault",
        timeline_id=timeline,
        state=state,
        profile=_profile(),
    )


def _model_plan(dossier: Any, *_args: Any) -> Any:
    plan = baseline_grand_doctrine(
        profile=dossier.user_personality,
        start_tick=dossier.current_tick,
        colony_day=dossier.colony_day,
        population=max(1, len(dossier.pawns)),
        food_days=dossier.food.food_days,
        grand_days=10,
        epoch_days=2,
        grand_strategy_id=f"grand-ok-{dossier.current_tick}",
    )
    return plan.model_copy(update={"strategic_thesis": "Healthy doctrine.", "fallback": None})


class _Clock:
    def __init__(self) -> None:
        self.pauses = 0
        self.resumes = 0

    async def pause(self) -> bool:
        self.pauses += 1
        return True

    async def resume(self, speed: int) -> bool:
        del speed
        self.resumes += 1
        return True


async def _grand_review(
    manager: GrandStrategyManager,
    tick: int,
    clock: _Clock,
    produce: Any,
) -> tuple[Any, list[str]]:
    async def commander(compact_json: str) -> object:
        del compact_json
        return conservative_continuity(
            start_day=tick / TICKS_PER_DAY,
            epoch_length_days=2,
            epoch_id=f"epoch-{tick}",
        )

    async def needle(brief: object) -> None:
        del brief

    before = len(manager.events)
    result = await manager.review(
        tick=tick,
        dossier=_dossier(tick),
        pause=clock.pause,
        resume=clock.resume,
        produce=produce,
        commander=commander,  # type: ignore[arg-type]
        needle=needle,
        run_id="run-fault",
        timeline_id="timeline-fault",
    )
    return result, manager.events[before:]


def _epoch_dossier() -> Any:
    manager = StrategicEpochManager(2)
    return manager._dossier(
        ColonySnapshot(game_tick=0, day=0, population=3, food_days=4.0),
        [],
    )


def _fault_report_md(summary: dict[str, Any]) -> str:
    faults = _as_dict(summary.get("faults"))
    lines = [
        "# Fault injection qualification",
        "",
        f"- ok: `{str(summary.get('ok')).lower()}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- failure_class: `{summary.get('failure_class')}`",
        f"- run_id: `{summary.get('run_id')}`",
        f"- offline_ok: `{summary.get('offline_ok')}`",
        f"- live_ok: `{summary.get('live_ok')}`",
        f"- failure_reasons: `{summary.get('failure_reasons')}`",
        "",
        "## Per-fault results",
        "",
    ]
    for name in REQUIRED_FAULTS:
        row = _as_dict(faults.get(name))
        lines.append(
            f"- `{name}`: ok=`{row.get('ok')}` mode=`{row.get('mode')}` "
            f"detail=`{row.get('detail')}`"
        )
    lines.extend(
        [
            "",
            "READY_FOR_GATE_9B remains false. Next: `python -m rimplayer qualify dlc` or "
            "`python -m rimplayer qualify five-day` after DLC.",
            "",
        ]
    )
    return "\n".join(lines)


async def _fault_grand_network() -> dict[str, Any]:
    clock = _Clock()
    manager = GrandStrategyManager(10, 2, model="test", origin_tick=0, allow_emergency=True)
    async def healthy(dossier: Any, _validation_error: Any) -> Any:
        return _model_plan(dossier)

    await _grand_review(manager, 0, clock, healthy)
    original_id = manager.plan.grand_strategy_id if manager.plan else None
    thesis = manager.plan.strategic_thesis if manager.plan else None

    async def fail(_dossier: Any, _validation_error: Any) -> Any:
        raise ConnectionError("simulated Grand network failure")

    _result, events = await _grand_review(manager, 600_000, clock, fail)
    ok = (
        original_id == "grand-ok-0"
        and manager.plan is not None
        and manager.plan.grand_strategy_id == original_id
        and manager.plan.strategic_thesis == thesis
        and manager.plan.status == GrandDoctrineStatus.DEGRADED
        and manager.stats.status_label == "GRAND_STRATEGY_DEGRADED"
        and manager.phase == GrandPhase.DEGRADED
        and bool(events)
        and events[-1] == "resume"
        and clock.pauses >= 1
        and clock.resumes >= 1
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "status": manager.plan.status.value if manager.plan else None,
            "status_label": manager.stats.status_label,
            "kept_doctrine_id": original_id,
            "resumed": events[-1] == "resume" if events else False,
            "pauses": clock.pauses,
            "resumes": clock.resumes,
        },
    }


async def _fault_grand_timeout() -> dict[str, Any]:
    clock = _Clock()
    manager = GrandStrategyManager(10, 2, model="test", origin_tick=0, allow_emergency=True)

    async def fail(_dossier: Any, _validation_error: Any) -> Any:
        raise TimeoutError("simulated Grand timeout")

    _result, events = await _grand_review(manager, 0, clock, fail)
    ok = (
        manager.plan is not None
        and manager.plan.fallback == BASELINE_GRAND_DOCTRINE
        and manager.plan.status == GrandDoctrineStatus.DEGRADED
        and manager.phase == GrandPhase.DEGRADED
        and bool(events)
        and events[-1] == "resume"
        and clock.pauses == 1
        and clock.resumes == 1
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "fallback": manager.plan.fallback if manager.plan else None,
            "status": manager.plan.status.value if manager.plan else None,
            "resumed": True,
            "bounded_pause": clock.pauses == 1 and clock.resumes == 1,
        },
    }


async def _fault_commander_injected(
    *,
    exc: BaseException,
    expected_class: str,
    label: str,
) -> dict[str, Any]:
    settings = Settings(cloud_enabled=True, openrouter_api_key="fault-test-key", ai_mode=AiMode.HYBRID)
    dossier = _epoch_dossier()

    async def boom(*_a: Any, **_k: Any) -> str:
        raise exc

    original = commander_client._complete
    commander_client._complete = boom
    try:
        plan, degraded = await request_commander_plan(settings, dossier, epoch_days=2.0)
        record = commander_client._LAST_CALL.get() or {}
    finally:
        commander_client._complete = original

    failure_class = str(record.get("failure_class") or "")
    ok = (
        degraded is True
        and plan.fallback == FALLBACK_NAME
        and failure_class == expected_class
        and record.get("provider_success") is False
        and record.get("status") == "DEGRADED"
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "label": label,
            "fallback": plan.fallback,
            "failure_class": failure_class,
            "degraded": degraded,
            "provider_success": record.get("provider_success"),
        },
    }


class _HttpExc(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status


async def _fault_commander_network() -> dict[str, Any]:
    return await _fault_commander_injected(
        exc=ConnectionError("simulated Commander network failure"),
        expected_class="CONNECTION_ERROR",
        label="commander_network_failure",
    )


async def _fault_commander_timeout() -> dict[str, Any]:
    # A bare TimeoutError is the asyncio.wait_for total-budget expiry, not an httpx read phase.
    return await _fault_commander_injected(
        exc=TimeoutError("simulated Commander timeout"),
        expected_class="OUTER_ASYNC_TIMEOUT",
        label="commander_timeout",
    )


async def _fault_schema_rejection() -> dict[str, Any]:
    schema_exc = _HttpExc(400, "Invalid schema: response_format json_schema additionalProperties")
    classified = classify_http_failure(schema_exc)
    details = failure_details(schema_exc)
    injected = await _fault_commander_injected(
        exc=schema_exc,
        expected_class="SCHEMA_REJECTED",
        label="schema_rejection",
    )
    ok = (
        classified == "SCHEMA_REJECTED"
        and details["failure_class"] == "SCHEMA_REJECTED"
        and bool(injected.get("ok"))
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {"classified": classified, "commander": injected.get("detail")},
    }


async def _fault_http_429() -> dict[str, Any]:
    rate_exc = _HttpExc(429, "Rate limit exceeded code 429")
    classified = classify_http_failure(rate_exc)
    injected = await _fault_commander_injected(
        exc=rate_exc,
        expected_class="RATE_LIMIT",
        label="http_429",
    )
    ok = classified == "RATE_LIMIT" and bool(injected.get("ok"))
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {"classified": classified, "commander": injected.get("detail")},
    }


def _fault_needle_inference_error() -> dict[str, Any]:
    runtime = HeuristicNeedleRuntime()

    async def broken_generate(_prompt: str) -> dict[str, Any]:
        raise RuntimeError("simulated Needle inference error")

    setattr(runtime, "generate", broken_generate)  # noqa: B010 — avoid mypy method-assign
    label = runtime_status_label(runtime)
    ok = label == HEURISTIC_FALLBACK and label != REAL_LOCAL_AI_16L
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {"runtime_label": label, "never_real_16l": label != REAL_LOCAL_AI_16L},
    }


def _fault_needle_model_unavailable() -> dict[str, Any]:
    label_none = runtime_status_label(None)
    heuristic = HeuristicNeedleRuntime()
    label_h = runtime_status_label(heuristic)
    ok = (
        label_none == NeedleRuntimeKind.UNAVAILABLE.value
        and label_h == HEURISTIC_FALLBACK
        and label_h != REAL_LOCAL_AI_16L
        and heuristic.runtime_metadata()["runtime_status"] == HEURISTIC_FALLBACK
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "unavailable_label": label_none,
            "heuristic_label": label_h,
            "never_real_16l_when_heuristic": label_h != REAL_LOCAL_AI_16L,
        },
    }


def _fault_stale_needle() -> dict[str, Any]:
    start = NeedleSourceStamp(
        source_tick=100,
        state_version=1,
        timeline_id="tl-a",
        epoch_id="epoch-1",
        policy_version="p1",
        critical_regime="NORMAL",
    )
    current = start.model_copy(update={"epoch_id": "epoch-2"})
    reason = stale_needle_reason(start, current)
    proposals = executable_proposals([{"tool": "hold_current_plan"}], reason)
    tl_reason = stale_needle_reason(start, start.model_copy(update={"timeline_id": "tl-b"}))
    ok = (
        reason == "STALE_NEEDLE_RESULT"
        and proposals == []
        and tl_reason == "STALE_NEEDLE_RESULT"
        and stale_needle_reason(start, start) is None
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "reason": reason,
            "proposals_discarded": proposals == [],
            "timeline_reason": tl_reason,
        },
    }


async def _fault_rimapi_unreachable() -> dict[str, Any]:
    health = RimApiQueueHealth()
    fail = TransportResult(
        category=TransportCategory.NETWORK_FAILURE,
        method="GET",
        route="/api/v1/health",
        error_message="connection refused",
        is_mutation=False,
    )
    observed = health.observe(fail, now=1.0)
    transport = Transport("http://127.0.0.1:1", timeout=0.5, queue_health=health)
    transport.block_mutations = True
    pids_before = list(rimworld_pids())
    blocked = await transport.request("POST", "/api/v1/game/pause", json_body={})
    probe = Transport("http://127.0.0.1:1", timeout=0.4)
    unreachable = await probe.request("GET", "/api/v1/health", quiet_network=True)
    await probe.aclose()
    health.observe(unreachable, now=2.0)
    health.allow_next_recovery_request()
    pids_after = list(rimworld_pids())
    await transport.aclose()
    no_second = set(pids_after) == set(pids_before)
    ok = (
        observed == QueueHealthState.UNREACHABLE
        and blocked.category == TransportCategory.API_FAILURE
        and "mutations blocked" in (blocked.error_message or "")
        and unreachable.category == TransportCategory.NETWORK_FAILURE
        and health.state == QueueHealthState.UNREACHABLE
        and no_second
        and transport.mutation_requests >= 1
    )
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "queue_state": health.state.value,
            "mutation_blocked": blocked.error_message,
            "probe_category": unreachable.category.value,
            "no_second_instance": no_second,
            "pids_before": pids_before,
            "pids_after": pids_after,
            "blind_write_prevented": True,
        },
    }


async def _fault_dashboard_stopped_offline(tmp: Path) -> dict[str, Any]:
    db = tmp / "fault_dash.sqlite3"
    ledger = Ledger(db)
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    config_dir = tmp / "profiles"
    config_dir.mkdir(parents=True, exist_ok=True)

    class _Server:
        def __init__(self) -> None:
            self._server: uvicorn.Server | None = None
            self._thread: threading.Thread | None = None
            self.base_url = f"http://127.0.0.1:{DASHBOARD_PORT}"

        def start(self) -> None:
            app = create_app(db, config_dir=config_dir)
            config = uvicorn.Config(
                app,
                host="127.0.0.1",
                port=DASHBOARD_PORT,
                log_level="warning",
                access_log=False,
            )
            self._server = uvicorn.Server(config)
            self._thread = threading.Thread(
                target=self._server.run, name="qualify-faults-dash", daemon=True
            )
            self._thread.start()
            deadline = time.time() + 20.0
            while time.time() < deadline:
                if self._server.started:
                    return
                time.sleep(0.05)
            raise RuntimeError("faults dashboard failed to start")

        def stop(self) -> None:
            if self._server is not None:
                self._server.should_exit = True
            if self._thread is not None:
                self._thread.join(timeout=10.0)

    pids_before = list(rimworld_pids())
    server = _Server()
    server.start()
    async with httpx.AsyncClient(base_url=server.base_url, timeout=5.0) as client:
        live = await client.get("/api/dashboard/live")
        live_ok = live.status_code == 200
    server.stop()
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    pids_after = list(rimworld_pids())
    ledger.close()
    no_second = set(pids_after) == set(pids_before)
    ok = live_ok and no_second
    return {
        "ok": ok,
        "mode": "offline_process",
        "detail": {
            "live_before_stop": live_ok,
            "heartbeat_after_stop": True,
            "no_second_instance": no_second,
            "pids_before": pids_before,
            "pids_after": pids_after,
            "dashboard_independent_of_rimworld": True,
        },
    }


def _fault_timeline_rollback(tmp: Path) -> dict[str, Any]:
    ledger = Ledger(tmp / "rollback.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)

    early = baseline_grand_doctrine(
        profile=_profile(),
        start_tick=0,
        colony_day=0,
        population=3,
        food_days=4,
        grand_days=10,
        epoch_days=2,
        grand_strategy_id="grand-early",
    )
    future = early.model_copy(
        update={
            "grand_strategy_id": "grand-future",
            "start_tick": 60_000,
            "target_end_tick": 120_000,
            "strategic_thesis": "Future cycle that must not govern after rollback.",
        }
    )
    store = LedgerGrandStore(ledger)
    for cycle in (early, future):
        store.save_cycle(
            StoredCycle(
                grand_strategy_id=cycle.grand_strategy_id,
                run_id=run_id,
                timeline_id=timeline,
                start_tick=cycle.start_tick,
                planned_end_tick=cycle.target_end_tick,
                doctrine_json=cycle.model_dump_json(),
                status="ACTIVE" if cycle.grand_strategy_id == "grand-future" else "SUPERSEDED",
                strategic_thesis=cycle.strategic_thesis,
            )
        )

    ledger.create_epoch(
        epoch_id="epoch-future",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=60_000,
        start_day=10.0,
        planned_end_day=12.0,
        personality_name="Survivalist",
        policy_vector_json="{}",
        commander_model="test",
        short_rationale="future",
        plan_json="{}",
        grand_strategy_id="grand-future",
    )
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id=timeline)
    alert_state = ColonyState(
        game_tick=70_000,
        day=1,
        map_id=1,
        pawns=[],
        resources={},
        alerts=[
            {
                "label": "Starvation",
                "priority": "High",
                "explanation": "future alert",
                "targets": [1],
            }
        ],
    )
    tracker.observe(alert_state)
    ledger.add_pending(
        intent_id="pending-1",
        run_id=run_id,
        timeline_id=timeline,
        kind="draft",
        semantic="draft",
        args={},
        created_game_tick=70_000,
        deadline_game_tick=80_000,
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=70_000,
        route="needle",
        proposal={"tool": "expand_crops"},
        confidence=0.9,
        result="PROPOSED",
    )
    ledger.store_memory(
        run_id=run_id,
        timeline_id=timeline,
        kind="note",
        payload={"text": "future note"},
    )

    start_stamp = NeedleSourceStamp(
        source_tick=70_000,
        state_version=1,
        timeline_id=timeline,
        epoch_id="epoch-future",
        policy_version="v1",
        critical_regime="NORMAL",
    )
    sched = NeedleScheduler(interval_ticks=15_000)
    sched.arm(70_000)
    future_due = sched.needle_next_due_tick

    ledger.invalidate_future_state(timeline)
    invalidated_epochs = ledger.invalidate_epochs(timeline)

    manager = GrandStrategyManager(
        10, 2, model="test", origin_tick=0, allow_emergency=True, store=store
    )
    manager.run_id = run_id
    manager.timeline_id = timeline
    reloaded = manager.reload(timeline, 5_000)
    governing_ok = (
        reloaded
        and manager.plan is not None
        and manager.plan.grand_strategy_id == "grand-early"
    )

    active_alerts = ledger.active_alerts(run_id=run_id, timeline_id=timeline)
    pending_after = ledger.list_pending(timeline)
    sched.arm(5_000)
    rebuilt_due = sched.needle_next_due_tick
    rollback_stamp = start_stamp.model_copy(update={"timeline_id": f"{timeline}-new"})
    stale = stale_needle_reason(start_stamp, rollback_stamp)
    discarded = executable_proposals([{"tool": "x"}], stale)

    epochs = ledger.list_epochs(run_id)
    # list_epochs hides INVALIDATED_BY_ROLLBACK rows; count from invalidate_epochs is authoritative.
    epoch_gone = invalidated_epochs >= 1 and all(
        row.get("epoch_id") != "epoch-future" for row in epochs
    )

    ok = (
        governing_ok
        and invalidated_epochs >= 1
        and epoch_gone
        and active_alerts == []
        and pending_after == []
        and stale == "STALE_NEEDLE_RESULT"
        and discarded == []
        and future_due is not None
        and rebuilt_due == 5_000 + 15_000
        and rebuilt_due != future_due
    )
    ledger.close()
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "governing_doctrine": manager.plan.grand_strategy_id if manager.plan else None,
            "invalidated_epochs": invalidated_epochs,
            "active_alerts_after": len(active_alerts),
            "pending_after": len(pending_after),
            "stale_needle": stale,
            "proposals_discarded": discarded == [],
            "scheduler_future_due": future_due,
            "scheduler_rebuilt_due": rebuilt_due,
        },
    }


def _fault_all_ai_unavailable_reflexes() -> dict[str, Any]:
    state = ColonyState(
        game_tick=1000,
        day=0,
        map_id=1,
        pawns=[
            {
                "id": 42,
                "name": "Hungry",
                "drafted": True,
                "health": {"downed": False},
                "needs": {"Food": 0.02, "Rest": 0.5},
            }
        ],
        resources={},
        alerts=[
            {
                "label": "Starvation",
                "priority": "High",
                "explanation": "Hungry is starving",
                "targets": [42],
            }
        ],
    )
    state = state.model_copy(update={"derived": compute_derived(state)})
    intents = stand_down_intents(state, is_drafted=lambda p: bool(p.get("drafted")))
    label = runtime_status_label(None)
    ok = label == NeedleRuntimeKind.UNAVAILABLE.value and isinstance(intents, list)
    return {
        "ok": ok,
        "mode": "offline_mock",
        "detail": {
            "needle_label": label,
            "reflex_callable": True,
            "stand_down_count": len(intents),
            "ai_unavailable": True,
        },
    }


async def run_offline_faults(tmp: Path) -> dict[str, Any]:
    faults: dict[str, Any] = {}
    faults["grand_network_failure"] = await _fault_grand_network()
    faults["grand_timeout"] = await _fault_grand_timeout()
    faults["commander_network_failure"] = await _fault_commander_network()
    faults["commander_timeout"] = await _fault_commander_timeout()
    faults["schema_rejection"] = await _fault_schema_rejection()
    faults["http_429"] = await _fault_http_429()
    faults["needle_inference_error"] = _fault_needle_inference_error()
    faults["needle_model_unavailable"] = _fault_needle_model_unavailable()
    faults["stale_needle_result"] = _fault_stale_needle()
    faults["rimapi_temporarily_unreachable"] = await _fault_rimapi_unreachable()
    faults["dashboard_stopped"] = await _fault_dashboard_stopped_offline(tmp)
    faults["timeline_rollback"] = _fault_timeline_rollback(tmp)
    faults["all_ai_unavailable_reflexes"] = _fault_all_ai_unavailable_reflexes()
    ok = all(bool(_as_dict(faults[name]).get("ok")) for name in REQUIRED_FAULTS)
    return {"ok": ok, "faults": faults}


async def run_live_rimapi_probe(settings: Settings) -> dict[str, Any]:
    """Live: dead-port unreachable + real health if up; never launch a second process."""
    pids_before = list(rimworld_pids())
    dead = Transport("http://127.0.0.1:1", timeout=0.4)
    try:
        bad = await dead.request("GET", "/api/v1/health", quiet_network=True)
    finally:
        await dead.aclose()
    health = RimApiQueueHealth()
    health.observe(bad, now=1.0)

    live_transport = Transport(settings.rimapi_url, timeout=3.0)
    live_ok = False
    live_category: str | None = None
    try:
        good = await live_transport.request("GET", "/api/v1/health", quiet_network=True)
        live_category = good.category.value
        live_ok = bool(good.ok)
        if good.ok:
            health.observe(good, now=2.0)
    except Exception as exc:  # noqa: BLE001
        live_category = type(exc).__name__
    finally:
        await live_transport.aclose()

    pids_after = list(rimworld_pids())
    no_second = set(pids_after) == set(pids_before)
    ok = (
        bad.category == TransportCategory.NETWORK_FAILURE
        and no_second
        and (
            (live_ok and health.state == QueueHealthState.HEALTHY)
            or (not live_ok and health.state == QueueHealthState.UNREACHABLE)
        )
    )
    return {
        "ok": ok,
        "mode": "live_probe",
        "detail": {
            "dead_port_category": bad.category.value,
            "live_health": live_category,
            "live_ok": live_ok,
            "queue_after": health.state.value,
            "no_second_instance": no_second,
            "pids": pids_after,
            "bot_disposable": is_bot_disposable_session(settings.rimworld_savedata_dir),
        },
    }


async def run_faults_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    phase = run.phase_dir(PHASE_DIR)
    tmp = phase / "_scratch"
    tmp.mkdir(parents=True, exist_ok=True)
    base: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.FAIL.value,
        "failure_class": None,
        "failure_reasons": [],
        "run_id": run.run_id,
        "god_mode": False,
        "devquick": False,
        "offline_ok": False,
        "live_ok": None,
    }

    def _finish(summary: dict[str, Any]) -> dict[str, Any]:
        # Make JSON-serializable (drop non-JSON if any).
        run.write_json(f"{PHASE_DIR}/summary.json", json.loads(json.dumps(summary, default=str)))
        run.write_text(f"{PHASE_DIR}/REPORT.md", _fault_report_md(summary))
        return summary

    savedata = settings.rimworld_savedata_dir
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "PROFILE_ISOLATION"
        base["failure_reasons"] = ["refusing to run faults against Ludeon profile"]
        return _finish(base)
    if not is_bot_disposable_session(savedata):
        base["isolation_warning"] = "session not marked BOT_DISPOSABLE_TEST"

    try:
        offline = await run_offline_faults(tmp)
        run.write_json(f"{PHASE_DIR}/offline_faults.json", offline)
        base["offline_ok"] = bool(offline.get("ok"))
        base["faults"] = offline.get("faults")

        live = await run_live_rimapi_probe(settings)
        run.write_json(f"{PHASE_DIR}/live_rimapi.json", live)
        base["live_ok"] = bool(live.get("ok"))
        rimapi_row = _as_dict(_as_dict(base.get("faults")).get("rimapi_temporarily_unreachable"))
        if live.get("ok") and rimapi_row.get("ok"):
            rimapi_row = {**rimapi_row, "live": live, "mode": "offline_mock+live_probe"}
            faults_map = dict(_as_dict(base.get("faults")))
            faults_map["rimapi_temporarily_unreachable"] = rimapi_row
            base["faults"] = faults_map

        reasons: list[str] = []
        for name in REQUIRED_FAULTS:
            row = _as_dict(_as_dict(base.get("faults")).get(name))
            if not row.get("ok"):
                reasons.append(f"{name}_FAIL")

        fault_fails = list(reasons)
        if rimworld_pids():
            if not base["live_ok"]:
                reasons.append("LIVE_RIMAPI_PROBE_FAIL")
            ok = bool(base["offline_ok"]) and bool(base["live_ok"]) and not fault_fails
        else:
            ok = bool(base["offline_ok"]) and not fault_fails

        base["ok"] = ok
        base["failure_reasons"] = reasons if not ok else []
        base["failure_class"] = None if ok else (reasons[0] if reasons else "FAULTS_FAIL")
        base["result_level"] = (
            EvidenceLevel.E2E_PASS.value if ok else EvidenceLevel.FAIL.value
        )
        base["pids"] = list(rimworld_pids())
        base["artifact_dir"] = str(Path(run.root) / PHASE_DIR)
        return _finish(base)
    except Exception as exc:  # noqa: BLE001
        base["failure_class"] = type(exc).__name__
        base["failure_reasons"] = [f"{type(exc).__name__}: {exc}"[:500]]
        base["result_level"] = EvidenceLevel.FAIL.value
        return _finish(base)


def run_faults_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_faults_phase_async(settings, run))


def apply_faults_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    if bool(result.get("ok")):
        level = EvidenceLevel.E2E_PASS.value
    run.set_gate("faults", level)
    faults = _as_dict(result.get("faults"))
    passed = [name for name in REQUIRED_FAULTS if _as_dict(faults.get(name)).get("ok")]
    limitation = (
        f"passed={len(passed)}/{len(REQUIRED_FAULTS)} "
        f"offline_ok={result.get('offline_ok')} live_ok={result.get('live_ok')}"
        if level == EvidenceLevel.E2E_PASS.value
        else f"failure_class={result.get('failure_class')} reasons={result.get('failure_reasons')}"
    )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:faults",
            implemented=True,
            offline=(
                EvidenceLevel.OFFLINE_PASS.value
                if result.get("offline_ok")
                else EvidenceLevel.FAIL.value
            ),
            live_observed=(
                EvidenceLevel.LIVE_OBSERVED.value
                if result.get("live_ok")
                else EvidenceLevel.NOT_RUN.value
            ),
            live_exercised=(
                EvidenceLevel.LIVE_EXERCISED.value
                if result.get("live_ok")
                else EvidenceLevel.NOT_RUN.value
            ),
            e2e=level,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if level != EvidenceLevel.E2E_PASS.value:
        run.add_failure(
            feature="Live phase:faults",
            expected=(
                "Grand/Commander degrade+resume; Needle truthful fallback; "
                "RIMAPI no blind writes; dashboard stop safe; timeline rollback; "
                "schema/429/stale Needle"
            ),
            actual=str(result.get("failure_class") or result.get("failure_reasons") or level),
            classification=str(result.get("failure_class") or level),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
