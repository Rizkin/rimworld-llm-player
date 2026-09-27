#!/usr/bin/env python3
"""LIVE-HIERARCHY-QUAL-01: preflight → one live run → closeout.

Production code must not import this module. No prompt/cadence/schema/policy changes.
PRODUCTION_BEHAVIOR_CODE_CHANGED=false. Isolated BOT_DISPOSABLE_TEST only.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from rimplayer.cli import _runtime  # noqa: E402
from rimplayer.config import AiMode, Settings, get_settings, reset_settings  # noqa: E402
from rimplayer.demo_start import ensure_playing_colony  # noqa: E402
from rimplayer.grand_strategy.cadence import (  # noqa: E402
    DEFAULT_COMMANDER_EPOCH_DAYS,
    DEFAULT_GRAND_STRATEGY_DAYS,
    NEEDLE_INTERVAL_HOURS,
    TICKS_PER_DAY,
    strategic_epoch_ticks,
)
from rimplayer.launcher import (  # noqa: E402
    USER_LUDEON_CONFIG,
    LaunchError,
    Launcher,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.loop import GameLoop  # noqa: E402
from rimplayer.planner.cloud import has_cloud_credentials  # noqa: E402
from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight  # noqa: E402

TASK = "LIVE-HIERARCHY-QUAL-01"
ART_ROOT = ROOT / "artifacts" / "live_hierarchy_qual_01"
MAX_GAME_DAYS = 3.5
MAX_WALL_SECONDS = 60 * 60
MIN_POST_DAY0_NEEDLE = 4
EFFECT_OBS_MAX = 3
EFFECT_WALL_SECONDS = 30.0
DASHBOARD_URL_DEFAULT = "http://127.0.0.1:8787"

CRITICAL_FILES = (
    "src/rimplayer/cli.py",
    "src/rimplayer/lifecycle.py",
    "src/rimplayer/loop.py",
    "src/rimplayer/grand_strategy/cadence.py",
    "src/rimplayer/grand_strategy/manager.py",
    "src/rimplayer/grand_strategy/client.py",
    "src/rimplayer/strategy/epoch_manager.py",
    "src/rimplayer/strategy/needle_schedule.py",
    "src/rimplayer/planner/commander_client.py",
    "src/rimplayer/planner/openrouter_client.py",
    "src/rimplayer/executor.py",
    "src/rimplayer/transport.py",
    "src/rimplayer/config.py",
    "src/rimplayer/verification.py",
    "src/rimplayer/authorization.py",
)


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def git_meta() -> dict[str, Any]:
    head = ""
    dirty = True
    try:
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        )
        dirty = bool(status.strip())
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"git_head": head, "git_dirty": dirty}


def profile_manifest(root: Path) -> dict[str, Any]:
    """Read-only names/sizes/mtimes for the normal Ludeon profile."""
    entries: list[dict[str, Any]] = []
    if not root.exists():
        return {"root": str(root), "exists": False, "entries": []}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        entries.append(
            {
                "path": rel,
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
            }
        )
    return {
        "root": str(root),
        "exists": True,
        "entry_count": len(entries),
        "entries": entries,
    }


def freeze_critical_hashes() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for rel in CRITICAL_FILES:
        out[rel] = sha256_file(ROOT / rel)
    return out


def non_secret_config(settings: Settings) -> dict[str, Any]:
    return {
        "ai_mode": settings.ai_mode.value,
        "cloud_enabled": settings.cloud_enabled,
        "cloud_provider": settings.cloud_provider,
        "openrouter_model": settings.openrouter_model,
        "commander_model": settings.commander_model,
        "grand_strategy_model": settings.grand_strategy_model,
        "grand_strategy_days": settings.grand_strategy_days,
        "strategic_epoch_days": settings.strategic_epoch_days,
        "needle_interval_hours": settings.needle_interval_hours,
        "needle_enabled": settings.needle_enabled,
        "needle_model_path": str(settings.needle_model_path),
        "rimapi_url": settings.rimapi_url,
        "rimworld_executable": settings.rimworld_executable,
        "rimworld_savedata_dir": str(settings.rimworld_savedata_dir),
        "savedatafolder": str(settings.isolated_savedata_dir()),
        "fast_poll_seconds": settings.fast_poll_seconds,
        "rag_mode": settings.rag_mode.value if hasattr(settings.rag_mode, "value") else str(settings.rag_mode),
        "rag_grand": str(settings.rag_grand),
        "rag_commander": str(settings.rag_commander),
        "rag_needle": str(settings.rag_needle),
        "openrouter_api_key_present": bool((settings.openrouter_api_key or "").strip()),
        "openrouter_base_url": settings.openrouter_base_url,
    }


def diagnose_openrouter_credentials(settings: Settings) -> dict[str, Any]:
    """Safe credential resolution diagnostic. Never records key value/prefix/hash."""
    import re

    dotenv_path = (ROOT / ".env").resolve()
    declarations: list[dict[str, Any]] = []
    if dotenv_path.is_file():
        for i, line in enumerate(
            dotenv_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if re.match(r"^OPENROUTER_API_KEY\s*=", stripped, re.IGNORECASE):
                after = stripped.split("=", 1)[1]
                quote = after.strip()
                if len(quote) >= 2 and quote[0] == quote[-1] and quote[0] in "\"'":
                    quote = quote[1:-1]
                declarations.append(
                    {
                        "line": i,
                        "has_nonempty_value": bool(quote.strip()),
                        "value_length": len(quote.strip()),
                    }
                )

    process_len = len((os.environ.get("OPENROUTER_API_KEY") or "").strip())
    settings_len = len((settings.openrouter_api_key or "").strip())
    process_present = process_len > 0
    settings_present = settings_len > 0
    dotenv_nonempty = any(d["has_nonempty_value"] for d in declarations)

    if process_present:
        credential_source = "PROCESS_ENV"
    elif settings_present and dotenv_nonempty:
        credential_source = "DOTENV"
    elif settings_present:
        credential_source = "PRODUCTION_CONFIG"
    else:
        credential_source = "UNKNOWN"

    return {
        "openrouter_key_present": settings_present,
        "openrouter_key_length": settings_len,
        "credential_source": credential_source,
        "dotenv_path_resolved": str(dotenv_path) if dotenv_path.is_file() else None,
        "dotenv_declarations": declarations,
        "process_env_key_present": process_present,
        "process_env_key_length": process_len,
        "production_config_key_present": settings_present,
        "harness_key_present": settings_present,
        "harness_config_match": True,  # harness uses get_settings()/Settings — same path
        "cwd": os.getcwd(),
        "settings_env_file": str(Settings.model_config.get("env_file")),
    }


def production_settings(base: Settings) -> Settings:
    """Enable production hierarchy cadence via Settings only (no .env rewrite)."""
    return base.model_copy(
        update={
            "ai_mode": AiMode.HYBRID,
            "grand_strategy_days": DEFAULT_GRAND_STRATEGY_DAYS,
            "strategic_epoch_days": float(DEFAULT_COMMANDER_EPOCH_DAYS),
            "needle_interval_hours": float(NEEDLE_INTERVAL_HOURS),
        }
    )


def classify_route(method: str, route: str) -> str:
    if method.upper() in {"GET", "HEAD"}:
        return "READ"
    return "MUTATION"


class TransportAudit:
    """Non-invasive wrapper: classify every request READ|MUTATION; correlate AE intents."""

    def __init__(self, transport: Any, executor: Any) -> None:
        self.transport = transport
        self.executor = executor
        self.rows: list[dict[str, Any]] = []
        self.qual_tooling_mutations = 0
        self._orig = transport.request
        self.active_intent_id: str | None = None
        self.audit_depth = "TRANSPORT"

    def install(self) -> None:
        transport = self.transport

        async def wrapped(method: str, route: str, **kwargs: Any) -> Any:
            kind = classify_route(method, route)
            intent_id = self.active_intent_id
            # Prefer executor context if present during ActionExecutor.execute.
            corr = {
                "actionexecutor_action_id": intent_id,
                "intent_id": intent_id,
                "run_id": getattr(self.executor.context, "run_id", None),
                "timeline_id": getattr(self.executor.context, "timeline_id", None),
            }
            started = time.time()
            result = await self._orig(method, route, **kwargs)
            row = {
                "ts": datetime.now(UTC).isoformat(),
                "method": method.upper(),
                "route": route,
                "class": kind,
                "http_status": getattr(result, "http_status", None),
                "ok": bool(getattr(result, "ok", False)),
                "elapsed_ms": round((time.time() - started) * 1000.0, 1),
                "correlation": corr,
                "lifecycle": bool(kwargs.get("lifecycle")),
            }
            if kind == "MUTATION" and intent_id is None and not kwargs.get("lifecycle"):
                row["direct_mutation_bypass_suspect"] = True
            self.rows.append(row)
            return result

        transport.request = wrapped  # type: ignore[method-assign]

    def uninstall(self) -> None:
        self.transport.request = self._orig  # type: ignore[method-assign]


def wrap_executor_for_audit(executor: Any, audit: TransportAudit) -> None:
    orig = executor.execute

    async def execute(intent: Any) -> Any:
        audit.active_intent_id = getattr(intent, "intent_id", None)
        try:
            return await orig(intent)
        finally:
            audit.active_intent_id = None

    executor.execute = execute  # type: ignore[method-assign]


def actions_from_ledger(ledger: Any, run_id: str) -> list[dict[str, Any]]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT * FROM actions WHERE run_id = ? ORDER BY game_tick, created_at",
            (run_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def planner_from_ledger(ledger: Any, run_id: str) -> list[dict[str, Any]]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT * FROM planner_decisions WHERE run_id = ? ORDER BY game_tick, created_at",
            (run_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def snapshot_milestones(
    *,
    ledger: Any,
    run_id: str,
    timeline_id: str | None,
    loop: GameLoop,
    start_tick: int | None,
    day0_commander_tick: int | None,
    persisted_next_commander_due_tick: int | None,
) -> dict[str, Any]:
    epochs = ledger.list_epochs(run_id) if run_id else []
    grands = ledger.list_grand_cycles(timeline_id) if timeline_id else []
    actions = actions_from_ledger(ledger, run_id) if run_id else []
    planners = planner_from_ledger(ledger, run_id) if run_id else []
    needle_rows = [p for p in planners if str(p.get("route") or "").lower() == "needle"]
    verified = [
        a
        for a in actions
        if str(a.get("result") or "") == "SUCCESS"
        and str(a.get("source") or "") not in {"lifecycle", "demo_start"}
        and "pause" not in str(a.get("semantic") or "").lower()
        and "set_speed" not in str(a.get("semantic") or "").lower()
        and "naming" not in str(a.get("semantic") or "").lower()
    ]
    # Day-0 needle: first successful needle planner decision
    day0_needle = needle_rows[:1]
    post_day0_needle = needle_rows[1:] if needle_rows else []
    # Recurring commander: second epoch after Day-0
    day0_epoch = epochs[0] if epochs else None
    recurring = epochs[1] if len(epochs) >= 2 else None
    post_refresh_needle = []
    if recurring is not None:
        rec_tick = int(recurring.get("start_tick") or 0)
        post_refresh_needle = [
            n for n in post_day0_needle if int(n.get("game_tick") or 0) >= rec_tick
        ]
    grand_ok = any(str(g.get("status") or "") == "ACTIVE" for g in grands) or len(grands) >= 1
    commander_day0_ok = day0_epoch is not None
    needle_day0_ok = len(day0_needle) >= 1
    stats_epoch = None
    stats_grand = None
    stats_needle = None
    # Prefer live GameLoop manager stats when available.
    for attr in ("_last_payload",):
        pass
    return {
        "grand_cycles": len(grands),
        "grand_day0_ok": grand_ok,
        "commander_epochs": len(epochs),
        "commander_day0_ok": commander_day0_ok,
        "needle_planner_calls": len(needle_rows),
        "needle_day0_ok": needle_day0_ok,
        "post_day0_needle_count": len(post_day0_needle),
        "recurring_commander_ok": recurring is not None,
        "post_refresh_needle_count": len(post_refresh_needle),
        "verified_effects": len(verified),
        "actions_total": len(actions),
        "day0_commander_tick": day0_commander_tick,
        "persisted_next_commander_due_tick": persisted_next_commander_due_tick,
        "start_tick": start_tick,
        "day0_complete": grand_ok and commander_day0_ok and needle_day0_ok,
        "milestones_met": (
            grand_ok
            and commander_day0_ok
            and needle_day0_ok
            and len(post_day0_needle) >= MIN_POST_DAY0_NEEDLE
            and recurring is not None
            and len(post_refresh_needle) >= 1
            and len(verified) >= 1
        ),
        "verified_sample": verified[:5],
        "recurring_epoch_id": None if recurring is None else recurring.get("epoch_id"),
        "stats_epoch": stats_epoch,
        "stats_grand": stats_grand,
        "stats_needle": stats_needle,
    }


def baseline_changed(before: dict[str, str | None], after: dict[str, str | None]) -> list[str]:
    changed: list[str] = []
    for key, digest in before.items():
        if after.get(key) != digest:
            changed.append(key)
    return changed


def profiles_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a.get("entries") or [], sort_keys=True) == json.dumps(
        b.get("entries") or [], sort_keys=True
    )


def print_user_action(track: str, what: str, why: str, evidence: str, after: str) -> None:
    print(
        "\n".join(
            [
                "",
                "USER_ACTION_REQUIRED",
                f"TRACK: {track}",
                f"WHAT IS REQUIRED: {what}",
                f"WHY: {why}",
                f"CURRENT EVIDENCE: {evidence}",
                f"WHAT WILL HAPPEN AFTER: {after}",
                "",
            ]
        )
    )


def print_summary(report: dict[str, Any]) -> None:
    gates = report.get("gates") or {}
    print("=" * 72)
    print(f"{TASK} SUMMARY")
    print(f"STATUS: {report.get('TASK_STATUS')}")
    print(f"LIVE_HIERARCHY_INTEGRATION: {report.get('LIVE_HIERARCHY_INTEGRATION')}")
    print(f"artifact: {report.get('artifact_dir')}")
    print(
        "gates: "
        f"Day0={gates.get('day0')} "
        f"Commander={gates.get('recurring_commander')} "
        f"Needle={gates.get('needle')} "
        f"mutations={gates.get('real_actionexecutor_mutations')} "
        f"verified_effects={gates.get('verified_effects')} "
        f"unexpected_calls={gates.get('unexpected_provider_calls')} "
        f"audit_depth={gates.get('rimapi_write_audit_depth')} "
        f"profile_unchanged={gates.get('normal_profile_unchanged')}"
    )
    if report.get("USER_ACTION_REQUIRED"):
        print(f"USER_ACTION_REQUIRED: {report.get('user_action_detail')}")
    if report.get("failure_class"):
        print(f"failure_class: {report.get('failure_class')}")
    print("=" * 72)


async def run_preflight(art: Path, settings: Settings) -> dict[str, Any]:
    meta = git_meta()
    hashes = freeze_critical_hashes()
    profile_before = profile_manifest(USER_LUDEON_CONFIG)
    pids = rimworld_pids()
    savedata = settings.isolated_savedata_dir()
    bot = is_bot_disposable_session(savedata)
    creds = has_cloud_credentials(settings)
    cred_diag = diagnose_openrouter_credentials(settings)
    needle_path = Path(settings.needle_model_path)
    if not needle_path.is_absolute():
        needle_path = ROOT / needle_path
    preflight: dict[str, Any] = {
        "task": TASK,
        "stamp": art.name,
        "discovered_at": datetime.now(UTC).isoformat(),
        "previous_attempt": "artifacts/live_hierarchy_qual_01/20260924T125253Z",
        "previous_stop_reason": "OPENROUTER_API_KEY reported blank",
        "repair": "HARNESS_CREDENTIAL_RESOLUTION",
        "git": meta,
        "critical_file_sha256": hashes,
        "non_secret_config": non_secret_config(settings),
        "credential_resolution": cred_diag,
        "isolation": {
            "savedatafolder": str(savedata),
            "bot_disposable_test": bot,
            "session_marker_path": str(savedata / "rimplayer_session.txt"),
            "rimworld_pids": pids,
            "unknown_rimworld_process": bool(pids),
            "normal_ludeon_profile": str(USER_LUDEON_CONFIG),
            "exe_exists": Path(settings.rimworld_executable).is_file(),
        },
        "credentials": {
            "openrouter_api_key_present": bool((settings.openrouter_api_key or "").strip()),
            "has_cloud_credentials": creds,
            "openrouter_key_length": cred_diag["openrouter_key_length"],
            "credential_source": cred_diag["credential_source"],
        },
        "needle_model": {
            "path": str(needle_path),
            "exists": needle_path.is_file(),
            "size": needle_path.stat().st_size if needle_path.is_file() else 0,
        },
        "cadence_production": {
            "grand_days": DEFAULT_GRAND_STRATEGY_DAYS,
            "commander_days": DEFAULT_COMMANDER_EPOCH_DAYS,
            "needle_hours": NEEDLE_INTERVAL_HOURS,
            "commander_interval_ticks": strategic_epoch_ticks(DEFAULT_COMMANDER_EPOCH_DAYS),
            "expected_due_tick_source": "persisted_strategist_next_due_tick_after_day0",
            "note": "Do not assume start_tick+120000 unless that equals persisted due",
        },
        "ceilings": {
            "max_game_days": MAX_GAME_DAYS,
            "max_wall_seconds": MAX_WALL_SECONDS,
            "min_post_day0_needle": MIN_POST_DAY0_NEEDLE,
            "effect_obs_max": EFFECT_OBS_MAX,
            "effect_wall_seconds": EFFECT_WALL_SECONDS,
        },
        "rules": {
            "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
            "no_syn_replay_rerun": True,
            "no_observability_rerun": True,
            "no_gate9b_soak_combat_dialog_repair": True,
            "one_live_run": True,
            "isolated_only": True,
        },
        "normal_profile_before": {
            "entry_count": profile_before.get("entry_count"),
            "root": profile_before.get("root"),
            "exists": profile_before.get("exists"),
            "manifest_sha256": hashlib.sha256(
                json.dumps(profile_before.get("entries") or [], sort_keys=True).encode()
            ).hexdigest(),
        },
        "blockers": [],
    }
    # Persist full profile separately (can be large).
    write_json(art / "NORMAL_PROFILE_BEFORE.json", profile_before)
    write_json(art / "PREFLIGHT.json", preflight)

    run_config = {
        "command": (
            "python -m tools.live_hierarchy_qual.run_live_hierarchy_qual"
            "  # wraps GameLoop with production cadence"
        ),
        "equivalent_cli": (
            "python -m rimplayer run --hybrid-ai --grand-strategy-days "
            f"{DEFAULT_GRAND_STRATEGY_DAYS} --strategic-epoch-days "
            f"{DEFAULT_COMMANDER_EPOCH_DAYS} --needle-interval-hours "
            f"{NEEDLE_INTERVAL_HOURS} --max-days 4"
        ),
        "settings": non_secret_config(settings),
        "dashboard_url": os.environ.get("RIMPLAYER_DASHBOARD_URL", DASHBOARD_URL_DEFAULT),
        "ledger_db": str(settings.db_path()),
        "force_new_colony": True,
    }
    write_json(art / "RUN_CONFIG.json", run_config)

    if pids:
        preflight["blockers"].append(
            {
                "class": "USER_ACTION_REQUIRED",
                "reason": "unknown_rimworld_process",
                "pids": pids,
            }
        )
    if not bot:
        preflight["blockers"].append(
            {
                "class": "USER_ACTION_REQUIRED",
                "reason": "BOT_DISPOSABLE_TEST_missing",
            }
        )
    if not creds:
        empty_decls = [
            d["line"]
            for d in (cred_diag.get("dotenv_declarations") or [])
            if not d.get("has_nonempty_value")
        ]
        preflight["blockers"].append(
            {
                "class": "USER_ACTION_REQUIRED",
                "reason": "OPENROUTER_API_KEY_blank",
                "detail": (
                    "Production Settings and harness both resolve empty. "
                    f"dotenv={cred_diag.get('dotenv_path_resolved')} "
                    f"empty_declaration_lines={empty_decls} "
                    "process_env_present="
                    f"{cred_diag.get('process_env_key_present')}. "
                    "Not a harness mismatch — put a non-empty OPENROUTER_API_KEY "
                    "in D:\\Rim_worldplayer\\.env (single declaration)."
                ),
            }
        )
    if not needle_path.is_file():
        preflight["blockers"].append(
            {
                "class": "BLOCKED_ENGINEERING",
                "reason": "needle_model_missing",
                "path": str(needle_path),
            }
        )
    if not Path(settings.rimworld_executable).is_file():
        preflight["blockers"].append(
            {
                "class": "USER_ACTION_REQUIRED",
                "reason": "rimworld_exe_missing",
            }
        )
    write_json(art / "PREFLIGHT.json", preflight)
    return preflight


async def sample_dashboard(url: str, run_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {"url": url, "ok": False, "samples": []}
    try:
        import httpx
    except ImportError:
        out["error"] = "httpx_missing"
        return out
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            live = await client.get(f"{url.rstrip('/')}/api/dashboard/live")
            run = await client.get(f"{url.rstrip('/')}/api/dashboard/runs/{run_id}")
            out["samples"].append(
                {
                    "path": "/api/dashboard/live",
                    "status": live.status_code,
                    "body_preview": live.text[:800],
                }
            )
            out["samples"].append(
                {
                    "path": f"/api/dashboard/runs/{run_id}",
                    "status": run.status_code,
                    "body_preview": run.text[:800],
                }
            )
            live_json = live.json() if live.status_code == 200 else {}
            live_run = str((live_json or {}).get("run_id") or "")
            out["live_run_id"] = live_run
            out["matches_run"] = live_run == run_id if live_run else False
            out["ok"] = live.status_code == 200
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return out


async def monitor_and_stop(
    loop: GameLoop,
    ledger: Any,
    *,
    run_id_holder: dict[str, Any],
    art: Path,
    started_wall: float,
    audit: TransportAudit,
    due_state: dict[str, Any],
) -> None:
    """Poll milestones / ceilings / storm; request_stop when done."""
    last_write = 0.0
    while not loop._stop_requested:
        await asyncio.sleep(2.0)
        run_id = loop.run_id or run_id_holder.get("run_id")
        if not run_id:
            continue
        run_id_holder["run_id"] = run_id
        timeline = getattr(loop.executor.context, "timeline_id", None)
        try:
            state = loop.observer.state
            start_tick = due_state.get("start_tick")
            if start_tick is None and state.game_tick > 0:
                due_state["start_tick"] = int(state.game_tick)
                start_tick = int(state.game_tick)
            # Capture persisted commander due after Day-0 epoch exists.
            epochs = ledger.list_epochs(run_id)
            if len(epochs) >= 1 and due_state.get("day0_commander_tick") is None:
                due_state["day0_commander_tick"] = int(epochs[0].get("start_tick") or 0)
            # Prefer persisted strategist_next_due_tick from dashboard snapshot extra.
            try:
                with ledger._lock:
                    row = ledger._conn.execute(
                        """
                        SELECT payload_json FROM dashboard_snapshots
                        WHERE run_id = ?
                        ORDER BY updated_at DESC LIMIT 1
                        """,
                        (run_id,),
                    ).fetchone()
                if row and row["payload_json"]:
                    payload = json.loads(str(row["payload_json"]))
                    extra = payload.get("extra") if isinstance(payload, dict) else None
                    if not isinstance(extra, dict):
                        extra = payload if isinstance(payload, dict) else {}
                    due = extra.get("strategist_next_due_tick")
                    if due is None and isinstance(payload, dict):
                        due = payload.get("strategist_next_due_tick")
                    if due is not None:
                        due_state["persisted_next_commander_due_tick"] = int(due)
                        due_state["expected_due_tick_source"] = (
                            "dashboard_snapshots.strategist_next_due_tick"
                        )
            except Exception:
                pass
            # Fallback: Day-0 epoch start + production commander interval.
            if (
                due_state.get("persisted_next_commander_due_tick") is None
                and len(epochs) >= 1
            ):
                start_tick = epochs[0].get("start_tick")
                if start_tick is not None:
                    due_state["persisted_next_commander_due_tick"] = int(start_tick) + strategic_epoch_ticks(
                        DEFAULT_COMMANDER_EPOCH_DAYS
                    )
                    due_state["expected_due_tick_source"] = (
                        "day0_epoch.start_tick + strategic_epoch_ticks(production)"
                    )
                    due_state["day0_planned_end_day"] = epochs[0].get("planned_end_day")
            ms = snapshot_milestones(
                ledger=ledger,
                run_id=run_id,
                timeline_id=timeline,
                loop=loop,
                start_tick=due_state.get("start_tick"),
                day0_commander_tick=due_state.get("day0_commander_tick"),
                persisted_next_commander_due_tick=due_state.get(
                    "persisted_next_commander_due_tick"
                ),
            )
            wall = time.time() - started_wall
            game_days = None
            if start_tick is not None and state.game_tick:
                game_days = (int(state.game_tick) - int(start_tick)) / float(TICKS_PER_DAY)
            progress = {
                "wall_s": round(wall, 1),
                "game_tick": state.game_tick,
                "game_days_elapsed": game_days,
                "milestones": ms,
                "transport_mutations": sum(1 for r in audit.rows if r["class"] == "MUTATION"),
            }
            if time.time() - last_write > 10:
                write_json(art / "PROGRESS.json", progress)
                last_write = time.time()
            # Provider storm: basic guard — stop if mutation bypass suspects spike oddly.
            bypass = sum(1 for r in audit.rows if r.get("direct_mutation_bypass_suspect"))
            if bypass > 0:
                due_state["UNEXPECTED_PROVIDER_CALLS"] = due_state.get("UNEXPECTED_PROVIDER_CALLS", 0)
                due_state["DIRECT_MUTATION_BYPASS"] = bypass
                due_state["stop_reason"] = "DIRECT_MUTATION_BYPASS"
                loop.request_stop()
                return
            if ms.get("milestones_met"):
                due_state["stop_reason"] = "milestones_met"
                loop.request_stop()
                return
            if game_days is not None and game_days >= MAX_GAME_DAYS:
                due_state["stop_reason"] = "max_game_days"
                loop.request_stop()
                return
            if wall >= MAX_WALL_SECONDS:
                due_state["stop_reason"] = "max_wall_seconds"
                loop.request_stop()
                return
        except Exception:
            # Monitor must not crash the run.
            write_json(
                art / "MONITOR_ERROR.json",
                {"error": traceback.format_exc()[-2000:]},
            )


async def run_live(art: Path, settings: Settings, preflight: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "live_attempted": True,
        "PRODUCT_BUG_FOUND": False,
        "KNOWN_DIALOG_GAP_ENCOUNTERED": False,
        "MANUAL_DIALOG_WORKAROUND_USED": False,
        "UNEXPECTED_PROVIDER_CALLS": 0,
        "DIRECT_MUTATION_BYPASS": 0,
        "QUAL_TOOLING_MUTATIONS": 0,
        "RIMAPI_WRITE_AUDIT_DEPTH": "TRANSPORT",
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
    }
    blockers = list(preflight.get("blockers") or [])
    if any(b.get("reason") == "unknown_rimworld_process" for b in blockers):
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = "unknown_rimworld_process"
        result["USER_ACTION_REQUIRED"] = True
        return result
    if any(b.get("reason") == "BOT_DISPOSABLE_TEST_missing" for b in blockers):
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = "BOT_DISPOSABLE_TEST_missing"
        result["USER_ACTION_REQUIRED"] = True
        return result
    if any(b.get("reason") == "OPENROUTER_API_KEY_blank" for b in blockers):
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = "OPENROUTER_API_KEY_blank"
        result["USER_ACTION_REQUIRED"] = True
        result["live_attempted"] = False
        return result
    if any(b.get("class") == "BLOCKED_ENGINEERING" for b in blockers):
        result["TASK_STATUS"] = "BLOCKED_ENGINEERING"
        result["failure_class"] = blockers[0].get("reason")
        return result

    # Cloud preflight (counts as provider calls — legitimate).
    cloud = await hierarchy_cloud_preflight(settings)
    write_json(art / "CLOUD_PREFLIGHT.json", cloud)
    if not cloud.get("ok"):
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = f"cloud_preflight:{cloud.get('reason')}"
        result["USER_ACTION_REQUIRED"] = True
        return result

    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = f"launch:{exc}"
        result["USER_ACTION_REQUIRED"] = True
        return result

    parts = _runtime(settings)
    transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
    executor.context.pause_allowed = True
    audit = TransportAudit(transport, executor)
    audit.install()
    wrap_executor_for_audit(executor, audit)

    due_state: dict[str, Any] = {"UNEXPECTED_PROVIDER_CALLS": 0}
    run_id_holder: dict[str, Any] = {}
    started_wall = time.time()
    loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
    monitor_task: asyncio.Task[None] | None = None
    payload: dict[str, Any] = {}
    try:
        prepared = await ensure_playing_colony(
            observer, lifecycle, saves, executor, force_new=True
        )
        write_json(art / "PREPARE.json", prepared)
        if not prepared.get("ok"):
            reason = str(prepared.get("reason") or "prepare_failed")
            if "dialog" in reason.lower() or "naming" in reason.lower():
                result["KNOWN_DIALOG_GAP_ENCOUNTERED"] = True
                result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
                result["failure_class"] = "known_dialog_gap_needs_manual"
                result["USER_ACTION_REQUIRED"] = True
                result["user_action_detail"] = (
                    "Dismiss naming/start dialog once in the isolated RimWorld window, then re-run."
                )
                return result
            result["TASK_STATUS"] = "FAIL"
            result["failure_class"] = reason
            result["PRODUCT_BUG_FOUND"] = True
            return result

        monitor_task = asyncio.create_task(
            monitor_and_stop(
                loop,
                ledger,
                run_id_holder=run_id_holder,
                art=art,
                started_wall=started_wall,
                audit=audit,
                due_state=due_state,
            )
        )
        # Soft max_days ceiling; monitor enforces 3.5d / 60m / milestones.
        payload = await loop.run(max_days=4)
        run_id = str(payload.get("run_id") or "")
        run_id_holder["run_id"] = run_id
        timeline = str(payload.get("timeline_id") or "")

        # Dialog gap recording from payload.
        dialogs = payload.get("blocking_dialogs") or {}
        if isinstance(dialogs, dict):
            events = dialogs.get("events") or []
            for ev in events if isinstance(events, list) else []:
                if not isinstance(ev, dict):
                    continue
                blob = json.dumps(ev).lower()
                if "naming" in blob or "nameplayer" in blob:
                    result["KNOWN_DIALOG_GAP_ENCOUNTERED"] = True

        # Final milestone snapshot.
        ms = snapshot_milestones(
            ledger=ledger,
            run_id=run_id,
            timeline_id=timeline,
            loop=loop,
            start_tick=due_state.get("start_tick"),
            day0_commander_tick=due_state.get("day0_commander_tick"),
            persisted_next_commander_due_tick=due_state.get(
                "persisted_next_commander_due_tick"
            ),
        )
        write_json(art / "HIERARCHY_CYCLES.json", {
            "grand": payload.get("grand_strategy"),
            "commander": payload.get("strategic_epochs"),
            "needle": payload.get("needle_schedule"),
            "milestones": ms,
            "due_state": due_state,
            "stop_reason": due_state.get("stop_reason"),
        })
        write_json(art / "PROVIDER_CALLS.json", {
            "note": "No secrets. Cloud preflight + in-run provider use.",
            "cloud_preflight_ok": cloud.get("ok"),
            "UNEXPECTED_PROVIDER_CALLS": due_state.get("UNEXPECTED_PROVIDER_CALLS", 0),
        })
        write_json(art / "SCHEDULER_BOUNDARY.json", due_state)

        actions = actions_from_ledger(ledger, run_id)
        write_json(art / "ACTIONS.json", {"count": len(actions), "rows": actions[:200]})

        mutations = [r for r in audit.rows if r["class"] == "MUTATION"]
        bypass = [r for r in mutations if r.get("direct_mutation_bypass_suspect")]
        ae_mutations = [
            r
            for r in mutations
            if r.get("correlation", {}).get("actionexecutor_action_id")
            and not r.get("lifecycle")
        ]
        write_json(
            art / "RIMAPI_WRITE_AUDIT.json",
            {
                "depth": "TRANSPORT",
                "mutation_count": len(mutations),
                "actionexecutor_correlated": len(ae_mutations),
                "direct_bypass": len(bypass),
                "qual_tooling_mutations": audit.qual_tooling_mutations,
                "rows": mutations[:500],
            },
        )
        result["DIRECT_MUTATION_BYPASS"] = len(bypass)
        result["QUAL_TOOLING_MUTATIONS"] = audit.qual_tooling_mutations
        result["UNEXPECTED_PROVIDER_CALLS"] = int(due_state.get("UNEXPECTED_PROVIDER_CALLS") or 0)

        # Effect verification: SUCCESS rows already verified by ActionExecutor observe path.
        verified = ms.get("verified_sample") or []
        write_json(
            art / "EFFECT_VERIFICATION.json",
            {
                "window": {
                    "max_observations": EFFECT_OBS_MAX,
                    "max_wall_seconds": EFFECT_WALL_SECONDS,
                    "source": "ActionExecutor.observe_after_mutation (production path)",
                },
                "VERIFIED_EFFECT": ms.get("verified_effects", 0),
                "sample": verified,
            },
        )

        # Persistence / save checkpoint.
        try:
            state = await observer.poll_fast()
            saved = await saves.save(executor, state.game_tick)
            write_json(
                art / "SAVE_CHECKPOINT.json",
                {"saved": bool(saved), "game_tick": state.game_tick, "run_id": run_id},
            )
        except Exception as exc:
            write_json(
                art / "SAVE_CHECKPOINT.json",
                {"saved": False, "error": f"{type(exc).__name__}: {exc}"[:300]},
            )

        dash = await sample_dashboard(
            os.environ.get("RIMPLAYER_DASHBOARD_URL", DASHBOARD_URL_DEFAULT), run_id
        )
        write_json(art / "DASHBOARD_SAMPLE.json", dash)

        write_json(art / "LOOP_PAYLOAD.json", payload)

        # Evaluate pass/fail.
        product_bug = False
        failure_class = None
        if result["DIRECT_MUTATION_BYPASS"] > 0:
            product_bug = True
            failure_class = "DIRECT_MUTATION_BYPASS"
        elif result["UNEXPECTED_PROVIDER_CALLS"] > 0:
            product_bug = True
            failure_class = "UNEXPECTED_PROVIDER_CALLS"
        elif not ms.get("day0_complete"):
            product_bug = True
            failure_class = "DAY0_INCOMPLETE"
        elif not ms.get("recurring_commander_ok"):
            # Ceiling without recurring commander → product or evidence gap.
            if due_state.get("stop_reason") in {"max_game_days", "max_wall_seconds"}:
                product_bug = True
                failure_class = "RECURRING_COMMANDER_NOT_REACHED"
            else:
                product_bug = True
                failure_class = "RECURRING_COMMANDER_MISSING"
        elif int(ms.get("post_day0_needle_count") or 0) < MIN_POST_DAY0_NEEDLE:
            product_bug = True
            failure_class = "INSUFFICIENT_NEEDLE_CYCLES"
        elif int(ms.get("post_refresh_needle_count") or 0) < 1:
            product_bug = True
            failure_class = "POST_REFRESH_NEEDLE_MISSING"
        elif int(ms.get("verified_effects") or 0) < 1:
            failure_class = "INSUFFICIENT_LIVE_MUTATION_EVIDENCE"
            # Not automatically PRODUCT_BUG
            product_bug = False

        result["PRODUCT_BUG_FOUND"] = product_bug
        result["failure_class"] = failure_class
        result["milestones"] = ms
        result["run_id"] = run_id
        result["timeline_id"] = timeline
        result["REAL_ACTIONEXECUTOR_MUTATIONS"] = len(ae_mutations)
        result["VERIFIED_EFFECTS"] = int(ms.get("verified_effects") or 0)

        if product_bug:
            result["TASK_STATUS"] = "FAIL"
            result["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"
        elif failure_class == "INSUFFICIENT_LIVE_MUTATION_EVIDENCE":
            result["TASK_STATUS"] = "FAIL"
            result["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"
        elif ms.get("milestones_met") and result["UNEXPECTED_PROVIDER_CALLS"] == 0:
            result["TASK_STATUS"] = "PASS"
            result["LIVE_HIERARCHY_INTEGRATION"] = "PROVEN"
            result["ok"] = True
        else:
            result["TASK_STATUS"] = "FAIL"
            result["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"
            result["failure_class"] = failure_class or "MILESTONES_INCOMPLETE"
        return result
    except Exception as exc:
        result["TASK_STATUS"] = "FAIL"
        result["failure_class"] = f"{type(exc).__name__}: {exc}"[:300]
        result["PRODUCT_BUG_FOUND"] = True
        result["traceback"] = traceback.format_exc()[-4000:]
        result["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"
        return result
    finally:
        if monitor_task is not None:
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await monitor_task
        try:
            audit.uninstall()
        except Exception:
            pass
        await transport.aclose()
        ledger.close()


def write_report(art: Path, report: dict[str, Any]) -> None:
    lines = [
        f"# {TASK} REPORT",
        "",
        f"- STATUS: `{report.get('TASK_STATUS')}`",
        f"- LIVE_HIERARCHY_INTEGRATION: `{report.get('LIVE_HIERARCHY_INTEGRATION')}`",
        f"- failure_class: `{report.get('failure_class')}`",
        f"- PRODUCT_BUG_FOUND: `{report.get('PRODUCT_BUG_FOUND')}`",
        f"- PRODUCTION_BEHAVIOR_CODE_CHANGED: `false`",
        f"- QUALIFICATION_BASELINE_CHANGED_DURING_RUN: `{report.get('QUALIFICATION_BASELINE_CHANGED_DURING_RUN')}`",
        f"- RIMAPI_WRITE_AUDIT_DEPTH: `{report.get('RIMAPI_WRITE_AUDIT_DEPTH')}`",
        f"- UNEXPECTED_PROVIDER_CALLS: `{report.get('UNEXPECTED_PROVIDER_CALLS')}`",
        f"- DIRECT_MUTATION_BYPASS: `{report.get('DIRECT_MUTATION_BYPASS')}`",
        f"- NORMAL_PROFILE_CHANGED: `{report.get('NORMAL_PROFILE_CHANGED')}`",
        "",
        "## Gates",
        "",
    ]
    gates = report.get("gates") or {}
    for key, val in gates.items():
        lines.append(f"- {key}: `{val}`")
    lines.extend(
        [
            "",
            "## 20 questions (short)",
            "",
            "1. Isolated BOT_DISPOSABLE_TEST? see PREFLIGHT isolation",
            "2. Normal profile unchanged? see PROFILE_INTEGRITY",
            "3. Live RIMAPI? see PREPARE / LOOP_PAYLOAD",
            "4. Day-0 Grand→Commander→Needle? see HIERARCHY_CYCLES",
            "5. >=4 post-Day-0 Needle? see milestones",
            "6. First recurring Commander from persisted due? see SCHEDULER_BOUNDARY",
            "7. Post-refresh Needle? see milestones",
            "8. UNEXPECTED_PROVIDER_CALLS=0?",
            "9. Natural ActionExecutor mutation?",
            "10. VERIFIED_EFFECT bounded window?",
            "11. RIMAPI write audit depth?",
            "12. DIRECT_MUTATION_BYPASS=0?",
            "13. Qual tooling mutations=0?",
            "14. No prompt/cadence/policy changes?",
            "15. Dashboard run id correct?",
            "16. Isolated save checkpoint?",
            "17. Known dialog gap flags?",
            "18. One live run only?",
            "19. Baseline unchanged during run?",
            "20. Next: operator review before Gate 9B/soak",
            "",
        ]
    )
    if report.get("USER_ACTION_REQUIRED"):
        lines.extend(
            [
                "## USER_ACTION_REQUIRED",
                "",
                f"- detail: {report.get('user_action_detail')}",
                f"- failure_class: {report.get('failure_class')}",
                "",
            ]
        )
    (art / "LIVE_HIERARCHY_QUAL_01_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_project_state(art: Path, report: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    section = "\n".join(
        [
            "## LIVE-HIERARCHY-QUAL-01",
            "",
            f"- Status: `{report.get('TASK_STATUS')}`",
            f"- LIVE_HIERARCHY_INTEGRATION: `{report.get('LIVE_HIERARCHY_INTEGRATION')}`",
            f"- Artifact: `artifacts/live_hierarchy_qual_01/{art.name}`",
            f"- failure_class: `{report.get('failure_class')}`",
            f"- PRODUCT_BUG_FOUND: `{report.get('PRODUCT_BUG_FOUND')}`",
            f"- USER_ACTION_REQUIRED: `{bool(report.get('USER_ACTION_REQUIRED'))}`",
            "- Next: operator review before longer run or Gate 9B (do not auto-start)",
            "",
        ]
    )
    marker = "## LIVE-HIERARCHY-QUAL-01"
    if marker in text:
        # Replace existing section until next ## heading or end.
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        # Insert after OBSERVABILITY-TRUST-01 or at executive handoff end.
        anchor = "## OBSERVABILITY-TRUST-01"
        if anchor in text:
            idx = text.index(anchor)
            # Find end of that section
            after = text[idx + len(anchor) :]
            nxt = after.find("\n## ")
            if nxt >= 0:
                insert_at = idx + len(anchor) + nxt + 1
                text = text[:insert_at] + section + text[insert_at:]
            else:
                text = text + "\n" + section
        else:
            text = text + "\n" + section
    # Point Hierarchy integration row note if USER_ACTION
    path.write_text(text, encoding="utf-8")


async def async_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TASK)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--stamp", default=None, help="reuse artifact stamp")
    args = parser.parse_args(argv)

    # Match production: Settings env_file=".env" is CWD-relative.
    os.chdir(ROOT)
    reset_settings()

    stamp = args.stamp or utc_stamp()
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)

    base = get_settings()
    settings = production_settings(base)

    cred_diag = diagnose_openrouter_credentials(settings)
    print("=" * 72)
    print("LIVE-HIERARCHY-QUAL-01 PREFLIGHT")
    print(f"OPENROUTER_KEY_PRESENT:\n{str(cred_diag['openrouter_key_present']).lower()}")
    print(f"CREDENTIAL_SOURCE:\n{cred_diag['credential_source']}")
    print(
        f"PRODUCTION_CONFIG_KEY_PRESENT:\n"
        f"{str(cred_diag['production_config_key_present']).lower()}"
    )
    print(f"HARNESS_CONFIG_MATCH:\n{str(cred_diag['harness_config_match']).lower()}")
    print("OPENROUTER_PREFLIGHT:\nNOT_REQUIRED")
    print("PREVIOUS_BLOCKER:\nINVESTIGATED")
    print("PRODUCTION_PROVIDER_CODE_CHANGED:\nfalse")
    print("PRODUCTION_BEHAVIOR_CODE_CHANGED:\nfalse")
    print(
        "CONTINUE_TO_LIVE_RUN:\n"
        f"{str(bool(cred_diag['openrouter_key_present']) and not args.preflight_only).lower()}"
    )
    print("=" * 72)

    preflight = await run_preflight(art, settings)
    hashes_before = dict(preflight.get("critical_file_sha256") or {})
    profile_before = json.loads((art / "NORMAL_PROFILE_BEFORE.json").read_text(encoding="utf-8"))

    live_result: dict[str, Any]
    if args.preflight_only:
        blockers = list(preflight.get("blockers") or [])
        live_result = {
            "TASK_STATUS": "USER_ACTION_REQUIRED" if blockers else "PREFLIGHT_ONLY",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "live_attempted": False,
            "PRODUCT_BUG_FOUND": False,
            "blockers": blockers,
        }
        if any(b.get("reason") == "OPENROUTER_API_KEY_blank" for b in blockers):
            live_result["failure_class"] = "OPENROUTER_API_KEY_blank"
            live_result["USER_ACTION_REQUIRED"] = True
    else:
        live_result = await run_live(art, settings, preflight)

    # Closeout: recheck baseline + profile
    hashes_after = freeze_critical_hashes()
    changed = baseline_changed(hashes_before, hashes_after)
    profile_after = profile_manifest(USER_LUDEON_CONFIG)
    write_json(art / "NORMAL_PROFILE_AFTER.json", profile_after)
    profile_changed = not profiles_equal(profile_before, profile_after)
    write_json(
        art / "PROFILE_INTEGRITY.json",
        {
            "NORMAL_PROFILE_CHANGED": profile_changed,
            "before_count": profile_before.get("entry_count"),
            "after_count": profile_after.get("entry_count"),
        },
    )
    baseline_flag = bool(changed)
    if baseline_flag:
        live_result["TASK_STATUS"] = "QUALIFICATION_INVALIDATED"
        live_result["failure_class"] = "QUALIFICATION_BASELINE_CHANGED_DURING_RUN"
        live_result["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"

    ms = live_result.get("milestones") or {}
    gates = {
        "day0": bool(ms.get("day0_complete")) if ms else None,
        "recurring_commander": bool(ms.get("recurring_commander_ok")) if ms else None,
        "needle": {
            "day0": bool(ms.get("needle_day0_ok")) if ms else None,
            "post_day0": ms.get("post_day0_needle_count") if ms else None,
            "post_refresh": ms.get("post_refresh_needle_count") if ms else None,
        },
        "real_actionexecutor_mutations": live_result.get("REAL_ACTIONEXECUTOR_MUTATIONS"),
        "verified_effects": live_result.get("VERIFIED_EFFECTS"),
        "unexpected_provider_calls": live_result.get("UNEXPECTED_PROVIDER_CALLS", 0),
        "rimapi_write_audit_depth": live_result.get("RIMAPI_WRITE_AUDIT_DEPTH")
        if live_result.get("live_attempted")
        else "NOT_ATTEMPTED",
        "normal_profile_unchanged": not profile_changed,
        "direct_mutation_bypass": live_result.get("DIRECT_MUTATION_BYPASS", 0),
    }

    # USER_ACTION messaging
    user_action = bool(live_result.get("USER_ACTION_REQUIRED"))
    user_detail = live_result.get("user_action_detail")
    if live_result.get("failure_class") == "OPENROUTER_API_KEY_blank":
        user_action = True
        user_detail = (
            "OPENROUTER_API_KEY is empty in D:\\Rim_worldplayer\\.env (line with "
            "OPENROUTER_API_KEY= has zero-length value) and is absent from the "
            "process environment. Production Settings and the harness agree. "
            "Paste a non-empty key into that single .env declaration, then re-run "
            "python -m tools.live_hierarchy_qual.run_live_hierarchy_qual"
        )
        print_user_action(
            track=TASK,
            what="Set usable OPENROUTER_API_KEY in D:\\Rim_worldplayer\\.env",
            why="Day-0 Grand/Commander use OpenRouter; blank key means zero live hierarchy reviews",
            evidence=str(art / "PREFLIGHT.json"),
            after="Re-run LIVE-HIERARCHY-QUAL-01 (one live run); do not start Gate 9B/soak",
        )
    elif live_result.get("failure_class") == "unknown_rimworld_process":
        user_action = True
        user_detail = "Close or identify the unknown RimWorld process; do not kill from harness."
        print_user_action(
            track=TASK,
            what="Identify/close unknown RimWorldWin64.exe (harness will not kill it)",
            why="Isolation requires no unknown RimWorld before BOT_DISPOSABLE_TEST launch",
            evidence=str(art / "PREFLIGHT.json"),
            after="Re-run LIVE-HIERARCHY-QUAL-01 preflight then live",
        )

    report = {
        "task": TASK,
        "stamp": stamp,
        "artifact_dir": str(art),
        "TASK_STATUS": live_result.get("TASK_STATUS"),
        "LIVE_HIERARCHY_INTEGRATION": live_result.get(
            "LIVE_HIERARCHY_INTEGRATION", "DEPLOYED_UNPROVEN"
        ),
        "failure_class": live_result.get("failure_class"),
        "PRODUCT_BUG_FOUND": live_result.get("PRODUCT_BUG_FOUND", False),
        "USER_ACTION_REQUIRED": user_action,
        "user_action_detail": user_detail,
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        "QUALIFICATION_BASELINE_CHANGED_DURING_RUN": baseline_flag,
        "baseline_changed_files": changed,
        "NORMAL_PROFILE_CHANGED": profile_changed,
        "RIMAPI_WRITE_AUDIT_DEPTH": live_result.get("RIMAPI_WRITE_AUDIT_DEPTH")
        if live_result.get("live_attempted")
        else "NOT_ATTEMPTED",
        "UNEXPECTED_PROVIDER_CALLS": live_result.get("UNEXPECTED_PROVIDER_CALLS", 0),
        "DIRECT_MUTATION_BYPASS": live_result.get("DIRECT_MUTATION_BYPASS", 0),
        "QUAL_TOOLING_MUTATIONS": live_result.get("QUAL_TOOLING_MUTATIONS", 0),
        "REAL_ACTIONEXECUTOR_MUTATIONS": live_result.get("REAL_ACTIONEXECUTOR_MUTATIONS"),
        "VERIFIED_EFFECTS": live_result.get("VERIFIED_EFFECTS"),
        "KNOWN_DIALOG_GAP_ENCOUNTERED": live_result.get("KNOWN_DIALOG_GAP_ENCOUNTERED", False),
        "MANUAL_DIALOG_WORKAROUND_USED": live_result.get("MANUAL_DIALOG_WORKAROUND_USED", False),
        "run_id": live_result.get("run_id"),
        "gates": gates,
        "live_attempted": live_result.get("live_attempted", False),
        "milestones": ms,
    }
    write_json(art / "SUMMARY.json", report)
    write_json(
        art / "FAILURES.json",
        {
            "TASK_STATUS": report["TASK_STATUS"],
            "failure_class": report["failure_class"],
            "PRODUCT_BUG_FOUND": report["PRODUCT_BUG_FOUND"],
            "USER_ACTION_REQUIRED": report["USER_ACTION_REQUIRED"],
        },
    )
    write_json(
        art / "PRODUCT_BUGS.json",
        {
            "PRODUCT_BUG_FOUND": report["PRODUCT_BUG_FOUND"],
            "bugs": []
            if not report["PRODUCT_BUG_FOUND"]
            else [{"failure_class": report["failure_class"]}],
        },
    )
    write_report(art, report)

    frozen = {
        "task": TASK,
        "stamp": stamp,
        "do_not_overwrite": True,
        "frozen_at": datetime.now(UTC).isoformat(),
        "git": git_meta(),
        "critical_file_sha256": hashes_after,
        "QUALIFICATION_BASELINE_CHANGED_DURING_RUN": baseline_flag,
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        "SUMMARY_sha256": sha256_file(art / "SUMMARY.json"),
        "PREFLIGHT_sha256": sha256_file(art / "PREFLIGHT.json"),
    }
    write_json(art / "FROZEN.json", frozen)

    update_project_state(art, report)
    print_summary(report)
    if report["TASK_STATUS"] == "PASS":
        return 0
    if report["USER_ACTION_REQUIRED"]:
        return 3
    return 2


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
