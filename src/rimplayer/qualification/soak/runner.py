"""Soak phase orchestration (Track I harness). Live 50-day run is coordinator-gated.

Track I builds and unit-tests this module. It does **not** execute the soak and does
**not** register ``soak50_lock`` unless the coordinator sets PRE50_READY.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.soak.artifacts import (
    SoakArtifactDir,
    progress_row,
    render_soak_report_md,
)
from rimplayer.qualification.soak.classify import SoakResultClass, classify_soak_result
from rimplayer.qualification.soak.constants import (
    CHECKPOINT_DAYS,
    DEFAULT_DASHBOARD_PORT,
    DEFAULT_TARGET_DAYS,
    SOAK_COMMANDER_DAYS,
    SOAK_GRAND_DAYS,
    SOAK_NEEDLE_HOURS,
    TARGET_ELAPSED_TICKS,
    TICK_STALL_WALL_SECONDS,
)
from rimplayer.qualification.soak.dashboard_proc import (
    DashboardProcess,
    ensure_dashboard_before_timer,
)
from rimplayer.qualification.soak.elapsed import (
    elapsed_days,
    elapsed_ticks,
    resolve_target_days,
    resolve_target_ticks,
    target_reached,
)
from rimplayer.qualification.soak.lock import (
    SoakLockError,
    assert_lock_unchanged,
    load_lock,
    lock_path,
    pre50_ready_flag,
    require_pre50_ready,
)
from rimplayer.qualification.soak.metrics import growth_snapshot
from rimplayer.qualification.soak.watchdogs import (
    ActionSpamTracker,
    PlannerSpamTracker,
    WatchdogFinding,
    evaluate_dashboard_health,
    evaluate_db_health,
    evaluate_tick_stall,
)


class SoakHarnessRefused(RuntimeError):
    """Live soak refused (PRE50, lock, dashboard, or dry-only mode)."""


@dataclass
class SoakMonitorState:
    """In-run monitor used by the harness side-loop (unit-testable without RimWorld)."""

    start_tick: int
    target_ticks: int = TARGET_ELAPSED_TICKS
    last_progress_tick: int = 0
    last_progress_wall: float = field(default_factory=time.time)
    max_no_progress_s: float = 0.0
    findings: list[WatchdogFinding] = field(default_factory=list)
    action_spam: ActionSpamTracker = field(default_factory=ActionSpamTracker)
    planner_spam: PlannerSpamTracker = field(default_factory=PlannerSpamTracker)
    failure_count: int = 0
    process_recovery_used: bool = False
    save_recovery_used: bool = False
    rollback_used: bool = False
    dashboard_restarts: int = 0
    controller_crash: bool = False

    def __post_init__(self) -> None:
        self.last_progress_tick = int(self.start_tick)

    def note_tick(
        self,
        current_tick: int,
        *,
        pause_owner: str | None = None,
        rimworld_alive: bool = True,
        rimapi_up: bool = True,
        observer_fresh: bool = True,
        dialog_blocking: bool = False,
        stall_limit_s: float = TICK_STALL_WALL_SECONDS,
        now: float | None = None,
    ) -> WatchdogFinding | None:
        now = time.time() if now is None else now
        if current_tick > self.last_progress_tick:
            self.last_progress_tick = current_tick
            self.last_progress_wall = now
            return None
        wall = now - self.last_progress_wall
        self.max_no_progress_s = max(self.max_no_progress_s, wall)
        finding = evaluate_tick_stall(
            last_tick=self.last_progress_tick,
            current_tick=current_tick,
            wall_seconds_since_progress=wall,
            pause_owner=pause_owner,
            stall_limit_s=stall_limit_s,
            rimworld_alive=rimworld_alive,
            rimapi_up=rimapi_up,
            observer_fresh=observer_fresh,
            dialog_blocking=dialog_blocking,
        )
        if finding is not None:
            self.findings.append(finding)
            self.failure_count += 1
        return finding

    def reached_target(self, current_tick: int) -> bool:
        return target_reached(
            current_tick=current_tick,
            start_tick=self.start_tick,
            target_ticks=self.target_ticks,
        )

    def elapsed(self, current_tick: int) -> dict[str, float | int]:
        return {
            "elapsed_ticks": elapsed_ticks(
                current_tick=current_tick, start_tick=self.start_tick
            ),
            "elapsed_days": elapsed_days(
                current_tick=current_tick, start_tick=self.start_tick
            ),
        }


def run_soak_offline_self_check(artifacts_dir: Path | None = None) -> dict[str, Any]:
    """Offline harness readiness: modules import, constants, artifact layout, no live game."""
    from rimplayer.qualification.soak import (
        CHECKPOINT_DAYS as _cp,
    )
    from rimplayer.qualification.soak import (
        TARGET_ELAPSED_TICKS as _ticks,
    )
    from rimplayer.qualification.soak.elapsed import ticks_for_days

    checks: list[dict[str, Any]] = []

    def _ok(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    _ok("target_ticks_3e6", _ticks == 3_000_000, str(_ticks))
    _ok("ticks_for_50_days", ticks_for_days(50) == 3_000_000)
    _ok(
        "checkpoints_complete",
        list(_cp) == [0, 2, 5, 10, 20, 30, 40, 50],
        str(list(_cp)),
    )
    _ok("cadence_production", SOAK_GRAND_DAYS == 10 and SOAK_NEEDLE_HOURS == 6.0)

    # Artifact layout without writing lock.
    if artifacts_dir is not None:
        stamp = f"OFFLINE_SELF_CHECK_{int(time.time() * 1000)}"
        art = SoakArtifactDir.create(Path(artifacts_dir), stamp=stamp)
        art.write_in_flight({"phase": "offline_self_check", "game_started": False})
        art.append_progress(
            progress_row(
                run_id="offline",
                timeline_id="offline",
                elapsed_days_value=0.0,
                tick=0,
                population=0,
            )
        )
        art.write_checkpoint_report(0, {"day": 0, "offline": True})
        # I020: second write without overwrite must fail.
        no_overwrite = False
        try:
            art.write_checkpoint_report(0, {"day": 0, "again": True})
        except FileExistsError:
            no_overwrite = True
        _ok("checkpoint_no_overwrite", no_overwrite)
        art.write_final_state({"offline": True})
        art.write_report_md(render_soak_report_md({"result_class": "HARNESS_OFFLINE_READY"}))
        art.clear_in_flight()
        _ok("artifact_layout", art.manifest_path.parent.is_dir(), str(art.root))
        # Must not create lock during self-check.
        _ok("lock_not_written", not lock_path(Path(artifacts_dir)).is_file())

    # Classification smoke.
    clean = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=3,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=False,
        process_recovery_used=False,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    _ok("classify_clean", clean == SoakResultClass.CLEAN_50D_PASS, clean.value)
    rolled = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=3,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=True,
        process_recovery_used=False,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    _ok("rollback_voids_clean", rolled == SoakResultClass.ENGINEERING_FAIL)

    ok = all(item["ok"] for item in checks)
    return {
        "ok": ok,
        "harness_only": True,
        "result_class": SoakResultClass.HARNESS_OFFLINE_READY.value,
        "checks": checks,
        "target_ticks": TARGET_ELAPSED_TICKS,
        "checkpoint_days": list(CHECKPOINT_DAYS),
        "live_soak_executed": False,
        "soak50_lock_registered": False,
    }


def refuse_live_soak_reasons(artifacts_dir: Path) -> list[str]:
    """Reasons the live soak must not start yet."""
    reasons: list[str] = []
    ready = pre50_ready_flag(artifacts_dir)
    if ready is not True:
        reasons.append("PRE50_READY_not_true")
    if not lock_path(artifacts_dir).is_file():
        reasons.append("soak50_lock_missing")
    return reasons


def run_soak_phase(
    settings: Settings,
    *,
    days: int | None = DEFAULT_TARGET_DAYS,
    offline_only: bool = True,
    register_lock: bool = False,
    dashboard_port: int = DEFAULT_DASHBOARD_PORT,
    dashboard_factory: Callable[[], DashboardProcess] | None = None,
    live_runner: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Entry used by ``qualify soak``.

    Default ``offline_only=True``: self-check only (Track I). Live execution requires
    ``offline_only=False``, PRE50_READY, and an existing immutable lock. This function
    never writes the lock unless ``register_lock=True`` (coordinator path).
    """
    artifacts_dir = Path(settings.artifacts_dir)
    target_days = resolve_target_days(days)
    target_ticks = resolve_target_ticks(days)

    if register_lock:
        # Coordinator-only path; still gated on PRE50_READY inside register_soak50_lock.
        raise SoakHarnessRefused(
            "register_lock must use qualification.soak.lock.register_soak50_lock "
            "with an explicit payload after PRE50_READY"
        )

    if offline_only:
        result = run_soak_offline_self_check(artifacts_dir)
        result.update(
            {
                "target_days": target_days,
                "target_ticks": target_ticks,
                "command": "qualify soak",
                "offline_only": True,
            }
        )
        return result

    # Live path — refuse until PRE50 + lock.
    reasons = refuse_live_soak_reasons(artifacts_dir)
    if reasons:
        summary = {
            "ok": False,
            "refused": True,
            "result_class": SoakResultClass.REFUSED.value,
            "reasons": reasons,
            "target_days": target_days,
            "target_ticks": target_ticks,
            "live_soak_executed": False,
            "soak50_lock_registered": False,
        }
        art = SoakArtifactDir.create(artifacts_dir)
        art.write_manifest(summary)
        art.write_final_state(summary)
        art.write_report_md(render_soak_report_md(summary))
        return summary

    try:
        require_pre50_ready(artifacts_dir)
        lock = load_lock(artifacts_dir)
        assert_lock_unchanged(artifacts_dir, lock)
    except SoakLockError as exc:
        return {
            "ok": False,
            "refused": True,
            "result_class": SoakResultClass.REFUSED.value,
            "reason": str(exc),
            "live_soak_executed": False,
        }

    # Dashboard before game timer (I024–I028).
    dash = dashboard_factory() if dashboard_factory else DashboardProcess(port=dashboard_port)
    art = SoakArtifactDir.create(artifacts_dir)
    art.write_in_flight(
        {
            "phase": "pre_timer",
            "game_started": False,
            "lock_hash": lock.get("lock_hash"),
            "target_ticks": int(lock.get("target_ticks") or target_ticks),
        }
    )
    dash_gate = ensure_dashboard_before_timer(dash)
    health_row: dict[str, Any] = {k: v for k, v in dash_gate.items() if k != "health"}
    health_payload = dash_gate.get("health")
    if isinstance(health_payload, dict):
        health_row.update(health_payload)
    health_row["event"] = "pre_timer"
    art.append_dashboard_health(health_row)
    if not dash_gate.get("ok"):
        summary = {
            "ok": False,
            "result_class": SoakResultClass.ENGINEERING_FAIL.value,
            "reason": dash_gate.get("reason") or "dashboard_unhealthy_at_start",
            "stop_before_game_timer": True,
            "dashboard_restarts": dash.restarts_used,
            "artifact_dir": str(art.root),
            "live_soak_executed": False,
        }
        art.write_final_state(summary)
        art.write_report_md(render_soak_report_md(summary))
        art.clear_in_flight()
        dash.stop()
        return summary

    if live_runner is None:
        # Safety: Track I / default never invents a live RimWorld soak here.
        summary = {
            "ok": False,
            "refused": True,
            "result_class": SoakResultClass.REFUSED.value,
            "reason": "live_runner_not_bound",
            "note": "Coordinator binds the live runner only after PRE50_READY.",
            "artifact_dir": str(art.root),
            "live_soak_executed": False,
        }
        art.write_final_state(summary)
        art.write_report_md(render_soak_report_md(summary))
        art.clear_in_flight()
        dash.stop()
        return summary

    try:
        live = live_runner(
            settings=settings,
            artifacts=art,
            lock=lock,
            dashboard=dash,
            target_days=int(lock.get("target_days") or target_days),
            target_ticks=int(lock.get("target_ticks") or target_ticks),
        )
    except Exception as exc:  # noqa: BLE001 — crash artifact immediately (I029)
        crash = art.write_crash_artifact(
            {
                "exception_type": type(exc).__name__,
                "message": str(exc)[:1000],
                "automatic_restart": False,
            }
        )
        summary = {
            "ok": False,
            "result_class": SoakResultClass.ENGINEERING_FAIL.value,
            "reason": "controller_crash",
            "crash_artifact": str(crash),
            "controller_stayed_up": False,
            "artifact_dir": str(art.root),
        }
        art.write_final_state(summary)
        art.write_report_md(render_soak_report_md(summary))
        art.clear_in_flight()
        dash.stop()
        return summary

    summary = dict(live) if isinstance(live, dict) else {"ok": False, "live": live}
    summary.setdefault("artifact_dir", str(art.root))
    summary.setdefault("dashboard_restarts", dash.restarts_used)
    failure_raw = summary.get("failure_count")
    failure_count = int(failure_raw) if isinstance(failure_raw, (int, float, str)) else 0
    metrics = growth_snapshot(
        db_path=settings.db_path() if hasattr(settings, "db_path") else None,
        dashboard_rss_mb=dash.rss_mb(),
        wall_seconds=art.wall_clock_duration_s(),
        failure_count=failure_count,
    )
    summary.setdefault("metrics", metrics)
    metrics_payload = summary.get("metrics")
    art.write_metrics(metrics_payload if isinstance(metrics_payload, dict) else metrics)
    art.write_final_state(summary)
    art.write_report_md(render_soak_report_md(summary))
    art.clear_in_flight()
    dash.stop()
    return summary


