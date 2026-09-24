"""Bounded ACTIVE_DIAGNOSTIC debug bundle (offline-safe).

Writes ``DEBUG_BUNDLE.json`` under ``artifacts/diagnostic/<timestamp>/``.
Read-only vs RIMAPI: probes connectivity only; never mutates the game.
SQLite fields are dumped even when RIMAPI is unreachable.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from rimplayer.config import Settings
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.diagnostic.run import DiagnosticRun
from rimplayer.logging import get_logger
from rimplayer.transport import Transport

log = get_logger(__name__)

SCHEMA_ID = "ACTIVE_DIAGNOSTIC_DEBUG_BUNDLE_V1"
RECENT_ACTIONS_LIMIT = 20
FAILURES_LIMIT = 10
PENDING_LIMIT = 50
SAVES_LIMIT = 5

_FAILURE_KEEP = (
    "failure_id",
    "run_id",
    "timeline_id",
    "game_tick",
    "category",
    "message",
    "component",
    "severity",
    "exception_type",
    "recoverable",
    "fallback_used",
    "occurrence_count",
    "fingerprint",
    "created_at",
    "first_seen_at",
    "last_seen_at",
)

_ACTION_KEEP = (
    "intent_id",
    "run_id",
    "timeline_id",
    "game_tick",
    "source",
    "kind",
    "semantic",
    "priority",
    "result",
    "category",
    "created_at",
)

_PENDING_KEEP = (
    "intent_id",
    "run_id",
    "timeline_id",
    "kind",
    "semantic",
    "created_game_tick",
    "deadline_game_tick",
    "invalidated",
    "created_at",
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: row.get(key) for key in keys if key in row}


def rimapi_candidate_urls(configured_url: str) -> list[str]:
    """Probe order: configured URL, then 127.0.0.1, [::1], localhost."""
    configured = configured_url.strip().rstrip("/")
    parsed = urlparse(configured)
    scheme = parsed.scheme or "http"
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    ordered = [
        configured,
        f"{scheme}://127.0.0.1:{port}",
        f"{scheme}://[::1]:{port}",
        f"{scheme}://localhost:{port}",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for url in ordered:
        key = url.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(url.rstrip("/"))
    return unique


async def probe_rimapi_connectivity(
    configured_url: str,
    *,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Read-only GET /api/v1/version probes. Never mutates config or game state."""
    attempts: list[dict[str, Any]] = []
    first_reachable: str | None = None
    for url in rimapi_candidate_urls(configured_url):
        transport = Transport(url, timeout=timeout)
        try:
            result = await transport.request(
                "GET",
                "/api/v1/version",
                timeout=timeout,
                max_read_retries=0,
            )
        except Exception as exc:  # noqa: BLE001 — connectivity must never abort the bundle
            attempts.append(
                {
                    "url": url,
                    "ok": False,
                    "http_status": None,
                    "category": "probe_exception",
                    "error": str(exc),
                }
            )
            continue
        finally:
            await transport.aclose()
        attempts.append(
            {
                "url": url,
                "ok": bool(result.ok),
                "http_status": result.http_status,
                "category": str(result.category),
                "error": result.error_message,
            }
        )
        if result.ok:
            first_reachable = url
            break
    configured = configured_url.rstrip("/")
    if first_reachable is None:
        status = "unreachable"
    elif first_reachable.rstrip("/").lower() == configured.lower():
        status = "reachable"
    else:
        status = "alternate_reachable"
    return {
        "configured_url": configured,
        "status": status,
        "first_reachable_url": first_reachable,
        "probes": attempts,
    }


def _section_status(repo: DashboardRepository, name: str) -> str:
    section = repo.health.sections.get(name)
    return section.status if section is not None else "NO_DATA"


def _game_tick(
    snapshot: dict[str, Any] | None,
    metrics: list[dict[str, Any]],
    actions: list[dict[str, Any]],
) -> int | None:
    if snapshot is not None and isinstance(snapshot.get("game_tick"), int):
        return int(snapshot["game_tick"])
    if metrics and isinstance(metrics[0].get("game_tick"), int):
        return int(metrics[0]["game_tick"])
    if actions and isinstance(actions[0].get("game_tick"), int):
        return int(actions[0]["game_tick"])
    return None


