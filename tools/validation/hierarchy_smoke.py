"""Hierarchy all-layer smoke (relocated from product CLI in MINIMAL-CORE-02)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from rimplayer.cli import _runtime
from rimplayer.config import AiMode, Settings
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.logging import get_logger
from rimplayer.loop import GameLoop
from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight
from rimplayer.qualification.hierarchy import (
    _evaluate,
    is_disqualified_pass_evidence,
    smoke_rag_settings,
)

log = get_logger(__name__)


async def cmd_smoke_hierarchy(settings: Settings) -> int:
    """Bounded all-layer acceptance harness. Always writes its run artifact."""
    # Force smoke RAG: Grand/Commander SHADOW, Needle OFF, vector OFF (not .env).
    settings = settings.model_copy(update=smoke_rag_settings())

    artifact_run_id = str(uuid4())
    artifact: dict[str, Any] = {
        "run_id": artifact_run_id,
        "timeline_id": None,
        "start_tick": None,
        "end_tick": None,
        "intervals": {"grand_days": 2, "strategist_days": 1, "needle_hours": 6},
        "grand_boundaries": [],
        "grand_start": 0,
        "grand_completed": 0,
        "grand_provider_success": False,
        "grand_fallbacks": 0,
        "strategist_boundaries": [],
        "strategist_start": 0,
        "strategist_completed": 0,
        "strategist_provider_success": False,
        "strategist_fallbacks": 0,
        "schema_repairs": {"attempted": 0, "failed": 0},
        "needle_runtime": None,
        "needle_scheduled_calls": 0,
        "needle_event_calls": 0,
        "needle_complete_calls": 0,
        "needle_real_calls": 0,
        "needle_fallback_calls": 0,
        "needle_empty_calls": 0,
        "needle_escalation_calls": 0,
        "needle_coalesced_calls": 0,
        "shared_expected": 1,
        "shared_completed": 0,
        "pause": 0,
        "resume": 0,
        "dialogs": {},
        "unknown": 0,
        "alerts": {},
        "actions": {},
        "planner_decisions": 0,
        "rag_grand_rows": 0,
        "rag_commander_rows": 0,
        "ok": False,
        "failure_reasons": [],
    }
    path = settings.artifacts_dir / "rimapi_live" / f"hierarchy_smoke_{artifact_run_id}.json"
    parts: tuple[Any, ...] | None = None
    try:
        if settings.ai_mode == AiMode.NONE:
            artifact["failure_reasons"].append("ALL_LAYER_SMOKE_INVALID_CONFIGURATION")
            return 2
        preflight = await hierarchy_cloud_preflight(settings)
        artifact["cloud_preflight"] = preflight
        if not preflight.get("ok"):
            artifact["failure_reasons"].append("ALL_LAYER_SMOKE_CLOUD_PREFLIGHT_FAILED")
            return 2
        parts = _runtime(settings)
        transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
        executor.context.pause_allowed = True
        prepared = await ensure_playing_colony(
            observer,
            lifecycle,
            saves,
            executor,
            force_new=True,
        )
        artifact["prepared"] = prepared
        if not prepared.get("ok"):
            artifact["failure_reasons"].append(str(prepared.get("reason") or "prepare_failed"))
            return 2
        loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
        payload = await loop.run(max_days=3)
        artifact_run_id = str(payload.get("run_id") or artifact_run_id)
        if is_disqualified_pass_evidence(artifact_run_id):
            artifact["failure_reasons"].append("HISTORICAL_FAIL_RUN_NOT_PASS_EVIDENCE")
            artifact["run_id"] = artifact_run_id
            return 2
        artifact.update(
            run_id=artifact_run_id,
            timeline_id=payload.get("timeline_id"),
            start_tick=payload.get("start_tick"),
            end_tick=payload.get("end_tick"),
            dialogs=payload.get("blocking_dialogs") or {},
            alerts=payload.get("alerts") or {},
        )
        epoch = payload.get("strategic_epochs") or {}
        grand = payload.get("grand_strategy") or {}
        needle = payload.get("needle_schedule") or {}
        artifact.update(
            grand_start=grand.get("grand_calls", 0),
            grand_completed=grand.get("grand_scheduled", 0) + grand.get("grand_event", 0),
            grand_provider_success=grand.get("status_label") == "ACTIVE",
            grand_fallbacks=grand.get("failures", 0),
            strategist_start=epoch.get("epochs_started", 0),
            strategist_completed=epoch.get("epochs_completed", 0),
            strategist_provider_success=epoch.get("commander_status") == "OK",
            strategist_fallbacks=epoch.get("commander_failures", 0),
            needle_runtime=epoch.get("needle_runtime"),
            needle_scheduled_calls=needle.get("scheduled_calls", 0),
            needle_event_calls=needle.get("event_calls", 0),
            needle_complete_calls=epoch.get("real_needle_calls", 0)
            + epoch.get("heuristic_fallback_calls", 0),
            needle_real_calls=epoch.get("real_needle_calls", 0),
            needle_fallback_calls=epoch.get("heuristic_fallback_calls", 0),
            needle_empty_calls=epoch.get("needle_empty_calls", 0),
            needle_escalation_calls=epoch.get("needle_escalations", 0),
            needle_coalesced_calls=needle.get("coalesced_events", 0),
            pause=grand.get("pause_calls", 0),
            resume=grand.get("resume_calls", 0),
        )
        artifact["schema_repairs"] = {
            "attempted": epoch.get("schema_repair_attempted", 0),
            "failed": epoch.get("schema_repair_failed", 0),
        }
        planner_decisions = 0
        rag_grand_rows = 0
        rag_commander_rows = 0
        rag_needle_injected = 0
        row = ledger._conn.execute(
            "SELECT COUNT(*) AS n FROM planner_decisions WHERE run_id = ?",
            (artifact_run_id,),
        ).fetchone()
        planner_decisions = int(row["n"]) if row is not None else 0
        for rag_row in ledger.rag_retrievals(artifact_run_id, limit=500):
            layer = str(rag_row.get("layer") or "").lower()
            mode = str(rag_row.get("rag_mode") or "").lower()
            injected = int(rag_row.get("context_injected") or 0)
            if layer == "grand" and mode == "shadow":
                rag_grand_rows += 1
            elif layer == "commander" and mode == "shadow":
                rag_commander_rows += 1
            elif layer == "needle" and injected:
                rag_needle_injected += 1
        artifact.update(
            planner_decisions=planner_decisions,
            rag_grand_rows=rag_grand_rows,
            rag_commander_rows=rag_commander_rows,
        )
        start_tick = payload.get("start_tick")
        end_tick = payload.get("end_tick")
        ok, reasons, metrics = _evaluate(
            ai_mode=settings.ai_mode.value,
            grand=grand if isinstance(grand, dict) else {},
            epoch=epoch if isinstance(epoch, dict) else {},
            needle=needle if isinstance(needle, dict) else {},
            dialogs=artifact["dialogs"] if isinstance(artifact["dialogs"], dict) else {},
            grand_real=1 if artifact.get("grand_provider_success") else 0,
            commander_real=1 if artifact.get("strategist_provider_success") else 0,
            start_tick=int(start_tick) if start_tick is not None else None,
            end_tick=int(end_tick) if end_tick is not None else None,
            planner_decisions=planner_decisions,
            run_id=artifact_run_id,
            rag_grand_rows=rag_grand_rows,
            rag_commander_rows=rag_commander_rows,
            rag_needle_injected=rag_needle_injected,
        )
        artifact["metrics"] = metrics
        artifact["failure_reasons"] = list(reasons)
        if artifact["needle_complete_calls"] < 1 and "NEEDLE_NOT_CALLED" not in artifact["failure_reasons"]:
            artifact["failure_reasons"].append("NEEDLE_NOT_CALLED")
        artifact["shared_completed"] = metrics.get("shared_boundaries_completed", 0)
        artifact["ok"] = bool(ok) and not artifact["failure_reasons"]
        if not ok:
            for reason in reasons:
                if reason not in artifact["failure_reasons"]:
                    artifact["failure_reasons"].append(reason)
            artifact["ok"] = False
        return 0 if artifact["ok"] else 2
    except Exception as exc:
        log.exception("hierarchy smoke failed")
        artifact["failure_reasons"].append(f"{type(exc).__name__}: {exc}"[:500])
        return 2
    finally:
        final_path = settings.artifacts_dir / "rimapi_live" / f"hierarchy_smoke_{artifact_run_id}.json"
        final_path.parent.mkdir(parents=True, exist_ok=True)
        final_path.write_text(json.dumps(artifact, indent=2, default=str), encoding="utf-8")
        if final_path != path and path.exists():
            path.unlink()
        if parts is not None:
            await parts[0].aclose()
            parts[1].close()
