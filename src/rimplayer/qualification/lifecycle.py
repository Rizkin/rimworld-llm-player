"""Phase 03 lifecycle qualification: 3 isolated launch/save/quit/restart/load cycles.

Requires offline + cloud PASS. Reuses Lifecycle.run_gate1_cycle (same path as
`smoke lifecycle`). Probes RimPlayerBridge GET /health each cycle. No GameLoop,
planner, or watchdog loop — lifecycle-exclusive ops only.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.observer import Observer
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.watchdog import Watchdog
from rimplayer.world_cache import WorldCache

REQUESTED_CYCLES = 3
BRIDGE_HEALTH_ROUTE = "/api/extensions/rimplayer-bridge/health"
ALLOWED_ACTION_SOURCES = frozenset({"lifecycle", "dialogs", "saves"})
PHASE_DIR = "03_lifecycle"


def _build_runtime(
    settings: Settings,
) -> tuple[Transport, Ledger, Observer, Lifecycle, SaveManager, Watchdog]:
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    arbiter = IntentArbiter()
    verifier = Verifier()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        if observer.paused and not lifecycle:
            return observer.state
        await observer.poll_fast(lifecycle=lifecycle)
        await observer.poll_construction(lifecycle=lifecycle)
        return observer.state

    executor = ActionExecutor(transport, ledger, arbiter, verifier, observe)
    launcher = Launcher(settings)
    saves = SaveManager(ledger, settings)
    life = Lifecycle(transport, observer, executor, launcher, saves, settings)
    watchdog = Watchdog(launcher, observer, transport)
    return transport, ledger, observer, life, saves, watchdog


async def probe_bridge_health(transport: Transport, *, lifecycle: bool = True) -> dict[str, Any]:
    """GET RimPlayerBridge /health. Expects envelope data {extension, status: ok}."""
    result = await transport.request(
        "GET",
        BRIDGE_HEALTH_ROUTE,
        timeout=5.0,
        max_read_retries=0,
        health_probe=True,
        lifecycle=lifecycle,
    )
    data = result.envelope.data if result.envelope else None
    payload = data if isinstance(data, dict) else {}
    ok = (
        result.ok
        and str(payload.get("status") or "").lower() == "ok"
        and str(payload.get("extension") or "") == "rimplayer-bridge"
    )
    return {
        "ok": ok,
        "route": BRIDGE_HEALTH_ROUTE,
        "http_status": result.http_status,
        "category": result.category.value if hasattr(result.category, "value") else str(result.category),
        "error_message": result.error_message,
        "body": payload if payload else (result.raw_text[:500] if result.raw_text else None),
    }


def _planner_sources(actions: list[dict[str, Any]]) -> list[str]:
    found: set[str] = set()
    for row in actions:
        source = str(row.get("source") or "")
        if source and source not in ALLOWED_ACTION_SOURCES:
            found.add(source)
    return sorted(found)


def _cycle_ok(report: dict[str, Any]) -> bool:
    if not report.get("ok"):
        return False
    bridge = report.get("bridge_health")
    if not isinstance(bridge, dict) or not bridge.get("ok"):
        return False
    if report.get("duplicate_rimworld"):
        return False
    if report.get("user_profile_path_used"):
        return False
    if not report.get("filesystem_verified"):
        return False
    if report.get("planner_writes"):
        return False
    return True


def _lifecycle_report_md(summary: dict[str, Any]) -> str:
    lines = [
        "# Lifecycle qualification REPORT",
        "",
        f"- ok: `{summary.get('ok')}`",
        f"- requested_cycles: `{summary.get('requested_cycles')}`",
        f"- completed_cycles: `{summary.get('completed_cycles')}`",
        f"- successful_cycles: `{summary.get('successful_cycles')}`",
        f"- bridge_health_all_ok: `{summary.get('bridge_health_all_ok')}`",
        f"- planner_writes: `{summary.get('planner_writes')}`",
        f"- savedata: `{summary.get('savedata')}`",
        f"- failure_class: `{summary.get('failure_class') or 'none'}`",
        "",
        "## Cycles",
        "",
    ]
    for cycle in summary.get("cycles") or []:
        if not isinstance(cycle, dict):
            continue
        raw_bridge = cycle.get("bridge_health")
        bridge: dict[str, Any] = raw_bridge if isinstance(raw_bridge, dict) else {}
        lines.append(
            f"- cycle `{cycle.get('cycle')}`: ok=`{cycle.get('ok')}` "
            f"old_pid=`{cycle.get('old_pid')}` new_pid=`{cycle.get('new_pid')}` "
            f"save=`{cycle.get('save')}` checkpoint_tick=`{cycle.get('checkpoint_tick')}` "
            f"continue_tick=`{cycle.get('continue_tick')}` "
            f"bridge_ok=`{bridge.get('ok')}` reason=`{cycle.get('reason') or ''}`"
        )
    lines.append("")
    return "\n".join(lines)


async def run_lifecycle_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    phase = run.phase_dir(PHASE_DIR)

    base_fail: dict[str, Any] = {
        "ok": False,
        "requested_cycles": REQUESTED_CYCLES,
        "completed_cycles": 0,
        "successful_cycles": 0,
        "bridge_health_all_ok": False,
        "planner_writes": [],
        "cycles": [],
        "savedata": str(savedata),
        "failure_class": None,
    }

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base_fail["failure_class"] = "USER_PROFILE_REFUSED"
        base_fail["reason"] = "refusing to use the user's normal RimWorld profile"
        run.write_json(f"{PHASE_DIR}/summary.json", base_fail)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _lifecycle_report_md(base_fail))
        return base_fail

    if not is_bot_disposable_session(savedata):
        base_fail["failure_class"] = "ISOLATION_REQUIRED"
        base_fail["reason"] = "isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
        run.write_json(f"{PHASE_DIR}/summary.json", base_fail)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _lifecycle_report_md(base_fail))
        return base_fail

    # Enough relaunches for 3 cycles with a small buffer; never touch user profile.
    life_settings = settings.model_copy(
        update={
            "max_rimworld_relaunch_attempts": max(
                settings.max_rimworld_relaunch_attempts, REQUESTED_CYCLES + 1
            )
        }
    )
    launcher = Launcher(life_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base_fail["failure_class"] = "LAUNCH_CONFIG"
        base_fail["reason"] = str(exc)
        run.write_json(f"{PHASE_DIR}/summary.json", base_fail)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _lifecycle_report_md(base_fail))
        return base_fail

    transport, ledger, _observer, life, saves, watchdog = _build_runtime(life_settings)
    # Watchdog exists but is never polled — no fight with restart.
    del watchdog
    del phase  # directory ensured via phase_dir above

    run_id = ledger.start_run(ai_mode=life_settings.ai_mode.value)
    saves.run_id = run_id
    timeline = ledger.start_timeline(run_id)
    saves.timeline_id = timeline
    life.executor.context.run_id = run_id
    life.executor.context.timeline_id = timeline

    reports: list[dict[str, Any]] = []
    try:
        for index in range(REQUESTED_CYCLES):
            cycle_num = index + 1
            try:
                report = dict(await life.run_gate1_cycle(cycle=cycle_num))
            except (LifecycleError, LaunchError) as exc:
                report = {"cycle": cycle_num, "ok": False, "reason": str(exc)}

            pids = rimworld_pids()
            report["rimworld_pids"] = list(pids)
            report["duplicate_rimworld"] = len(pids) > 1
            report["savedata"] = str(savedata)
            report["user_profile_path_used"] = savedata.resolve() == USER_LUDEON_CONFIG.resolve()
            report["timeline_id"] = timeline
            report["run_id"] = run_id
            report["watchdog_polled"] = False
            report["planner_invoked"] = False

            fingerprint_ok = bool(report.get("save")) and (
                bool(report.get("save_file_hash"))
                or bool(report.get("save_file_size"))
                or bool(report.get("save_file"))
            )
            # save_file_fingerprint keys; also accept path existence via save name
            if report.get("save") and not fingerprint_ok:
                path = saves.existing_save_path(str(report["save"]))
                fingerprint_ok = path is not None and path.is_file()
            report["filesystem_verified"] = fingerprint_ok

            # Bridge health only meaningful when RIMAPI is up after reconnect.
            if report.get("fresh_version") or report.get("new_pid") or report.get("ok"):
                bridge = await probe_bridge_health(transport, lifecycle=True)
            else:
                bridge = {
                    "ok": False,
                    "route": BRIDGE_HEALTH_ROUTE,
                    "skipped": True,
                    "reason": "api_not_ready_for_bridge_probe",
                }
            report["bridge_health"] = bridge

            actions = ledger.recent_actions(timeline, limit=500)
            forbidden = _planner_sources(actions)
            report["action_sources"] = sorted(
                {str(row.get("source") or "") for row in actions if row.get("source")}
            )
            report["planner_writes"] = forbidden

            if report.get("ok"):
                if not bridge.get("ok"):
                    report["ok"] = False
                    report["reason"] = "bridge_health_failed"
                elif report.get("duplicate_rimworld"):
                    report["ok"] = False
                    report["reason"] = "duplicate_rimworld"
                elif report.get("user_profile_path_used"):
                    report["ok"] = False
                    report["reason"] = "user_profile_touched"
                elif not report.get("filesystem_verified"):
                    report["ok"] = False
                    report["reason"] = "filesystem_verify_failed"
                elif forbidden:
                    report["ok"] = False
                    report["reason"] = "planner_writes_detected"

            report["qualify_ok"] = _cycle_ok(report)
            if report.get("ok") and not report.get("qualify_ok"):
                report["ok"] = False
                report.setdefault("reason", "qualify_checks_failed")

            run.write_json(f"{PHASE_DIR}/cycle_{cycle_num:02d}.json", report)
            reports.append(report)
            if not report.get("ok"):
                break

        actions = ledger.recent_actions(timeline, limit=500)
        planner_writes = _planner_sources(actions)
        completed = len(reports)
        successful = sum(1 for item in reports if item.get("ok"))
        bridge_all = bool(reports) and all(
            isinstance(item.get("bridge_health"), dict) and item["bridge_health"].get("ok")
            for item in reports
        )
        ok = (
            REQUESTED_CYCLES == completed == successful
            and bridge_all
            and not planner_writes
        )
        failure: str | None = None
        if not ok:
            if planner_writes:
                failure = "PLANNER_WRITES"
            elif any(
                isinstance(r.get("bridge_health"), dict) and not r["bridge_health"].get("ok")
                for r in reports
            ):
                failure = "BRIDGE_HEALTH"
            elif any(r.get("duplicate_rimworld") for r in reports):
                failure = "DUPLICATE_PROCESS"
            elif any(r.get("user_profile_path_used") for r in reports):
                failure = "USER_PROFILE"
            elif completed < REQUESTED_CYCLES or successful < REQUESTED_CYCLES:
                last = reports[-1] if reports else {}
                failure = str(last.get("reason") or "CYCLE_INCOMPLETE")
            else:
                failure = "LIFECYCLE_FAIL"

        summary: dict[str, Any] = {
            "ok": ok,
            "requested_cycles": REQUESTED_CYCLES,
            "completed_cycles": completed,
            "successful_cycles": successful,
            "bridge_health_all_ok": bridge_all,
            "planner_writes": planner_writes,
            "action_sources": sorted(
                {str(row.get("source") or "") for row in actions if row.get("source")}
            ),
            "savedata": str(savedata),
            "run_id": run_id,
            "timeline_id": timeline,
            "watchdog_polled": False,
            "planner_invoked": False,
            "failure_class": failure,
            "cycles": reports,
            "artifact_dir": str(Path(run.root) / PHASE_DIR),
        }
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _lifecycle_report_md(summary))
        return summary
    finally:
        await transport.aclose()
        ledger.close()


def run_lifecycle_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_lifecycle_phase_async(settings, run))


def apply_lifecycle_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    ok = bool(result.get("ok"))
    level = EvidenceLevel.LIVE_EXERCISED.value if ok else EvidenceLevel.FAIL.value
    run.set_gate("lifecycle", level)
    limitation = ""
    if not ok:
        limitation = (
            f"requested={result.get('requested_cycles')} "
            f"completed={result.get('completed_cycles')} "
            f"successful={result.get('successful_cycles')} "
            f"failure_class={result.get('failure_class') or 'LIFECYCLE_FAIL'}"
        )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:lifecycle",
            implemented=True,
            offline=EvidenceLevel.OFFLINE_PASS.value,
            live_observed=level if ok else EvidenceLevel.FAIL.value,
            live_exercised=level if ok else EvidenceLevel.FAIL.value,
            e2e=EvidenceLevel.NOT_RUN.value,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level if ok else EvidenceLevel.FAIL.value,
            known_limitation=limitation,
        )
    )
    if not ok:
        run.add_failure(
            feature="lifecycle.cycles",
            expected="requested_cycles == completed_cycles == successful_cycles == 3",
            actual=(
                f"requested={result.get('requested_cycles')} "
                f"completed={result.get('completed_cycles')} "
                f"successful={result.get('successful_cycles')} "
                f"bridge_health_all_ok={result.get('bridge_health_all_ok')} "
                f"planner_writes={result.get('planner_writes')} "
                f"failure_class={result.get('failure_class')}"
            ),
            classification=str(result.get("failure_class") or "LIFECYCLE_FAIL"),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