def _hierarchy_status(
    repo: DashboardRepository,
    run_id: str,
    metrics: list[dict[str, Any]],
) -> dict[str, Any]:
    grand = repo.latest_grand_cycle(run_id)
    epoch = repo.latest_epoch(run_id)
    sample = metrics[0] if metrics else {}
    return {
        "grand": {
            "status": _section_status(repo, "grand_strategy_cycles"),
            "latest_cycle": (
                {
                    "grand_strategy_id": grand.get("grand_strategy_id"),
                    "status": grand.get("status"),
                    "start_tick": grand.get("start_tick"),
                    "end_tick": grand.get("end_tick"),
                    "personality": grand.get("personality"),
                    "model": grand.get("model"),
                }
                if grand
                else None
            ),
            "metric_status": sample.get("grand_status"),
        },
        "commander": {
            "status": _section_status(repo, "strategic_epochs"),
            "latest_epoch": (
                {
                    "epoch_id": epoch.get("epoch_id"),
                    "status": epoch.get("status"),
                    "start_tick": epoch.get("start_tick"),
                    "end_tick": epoch.get("end_tick"),
                    "commander_model": epoch.get("commander_model"),
                }
                if epoch
                else None
            ),
            "metric_status": sample.get("commander_status"),
        },
        "needle": {
            "runtime": sample.get("needle_runtime"),
            "latency_ms": sample.get("needle_latency_ms"),
            "metric_sample_status": _section_status(repo, "metrics"),
        },
    }


def _intelligence_freshness(
    settings: Settings,
    *,
    run_id: str | None,
    observation_tick: int | None,
) -> dict[str, Any]:
    path = settings.intelligence_db()
    payload: dict[str, Any] = {
        "db_path": str(path.resolve()),
        "exists": path.is_file(),
        "status": "NO_DATA",
        "freshness_label": "NO_DATA",
        "observation_tick": observation_tick,
        "max_snapshot_tick": None,
        "domain_count": 0,
        "domains": {},
    }
    if not path.is_file():
        payload["status"] = "DB_MISSING"
        return payload
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        payload["status"] = "DB_UNREACHABLE"
        payload["error"] = str(exc)
        payload["freshness_label"] = "UNKNOWN"
        return payload
    try:
        sql = """
            SELECT domain, game_tick, created_at, run_id,
                   intelligence_snapshot_id, refresh_reason, provenance
            FROM intelligence_snapshots
            WHERE COALESCE(invalidated, 0) = 0
        """
        params: list[Any] = []
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        sql += " ORDER BY game_tick DESC, created_at DESC"
        try:
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            payload["status"] = "QUERY_FAILED"
            payload["error"] = str(exc)
            payload["freshness_label"] = "UNKNOWN"
            return payload
    finally:
        conn.close()

    domains: dict[str, dict[str, Any]] = {}
    ticks: list[int] = []
    for row in rows:
        domain = str(row["domain"])
        if domain in domains:
            continue
        tick = int(row["game_tick"]) if row["game_tick"] is not None else None
        if isinstance(tick, int):
            ticks.append(tick)
        domains[domain] = {
            "game_tick": tick,
            "created_at": row["created_at"],
            "run_id": row["run_id"],
            "intelligence_snapshot_id": row["intelligence_snapshot_id"],
            "refresh_reason": row["refresh_reason"],
            "provenance": row["provenance"],
        }
    max_tick = max(ticks) if ticks else None
    payload["domains"] = domains
    payload["domain_count"] = len(domains)
    payload["max_snapshot_tick"] = max_tick
    if observation_tick is None and not domains:
        payload["freshness_label"] = "NO_DATA"
        payload["status"] = "NO_DATA"
    elif observation_tick is None:
        payload["freshness_label"] = "UNKNOWN"
        payload["status"] = "OK"
    else:
        payload["freshness_label"] = "OBSERVED"
        payload["status"] = "OK"
    return payload


