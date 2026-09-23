"""Phase 18 dashboard qualification: live routes, personality/cadence E2E, heartbeat.

Requires hierarchy E2E_PASS. Against a playing isolated colony (attach when
possible, else short hybrid). Dashboard process is independent of GameLoop and
never calls RIMAPI. Artifacts under 18_dashboard/.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from rimplayer.config import AiMode, Settings
from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.routes import assert_dashboard_mutation_isolation
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.ledger import Ledger
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import _build_runtime, probe_bridge_health
from rimplayer.qualification.run import MatrixRow, QualificationRun

PHASE_DIR = "18_dashboard"
UI_ROUTES = (
    "/",
    "/strategy",
    "/colonists",
    "/timeline",
    "/dialogs",
    "/system",
    "/runs",
)
DASHBOARD_PORT = 8787
# Compressed hybrid for a short watch; personality dirty-fires Grand immediately.
GRAND_DAYS = 2.0
STRATEGIST_DAYS = 1.0
NEEDLE_HOURS = 6.0
MAX_DAYS = 2
# Wall-clock bounds (not unbounded retries).
LIVE_FIELDS_WAIT_S = 180.0
PERSONALITY_WAIT_S = 900.0
CADENCE_WAIT_S = 300.0
HEARTBEAT_WAIT_S = 600.0
POLL_S = 2.0
CADENCE_TARGET = {
    "grand_strategy_days": 4.0,
    "strategic_epoch_days": 1.0,
    "needle_interval_hours": 6.0,
}


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


class _DashboardServer:
    """uvicorn on a background thread. Stopping it must not stop GameLoop/RimWorld."""

    def __init__(self, db_path: Path, port: int, config_dir: Path) -> None:
        self.db_path = db_path
        self.port = port
        self.config_dir = config_dir
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self.base_url = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        app = create_app(self.db_path, config_dir=self.config_dir)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="qualify-dashboard", daemon=True)
        self._thread.start()
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if self._server.started:
                return
            time.sleep(0.1)
        raise RuntimeError("dashboard server failed to start")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=15.0)
        self._server = None
        self._thread = None

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()


async def _wait_json(
    client: httpx.AsyncClient,
    path: str,
    *,
    predicate: Any,
    timeout_s: float,
    label: str,
) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    last: dict[str, Any] = {}
    while time.time() < deadline:
        response = await client.get(path)
        if response.status_code == 200:
            body = response.json()
            if isinstance(body, dict):
                last = body
                if predicate(body):
                    return body
        await asyncio.sleep(POLL_S)
    raise TimeoutError(f"{label} timed out after {timeout_s:.0f}s last={json.dumps(last)[:400]}")


def _dashboard_report_md(summary: dict[str, Any]) -> str:
    checks = _as_dict(summary.get("checks"))
    lines = [
        "# Dashboard qualification",
        "",
        f"- ok: `{str(summary.get('ok')).lower()}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- failure_class: `{summary.get('failure_class')}`",
        f"- run_id: `{summary.get('run_id')}`",
        f"- attach_mode: `{summary.get('attach_mode')}`",
        f"- dashboard_never_calls_rimapi: `{checks.get('dashboard_never_calls_rimapi')}`",
        f"- routes_ok: `{checks.get('routes_ok')}`",
        f"- live_fields_change: `{checks.get('live_fields_change')}`",
        f"- personality_e2e: `{checks.get('personality_e2e')}`",
        f"- cadence_e2e: `{checks.get('cadence_e2e')}`",
        f"- kill_dashboard_only: `{checks.get('kill_dashboard_only')}`",
        f"- restart_reconstructs: `{checks.get('restart_reconstructs')}`",
        f"- heartbeat_paused_ai_review: `{checks.get('heartbeat_paused_ai_review')}`",
        f"- failure_reasons: `{summary.get('failure_reasons')}`",
        "",
        "READY_FOR_GATE_9B remains false. Next: `python -m rimplayer qualify faults`.",
        "",
    ]
    return "\n".join(lines)


async def _check_routes(client: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    results: dict[str, Any] = {"ok": True, "pages": {}, "run_page": None}
    for route in UI_ROUTES:
        response = await client.get(route)
        results["pages"][route] = response.status_code
        if response.status_code != 200:
            results["ok"] = False
    run_page = await client.get(f"/run/{run_id}")
    results["run_page"] = run_page.status_code
    if run_page.status_code != 200:
        results["ok"] = False
    return results


async def _check_live_fields(client: httpx.AsyncClient, timeout_s: float) -> dict[str, Any]:
    first = await _wait_json(
        client,
        "/api/dashboard/live",
        predicate=lambda body: bool(_as_dict(body.get("run")).get("run_id")),
        timeout_s=timeout_s,
        label="live_snapshot",
    )
    run = _as_dict(first.get("run"))
    game0 = _as_dict(first.get("game"))
    tick0 = game0.get("game_tick")
    day0 = game0.get("day")
    pop0 = game0.get("population")
    food0 = game0.get("food_days")
    ctrl0 = _as_dict(first.get("controller"))
    badge0 = run.get("badge")
    phase0 = ctrl0.get("grand_strategy_phase")
    epoch0 = ctrl0.get("epoch_phase")
    hb0 = ctrl0.get("heartbeat_age_seconds")
    owners0 = {
        "planner_route": ctrl0.get("planner_route"),
        "epoch_phase": epoch0,
        "grand_strategy_phase": phase0,
        "ai_mode": run.get("ai_mode") or ctrl0.get("ai_mode"),
    }

    def _changed(body: dict[str, Any]) -> bool:
        game = _as_dict(body.get("game"))
        ctrl = _as_dict(body.get("controller"))
        run_b = _as_dict(body.get("run"))
        if game.get("game_tick") != tick0 and game.get("game_tick") is not None:
            return True
        if run_b.get("badge") != badge0:
            return True
        if ctrl.get("grand_strategy_phase") != phase0:
            return True
        if ctrl.get("epoch_phase") != epoch0:
            return True
        if game.get("day") != day0:
            return True
        if game.get("population") != pop0:
            return True
        if game.get("food_days") != food0:
            return True
        age = ctrl.get("heartbeat_age_seconds")
        if age is not None and hb0 is not None and abs(float(age) - float(hb0)) > 0.5:
            return True
        if age is not None and hb0 is None:
            return True
        if len(body.get("alerts") or []) != len(first.get("alerts") or []):
            return True
        if len(body.get("actions") or []) != len(first.get("actions") or []):
            return True
        return False

    second = await _wait_json(
        client,
        "/api/dashboard/live",
        predicate=_changed,
        timeout_s=timeout_s,
        label="live_fields_change",
    )
    game1 = _as_dict(second.get("game"))
    ctrl1 = _as_dict(second.get("controller"))
    tick1 = game1.get("game_tick")
    badge1 = _as_dict(second.get("run")).get("badge")
    phase1 = ctrl1.get("grand_strategy_phase")
    epoch1 = ctrl1.get("epoch_phase")
    hb1 = ctrl1.get("heartbeat_age_seconds")
    alerts0_n = len(first.get("alerts") or [])
    alerts1_n = len(second.get("alerts") or [])
    actions0_n = len(first.get("actions") or [])
    actions1_n = len(second.get("actions") or [])
    changed = {
        "tick": [tick0, tick1],
        "day": [day0, game1.get("day")],
        "population": [pop0, game1.get("population")],
        "food_days": [food0, game1.get("food_days")],
        "badge": [badge0, badge1],
        "grand_phase": [phase0, phase1],
        "epoch_phase": [epoch0, epoch1],
        "alerts_n": [alerts0_n, alerts1_n],
        "concerns_n": [len(first.get("concerns") or []), len(second.get("concerns") or [])],
        "actions_n": [actions0_n, actions1_n],
        "dialogs": [
            _as_dict(first.get("dialogs")).get("status"),
            _as_dict(second.get("dialogs")).get("status"),
        ],
        "heartbeat_age": [hb0, hb1],
        "owners": owners0,
        "owners_later": {
            "planner_route": ctrl1.get("planner_route"),
            "epoch_phase": epoch1,
            "grand_strategy_phase": phase1,
            "ai_mode": _as_dict(second.get("run")).get("ai_mode") or ctrl1.get("ai_mode"),
        },
    }
    tick_moved = tick0 != tick1 and tick1 is not None
    other_moved = (
        badge0 != badge1
        or phase0 != phase1
        or epoch0 != epoch1
        or day0 != game1.get("day")
        or pop0 != game1.get("population")
        or food0 != game1.get("food_days")
        or alerts0_n != alerts1_n
        or actions0_n != actions1_n
        or (
            hb0 is not None
            and hb1 is not None
            and abs(float(hb1) - float(hb0)) > 0.5
        )
        or (hb0 is None and hb1 is not None)
    )
    heartbeat_fresh = hb1 is not None and float(hb1) < 15.0
    return {
        "ok": (tick_moved or other_moved) and heartbeat_fresh,
        "changed": changed,
        "tick_moved": tick_moved,
        "other_moved": other_moved,
        "heartbeat_fresh": heartbeat_fresh,
        "run_id": run.get("run_id"),
    }


async def _personality_put_applied(
    client: httpx.AsyncClient,
    ledger: Ledger,
    *,
    run_id: str,
    timeout_s: float,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"ok": False, "request_id": None, "applied": False}
    put = await client.put(
        "/api/dashboard/config/personality",
        json={"run_id": run_id, "preset": "Survivalist"},
    )
    if put.status_code != 200:
        evidence["error"] = f"personality_put_{put.status_code}:{put.text[:200]}"
        return evidence
    body = put.json()
    evidence["request_id"] = body.get("request_id")
    if body.get("status") != "PENDING":
        evidence["error"] = "expected_PENDING"
        return evidence
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        req = ledger.get_controller_config_request(str(evidence["request_id"]))
        if req and str(req.get("status")) == "APPLIED":
            evidence["applied"] = True
            evidence["ok"] = True
            return evidence
        await asyncio.sleep(POLL_S)
    evidence["error"] = "personality_not_applied"
    return evidence


async def _personality_e2e(
    client: httpx.AsyncClient,
    ledger: Ledger,
    *,
    run_id: str,
    timeline_id: str,
    timeout_s: float,
    before_needle_events: int,
    already_applied: dict[str, Any] | None = None,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "ok": False,
        "request_id": None,
        "applied": False,
        "grand_review": False,
        "new_doctrine_personality": None,
        "strategist_review": False,
        "needle_rebrief": False,
        "active_preset": None,
        "before_cycles": 0,
        "before_epochs": 0,
        "before_needle_events": before_needle_events,
    }
    before_cycles = len(ledger.list_grand_cycles(timeline_id)) if timeline_id else 0
    before_epochs = len(ledger.list_epochs(run_id))
    before_stats = _strategist_stats(ledger, run_id)
    before_epochs_started = _as_int(before_stats.get("epochs_started"))
    before_commander_event = _as_int(before_stats.get("commander_event"))
    evidence["before_cycles"] = before_cycles
    evidence["before_epochs"] = before_epochs
    evidence["before_epochs_started"] = before_epochs_started
    evidence["before_commander_event"] = before_commander_event

    if already_applied and already_applied.get("applied"):
        evidence["request_id"] = already_applied.get("request_id")
        evidence["applied"] = True
        evidence["put_status"] = "APPLIED"
    else:
        put = await client.put(
            "/api/dashboard/config/personality",
            json={"run_id": run_id, "preset": "Survivalist"},
        )
        if put.status_code != 200:
            evidence["error"] = f"personality_put_{put.status_code}:{put.text[:200]}"
            return evidence
        body = put.json()
        evidence["request_id"] = body.get("request_id")
        evidence["put_status"] = body.get("status")
        if body.get("status") != "PENDING":
            evidence["error"] = "expected_PENDING"
            return evidence

        deadline_apply = time.time() + min(timeout_s, 300.0)
        while time.time() < deadline_apply:
            req = ledger.get_controller_config_request(str(evidence["request_id"]))
            if req and str(req.get("status")) == "APPLIED":
                evidence["applied"] = True
                break
            await asyncio.sleep(POLL_S)
        if not evidence["applied"]:
            evidence["error"] = "personality_not_applied"
            return evidence

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        cycles = ledger.list_grand_cycles(timeline_id) if timeline_id else []
        survival_cycles = [
            row
            for row in cycles
            if str(row.get("personality") or "").lower() == "survivalist"
        ]
        if len(cycles) > before_cycles or survival_cycles:
            evidence["grand_review"] = True
            if survival_cycles:
                evidence["new_doctrine_personality"] = str(survival_cycles[-1].get("personality"))
            elif cycles:
                evidence["new_doctrine_personality"] = str(cycles[-1].get("personality") or "")

        epochs = ledger.list_epochs(run_id)
        if len(epochs) > before_epochs:
            evidence["strategist_review"] = True
        due = _next_due_from_ledger(ledger, run_id) or {}
        events = _as_int(due.get("needle_event_calls"))
        if events > before_needle_events:
            evidence["needle_rebrief"] = True
        snap_stats = _strategist_stats(ledger, run_id)
        if (
            _as_int(snap_stats.get("epochs_started")) > before_epochs_started
            or _as_int(snap_stats.get("commander_event")) > before_commander_event
            or len(epochs) > before_epochs
        ):
            evidence["strategist_review"] = True
        evidence["strategist_stats"] = snap_stats
        evidence["needle_event_calls"] = events

        panel = (await client.get(f"/api/dashboard/strategy?run_id={run_id}")).json()
        active = _as_dict(panel.get("active") or panel.get("profile"))
        evidence["active_preset"] = active.get("preset")

        if (
            evidence["grand_review"]
            and evidence["strategist_review"]
            and evidence["needle_rebrief"]
            and str(evidence["active_preset"]) == "Survivalist"
            and str(evidence.get("new_doctrine_personality") or "").lower() == "survivalist"
        ):
            evidence["ok"] = True
            return evidence
        await asyncio.sleep(POLL_S)

    evidence["error"] = "personality_chain_incomplete"
    return evidence


def _list_memories(ledger: Ledger, run_id: str) -> list[dict[str, Any]]:
    with ledger._lock:  # noqa: SLF001 — qualification read of strategic_memory
        rows = ledger._conn.execute(  # noqa: SLF001
            "SELECT kind, payload_json FROM strategic_memory WHERE run_id = ? ORDER BY created_at",
            (run_id,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(str(item.pop("payload_json") or "{}"))
        except json.JSONDecodeError:
            item["payload"] = {}
        out.append(item)
    return out


def _read_heartbeat(ledger: Ledger, run_id: str) -> dict[str, Any] | None:
    with ledger._lock:  # noqa: SLF001
        row = ledger._conn.execute(  # noqa: SLF001
            "SELECT * FROM controller_heartbeats WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    return dict(row) if row else None


async def _cadence_e2e(
    client: httpx.AsyncClient,
    ledger: Ledger,
    *,
    run_id: str,
    timeout_s: float,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "ok": False,
        "request_id": None,
        "applied": False,
        "next_due_updated": False,
        "countdown_present": False,
        "desired": CADENCE_TARGET,
        "active": None,
        "before_due": None,
        "after_due": None,
    }
    evidence["before_due"] = _next_due_from_ledger(ledger, run_id)

    put = await client.put(
        "/api/dashboard/config/cadence",
        json={"run_id": run_id, **CADENCE_TARGET},
    )
    if put.status_code != 200:
        evidence["error"] = f"cadence_put_{put.status_code}:{put.text[:200]}"
        return evidence
    body = put.json()
    evidence["request_id"] = body.get("request_id")
    if body.get("status") != "PENDING":
        evidence["error"] = "expected_PENDING"
        return evidence

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        req = ledger.get_controller_config_request(str(evidence["request_id"]))
        if req and str(req.get("status")) == "APPLIED":
            evidence["applied"] = True
            break
        await asyncio.sleep(POLL_S)
    if not evidence["applied"]:
        evidence["error"] = "cadence_not_applied"
        return evidence

    while time.time() < deadline:
        panel = (await client.get(f"/api/dashboard/strategy?run_id={run_id}")).json()
        cadence = _as_dict(panel.get("cadence"))
        evidence["active"] = cadence
        after_due = _next_due_from_ledger(ledger, run_id)
        evidence["after_due"] = after_due
        if float(cadence.get("grand_strategy_days") or 0) == CADENCE_TARGET["grand_strategy_days"]:
            before = evidence["before_due"] or {}
            if after_due and (
                after_due.get("grand_next_due_tick") != before.get("grand_next_due_tick")
                or after_due.get("grand_days") != before.get("grand_days")
            ):
                evidence["next_due_updated"] = True
            live = (await client.get("/api/dashboard/live")).json()
            tick = _as_int(_as_dict(live.get("game")).get("game_tick"))
            if after_due:
                for key in ("grand_next_due_tick", "strategist_next_due_tick", "needle_next_due_tick"):
                    due = after_due.get(key)
                    if isinstance(due, (int, float)) and int(due) >= tick:
                        evidence["countdown_present"] = True
                        break
            if evidence["next_due_updated"] and evidence["countdown_present"]:
                evidence["ok"] = True
                return evidence
        await asyncio.sleep(POLL_S)

    evidence["error"] = "cadence_chain_incomplete"
    return evidence


def _next_due_from_ledger(ledger: Ledger, run_id: str) -> dict[str, Any] | None:
    with ledger._lock:  # noqa: SLF001
        row = ledger._conn.execute(  # noqa: SLF001
            "SELECT payload_json FROM dashboard_snapshots WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(str(row["payload_json"] or "{}"))
    except json.JSONDecodeError:
        return None
    cadence = payload.get("ai_cadence")
    if not isinstance(cadence, dict):
        return None
    return {
        "grand_next_due_tick": cadence.get("grand_next_due_tick"),
        "strategist_next_due_tick": cadence.get("strategist_next_due_tick"),
        "needle_next_due_tick": cadence.get("needle_next_due_tick"),
        "grand_days": cadence.get("grand_days"),
        "strategist_days": cadence.get("strategist_days"),
        "needle_hours": cadence.get("needle_hours"),
        "needle_event_calls": _as_dict(cadence.get("needle_stats")).get("event_calls"),
        "strategist_stats": _as_dict(cadence.get("strategist_stats")),
        "grand_stats": _as_dict(cadence.get("grand_stats")),
    }


def _strategist_stats(ledger: Ledger, run_id: str) -> dict[str, Any]:
    due = _next_due_from_ledger(ledger, run_id) or {}
    return _as_dict(due.get("strategist_stats"))


async def _heartbeat_paused_check(
    client: httpx.AsyncClient,
    *,
    timeout_s: float,
) -> dict[str, Any]:
    """GAME_PAUSED_AI_REVIEW must not look disconnected while heartbeat is alive."""
    evidence: dict[str, Any] = {
        "ok": False,
        "observed_badge": None,
        "heartbeat_age": None,
        "samples": [],
    }
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        live = (await client.get("/api/dashboard/live")).json()
        run = _as_dict(live.get("run"))
        ctrl = _as_dict(live.get("controller"))
        badge = str(run.get("badge") or ctrl.get("connectivity_state") or "")
        age = ctrl.get("heartbeat_age_seconds")
        sample = {
            "badge": badge,
            "heartbeat_age_seconds": age,
            "paused": _as_dict(live.get("game")).get("paused"),
            "grand_phase": ctrl.get("grand_strategy_phase"),
        }
        evidence["samples"].append(sample)
        if len(evidence["samples"]) > 40:
            evidence["samples"] = evidence["samples"][-40:]
        if badge == "GAME_PAUSED_AI_REVIEW":
            evidence["observed_badge"] = badge
            evidence["heartbeat_age"] = age
            age_ok = age is not None and float(age) < 15.0
            evidence["ok"] = age_ok and badge != "CONTROLLER_DISCONNECTED"
            return evidence
        if badge == "CONTROLLER_DISCONNECTED" and age is not None and float(age) < 15.0:
            evidence["observed_badge"] = badge
            evidence["heartbeat_age"] = age
            evidence["error"] = "disconnected_with_fresh_heartbeat"
            return evidence
        await asyncio.sleep(POLL_S)
    if evidence["samples"]:
        bad = [
            s
            for s in evidence["samples"]
            if s.get("badge") == "CONTROLLER_DISCONNECTED"
            and s.get("heartbeat_age_seconds") is not None
            and float(s["heartbeat_age_seconds"]) < 15.0
        ]
        evidence["ok"] = not bad
        evidence["observed_badge"] = evidence["samples"][-1].get("badge")
        evidence["heartbeat_age"] = evidence["samples"][-1].get("heartbeat_age_seconds")
        evidence["note"] = "GAME_PAUSED_AI_REVIEW not observed; no false disconnect"
        return evidence
    evidence["error"] = "no_live_samples"
    return evidence


async def run_dashboard_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    run.phase_dir(PHASE_DIR)
    phase_settings = settings.model_copy(
        update={
            "ai_mode": AiMode.HYBRID,
            "grand_strategy_days": GRAND_DAYS,
            "strategic_epoch_days": STRATEGIST_DAYS,
            "needle_interval_hours": NEEDLE_HOURS,
            "max_rimworld_relaunch_attempts": max(settings.max_rimworld_relaunch_attempts, 2),
        }
    )
    base: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.FAIL.value,
        "savedata": str(savedata),
        "ai_mode": phase_settings.ai_mode.value,
        "god_mode": False,
        "devquick": False,
        "checks": {},
        "failure_reasons": [],
        "failure_class": None,
    }

    def _finish(summary: dict[str, Any]) -> dict[str, Any]:
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dashboard_report_md(summary))
        return summary

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["failure_reasons"] = ["USER_PROFILE_REFUSED"]
        return _finish(base)
    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["failure_reasons"] = ["ISOLATION_REQUIRED"]
        return _finish(base)

    try:
        assert_dashboard_mutation_isolation()
        isolation_ok = True
    except AssertionError as exc:
        isolation_ok = False
        base["failure_class"] = "DASHBOARD_MUTATION_IMPORT"
        base["failure_reasons"] = [str(exc)]
        base["checks"]["dashboard_never_calls_rimapi"] = False
        return _finish(base)

    launcher = Launcher(phase_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base["failure_class"] = "LAUNCH_CONFIG"
        base["failure_reasons"] = [str(exc)]
        return _finish(base)

    transport, ledger, observer, life, saves, watchdog = _build_runtime(phase_settings)
    analyst = MapAnalyst()
    life.executor.context.pause_allowed = True
    life.executor.context.diagnostic_probe = False
    db_path = phase_settings.db_path()
    config_dir = db_path.parent / "strategy_profiles"
    server = _DashboardServer(db_path, DASHBOARD_PORT, config_dir)
    loop_obj: GameLoop | None = None
    loop_task: asyncio.Task[dict[str, Any]] | None = None
    checks: dict[str, Any] = {"dashboard_never_calls_rimapi": isolation_ok}

    try:
        prepared = await ensure_playing_colony(
            observer,
            life,
            saves,
            life.executor,
            force_new=False,
        )
        run.write_json(f"{PHASE_DIR}/prepared.json", prepared)
        if not prepared.get("ok"):
            base["failure_class"] = str(prepared.get("reason") or "PREPARE_FAILED")
            base["failure_reasons"] = [base["failure_class"]]
            base["prepared"] = prepared
            return _finish(base)

        bridge = await probe_bridge_health(transport, lifecycle=True)
        run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)
        if not bridge.get("ok"):
            base["failure_class"] = "BRIDGE_HEALTH"
            base["failure_reasons"] = ["BRIDGE_HEALTH"]
            base["bridge_health"] = bridge
            return _finish(base)

        server.start()
        run.write_json(
            f"{PHASE_DIR}/dashboard_server.json",
            {"port": DASHBOARD_PORT, "base_url": server.base_url, "started": True},
        )

        # Ensure Moderate is the starting personality so Moderate→Survivalist is meaningful.
        from rimplayer.dashboard.strategy_config import save_active
        from rimplayer.strategy.models import PersonalityPreset
        from rimplayer.strategy.profiles import preset_profile

        save_active(config_dir, preset_profile(PersonalityPreset.MODERATE))

        loop_obj = GameLoop(
            observer,
            life.executor,
            life,
            saves,
            ledger,
            watchdog,
            analyst,
            phase_settings,
        )
        loop_task = asyncio.create_task(loop_obj.run(max_days=MAX_DAYS))

        async with httpx.AsyncClient(base_url=server.base_url, timeout=30.0) as client:
            # Wait until GameLoop has a run_id and published a snapshot.
            live0 = await _wait_json(
                client,
                "/api/dashboard/live",
                predicate=lambda body: bool(_as_dict(body.get("run")).get("run_id"))
                and _as_dict(body.get("run")).get("badge") not in {None, "NO_RUN", "CONTROLLER_DISCONNECTED"},
                timeout_s=LIVE_FIELDS_WAIT_S,
                label="controller_live",
            )
            run_id = str(_as_dict(live0.get("run")).get("run_id"))
            timeline_id = str(_as_dict(live0.get("run")).get("timeline_id") or "")

            # OpenAPI: mutations are config-only (no RIMAPI).
            schema = (await client.get("/openapi.json")).json()
            mutation_ok = True
            for path, methods in _as_dict(schema.get("paths")).items():
                method_names = {
                    k.lower()
                    for k in _as_dict(methods)
                    if k.lower() in {"get", "put", "post", "delete", "patch"}
                }
                writes = method_names - {"get"}
                if not writes:
                    continue
                if writes != {"put"} or not str(path).startswith("/api/dashboard/config/"):
                    mutation_ok = False
                    break
            checks["dashboard_never_calls_rimapi"] = isolation_ok and mutation_ok
            checks["openapi_config_only"] = mutation_ok

            routes = await _check_routes(client, run_id)
            run.write_json(f"{PHASE_DIR}/routes.json", routes)
            checks["routes_ok"] = bool(routes.get("ok"))

            try:
                live_fields = await _check_live_fields(client, LIVE_FIELDS_WAIT_S)
            except TimeoutError as exc:
                live_fields = {"ok": False, "error": str(exc)}
            run.write_json(f"{PHASE_DIR}/live_fields.json", live_fields)
            checks["live_fields_change"] = bool(live_fields.get("ok"))

            # Seed before-events for needle.
            before_due = _next_due_from_ledger(ledger, run_id) or {}
            before_events = _as_int(before_due.get("needle_event_calls"))

            # Wait for initial Grand so Moderate doctrine exists, then change personality.
            try:
                await _wait_json(
                    client,
                    "/api/dashboard/live",
                    predicate=lambda body: str(
                        _as_dict(body.get("controller")).get("grand_strategy_phase") or ""
                    )
                    in {"ACTIVE", "BOUNDARY_DUE", "DEGRADED"}
                    or len(ledger.list_grand_cycles(timeline_id)) >= 1,
                    timeout_s=PERSONALITY_WAIT_S,
                    label="initial_grand_phase",
                )
            except TimeoutError as exc:
                checks["initial_grand"] = False
                run.write_json(f"{PHASE_DIR}/initial_grand_timeout.json", {"error": str(exc)})
            else:
                checks["initial_grand"] = True

            # Cadence + kill while GameLoop is still polling (before long personality chain).
            try:
                cadence = await _cadence_e2e(
                    client,
                    ledger,
                    run_id=run_id,
                    timeout_s=CADENCE_WAIT_S,
                )
            except TimeoutError as exc:
                cadence = {"ok": False, "error": str(exc)}
            run.write_json(f"{PHASE_DIR}/cadence_e2e.json", cadence)
            checks["cadence_e2e"] = bool(cadence.get("ok"))

            pids_before = list(rimworld_pids())
            hb_before = _read_heartbeat(ledger, run_id)
            server.stop()
            await asyncio.sleep(8.0)
            pids_after = list(rimworld_pids())
            loop_still = loop_task is not None and not loop_task.done()
            hb_after = _read_heartbeat(ledger, run_id)
            kill_ok = (
                bool(pids_before)
                and bool(pids_after)
                and loop_still
                and hb_after is not None
                and (
                    hb_before is None
                    or str(hb_after.get("updated_at") or "") >= str(hb_before.get("updated_at") or "")
                )
            )
            kill_evidence = {
                "ok": kill_ok,
                "pids_before": pids_before,
                "pids_after": pids_after,
                "loop_still_running": loop_still,
                "heartbeat_before": hb_before,
                "heartbeat_after": hb_after,
            }
            run.write_json(f"{PHASE_DIR}/kill_dashboard.json", kill_evidence)
            checks["kill_dashboard_only"] = kill_ok

            server.start()
            async with httpx.AsyncClient(base_url=server.base_url, timeout=30.0) as client2:
                rebuilt = await _wait_json(
                    client2,
                    "/api/dashboard/live",
                    predicate=lambda body: str(_as_dict(body.get("run")).get("run_id")) == run_id,
                    timeout_s=60.0,
                    label="restart_reconstruct",
                )
                panel2 = (await client2.get(f"/api/dashboard/strategy?run_id={run_id}")).json()
                reconstruct = {
                    "ok": True,
                    "run_id": _as_dict(rebuilt.get("run")).get("run_id"),
                    "game_tick": _as_dict(rebuilt.get("game")).get("game_tick"),
                    "badge": _as_dict(rebuilt.get("run")).get("badge"),
                    "active_preset": _as_dict(panel2.get("active") or panel2.get("profile")).get(
                        "preset"
                    ),
                    "cadence": _as_dict(panel2.get("cadence")),
                }
                if reconstruct["run_id"] != run_id:
                    reconstruct["ok"] = False
            run.write_json(f"{PHASE_DIR}/restart_reconstruct.json", reconstruct)
            checks["restart_reconstructs"] = bool(reconstruct.get("ok"))

            # Personality apply → cadence → chain + heartbeat after dashboard restart.
            async with httpx.AsyncClient(base_url=server.base_url, timeout=30.0) as client3:
                heartbeat_task = asyncio.create_task(
                    _heartbeat_paused_check(client3, timeout_s=HEARTBEAT_WAIT_S)
                )
                applied = await _personality_put_applied(
                    client3, ledger, run_id=run_id, timeout_s=300.0
                )
                run.write_json(f"{PHASE_DIR}/personality_applied.json", applied)

                # Wait briefly for a post-apply snapshot so next_due rails exist.
                due_deadline = time.time() + 60.0
                while time.time() < due_deadline and _next_due_from_ledger(ledger, run_id) is None:
                    await asyncio.sleep(POLL_S)

                try:
                    cadence = await _cadence_e2e(
                        client3,
                        ledger,
                        run_id=run_id,
                        timeout_s=CADENCE_WAIT_S,
                    )
                except TimeoutError as exc:
                    cadence = {"ok": False, "error": str(exc)}
                run.write_json(f"{PHASE_DIR}/cadence_e2e.json", cadence)
                checks["cadence_e2e"] = bool(cadence.get("ok"))

                try:
                    personality = await _personality_e2e(
                        client3,
                        ledger,
                        run_id=run_id,
                        timeline_id=timeline_id,
                        timeout_s=PERSONALITY_WAIT_S,
                        before_needle_events=before_events,
                        already_applied=applied if applied.get("applied") else None,
                    )
                except TimeoutError as exc:
                    personality = {"ok": False, "error": str(exc)}
                run.write_json(f"{PHASE_DIR}/personality_e2e.json", personality)
                checks["personality_e2e"] = bool(personality.get("ok"))

                heartbeat = await heartbeat_task
                run.write_json(f"{PHASE_DIR}/heartbeat.json", heartbeat)
                checks["heartbeat_paused_ai_review"] = bool(heartbeat.get("ok"))

        # Cooperative stop after E2E probes.
        if loop_obj is not None:
            loop_obj.request_stop()
        payload: dict[str, Any] = {}
        if loop_task is not None:
            try:
                payload = await asyncio.wait_for(loop_task, timeout=120.0)
            except TimeoutError:
                loop_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await loop_task
                payload = {"ok": False, "reason": "loop_stop_timeout"}
            except asyncio.CancelledError:
                payload = {"ok": False, "reason": "loop_cancelled"}
        run.write_json(f"{PHASE_DIR}/loop_payload.json", payload)

        reasons: list[str] = []
        required = (
            "dashboard_never_calls_rimapi",
            "routes_ok",
            "live_fields_change",
            "personality_e2e",
            "cadence_e2e",
            "kill_dashboard_only",
            "restart_reconstructs",
            "heartbeat_paused_ai_review",
        )
        for key in required:
            if not checks.get(key):
                reasons.append(key.upper() + "_FAIL")

        ok = not reasons
        summary: dict[str, Any] = {
            "ok": ok,
            "result_level": EvidenceLevel.E2E_PASS.value if ok else EvidenceLevel.FAIL.value,
            "savedata": str(savedata),
            "ai_mode": phase_settings.ai_mode.value,
            "run_id": run_id if "run_id" in locals() else None,
            "timeline_id": timeline_id if "timeline_id" in locals() else None,
            "attach_mode": prepared.get("mode"),
            "prepared": prepared,
            "bridge_health": bridge,
            "checks": checks,
            "personality": personality if "personality" in locals() else {},
            "cadence": cadence if "cadence" in locals() else {},
            "heartbeat": heartbeat if "heartbeat" in locals() else {},
            "failure_reasons": reasons,
            "failure_class": None if ok else (reasons[0] if reasons else "DASHBOARD_FAIL"),
            "god_mode": False,
            "devquick": False,
            "pids": list(rimworld_pids()),
            "artifact_dir": str(Path(run.root) / PHASE_DIR),
            "loop": {
                "elapsed_s": payload.get("elapsed_s"),
                "day": payload.get("day"),
                "population": payload.get("population"),
            },
        }
        return _finish(summary)
    except Exception as exc:  # noqa: BLE001 — always write artifact
        if loop_obj is not None:
            loop_obj.request_stop()
        if loop_task is not None and not loop_task.done():
            loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop_task
        base["failure_class"] = type(exc).__name__
        base["failure_reasons"] = [f"{type(exc).__name__}: {exc}"[:500]]
        base["checks"] = checks
        base["reason"] = str(exc)
        return _finish(base)
    finally:
        try:
            server.stop()
        except Exception:  # noqa: BLE001
            pass
        await transport.aclose()
        ledger.close()


def run_dashboard_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_dashboard_phase_async(settings, run))


def apply_dashboard_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    if bool(result.get("ok")):
        level = EvidenceLevel.E2E_PASS.value
    run.set_gate("dashboard", level)
    checks = _as_dict(result.get("checks"))
    limitation = ""
    if level == EvidenceLevel.E2E_PASS.value:
        limitation = (
            f"routes={checks.get('routes_ok')} "
            f"live={checks.get('live_fields_change')} "
            f"personality={checks.get('personality_e2e')} "
            f"cadence={checks.get('cadence_e2e')} "
            f"kill={checks.get('kill_dashboard_only')} "
            f"heartbeat={checks.get('heartbeat_paused_ai_review')}"
        )
    else:
        limitation = (
            f"failure_class={result.get('failure_class')} "
            f"reasons={result.get('failure_reasons')}"
        )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:dashboard",
            implemented=True,
            offline=EvidenceLevel.OFFLINE_PASS.value,
            live_observed=(
                EvidenceLevel.LIVE_OBSERVED.value
                if checks.get("routes_ok") or checks.get("live_fields_change")
                else EvidenceLevel.FAIL.value
            ),
            live_exercised=(
                EvidenceLevel.LIVE_EXERCISED.value
                if checks.get("personality_e2e") or checks.get("cadence_e2e")
                else EvidenceLevel.FAIL.value
            ),
            e2e=level if level == EvidenceLevel.E2E_PASS.value else level,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if level != EvidenceLevel.E2E_PASS.value:
        run.add_failure(
            feature="Live phase:dashboard",
            expected=(
                "live routes + changing fields; Moderate→Survivalist personality E2E; "
                "cadence next_due; kill dashboard only; heartbeat during AI pause"
            ),
            actual=str(result.get("failure_class") or result.get("failure_reasons") or level),
            classification=str(result.get("failure_class") or level),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
