"""Phase 20 integrated hierarchy: compressed hybrid Grand/Strategist/Needle smoke.

Requires combat E2E_PASS. Fresh isolated colony, AI_MODE=hybrid, cadence from the
qualify command (Grand 2d / Strategist 1d / Needle 6h, max 3 days) — not .env.
Reuses GameLoop + ensure_playing_colony patterns from smoke hierarchy.
Fallback doctrine alone is NOT PASS. Always writes 20_integrated/ artifacts.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from rimplayer.config import AiMode, RagMode, Settings
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import _build_runtime, probe_bridge_health
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.strategy.needle_runtime import REAL_LOCAL_AI_16L

PHASE_DIR = "20_integrated"
MAX_DAYS = 3
GRAND_DAYS = 2
STRATEGIST_DAYS = 1.0
NEEDLE_HOURS = 6.0
SHARED_BOUNDARIES_EXPECTED = 1
# H001: historical compressed-smoke FAIL — never cite as PRE50 / Gate-3 PASS evidence.
DISQUALIFIED_PASS_RUN_PREFIXES = ("cab98cb4",)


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


def _plan_fallback(plan_json: object) -> str | None:
    if not isinstance(plan_json, str) or not plan_json.strip():
        return "missing_plan"
    try:
        payload = json.loads(plan_json)
    except json.JSONDecodeError:
        return "invalid_json"
    if not isinstance(payload, dict):
        return "not_object"
    fallback = payload.get("fallback")
    return str(fallback) if fallback else None


def _count_grand_real(cycles: list[dict[str, Any]]) -> int:
    count = 0
    for row in cycles:
        if str(row.get("status") or "") != "ACTIVE":
            continue
        if _plan_fallback(row.get("doctrine_json")) is not None:
            continue
        count += 1
    return count


def _count_commander_real(epochs: list[dict[str, Any]]) -> int:
    count = 0
    for row in epochs:
        if _plan_fallback(row.get("plan_json")) is not None:
            continue
        count += 1
    return count


def _incorrect_dialog_resumes(dialogs: dict[str, Any]) -> list[dict[str, Any]]:
    """Events that resumed while an unresolved forced-pause blocker remained."""
    bad: list[dict[str, Any]] = []
    events = dialogs.get("events")
    if not isinstance(events, list):
        return bad
    for raw in events:
        if not isinstance(raw, dict):
            continue
        status = str(raw.get("status") or "")
        if status in {"RESUMED_WHILE_BLOCKING", "INCORRECT_RESUME", "RESUMED_OVER_UNKNOWN"}:
            bad.append(raw)
            continue
        # Fail-closed: unknown/escalated that claims resumed while still held.
        if status in {"ESCALATED", "UNKNOWN", "OPEN"} and raw.get("resumed_while_open") is True:
            bad.append(raw)
    return bad


def is_disqualified_pass_evidence(run_id: str | None) -> bool:
    """H001: historical FAIL runs (e.g. cab98cb4) must never count as live PASS."""
    rid = (run_id or "").strip().lower()
    if not rid:
        return False
    return any(rid.startswith(prefix) for prefix in DISQUALIFIED_PASS_RUN_PREFIXES)


def smoke_rag_settings() -> dict[str, Any]:
    """PRE50 hierarchy smoke: Grand/Commander SHADOW, Needle OFF, vector OFF."""
    return {
        "rag_mode": RagMode.SHADOW,
        "rag_grand": RagMode.SHADOW,
        "rag_commander": RagMode.SHADOW,
        "rag_needle": RagMode.OFF,
        "rag_vector_enabled": False,
    }


def _evaluate(
    *,
    ai_mode: str,
    grand: dict[str, Any],
    epoch: dict[str, Any],
    needle: dict[str, Any],
    dialogs: dict[str, Any],
    grand_real: int,
    commander_real: int,
    start_tick: int | None,
    end_tick: int | None,
    planner_decisions: int = 0,
    run_id: str | None = None,
    rag_grand_rows: int = 0,
    rag_commander_rows: int = 0,
    rag_needle_injected: int = 0,
) -> tuple[bool, list[str], dict[str, Any]]:
    reasons: list[str] = []
    needle_real = _as_int(epoch.get("real_needle_calls"))
    needle_complete = needle_real + _as_int(epoch.get("heuristic_fallback_calls"))
    needle_runtime = str(epoch.get("needle_runtime") or "")
    pause = _as_int(grand.get("pause_calls"))
    resume = _as_int(grand.get("resume_calls"))
    grand_scheduled = _as_int(grand.get("grand_scheduled")) + _as_int(grand.get("grand_event"))
    strategist_started = _as_int(epoch.get("epochs_started"))
    needle_briefs = _as_int(grand.get("needle_briefs"))
    needle_events = _as_int(needle.get("event_calls"))

    # Day-2 shared handoff: second grand boundary fired (overdue-safe) with
    # commander+needle brief inside one pause, and POLICY_CHANGED wake observed.
    shared_completed = 0
    if (
        grand_scheduled >= 2
        and needle_briefs >= 1
        and needle_events >= 1
        and pause >= 1
        and resume >= 1
        and resume >= pause  # no abandoned grand pause
    ):
        shared_completed = 1

    ticks_resumed = (
        start_tick is not None
        and end_tick is not None
        and end_tick > start_tick
        and _as_int(epoch.get("resume_failures")) == 0
        and resume >= 1
    )
    bad_dialogs = _incorrect_dialog_resumes(dialogs)
    orphan_pause = pause > resume

    if is_disqualified_pass_evidence(run_id):
        reasons.append("HISTORICAL_FAIL_RUN_NOT_PASS_EVIDENCE")
    if ai_mode != AiMode.HYBRID.value:
        reasons.append("AI_MODE_NOT_HYBRID")
    if grand_real < 1:
        reasons.append("GRAND_REAL_PROVIDER_REQUIRED")
    if commander_real < 1:
        reasons.append("COMMANDER_REAL_PROVIDER_REQUIRED")
    if needle_real < 1:
        reasons.append("NEEDLE_REAL_CALLS_REQUIRED")
    if needle_complete < 1:
        reasons.append("NEEDLE_NOT_CALLED")
    if needle_runtime != REAL_LOCAL_AI_16L:
        reasons.append("NEEDLE_RUNTIME_NOT_REAL_16L")
    if planner_decisions < 1:
        reasons.append("PLANNER_DECISIONS_REQUIRED")
    if grand_scheduled < 2:
        reasons.append("GRAND_BOUNDARY_INCOMPLETE")
    if strategist_started < 3:
        reasons.append("STRATEGIST_BOUNDARY_INCOMPLETE")
    if shared_completed < SHARED_BOUNDARIES_EXPECTED:
        reasons.append("SHARED_BOUNDARY_INCOMPLETE")
    if not ticks_resumed:
        reasons.append("TICKS_NOT_RESUMED")
    if orphan_pause:
        reasons.append("ORPHAN_PAUSE_OWNER")
    if bad_dialogs:
        reasons.append("UNRESOLVED_BLOCKER_INCORRECTLY_RESUMED")
    if _as_int(epoch.get("pause_failures")) > 0:
        reasons.append("PAUSE_FAILURES")
    if rag_grand_rows < 1:
        reasons.append("RAG_GRAND_SHADOW_ROW_REQUIRED")
    if rag_commander_rows < 1:
        reasons.append("RAG_COMMANDER_SHADOW_ROW_REQUIRED")
    if rag_needle_injected > 0:
        reasons.append("RAG_NEEDLE_MUST_STAY_OFF")

    metrics = {
        "ai_mode": ai_mode,
        "grand_real_provider_success": grand_real,
        "commander_real_provider_success": commander_real,
        "needle_real_calls": needle_real,
        "needle_complete_calls": needle_complete,
        "needle_runtime": needle_runtime or None,
        "planner_decisions": planner_decisions,
        "grand_scheduled": grand_scheduled,
        "strategist_started": strategist_started,
        "strategist_completed": _as_int(epoch.get("epochs_completed")),
        "needle_briefs": needle_briefs,
        "needle_event_calls": needle_events,
        "shared_boundaries_expected": SHARED_BOUNDARIES_EXPECTED,
        "shared_boundaries_completed": shared_completed,
        "pause_calls": pause,
        "resume_calls": resume,
        "orphan_pause": orphan_pause,
        "ticks_resumed": ticks_resumed,
        "start_tick": start_tick,
        "end_tick": end_tick,
        "incorrect_dialog_resumes": bad_dialogs,
        "grand_status_label": grand.get("status_label"),
        "commander_status": epoch.get("commander_status"),
        "missed_grand_boundaries": _as_int(grand.get("missed_boundary_count")),
        "missed_strategist_boundaries": _as_int(epoch.get("missed_boundary_count")),
        "rag_grand_rows": rag_grand_rows,
        "rag_commander_rows": rag_commander_rows,
        "rag_needle_injected": rag_needle_injected,
        "run_id": run_id,
    }
    return not reasons, reasons, metrics


def _hierarchy_report_md(summary: dict[str, Any]) -> str:
    metrics = _as_dict(summary.get("metrics"))
    lines = [
        "# Hierarchy qualification",
        "",
        f"- ok: `{str(summary.get('ok')).lower()}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- failure_class: `{summary.get('failure_class')}`",
        f"- ai_mode: `{metrics.get('ai_mode')}`",
        f"- cadence: Grand {GRAND_DAYS}d / Strategist {STRATEGIST_DAYS}d / Needle {NEEDLE_HOURS}h / max {MAX_DAYS}d",
        f"- grand_real_provider_success: `{metrics.get('grand_real_provider_success')}`",
        f"- commander_real_provider_success: `{metrics.get('commander_real_provider_success')}`",
        f"- needle_real_calls: `{metrics.get('needle_real_calls')}`",
        f"- needle_runtime: `{metrics.get('needle_runtime')}`",
        f"- shared_boundaries_expected: `{metrics.get('shared_boundaries_expected')}`",
        f"- shared_boundaries_completed: `{metrics.get('shared_boundaries_completed')}`",
        f"- ticks_resumed: `{metrics.get('ticks_resumed')}`",
        f"- failure_reasons: `{summary.get('failure_reasons')}`",
        "",
        "Fallback doctrine alone is not PASS. READY_FOR_GATE_9B remains false.",
        "",
    ]
    return "\n".join(lines)


async def run_hierarchy_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    run.phase_dir(PHASE_DIR)

    # Cadence + RAG from command, not .env production defaults.
    phase_settings = settings.model_copy(
        update={
            "ai_mode": AiMode.HYBRID,
            "grand_strategy_days": GRAND_DAYS,
            "strategic_epoch_days": STRATEGIST_DAYS,
            "needle_interval_hours": NEEDLE_HOURS,
            "max_rimworld_relaunch_attempts": max(settings.max_rimworld_relaunch_attempts, 2),
            **smoke_rag_settings(),
        }
    )

    base: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.FAIL.value,
        "savedata": str(savedata),
        "ai_mode": phase_settings.ai_mode.value,
        "intervals": {
            "grand_days": GRAND_DAYS,
            "strategist_days": STRATEGIST_DAYS,
            "needle_hours": NEEDLE_HOURS,
            "max_days": MAX_DAYS,
        },
        "god_mode": False,
        "devquick": False,
        "cloud_preflight": {},
        "bridge_health": {"ok": False},
        "metrics": {},
        "failure_reasons": [],
        "failure_class": None,
    }

    def _finish(summary: dict[str, Any]) -> dict[str, Any]:
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _hierarchy_report_md(summary))
        return summary

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["failure_reasons"] = ["USER_PROFILE_REFUSED"]
        base["reason"] = "refusing to use the user's normal RimWorld profile"
        return _finish(base)

    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["failure_reasons"] = ["ISOLATION_REQUIRED"]
        base["reason"] = "isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
        return _finish(base)

    if phase_settings.ai_mode == AiMode.NONE:
        base["failure_class"] = "AI_MODE_NOT_HYBRID"
        base["failure_reasons"] = ["AI_MODE_NOT_HYBRID"]
        return _finish(base)

    launcher = Launcher(phase_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base["failure_class"] = "LAUNCH_CONFIG"
        base["failure_reasons"] = [str(exc)]
        base["reason"] = str(exc)
        return _finish(base)

    try:
        preflight = await hierarchy_cloud_preflight(phase_settings)
    except Exception as exc:  # noqa: BLE001 — always write artifact
        preflight = {"ok": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}
    run.write_json(f"{PHASE_DIR}/cloud_preflight.json", preflight)
    base["cloud_preflight"] = preflight
    if not preflight.get("ok"):
        base["failure_class"] = "CLOUD_PREFLIGHT_FAILED"
        base["failure_reasons"] = ["CLOUD_PREFLIGHT_FAILED"]
        return _finish(base)

    transport, ledger, observer, life, saves, watchdog = _build_runtime(phase_settings)
    analyst = MapAnalyst()
    life.executor.context.pause_allowed = True
    life.executor.context.diagnostic_probe = False

    live: dict[str, Any] = {}
    bridge: dict[str, Any] = {"ok": False}
    try:
        try:
            prepared = await ensure_playing_colony(
                observer,
                life,
                saves,
                life.executor,
                force_new=True,
            )
            run.write_json(f"{PHASE_DIR}/prepared.json", prepared)
            if not prepared.get("ok"):
                base["failure_class"] = str(prepared.get("reason") or "PREPARE_FAILED")
                base["failure_reasons"] = [base["failure_class"]]
                base["prepared"] = prepared
                return _finish(base)

            loop = GameLoop(
                observer,
                life.executor,
                life,
                saves,
                ledger,
                watchdog,
                analyst,
                phase_settings,
            )
            payload = await loop.run(max_days=MAX_DAYS)
            run.write_json(f"{PHASE_DIR}/loop_payload.json", payload)
            live = payload

            bridge = await probe_bridge_health(transport, lifecycle=True)
            run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)

            run_id = str(payload.get("run_id") or "")
            timeline_id = str(payload.get("timeline_id") or "")
            cycles = ledger.list_grand_cycles(timeline_id) if timeline_id else []
            epochs = ledger.list_epochs(run_id) if run_id else []
            run.write_json(f"{PHASE_DIR}/grand_cycles.json", cycles)
            run.write_json(f"{PHASE_DIR}/strategic_epochs.json", epochs)

            planner_decisions = 0
            rag_grand_rows = 0
            rag_commander_rows = 0
            rag_needle_injected = 0
            if run_id:
                row = ledger._conn.execute(
                    "SELECT COUNT(*) AS n FROM planner_decisions WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                planner_decisions = int(row["n"]) if row is not None else 0
                for rag_row in ledger.rag_retrievals(run_id, limit=500):
                    layer = str(rag_row.get("layer") or "").lower()
                    mode = str(rag_row.get("rag_mode") or "").lower()
                    injected = int(rag_row.get("context_injected") or 0)
                    if layer == "grand" and mode == "shadow":
                        rag_grand_rows += 1
                    elif layer == "commander" and mode == "shadow":
                        rag_commander_rows += 1
                    elif layer == "needle" and injected:
                        rag_needle_injected += 1

            grand = _as_dict(payload.get("grand_strategy"))
            epoch = _as_dict(payload.get("strategic_epochs"))
            needle = _as_dict(payload.get("needle_schedule"))
            dialogs = _as_dict(payload.get("blocking_dialogs"))
            grand_real = _count_grand_real(cycles)
            commander_real = _count_commander_real(epochs)
            start_tick = payload.get("start_tick")
            end_tick = payload.get("end_tick")
            start_i = _as_int(start_tick) if start_tick is not None else None
            end_i = _as_int(end_tick) if end_tick is not None else None

            ok, reasons, metrics = _evaluate(
                ai_mode=phase_settings.ai_mode.value,
                grand=grand,
                epoch=epoch,
                needle=needle,
                dialogs=dialogs,
                grand_real=grand_real,
                commander_real=commander_real,
                start_tick=start_i,
                end_tick=end_i,
                planner_decisions=planner_decisions,
                run_id=run_id,
                rag_grand_rows=rag_grand_rows,
                rag_commander_rows=rag_commander_rows,
                rag_needle_injected=rag_needle_injected,
            )
            if not bridge.get("ok"):
                ok = False
                reasons = [*reasons, "BRIDGE_HEALTH"]

            failure = None if ok else (reasons[0] if reasons else "HIERARCHY_FAIL")
            summary: dict[str, Any] = {
                "ok": ok,
                "result_level": EvidenceLevel.E2E_PASS.value if ok else EvidenceLevel.FAIL.value,
                "savedata": str(savedata),
                "ai_mode": phase_settings.ai_mode.value,
                "intervals": base["intervals"],
                "run_id": run_id,
                "timeline_id": timeline_id,
                "cloud_preflight": preflight,
                "bridge_health": bridge,
                "prepared": prepared,
                "metrics": metrics,
                "failure_reasons": reasons,
                "failure_class": failure,
                "god_mode": False,
                "devquick": False,
                "pids": list(rimworld_pids()),
                "duplicate_rimworld": len(rimworld_pids()) > 1,
                "user_profile_path_used": savedata.resolve() == USER_LUDEON_CONFIG.resolve(),
                "artifact_dir": str(Path(run.root) / PHASE_DIR),
                "loop": {
                    "elapsed_s": payload.get("elapsed_s"),
                    "day": payload.get("day"),
                    "population": payload.get("population"),
                    "food_days": payload.get("food_days"),
                    "alerts": payload.get("alerts"),
                    "pause_resume": payload.get("pause_resume"),
                },
            }
            return _finish(summary)
        except Exception as exc:  # noqa: BLE001 — artifact always written
            live = {"ok": False, "reason": str(exc)}
            base["reason"] = str(exc)
            base["failure_class"] = type(exc).__name__
            base["failure_reasons"] = [f"{type(exc).__name__}: {exc}"[:500]]
            base["live"] = live
            if not bridge.get("ok"):
                try:
                    bridge = await probe_bridge_health(transport, lifecycle=True)
                except Exception:  # noqa: BLE001
                    bridge = {"ok": False, "error": "probe_failed"}
            base["bridge_health"] = bridge
            return _finish(base)
    finally:
        await transport.aclose()
        ledger.close()


def run_hierarchy_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_hierarchy_phase_async(settings, run))


def apply_hierarchy_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    if bool(result.get("ok")):
        level = EvidenceLevel.E2E_PASS.value
    run.set_gate("hierarchy", level)
    metrics = _as_dict(result.get("metrics"))
    limitation = ""
    if level == EvidenceLevel.E2E_PASS.value:
        limitation = (
            f"grand_real={metrics.get('grand_real_provider_success')} "
            f"commander_real={metrics.get('commander_real_provider_success')} "
            f"needle_real={metrics.get('needle_real_calls')} "
            f"shared={metrics.get('shared_boundaries_completed')}/"
            f"{metrics.get('shared_boundaries_expected')}"
        )
    else:
        limitation = (
            f"failure_class={result.get('failure_class')} "
            f"reasons={result.get('failure_reasons')}"
        )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:hierarchy",
            implemented=True,
            offline=EvidenceLevel.NOT_TESTABLE.value,
            live_observed=(
                EvidenceLevel.LIVE_OBSERVED.value
                if metrics.get("grand_scheduled") or metrics.get("strategist_started")
                else EvidenceLevel.FAIL.value
            ),
            live_exercised=(
                EvidenceLevel.LIVE_EXERCISED.value
                if metrics.get("grand_real_provider_success")
                or metrics.get("commander_real_provider_success")
                or metrics.get("needle_real_calls")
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
            feature="Live phase:hierarchy",
            expected=(
                "hybrid 3-day compressed hierarchy: real Grand, real Commander, "
                "Needle complete()>0, shared Day-2 handoff, ticks resumed"
            ),
            actual=str(result.get("failure_class") or result.get("failure_reasons") or level),
            classification=str(result.get("failure_class") or level),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
