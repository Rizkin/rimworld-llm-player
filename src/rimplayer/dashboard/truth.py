"""Dashboard SQLite truth vs projection. Read-only; no RIMAPI."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from rimplayer.dashboard.models import DashboardTruth, DataHealthView, ProjectionErrorView
from rimplayer.dashboard.repository import DashboardRepository

WebsocketStatus = Literal["N/A", "IDLE", "CONNECTED", "UNKNOWN"]


def resolve_paths(
    dashboard_db: Path,
    controller_db: Path | None = None,
) -> tuple[Path, Path | None, bool]:
    dash = dashboard_db.resolve()
    ctrl = controller_db.resolve() if controller_db is not None else None
    match = True if ctrl is None else dash == ctrl
    return dash, ctrl, match


def _age_seconds(value: object, now: datetime) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return max(0.0, (now - parsed).total_seconds())


def _data_health(
    repository: DashboardRepository,
    *,
    controller_db_path: Path | None = None,
    corrupt_snapshot: bool = False,
    corrupt_sections: list[str] | None = None,
) -> DataHealthView:
    errors = [
        ProjectionErrorView(
            section=item["section"],
            status=item["status"],  # type: ignore[arg-type]
            message=item["message"],
        )
        for item in repository.health.projection_errors
    ]
    section_status = {name: str(section.status) for name, section in repository.health.sections.items()}
    _, _, paths_match = resolve_paths(repository.path, controller_db_path)
    if not paths_match:
        errors.append(
            ProjectionErrorView(
                section="db_path",
                status="DASHBOARD_DB_MISMATCH",
                message=(
                    f"dashboard db {repository.path.resolve()} != "
                    f"controller db {controller_db_path.resolve() if controller_db_path else None}"
                ),
            )
        )
        return DataHealthView(
            status="DASHBOARD_DB_MISMATCH",
            section_status=section_status,
            projection_errors=errors,
            note=(
                "ERROR / DASHBOARD_DB_MISMATCH: dashboard is not reading the controller SQLite file."
            ),
        )
    if corrupt_snapshot:
        errors.append(
            ProjectionErrorView(
                section="snapshot",
                status="CORRUPT_ROW",
                message="dashboard_snapshots.payload_json is not valid JSON",
            )
        )
    for section in corrupt_sections or []:
        errors.append(
            ProjectionErrorView(
                section=section,
                status="CORRUPT_ROW",
                message=f"{section} JSON was corrupt; section treated as DATA_ERROR not healthy empty",
            )
        )
        section_status[section] = "CORRUPT_ROW"
    status = repository.health.data_health_status()
    if (corrupt_snapshot or corrupt_sections) and status in {"OK", "NO_DATA"}:
        # Corrupt required/optional JSON must not look like a healthy empty panel.
        status = "DATA_ERROR" if corrupt_snapshot else "DEGRADED"
    note = None
    if status == "DATA_ERROR":
        note = "DATA_ERROR: one or more required ledger queries failed or JSON was corrupt."
    elif status == "DEGRADED":
        note = "DEGRADED: optional ledger queries failed; do not treat empty panels as healthy."
    elif status == "NO_DATA":
        note = "NO_DATA: ledger has no rows for this query (not a query failure)."
    return DataHealthView(
        status=status,
        section_status=section_status,
        projection_errors=errors,
        note=note,
    )


def build_truth(
    repository: DashboardRepository,
    *,
    state_run_id: str | None = None,
    timeline_id: str | None = None,
    snapshot_at: str | None = None,
    heartbeat_at: str | None = None,
    projection: object | None = None,
    controller_db_path: Path | None = None,
    data_health: DataHealthView | None = None,
    projection_row_counts: dict[str, int] | None = None,
    websocket_status: WebsocketStatus = "N/A",
    corrupt_sections: list[str] | None = None,
) -> DashboardTruth:
    del projection  # reserved for future direct state diff
    dash, ctrl, match = resolve_paths(repository.path, controller_db_path)
    health = data_health or _data_health(
        repository,
        controller_db_path=controller_db_path,
        corrupt_sections=corrupt_sections,
    )
    run_id = state_run_id or repository.latest_run_id()
    row_counts = repository.row_counts(run_id=run_id)
    proj_counts = projection_row_counts or {}
    now = datetime.now(UTC)
    snap_age = _age_seconds(snapshot_at, now)
    beat_age = _age_seconds(heartbeat_at, now)
    mismatches: list[str] = []
    if not match:
        mismatches.append(f"DASHBOARD_DB_MISMATCH dashboard={dash} controller={ctrl}")
    for key, sql_n in row_counts.items():
        if key not in proj_counts:
            continue
        # Projection lists are capped; only flag when SQL is zero but projection has rows,
        # or SQL has rows and projection is empty with a QUERY_FAILED on that section.
        proj_n = proj_counts[key]
        section = repository.health.sections.get(key)
        if section is not None and section.status == "QUERY_FAILED" and proj_n == 0 and sql_n > 0:
            mismatches.append(f"{key}: sql={sql_n} projection=0 (QUERY_FAILED)")
        elif sql_n == 0 and proj_n > 0:
            mismatches.append(f"{key}: sql=0 projection={proj_n}")
    return DashboardTruth(
        db_path=str(dash),
        controller_db_path=str(ctrl) if ctrl is not None else None,
        db_paths_match=match,
        db_reachable=repository.health.db_reachable and dash.exists(),
        run_id=run_id,
        timeline_id=timeline_id,
        latest_snapshot_at=snapshot_at,
        controller_heartbeat_at=heartbeat_at,
        snapshot_age_seconds=snap_age,
        heartbeat_age_seconds=beat_age,
        counts=dict(row_counts),
        row_counts=row_counts,
        projection_row_counts=proj_counts,
        mismatches=mismatches,
        projection_errors=health.projection_errors,
        data_health=health,
        websocket_status=websocket_status,
    )