def apply_progress_and_checkpoints(
    artifacts: SoakArtifactDir,
    monitor: SoakMonitorState,
    *,
    current_tick: int,
    run_id: str | None,
    timeline_id: str | None,
    population: int,
    food_days: float | None = None,
    threat: Any = None,
    power: Any = None,
    temperature_danger: Any = None,
    alerts: Any = None,
    grand: Any = None,
    commander: Any = None,
    needle: Any = None,
    rag_mode: Any = None,
    dashboard_health: Any = None,
    save_status: Any = None,
    save_verifier: Callable[[int], Path | None] | None = None,
) -> list[int]:
    """Append progress row and fire due checkpoints (I015–I021). Returns fired days."""
    elapsed = monitor.elapsed(current_tick)
    artifacts.append_progress(
        progress_row(
            run_id=run_id,
            timeline_id=timeline_id,
            elapsed_days_value=float(elapsed["elapsed_days"]),
            tick=current_tick,
            population=population,
            food_days=food_days,
            threat=threat,
            power=power,
            temperature_danger=temperature_danger,
            alerts=alerts,
            grand=grand,
            commander=commander,
            needle=needle,
            rag_mode=rag_mode,
            dashboard_health=dashboard_health,
            save_status=save_status,
            failure_count=monitor.failure_count,
        )
    )
    fired: list[int] = []
    for day in artifacts.due_checkpoints(
        current_tick=current_tick, start_tick=monitor.start_tick
    ):
        save_path = save_verifier(day) if save_verifier else None
        report = {
            "day": day,
            "elapsed_ticks": elapsed["elapsed_ticks"],
            "elapsed_days": elapsed["elapsed_days"],
            "tick": current_tick,
            "population": population,
            "food_days": food_days,
            "save_name": artifacts.checkpoint_save_name(day),
            "save_path": str(save_path) if save_path else None,
            "save_verified": artifacts.verify_save_exists(save_path) if save_path else False,
            "reload_on_clean_run": False,
        }
        artifacts.write_checkpoint_report(day, report)
        fired.append(day)
    return fired


def evaluate_infra_watchdogs(
    *,
    db_writable: bool,
    db_size_bytes: int | None = None,
    query_latency_ms: float | None = None,
    dashboard_http_ok: bool = True,
    dashboard_ws_ok: bool | None = True,
    heartbeat_ok: bool = True,
    snapshot_fresh: bool = True,
    current_run_correct: bool = True,
) -> list[WatchdogFinding]:
    findings: list[WatchdogFinding] = []
    db = evaluate_db_health(
        writable=db_writable,
        size_bytes=db_size_bytes,
        query_latency_ms=query_latency_ms,
    )
    if db:
        findings.append(db)
    dash = evaluate_dashboard_health(
        http_ok=dashboard_http_ok,
        websocket_ok=dashboard_ws_ok,
        heartbeat_ok=heartbeat_ok,
        snapshot_fresh=snapshot_fresh,
        current_run_correct=current_run_correct,
    )
    if dash:
        findings.append(dash)
    return findings


# Cadence re-export for manifest / docs.
SOAK_CADENCE = {
    "grand_days": SOAK_GRAND_DAYS,
    "commander_days": SOAK_COMMANDER_DAYS,
    "needle_hours": SOAK_NEEDLE_HOURS,
}
