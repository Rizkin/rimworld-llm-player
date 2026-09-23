"""Read-only SQLite access for the dashboard. No gameplay writes."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

SectionStatus = Literal["OK", "NO_DATA", "QUERY_FAILED", "DB_MISSING", "DB_UNREACHABLE"]


@dataclass
class QuerySection:
    """One repository section outcome. Empty rows alone are not a failure."""

    name: str
    status: SectionStatus
    rows: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


@dataclass
class RepositoryHealth:
    db_path: Path
    db_reachable: bool
    sections: dict[str, QuerySection] = field(default_factory=dict)

    @property
    def projection_errors(self) -> list[dict[str, str]]:
        errors: list[dict[str, str]] = []
        for section in self.sections.values():
            if section.status in {"QUERY_FAILED", "DB_UNREACHABLE", "DB_MISSING"}:
                errors.append(
                    {
                        "section": section.name,
                        "status": section.status,
                        "message": section.error or section.status,
                    }
                )
        return errors

    def data_health_status(self) -> Literal["OK", "NO_DATA", "DEGRADED", "DATA_ERROR"]:
        if any(s.status == "DB_UNREACHABLE" for s in self.sections.values()):
            return "DATA_ERROR"
        if any(s.status == "DB_MISSING" for s in self.sections.values()):
            return "NO_DATA"
        failed = [s for s in self.sections.values() if s.status == "QUERY_FAILED"]
        if failed:
            # Any failed optional section is DEGRADED; core runs failure is DATA_ERROR.
            core = {"runs", "list_runs", "run", "latest_run_id"}
            if any(s.name in core for s in failed):
                return "DATA_ERROR"
            return "DEGRADED"
        if not self.db_reachable:
            return "NO_DATA"
        if not self.sections:
            return "NO_DATA"
        if all(s.status == "NO_DATA" for s in self.sections.values()):
            return "NO_DATA"
        return "OK"


def _connect(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


class DashboardRepository:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.health = RepositoryHealth(db_path=path.resolve(), db_reachable=path.exists())

    def clear_health(self) -> None:
        self.health = RepositoryHealth(db_path=self.path.resolve(), db_reachable=self.path.exists())

    def _record(self, section: QuerySection) -> list[dict[str, Any]]:
        self.health.sections[section.name] = section
        if section.status == "DB_UNREACHABLE":
            self.health.db_reachable = False
        return section.rows

    def _query(self, name: str, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        if not self.path.exists():
            return self._record(
                QuerySection(
                    name=name,
                    status="DB_MISSING",
                    rows=[],
                    error=f"database file missing: {self.path}",
                )
            )
        try:
            conn = _connect(self.path)
        except sqlite3.Error as exc:
            return self._record(
                QuerySection(
                    name=name,
                    status="DB_UNREACHABLE",
                    rows=[],
                    error=str(exc),
                )
            )
        try:
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            return self._record(
                QuerySection(
                    name=name,
                    status="QUERY_FAILED",
                    rows=[],
                    error=str(exc),
                )
            )
        finally:
            conn.close()
        mapped = [dict(row) for row in rows]
        status: SectionStatus = "OK" if mapped else "NO_DATA"
        return self._record(QuerySection(name=name, status=status, rows=mapped))

    def _one(self, name: str, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self._query(name, sql, params)
        return rows[0] if rows else None

    def _count(self, name: str, table: str, *, run_id: str | None = None) -> int:
        if run_id is None:
            rows = self._query(f"count_{name}", f"SELECT COUNT(*) AS n FROM {table}")
        else:
            rows = self._query(
                f"count_{name}",
                f"SELECT COUNT(*) AS n FROM {table} WHERE run_id = ?",
                (run_id,),
            )
        if not rows:
            section = self.health.sections.get(f"count_{name}")
            if section is not None and section.status == "QUERY_FAILED":
                return -1
            return 0
        value = rows[0].get("n")
        return int(value) if isinstance(value, int) else 0

    def row_counts(self, *, run_id: str | None = None) -> dict[str, int]:
        tables = (
            ("runs", "runs"),
            ("timelines", "timelines"),
            ("actions", "actions"),
            ("alerts", "alerts"),
            ("alert_events", "alert_events"),
            ("failures", "failures"),
            ("planner_decisions", "planner_decisions"),
            ("saves", "save_checkpoints"),
            ("grand_strategy_cycles", "grand_strategy_cycles"),
            ("strategic_epochs", "strategic_epochs"),
            ("blocking_dialog_events", "blocking_dialog_events"),
            ("rag_retrievals", "rag_retrievals"),
        )
        counts: dict[str, int] = {}
        for key, table in tables:
            if key == "runs" and run_id is not None:
                counts[key] = 1 if self.run(run_id) is not None else 0
            else:
                counts[key] = self._count(key, table, run_id=None if key == "runs" else run_id)
        return counts

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._query(
            "list_runs",
            """
            SELECT run_id, started_at, ai_mode, outcome, extra_json
            FROM runs
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (limit,),
        )

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self._one("run", "SELECT * FROM runs WHERE run_id = ?", (run_id,))

    def latest_run_id(self) -> str | None:
        row = self._one("latest_run_id", "SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1")
        if row is None:
            return None
        value = row.get("run_id")
        return str(value) if value else None

    def timeline(self, run_id: str) -> dict[str, Any] | None:
        return self._one(
            "timeline",
            """
            SELECT * FROM timelines WHERE run_id = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (run_id,),
        )

    def snapshot(self, run_id: str) -> dict[str, Any] | None:
        return self._one("snapshot", "SELECT * FROM dashboard_snapshots WHERE run_id = ?", (run_id,))

    def controller_heartbeat(self, run_id: str) -> dict[str, Any] | None:
        return self._one(
            "controller_heartbeat",
            "SELECT * FROM controller_heartbeats WHERE run_id = ?",
            (run_id,),
        )

    def actions(self, run_id: str, *, limit: int, offset: int = 0) -> list[dict[str, Any]]:
        return self._query(
            "actions",
            """
            SELECT * FROM actions WHERE run_id = ?
            ORDER BY game_tick DESC, created_at DESC
            LIMIT ? OFFSET ?
            """,
            (run_id, limit, offset),
        )

    def pending(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        return self._query(
            "pending",
            """
            SELECT * FROM pending_actions
            WHERE run_id = ? AND invalidated = 0
            ORDER BY created_game_tick DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def alerts(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        return self._query(
            "alerts",
            """
            SELECT * FROM alerts WHERE run_id = ?
            ORDER BY COALESCE(severity, 0) DESC, first_seen_tick DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def active_alerts(self, *, run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if run_id is None:
            return self._query(
                "active_alerts",
                """
                SELECT * FROM alerts WHERE active = 1
                ORDER BY COALESCE(severity, 0) DESC, first_seen_tick ASC
                LIMIT ?
                """,
                (limit,),
            )
        return self._query(
            "active_alerts",
            """
            SELECT * FROM alerts WHERE run_id = ? AND active = 1
            ORDER BY COALESCE(severity, 0) DESC, first_seen_tick ASC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def alert_by_id(self, alert_instance_id: str) -> dict[str, Any] | None:
        rows = self._query(
            "alert_by_id",
            "SELECT * FROM alerts WHERE alert_id = ? LIMIT 1",
            (alert_instance_id,),
        )
        return rows[0] if rows else None

    def alert_events(self, run_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        return self._query(
            "alert_events",
            """
            SELECT * FROM alert_events WHERE run_id = ?
            ORDER BY game_tick ASC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def planner_decisions(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        return self._query(
            "planner_decisions",
            """
            SELECT * FROM planner_decisions
            WHERE run_id = ? AND invalidated = 0
            ORDER BY game_tick DESC, created_at DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def failures(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        return self._query(
            "failures",
            """
            SELECT * FROM failures WHERE run_id = ?
            ORDER BY game_tick DESC, created_at DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def saves(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        return self._query(
            "saves",
            """
            SELECT * FROM save_checkpoints WHERE run_id = ?
            ORDER BY game_tick DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def latest_grand_cycle(self, run_id: str) -> dict[str, Any] | None:
        return self._one(
            "grand_strategy_cycles",
            """
            SELECT * FROM grand_strategy_cycles
            WHERE run_id = ?
            ORDER BY start_tick DESC
            LIMIT 1
            """,
            (run_id,),
        )

    def latest_epoch(self, run_id: str) -> dict[str, Any] | None:
        return self._one(
            "strategic_epochs",
            """
            SELECT * FROM strategic_epochs
            WHERE run_id = ?
            ORDER BY start_tick DESC
            LIMIT 1
            """,
            (run_id,),
        )

    def metrics(self, run_id: str, *, limit: int) -> list[dict[str, Any]]:
        rows = self._query(
            "metrics",
            """
            SELECT * FROM dashboard_metric_samples WHERE run_id = ?
            ORDER BY game_tick DESC
            LIMIT ?
            """,
            (run_id, limit),
        )
        rows.reverse()
        return rows

    def rag_retrievals(self, run_id: str, *, limit: int = 40) -> list[dict[str, Any]]:
        return self._query(
            "rag_retrievals",
            """
            SELECT * FROM rag_retrievals
            WHERE run_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (run_id, limit),
        )

    def dialog_events(self, run_id: str) -> list[dict[str, Any]]:
        return self._query(
            "blocking_dialog_events",
            """
            SELECT * FROM blocking_dialog_events
            WHERE run_id = ?
            ORDER BY first_seen_tick, created_at
            """,
            (run_id,),
        )

    def dialog_attempts(self, run_id: str) -> list[dict[str, Any]]:
        return self._query(
            "blocking_dialog_attempts",
            """
            SELECT * FROM blocking_dialog_attempts
            WHERE run_id = ?
            ORDER BY created_at
            """,
            (run_id,),
        )

    def dialog_resolutions(self, run_id: str) -> list[dict[str, Any]]:
        return self._query(
            "blocking_dialog_resolutions",
            """
            SELECT * FROM blocking_dialog_resolutions
            WHERE run_id = ?
            ORDER BY created_at
            """,
            (run_id,),
        )

    def dialog_names(self, run_id: str) -> list[dict[str, Any]]:
        return self._query(
            "blocking_dialog_names",
            """
            SELECT * FROM blocking_dialog_names
            WHERE run_id = ?
            ORDER BY created_at
            """,
            (run_id,),
        )
