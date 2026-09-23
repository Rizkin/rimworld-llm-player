"""Intelligence-local SQLite store (WAVE 2 / P50-01 Track C).

READ-ONLY vs RIMAPI: this module only writes local SQLite summaries.
Never imports ActionExecutor / Transport. Never dumps full cell grids.

Schema v2 additive columns: intelligence_snapshot_id, refresh_reason, provenance,
invalidated. Map analysis keyed by fingerprint. Rollback invalidation hook.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.intelligence.diagnostics import (
    INTEL_PERSIST_FAILED,
    INTEL_ROLLBACK_INVALIDATED,
    INTEL_STORE_OPEN_FAILED,
)
from rimplayer.intelligence.models.persistence import (
    DossierMeta,
    IntelligenceDelta,
    IntelligenceDeltaBatch,
)

SCHEMA_VERSION = 2

_TABLES_WITH_META = (
    "intelligence_snapshots",
    "pawn_dossiers",
    "capability_snapshots",
    "strategic_deltas",
    "strategic_synthesis",
    "map_candidate_regions",
    "world_dossiers",
    "quest_evaluations",
    "construction_projects",
    "pawn_development_plans",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intelligence_snapshots (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    map_fingerprint TEXT,
    domain TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pawn_dossiers (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    pawn_id INTEGER NOT NULL,
    map_fingerprint TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS capability_snapshots (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    map_fingerprint TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS strategic_deltas (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    delta_kind TEXT NOT NULL,
    domain TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS strategic_synthesis (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    map_fingerprint TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS map_candidate_regions (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    map_fingerprint TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0,
    UNIQUE(map_fingerprint, candidate_id)
);

CREATE TABLE IF NOT EXISTS world_dossiers (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS quest_evaluations (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    quest_id TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS construction_projects (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    project_id TEXT,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pawn_development_plans (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    version TEXT NOT NULL,
    pawn_id INTEGER,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    intelligence_snapshot_id TEXT,
    refresh_reason TEXT,
    provenance TEXT,
    invalidated INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_intel_snap_tick
    ON intelligence_snapshots(game_tick);
CREATE INDEX IF NOT EXISTS idx_pawn_dossiers_pawn
    ON pawn_dossiers(pawn_id, game_tick);
CREATE INDEX IF NOT EXISTS idx_deltas_tick
    ON strategic_deltas(game_tick);
CREATE INDEX IF NOT EXISTS idx_map_candidates_fp
    ON map_candidate_regions(map_fingerprint);
"""

_V2_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_intel_snap_id
    ON intelligence_snapshots(intelligence_snapshot_id);
