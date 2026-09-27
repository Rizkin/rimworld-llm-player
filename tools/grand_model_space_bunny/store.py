"""SQLite checkpoint store for resumable Space Bunny benchmark (NOT_PRODUCT)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  case_id TEXT NOT NULL,
  input_hash TEXT NOT NULL,
  requested_model TEXT NOT NULL,
  logical_id TEXT NOT NULL,
  status TEXT NOT NULL,
  paid INTEGER NOT NULL DEFAULT 0,
  phase TEXT NOT NULL DEFAULT 'full',
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (case_id, input_hash, requested_model)
);
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


class BenchmarkStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(path))
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    def set_meta(self, key: str, value: Any) -> None:
        self.con.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )
        self.con.commit()

    def get_meta(self, key: str) -> Any | None:
        row = self.con.execute(
            "SELECT value FROM meta WHERE key=?", (key,)
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["value"])

    def get_success(
        self, case_id: str, input_hash: str, requested_model: str
    ) -> dict[str, Any] | None:
        row = self.con.execute(
            "SELECT result_json, status, paid FROM calls "
            "WHERE case_id=? AND input_hash=? AND requested_model=?",
            (case_id, input_hash, requested_model),
        ).fetchone()
        if row is None:
            return None
        if row["status"] != "success":
            return None
        return json.loads(row["result_json"])

    def count_paid_success(
        self, case_id: str, input_hash: str, requested_model: str
    ) -> int:
        row = self.con.execute(
            "SELECT COUNT(*) AS n FROM calls "
            "WHERE case_id=? AND input_hash=? AND requested_model=? "
            "AND status='success' AND paid=1",
            (case_id, input_hash, requested_model),
        ).fetchone()
        return int(row["n"])

    def checkpoint(
        self,
        *,
        case_id: str,
        input_hash: str,
        requested_model: str,
        logical_id: str,
        status: str,
        paid: bool,
        phase: str,
        result: dict[str, Any],
        created_at: str,
    ) -> None:
        existing = self.count_paid_success(case_id, input_hash, requested_model)
        if status == "success" and paid and existing >= 1:
            # Resume path should have skipped; treat as duplicate guard.
            result = {
                **result,
                "duplicate_paid_guard": True,
                "prior_paid_success_count": existing,
            }
            status = "duplicate_blocked"
            paid = False
        self.con.execute(
            "INSERT INTO calls(case_id, input_hash, requested_model, logical_id, "
            "status, paid, phase, result_json, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(case_id, input_hash, requested_model) DO UPDATE SET "
            "status=excluded.status, paid=excluded.paid, phase=excluded.phase, "
            "result_json=excluded.result_json, updated_at=excluded.updated_at, "
            "logical_id=excluded.logical_id",
            (
                case_id,
                input_hash,
                requested_model,
                logical_id,
                status,
                1 if paid else 0,
                phase,
                json.dumps(result),
                created_at,
                created_at,
            ),
        )
        self.con.commit()

    def all_results(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            "SELECT result_json FROM calls ORDER BY case_id"
        ).fetchall()
        return [json.loads(r["result_json"]) for r in rows]

    def success_count(self) -> int:
        row = self.con.execute(
            "SELECT COUNT(*) AS n FROM calls WHERE status='success'"
        ).fetchone()
        return int(row["n"])

    def duplicate_paid_success_calls(self) -> int:
        """Count case keys that somehow have >1 paid success rows (should be 0)."""
        # Primary key prevents duplicates; also scan result flags.
        n = 0
        for row in self.con.execute("SELECT result_json FROM calls"):
            data = json.loads(row["result_json"])
            if data.get("duplicate_paid_guard"):
                n += 1
        return n