def collect_debug_bundle(
    settings: Settings,
    *,
    diagnostic_run_id: str | None = None,
    probe_rimapi: bool = True,
    rimapi_timeout: float = 3.0,
) -> dict[str, Any]:
    """Build a bounded debug snapshot. Safe when RIMAPI and/or DBs are missing."""
    db_path = settings.db_path()
    repo = DashboardRepository(db_path)
    run_id = repo.latest_run_id()
    timeline: dict[str, Any] | None = None
    snapshot: dict[str, Any] | None = None
    heartbeat: dict[str, Any] | None = None
    failures: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    saves: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []

    if run_id is not None:
        timeline = repo.timeline(run_id)
        snapshot = repo.snapshot(run_id)
        heartbeat = repo.controller_heartbeat(run_id)
        failures = [_pick(row, _FAILURE_KEEP) for row in repo.failures(run_id, limit=FAILURES_LIMIT)]
        actions = [_pick(row, _ACTION_KEEP) for row in repo.actions(run_id, limit=RECENT_ACTIONS_LIMIT)]
        pending = [_pick(row, _PENDING_KEEP) for row in repo.pending(run_id, limit=PENDING_LIMIT)]
        saves = [
            {
                "checkpoint_id": row.get("checkpoint_id"),
                "save_name": row.get("save_name"),
                "game_tick": row.get("game_tick"),
                "verified": row.get("verified"),
                "created_at": row.get("created_at"),
            }
            for row in repo.saves(run_id, limit=SAVES_LIMIT)
        ]
        metrics = repo.metrics(run_id, limit=1)

    game_tick = _game_tick(snapshot, metrics, actions)
    hierarchy = (
        _hierarchy_status(repo, run_id, metrics)
        if run_id is not None
        else {
            "grand": {"status": "NO_DATA", "latest_cycle": None, "metric_status": None},
            "commander": {"status": "NO_DATA", "latest_epoch": None, "metric_status": None},
            "needle": {"runtime": None, "latency_ms": None, "metric_sample_status": "NO_DATA"},
        }
    )
    intelligence = _intelligence_freshness(settings, run_id=run_id, observation_tick=game_tick)

    if probe_rimapi:
        try:
            rimapi = asyncio.run(probe_rimapi_connectivity(settings.rimapi_url, timeout=rimapi_timeout))
        except Exception as exc:  # noqa: BLE001
            rimapi = {
                "configured_url": settings.rimapi_url.rstrip("/"),
                "status": "unreachable",
                "first_reachable_url": None,
                "probes": [],
                "error": str(exc),
            }
    else:
        rimapi = {
            "configured_url": settings.rimapi_url.rstrip("/"),
            "status": "skipped",
            "first_reachable_url": None,
            "probes": [],
        }

    dashboard_health = repo.health.data_health_status()
    return {
        "schema": SCHEMA_ID,
        "captured_at": _now(),
        "diagnostic_run_id": diagnostic_run_id,
        "run_id": run_id,
        "timeline_id": timeline.get("timeline_id") if timeline else None,
        "game_tick": game_tick,
        "controller_heartbeat": (
            {
                "run_id": heartbeat.get("run_id"),
                "state_hint": heartbeat.get("state_hint"),
                "updated_at": heartbeat.get("updated_at"),
                "status": _section_status(repo, "controller_heartbeat"),
            }
            if heartbeat
            else {
                "run_id": run_id,
                "state_hint": None,
                "updated_at": None,
                "status": _section_status(repo, "controller_heartbeat"),
            }
        ),
        "rimapi": rimapi,
        "failures": {
            "status": _section_status(repo, "failures"),
            "count": len(failures),
            "latest": failures,
        },
        "recent_actions": {
            "status": _section_status(repo, "actions"),
            "count": len(actions),
            "items": actions,
        },
        "pending_actions": {
            "status": _section_status(repo, "pending"),
            "count": len(pending),
            "items": pending,
        },
        "hierarchy": hierarchy,
        "intelligence": intelligence,
        "dashboard": {
            "db_path": str(db_path.resolve()),
            "exists": db_path.is_file(),
            "reachable": repo.health.db_reachable,
            "health": dashboard_health,
            "projection_errors": repo.health.projection_errors,
        },
        "saves": {
            "status": _section_status(repo, "saves"),
            "count": len(saves),
            "latest": saves,
        },
        "timeline": (
            {
                "timeline_id": timeline.get("timeline_id"),
                "save_name": timeline.get("save_name"),
                "world_seed": timeline.get("world_seed"),
                "starting_tile": timeline.get("starting_tile"),
                "map_id": timeline.get("map_id"),
                "created_at": timeline.get("created_at"),
            }
            if timeline
            else None
        ),
    }


def write_debug_bundle(
    run: DiagnosticRun,
    settings: Settings,
    *,
    probe_rimapi: bool = True,
) -> dict[str, Any]:
    """Collect and write DEBUG_BUNDLE.json into the diagnostic run directory."""
    payload = collect_debug_bundle(
        settings,
        diagnostic_run_id=run.run_id,
        probe_rimapi=probe_rimapi,
    )
    path = run.write_json("DEBUG_BUNDLE.json", payload)
    run.write_json(
        "25_bundle/summary.json",
        {
            "status": "PASS",
            "stage": "bundle",
            "schema": SCHEMA_ID,
            "path": str(path.resolve()),
            "run_id": payload.get("run_id"),
            "timeline_id": payload.get("timeline_id"),
            "rimapi_status": (payload.get("rimapi") or {}).get("status"),
            "dashboard_health": (payload.get("dashboard") or {}).get("health"),
        },
    )
    run.set_stage("bundle", "PASS")
    log.info(
        "debug bundle written path=%s rimapi=%s dashboard=%s",
        path,
        (payload.get("rimapi") or {}).get("status"),
        (payload.get("dashboard") or {}).get("health"),
    )
    return payload


def format_bundle_summary(payload: dict[str, Any]) -> str:
    """One-line human summary for CLI stdout."""
    rimapi = payload.get("rimapi") or {}
    dash = payload.get("dashboard") or {}
    return (
        f"debug_bundle schema={payload.get('schema')} "
        f"run_id={payload.get('run_id')} "
        f"timeline_id={payload.get('timeline_id')} "
        f"tick={payload.get('game_tick')} "
        f"rimapi={rimapi.get('status')} "
        f"dashboard={dash.get('health')} "
        f"failures={(payload.get('failures') or {}).get('count', 0)}"
    )


def dump_bundle_pretty(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, default=str)