"""

_V2_COLUMNS: tuple[tuple[str, str], ...] = (
    ("intelligence_snapshot_id", "TEXT"),
    ("refresh_reason", "TEXT"),
    ("provenance", "TEXT"),
    ("invalidated", "INTEGER NOT NULL DEFAULT 0"),
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return str(uuid.uuid4())


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, default=str)


def _strip_cell_grids(payload: dict[str, Any]) -> dict[str, Any]:
    """Refuse to persist full cell dumps / huge grids (J306)."""
    banned = {
        "cells",
        "grid",
        "walkable_grid",
        "fertility_grid",
        "terrain_grid",
        "cell_list",
        "raw_grid",
    }
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if key in banned:
            continue
        if isinstance(value, dict):
            out[key] = _strip_cell_grids(value)
        elif isinstance(value, list) and key.endswith("_cells"):
            out[key] = {"omitted": True, "reason": "cell_dump_forbidden", "count": len(value)}
        else:
            out[key] = value
    return out


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row[1]) for row in rows}


class IntelligenceStore:
    """Local SQLite persistence for intelligence summaries."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        try:
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._init()
        except sqlite3.Error as exc:
            raise RuntimeError(f"{INTEL_STORE_OPEN_FAILED}: {exc}") from exc

    def _init(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._migrate_to_v2()
            self._conn.executescript(_V2_INDEXES)
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.commit()

    def _migrate_to_v2(self) -> None:
        """Additive ALTER TABLE for existing intelligence.db (schema v1 → v2)."""
        for table in _TABLES_WITH_META:
            existing = _table_columns(self._conn, table)
            if not existing:
                continue
            for col, decl in _V2_COLUMNS:
                if col in existing:
                    continue
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def schema_version(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", ("schema_version",)
            ).fetchone()
        return int(row["value"]) if row else 0

    def _meta_extras(self, meta: DossierMeta) -> dict[str, Any]:
        snap_id = meta.intelligence_snapshot_id or _new_id()
        prov = meta.provenance.value if hasattr(meta.provenance, "value") else str(meta.provenance)
        return {
            "intelligence_snapshot_id": snap_id,
            "refresh_reason": meta.refresh_reason,
            "provenance": prov,
            "invalidated": 0,
        }

    def _insert(
        self,
        table: str,
        *,
        meta: DossierMeta,
        summary: dict[str, Any],
        extra: dict[str, Any] | None = None,
    ) -> str:
        row_id = _new_id()
        clean = _strip_cell_grids(summary)
        columns: dict[str, Any] = {
            "id": row_id,
            "run_id": meta.run_id,
            "timeline_id": meta.timeline_id,
            "game_tick": meta.game_tick,
            "version": meta.version,
            "summary_json": _json_dumps(clean),
            "created_at": _now(),
        }
        columns.update(self._meta_extras(meta))
        # Keep caller's snapshot id sticky for multi-row bundles.
        if meta.intelligence_snapshot_id:
            columns["intelligence_snapshot_id"] = meta.intelligence_snapshot_id
        if extra:
            columns.update(extra)
        col_sql = ", ".join(columns.keys())
        placeholders = ", ".join("?" for _ in columns)
        try:
            with self._lock:
                self._conn.execute(
                    f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
                    list(columns.values()),
                )
                self._conn.commit()
        except sqlite3.Error as exc:
            raise RuntimeError(f"{INTEL_PERSIST_FAILED}:{table}: {exc}") from exc
        return row_id

    def new_snapshot_id(self) -> str:
        return _new_id()

    def persist_snapshot(
        self,
        *,
        meta: DossierMeta,
        domain: str,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "intelligence_snapshots",
            meta=meta,
            summary=summary,
            extra={"domain": domain, "map_fingerprint": meta.map_fingerprint},
        )

    def persist_pawn_dossier(
        self,
        *,
        meta: DossierMeta,
        pawn_id: int,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "pawn_dossiers",
            meta=meta,
            summary=summary,
            extra={
                "pawn_id": int(pawn_id),
                "map_fingerprint": meta.map_fingerprint,
            },
        )

    def persist_capability_snapshot(
        self,
        *,
        meta: DossierMeta,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "capability_snapshots",
            meta=meta,
            summary=summary,
            extra={"map_fingerprint": meta.map_fingerprint},
        )

    def persist_delta(
        self,
        *,
        meta: DossierMeta,
        delta: IntelligenceDelta,
    ) -> str:
        return self._insert(
            "strategic_deltas",
            meta=meta,
            summary=delta.model_dump(mode="json"),
            extra={"delta_kind": delta.kind.value, "domain": delta.domain.value},
        )

    def persist_delta_batch(self, batch: IntelligenceDeltaBatch) -> list[str]:
        return [
            self.persist_delta(meta=batch.meta, delta=delta) for delta in batch.deltas
        ]

    def persist_synthesis(
        self,
        *,
        meta: DossierMeta,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "strategic_synthesis",
            meta=meta,
            summary=summary,
            extra={"map_fingerprint": meta.map_fingerprint},
        )

    def persist_map_candidates(
        self,
        *,
        meta: DossierMeta,
        candidates: list[dict[str, Any]],
    ) -> list[str]:
        """Persist planner-safe candidate summaries keyed by map fingerprint."""
        if not meta.map_fingerprint:
            raise ValueError(f"{INTEL_PERSIST_FAILED}:map_fingerprint_required")
        ids: list[str] = []
        extras = self._meta_extras(meta)
        for cand in candidates:
            candidate_id = str(cand.get("candidate_id") or "")
            if not candidate_id:
                continue
            clean = _strip_cell_grids(dict(cand))
            row_id = _new_id()
            try:
                with self._lock:
                    self._conn.execute(
                        """
                        INSERT INTO map_candidate_regions(
                            id, run_id, timeline_id, game_tick, version,
                            map_fingerprint, candidate_id, summary_json, created_at,
                            intelligence_snapshot_id, refresh_reason, provenance, invalidated
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(map_fingerprint, candidate_id) DO UPDATE SET
                            run_id=excluded.run_id,
                            timeline_id=excluded.timeline_id,
                            game_tick=excluded.game_tick,
                            version=excluded.version,
                            summary_json=excluded.summary_json,
                            created_at=excluded.created_at,
                            intelligence_snapshot_id=excluded.intelligence_snapshot_id,
                            refresh_reason=excluded.refresh_reason,
                            provenance=excluded.provenance,
                            invalidated=0
                        """,
                        (
                            row_id,
                            meta.run_id,
                            meta.timeline_id,
                            meta.game_tick,
                            meta.version,
                            meta.map_fingerprint,
                            candidate_id,
                            _json_dumps(clean),
                            _now(),
                            extras["intelligence_snapshot_id"],
                            extras["refresh_reason"],
                            extras["provenance"],
                            0,
                        ),
                    )
                    self._conn.commit()
            except sqlite3.Error as exc:
                raise RuntimeError(
                    f"{INTEL_PERSIST_FAILED}:map_candidate_regions: {exc}"
                ) from exc
            ids.append(row_id)
        return ids

    def persist_world_dossier(
        self,
        *,
        meta: DossierMeta,
        summary: dict[str, Any],
    ) -> str:
        return self._insert("world_dossiers", meta=meta, summary=summary)

    def persist_quest_evaluation(
        self,
        *,
        meta: DossierMeta,
        quest_id: str | None,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "quest_evaluations",
            meta=meta,
            summary=summary,
            extra={"quest_id": quest_id},
        )

    def persist_construction_project(
        self,
        *,
        meta: DossierMeta,
        project_id: str | None,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "construction_projects",
            meta=meta,
            summary=summary,
            extra={"project_id": project_id},
        )

    def persist_pawn_development_plan(
        self,
        *,
        meta: DossierMeta,
        pawn_id: int | None,
        summary: dict[str, Any],
    ) -> str:
        return self._insert(
            "pawn_development_plans",
            meta=meta,
            summary=summary,
            extra={"pawn_id": pawn_id},
        )

    def invalidate_after_tick(
        self,
        *,
        timeline_id: str,
        after_tick: int,
    ) -> int:
        """Rollback hook: mark rows on timeline with game_tick > after_tick invalidated."""
        total = 0
        with self._lock:
            for table in _TABLES_WITH_META:
                cur = self._conn.execute(
                    f"""
                    UPDATE {table}
                    SET invalidated = 1
                    WHERE timeline_id = ?
                      AND game_tick > ?
                      AND COALESCE(invalidated, 0) = 0
                    """,
                    (timeline_id, int(after_tick)),
                )
                total += int(cur.rowcount or 0)
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                (
                    f"rollback:{timeline_id}",
                    _json_dumps(
                        {
                            "after_tick": after_tick,
                            "code": INTEL_ROLLBACK_INVALIDATED,
                            "rows": total,
                            "at": _now(),
                        }
                    ),
                ),
            )
            self._conn.commit()
        return total

    def latest_snapshot(self, domain: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT summary_json, game_tick, map_fingerprint, run_id, timeline_id,
                       version, intelligence_snapshot_id, refresh_reason, provenance
                FROM intelligence_snapshots
                WHERE domain = ? AND COALESCE(invalidated, 0) = 0
                ORDER BY game_tick DESC, created_at DESC
                LIMIT 1
                """,
                (domain,),
            ).fetchone()
        if row is None:
            return None
        return {
            "summary": json.loads(row["summary_json"]),
            "game_tick": int(row["game_tick"]),
            "map_fingerprint": row["map_fingerprint"],
            "run_id": row["run_id"],
            "timeline_id": row["timeline_id"],
            "version": row["version"],
            "intelligence_snapshot_id": row["intelligence_snapshot_id"],
            "refresh_reason": row["refresh_reason"],
            "provenance": row["provenance"],
        }

    def latest_wealth(self) -> float | None:
        """Previous wealth for EconomyDossier.delta (Agent G hook)."""
        snap = self.latest_snapshot("ECONOMY")
        if not snap:
            return None
        summary = snap["summary"]
        wealth = summary.get("wealth") if isinstance(summary, dict) else None
        if isinstance(wealth, dict):
            current = wealth.get("current")
            if isinstance(current, dict) and current.get("value") is not None:
                return float(current["value"])
            if current is not None and not isinstance(current, dict):
                return float(current)
        if isinstance(summary, dict) and summary.get("wealth_current") is not None:
            return float(summary["wealth_current"])
        return None

    def map_candidates_for_fingerprint(self, fingerprint: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT candidate_id, summary_json, game_tick, intelligence_snapshot_id
                FROM map_candidate_regions
                WHERE map_fingerprint = ? AND COALESCE(invalidated, 0) = 0
                ORDER BY candidate_id
                """,
                (fingerprint,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["summary_json"])
            payload.setdefault("candidate_id", row["candidate_id"])
            payload["game_tick"] = int(row["game_tick"])
            payload["intelligence_snapshot_id"] = row["intelligence_snapshot_id"]
            out.append(payload)
        return out

    def recent_deltas(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT summary_json, game_tick, delta_kind, domain
                FROM strategic_deltas
                WHERE COALESCE(invalidated, 0) = 0
                ORDER BY game_tick DESC, created_at DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [json.loads(row["summary_json"]) for row in rows]

    def deltas_since(
        self,
        *,
        since_tick: int,
        run_id: str | None = None,
        timeline_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Deltas with game_tick > since_tick (since last epoch/cycle)."""
        sql = """
            SELECT summary_json, game_tick, delta_kind, domain, intelligence_snapshot_id
            FROM strategic_deltas
            WHERE COALESCE(invalidated, 0) = 0 AND game_tick > ?
        """
        params: list[Any] = [int(since_tick)]
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        if timeline_id:
            sql += " AND timeline_id = ?"
            params.append(timeline_id)
        sql += " ORDER BY game_tick ASC, created_at ASC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["summary_json"])
            payload["game_tick"] = int(row["game_tick"])
            payload["delta_kind"] = row["delta_kind"]
            payload["domain"] = row["domain"]
            payload["intelligence_snapshot_id"] = row["intelligence_snapshot_id"]
            out.append(payload)
        return out

    def latest_domain_snapshots(
        self,
        *,
        run_id: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Latest intelligence_snapshots row per domain (dashboard / freshness)."""
        sql = """
            SELECT domain, summary_json, game_tick, map_fingerprint, created_at, run_id,
                   intelligence_snapshot_id, refresh_reason, provenance
            FROM intelligence_snapshots
            WHERE COALESCE(invalidated, 0) = 0
        """
        params: list[Any] = []
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        sql += " ORDER BY game_tick DESC, created_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            domain = str(row["domain"])
            if domain in out:
                continue
            out[domain] = {
                "summary": json.loads(row["summary_json"]),
                "game_tick": int(row["game_tick"]),
                "map_fingerprint": row["map_fingerprint"],
                "created_at": row["created_at"],
                "run_id": row["run_id"],
                "intelligence_snapshot_id": row["intelligence_snapshot_id"],
                "refresh_reason": row["refresh_reason"],
                "provenance": row["provenance"],
            }
        return out

    def latest_table_row(
        self,
        table: str,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Latest summary row from an allowlisted table."""
        allowed = {
            "capability_snapshots",
            "strategic_synthesis",
            "world_dossiers",
        }
        if table not in allowed:
            raise ValueError(f"unknown table: {table}")
        sql = f"""
            SELECT summary_json, game_tick, created_at, run_id, version,
                   intelligence_snapshot_id, refresh_reason, provenance
            FROM {table}
            WHERE COALESCE(invalidated, 0) = 0
        """
        params: list[Any] = []
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        sql += " ORDER BY game_tick DESC, created_at DESC LIMIT 1"
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        if row is None:
            return None
        return {
            "summary": json.loads(row["summary_json"]),
            "game_tick": int(row["game_tick"]),
            "created_at": row["created_at"],
            "run_id": row["run_id"],
            "version": row["version"],
            "intelligence_snapshot_id": row["intelligence_snapshot_id"],
            "refresh_reason": row["refresh_reason"],
            "provenance": row["provenance"],
        }

    def latest_table_rows(
        self,
        table: str,
        *,
        run_id: str | None = None,
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        """Latest N summaries from an allowlisted multi-row table."""
        allowed = {
            "construction_projects",
            "pawn_development_plans",
            "quest_evaluations",
            "pawn_dossiers",
            "map_candidate_regions",
        }
        if table not in allowed:
            raise ValueError(f"unknown table: {table}")
        sql = f"""
            SELECT summary_json, game_tick, created_at, run_id, intelligence_snapshot_id
            FROM {table}
            WHERE COALESCE(invalidated, 0) = 0
        """
        params: list[Any] = []
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        sql += " ORDER BY game_tick DESC, created_at DESC LIMIT ?"
        params.append(max(1, min(limit, 200)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "summary": json.loads(row["summary_json"]),
                "game_tick": int(row["game_tick"]),
                "created_at": row["created_at"],
                "run_id": row["run_id"],
                "intelligence_snapshot_id": row["intelligence_snapshot_id"],
            }
            for row in rows
        ]

    def count_rows(self, table: str, *, include_invalidated: bool = False) -> int:
        allowed = {
            "intelligence_snapshots",
            "pawn_dossiers",
            "capability_snapshots",
            "strategic_deltas",
            "strategic_synthesis",
            "map_candidate_regions",
            "world_dossiers",
            "quest_evaluations",
            "construction_projects",
            "pawn_development_plans",
        }
        if table not in allowed:
            raise ValueError(f"unknown table: {table}")
        where = "" if include_invalidated else " WHERE COALESCE(invalidated, 0) = 0"
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}{where}"
            ).fetchone()
        return int(row["n"])
