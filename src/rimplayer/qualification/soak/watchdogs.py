"""Soak watchdogs (plan §§29–37). Pure evaluators; harness decides fail-fast vs degrade.

Action-effect and pending-horizon evaluators live in ``rimplayer.watchdogs``
(production library). Soak keeps soak-only evaluators here and re-exports the
promoted APIs for existing imports.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from rimplayer.qualification.soak.constants import (
    PLANNER_SPAM_REPEAT_LIMIT,
    STALL_EXEMPT_PAUSE_OWNERS,
    TICK_STALL_WALL_SECONDS,
    WD_CLOUD_TIMEOUT,
    WD_DASHBOARD_UNHEALTHY,
    WD_DB_UNHEALTHY,
    WD_NEEDLE_TIMEOUT,
    WD_PLANNER_SPAM,
    WD_RAG_DEGRADED,
    WD_TICK_STALL,
)
from rimplayer.watchdogs.action_effect import (
    ActionSpamTracker,
    action_effect_fingerprint,
    evaluate_action_spam,
)
from rimplayer.watchdogs.pending_horizon import evaluate_pending_horizon
from rimplayer.watchdogs.types import WatchdogFinding

__all__ = [
    "ActionSpamTracker",
    "PlannerSpamTracker",
    "WatchdogFinding",
    "action_effect_fingerprint",
    "evaluate_action_spam",
    "evaluate_cloud_timeout",
    "evaluate_dashboard_health",
    "evaluate_db_health",
    "evaluate_needle_timeout",
    "evaluate_pending_horizon",
    "evaluate_planner_spam",
    "evaluate_rag_failure",
    "evaluate_tick_stall",
    "planner_proposal_fingerprint",
]


def evaluate_tick_stall(
    *,
    last_tick: int,
    current_tick: int,
    wall_seconds_since_progress: float,
    pause_owner: str | None,
    stall_limit_s: float = TICK_STALL_WALL_SECONDS,
    rimworld_alive: bool = True,
    rimapi_up: bool = True,
    observer_fresh: bool = True,
    dialog_blocking: bool = False,
    last_action: str | None = None,
    last_failure: str | None = None,
    cloud_in_flight: bool = False,
    planner_in_flight: bool = False,
    dashboard_heartbeat_ok: bool = True,
) -> WatchdogFinding | None:
    """Tick stall: wall-clock no-progress excluding intentional pause owners (I011–I014)."""
    if current_tick > last_tick:
        return None
    owner = str(pause_owner or "NONE").upper()
    if owner in STALL_EXEMPT_PAUSE_OWNERS:
        return None
    if wall_seconds_since_progress < stall_limit_s:
        return None
    diagnosis = {
        "pause_owner": owner,
        "dialog_blocking": dialog_blocking,
        "rimworld_alive": rimworld_alive,
        "rimapi_up": rimapi_up,
        "observer_fresh": observer_fresh,
        "last_action": last_action,
        "last_failure": last_failure,
        "cloud_in_flight": cloud_in_flight,
        "planner_in_flight": planner_in_flight,
        "dashboard_heartbeat_ok": dashboard_heartbeat_ok,
        "wall_seconds_since_progress": wall_seconds_since_progress,
        "stall_limit_s": stall_limit_s,
        "last_tick": last_tick,
        "current_tick": current_tick,
    }
    reason = "tick_stall"
    if not rimworld_alive:
        reason = "rimworld_process_gone"
    elif not rimapi_up:
        reason = "rimapi_down"
    elif not observer_fresh:
        reason = "observer_stale"
    elif dialog_blocking:
        reason = "blocking_dialog"
    return WatchdogFinding(
        code=WD_TICK_STALL,
        severity="fail_fast",
        message=f"no tick progress for {wall_seconds_since_progress:.1f}s ({reason})",
        details=diagnosis,
    )


def planner_proposal_fingerprint(*, layer: str, proposal: Any, reason: str | None = None) -> str:
    blob = json.dumps(
        {"layer": layer, "proposal": proposal, "reason": reason},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def evaluate_planner_spam(
    *,
    layer: str,
    proposal: Any,
    blocked: bool,
    recent_equivalent_count: int,
    recent_result: str | None = None,
    reason: str | None = None,
    limit: int = PLANNER_SPAM_REPEAT_LIMIT,
) -> WatchdogFinding | None:
    if not blocked:
        return None
    if recent_equivalent_count < limit:
        return None
    fp = planner_proposal_fingerprint(layer=layer, proposal=proposal, reason=reason)
    return WatchdogFinding(
        code=WD_PLANNER_SPAM,
        severity="escalate",
        message=f"repeated equivalent blocked {layer} proposals",
        details={
            "fingerprint": fp,
            "layer": layer,
            "reason": reason,
            "recent_result": recent_result,
            "recent_equivalent_count": recent_equivalent_count,
            "limit": limit,
        },
    )


def evaluate_db_health(
    *,
    writable: bool,
    size_bytes: int | None = None,
    query_latency_ms: float | None = None,
    wal_size_bytes: int | None = None,
    max_query_latency_ms: float = 5_000.0,
    max_size_bytes: int | None = None,
) -> WatchdogFinding | None:
    problems: list[str] = []
    if not writable:
        problems.append("not_writable")
    if query_latency_ms is not None and query_latency_ms > max_query_latency_ms:
        problems.append("query_latency")
    if max_size_bytes is not None and size_bytes is not None and size_bytes > max_size_bytes:
        problems.append("size_cap")
    if not problems:
        return None
    return WatchdogFinding(
        code=WD_DB_UNHEALTHY,
        severity="fail_fast" if not writable else "escalate",
        message="sqlite health check failed: " + ",".join(problems),
        details={
            "writable": writable,
            "size_bytes": size_bytes,
            "query_latency_ms": query_latency_ms,
            "wal_size_bytes": wal_size_bytes,
            "problems": problems,
        },
    )


def evaluate_dashboard_health(
    *,
    http_ok: bool,
    websocket_ok: bool | None = None,
    heartbeat_ok: bool = True,
    snapshot_fresh: bool = True,
    current_run_correct: bool = True,
) -> WatchdogFinding | None:
    if http_ok and heartbeat_ok and snapshot_fresh and current_run_correct:
        if websocket_ok is False:
            return WatchdogFinding(
                code=WD_DASHBOARD_UNHEALTHY,
                severity="escalate",
                message="dashboard websocket unhealthy",
                details={"http_ok": http_ok, "websocket_ok": websocket_ok},
            )
        return None
    return WatchdogFinding(
        code=WD_DASHBOARD_UNHEALTHY,
        severity="fail_fast",
        message="dashboard health failed",
        details={
            "http_ok": http_ok,
            "websocket_ok": websocket_ok,
            "heartbeat_ok": heartbeat_ok,
            "snapshot_fresh": snapshot_fresh,
            "current_run_correct": current_run_correct,
        },
    )


def evaluate_cloud_timeout(
    *,
    timed_out: bool,
    provider: str | None = None,
    model: str | None = None,
    latency_ms: float | None = None,
    failure_class: str | None = None,
) -> WatchdogFinding | None:
    """Cloud timeout falls back; does not stall the game (degrade)."""
    if not timed_out:
        return None
    return WatchdogFinding(
        code=WD_CLOUD_TIMEOUT,
        severity="degrade",
        message="cloud timeout; fallback and continue",
        details={
            "provider": provider,
            "model": model,
            "latency_ms": latency_ms,
            "failure_class": failure_class or "timeout",
        },
    )


def evaluate_needle_timeout(*, timed_out: bool, policy: str = "continue_no_pause") -> WatchdogFinding | None:
    if not timed_out:
        return None
    return WatchdogFinding(
        code=WD_NEEDLE_TIMEOUT,
        severity="degrade",
        message="needle timeout; never pause the game",
        details={"policy": policy},
    )


def evaluate_rag_failure(*, failed: bool, mode: str | None = None) -> WatchdogFinding | None:
    """RAG failure degrades to no RAG; planner continues; game not blocked."""
    if not failed:
        return None
    return WatchdogFinding(
        code=WD_RAG_DEGRADED,
        severity="degrade",
        message="RAG failure; continue without RAG",
        details={"mode": mode, "continue_planner": True, "block_game": False},
    )


@dataclass
class PlannerSpamTracker:
    counts: dict[str, int] = field(default_factory=dict)

    def note(
        self,
        *,
        layer: str,
        proposal: Any,
        blocked: bool,
        recent_result: str | None = None,
        reason: str | None = None,
    ) -> WatchdogFinding | None:
        fp = planner_proposal_fingerprint(layer=layer, proposal=proposal, reason=reason)
        if not blocked:
            self.counts.pop(fp, None)
            return None
        self.counts[fp] = self.counts.get(fp, 0) + 1
        return evaluate_planner_spam(
            layer=layer,
            proposal=proposal,
            blocked=True,
            recent_equivalent_count=self.counts[fp],
            recent_result=recent_result,
            reason=reason,
        )
