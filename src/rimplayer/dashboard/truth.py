"""Dashboard SQLite truth vs projection. Read-only; no RIMAPI."""

from __future__ import annotations

from pathlib import Path

from rimplayer.dashboard.models import DashboardTruth, DataHealthView, ProjectionErrorView
from rimplayer.dashboard.repository import DashboardRepository


def resolve_paths(
    dashboard_db: Path,
    controller_db: Path | None = None,
) -> tuple[Path, Path | None, bool]:
    dash = dashboard_db.resolve()
    ctrl = controller_db.resolve() if controller_db is not None else None
    match = True if ctrl is None else dash == ctrl
    return dash, ctrl, match


def _data_health(
    repository: DashboardRepository,
    *,
    controller_db_path: Path | None = None,
    corrupt_snapshot: bool = False,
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
                status="DB_MISMATCH",
                message=(
                    f"dashboard db {repository.path.resolve()} != "
                    f"controller db {controller_db_path.resolve() if controller_db_path else None}"
                ),
            )
        )
        return DataHealthView(
            status="DB_MISMATCH",
            section_status=section_status,
            projection_errors=errors,
            note="ERROR / DB_MISMATCH: dashboard is not reading the controller SQLite file.",
        )
    if corrupt_snapshot:
        errors.append(
            ProjectionErrorView(
                section="snapshot",
                status="CORRUPT_ROW",
                message="dashboard_snapshots.payload_json is not valid JSON",
            )
        )
    status = repository.health.data_health_status()
    if corrupt_snapshot and status == "OK":
        status = "DEGRADED"
    note = None
    if status == "DATA_ERROR":
        note = "DATA_ERROR: one or more required ledger queries failed."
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
) -> DashboardTruth:
    del projection  # reserved for future direct state diff
    dash, ctrl, match = resolve_paths(repository.path, controller_db_path)
    health = data_health or _data_health(repository, controller_db_path=controller_db_path)
    run_id = state_run_id or repository.latest_run_id()
    row_counts = repository.row_counts(run_id=run_id)
    proj_counts = projection_row_counts or {}
    mismatches: list[str] = []
    if not match:
        mismatches.append(
            f"DB_MISMATCH dashboard={dash} controller={ctrl}"
        )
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
        row_counts=row_counts,
        projection_row_counts=proj_counts,
        mismatches=mismatches,
        projection_errors=health.projection_errors,
        data_health=health,
    )
