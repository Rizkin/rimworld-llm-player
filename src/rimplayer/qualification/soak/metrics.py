"""Resource / growth snapshots for soak metrics (I033–I039)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def controller_rss_mb() -> float | None:
    try:
        import psutil  # type: ignore[import-untyped]

        return round(float(psutil.Process().memory_info().rss) / (1024 * 1024), 1)
    except Exception:  # noqa: BLE001
        return None


def path_size_bytes(path: Path | None) -> int | None:
    if path is None:
        return None
    p = Path(path)
    if not p.exists():
        return None
    if p.is_file():
        return int(p.stat().st_size)
    total = 0
    for child in p.rglob("*"):
        if child.is_file():
            total += int(child.stat().st_size)
    return total


def growth_snapshot(
    *,
    db_path: Path | None = None,
    log_path: Path | None = None,
    dashboard_rss_mb: float | None = None,
    get_count: int | None = None,
    mutation_count: int | None = None,
    wall_seconds: float | None = None,
    failure_count: int | None = None,
) -> dict[str, Any]:
    """I033–I039 aggregate resource row."""
    wall = float(wall_seconds or 0.0)
    gets = int(get_count or 0)
    muts = int(mutation_count or 0)
    per_min = (wall / 60.0) if wall > 0 else None
    return {
        "wall_clock_s": round(wall, 3) if wall_seconds is not None else None,
        "controller_rss_mb": controller_rss_mb(),
        "dashboard_rss_mb": dashboard_rss_mb,
        "sqlite_bytes": path_size_bytes(db_path),
        "log_bytes": path_size_bytes(log_path),
        "get_count": gets if get_count is not None else None,
        "mutation_count": muts if mutation_count is not None else None,
        "get_per_minute": round(gets / per_min, 2) if per_min else None,
        "mutation_per_minute": round(muts / per_min, 2) if per_min else None,
        "failure_count": failure_count,
    }
