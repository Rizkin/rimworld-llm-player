"""Read-only dashboard-check: compare SQLite truth to DashboardProjection."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rimplayer.dashboard.app import ensure_schema
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.dashboard.truth import build_truth, resolve_paths

_FAIL_STATUSES = frozenset({"DATA_ERROR", "DB_MISMATCH", "DASHBOARD_DB_MISMATCH"})


def run_dashboard_check(
    db_path: Path,
    *,
    controller_db_path: Path | None = None,
    run_id: str | None = None,
) -> tuple[int, dict[str, object]]:
    """Return (exit_code, report). Exit 0 only when paths match and no DATA_ERROR/mismatch."""
    ensure_schema(db_path)
    dash, ctrl, match = resolve_paths(db_path, controller_db_path or db_path)
    repo = DashboardRepository(dash)
    view = DashboardProjection(repo, controller_db_path=ctrl)
    state = view.build(run_id) if run_id else view.build_live()
    snap = repo.snapshot(state.run.run_id) if state.run.run_id else None
    beat = repo.controller_heartbeat(state.run.run_id) if state.run.run_id else None
    truth = build_truth(
        repo,
        state_run_id=state.run.run_id,
        timeline_id=state.run.timeline_id,
        snapshot_at=str(snap["updated_at"]) if snap and snap.get("updated_at") else None,
        heartbeat_at=str(beat["updated_at"]) if beat and beat.get("updated_at") else None,
        controller_db_path=ctrl,
        data_health=state.data_health,
        projection_row_counts={
            "actions": len(state.actions),
            "alerts": len(state.alerts),
            "failures": len(state.watchdog.recent_failures),
            "planner_decisions": 1 if state.planner.decision_id else 0,
            "saves": 1 if state.lifecycle.last_verified_save else 0,
        },
        websocket_status="N/A",
    )
    health_status = truth.data_health.status
    report: dict[str, object] = {
        "ok": bool(match) and health_status not in _FAIL_STATUSES,
        "truth": truth.model_dump(mode="json"),
        "projection": {
            "run_id": state.run.run_id,
            "timeline_id": state.run.timeline_id,
            "badge": state.run.badge,
            "action_count": len(state.actions),
            "alert_count": len(state.alerts),
            "failure_count": state.watchdog.failure_count,
            "data_health": state.data_health.model_dump(mode="json"),
            "controller_loop_ms_latest": state.metrics.controller_loop_ms_latest,
            "intelligence_refresh_ms_latest": state.metrics.intelligence_refresh_ms_latest,
        },
    }
    exit_code = 0 if report["ok"] else 2
    return exit_code, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rimplayer.dashboard.check",
        description="Compare controller SQLite truth to DashboardProjection (read-only).",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Dashboard SQLite path (default: settings.db_path())",
    )
    parser.add_argument(
        "--controller-db",
        type=Path,
        default=None,
        help="Controller SQLite path; mismatch surfaces ERROR / DASHBOARD_DB_MISMATCH",
    )
    parser.add_argument(
        "--run-id",
        "--run",
        dest="run_id",
        default=None,
        help="Specific run id (default: latest). --run is an alias.",
    )
    ns = parser.parse_args(argv)
    if ns.db is None:
        from rimplayer.config import get_settings

        db_path = get_settings().db_path()
    else:
        db_path = ns.db
    controller = ns.controller_db if ns.controller_db is not None else db_path
    code, report = run_dashboard_check(db_path, controller_db_path=controller, run_id=ns.run_id)
    truth = report["truth"]
    assert isinstance(truth, dict)
    print(f"db_path={truth.get('db_path')}")
    print(f"controller_db_path={truth.get('controller_db_path')}")
    print(f"db_paths_match={truth.get('db_paths_match')}")
    print(f"db_reachable={truth.get('db_reachable')}")
    print(f"run_id={truth.get('run_id')}")
    print(f"snapshot_age_seconds={truth.get('snapshot_age_seconds')}")
    print(f"websocket_status={truth.get('websocket_status')}")
    print(f"data_health={truth.get('data_health')}")
    mismatches = truth.get("mismatches") or []
    if mismatches:
        print("MISMATCHES:")
        for item in mismatches:
            print(f"  - {item}")
    errors = truth.get("projection_errors") or []
    if errors:
        print("PROJECTION_ERRORS:")
        for item in errors:
            print(f"  - {item}")
    if not truth.get("db_paths_match"):
        print("ERROR / DASHBOARD_DB_MISMATCH")
    print(json.dumps(report, indent=2, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
