"""Read-only analysis telemetry writers for overnight closeout.

Append-only JSONL. Never mutates gameplay decisions — instrumentation only.
Missing fields stay null/UNKNOWN. Prefer event boundaries over per-tick spam.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_lock = threading.Lock()


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def _append(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _lock:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


class AnalysisTelemetry:
    """Per-attempt pack under attempt_NN/ plus optional global indexes."""

    def __init__(self, root: Path, *, attempt: int | None = None) -> None:
        self.root = Path(root)
        self.attempt = attempt
        if attempt is not None:
            self.pack = self.root / f"attempt_{attempt:02d}"
        else:
            self.pack = self.root

    def _path(self, name: str) -> Path:
        return self.pack / name

    def decision_lineage(self, **fields: Any) -> None:
        rec = {"utc": _utc(), "attempt": self.attempt, **fields}
        _append(self._path("DECISION_LINEAGE.jsonl"), rec)
        _append(self.root / "DECISION_LINEAGE.jsonl", rec)

    def daily_summary(self, **fields: Any) -> None:
        rec = {"utc": _utc(), "attempt": self.attempt, **fields}
        _append(self._path("DAILY_SUMMARIES.jsonl"), rec)
        _append(self.root / "DAILY_SUMMARIES.jsonl", rec)

    def run_snapshot(self, **fields: Any) -> None:
        rec = {"utc": _utc(), "attempt": self.attempt, **fields}
        _append(self.root / "RUN_STATE_SNAPSHOTS.jsonl", rec)

    def critical_event(self, **fields: Any) -> None:
        rec = {"utc": _utc(), "attempt": self.attempt, **fields}
        _append(self._path("CRITICAL_EVENTS.jsonl"), rec)
        _append(self.root / "CROSS_RUN_EVENT_INDEX.jsonl", {
            "utc": rec["utc"],
            "attempt": self.attempt,
            "run_id": fields.get("run_id"),
            "day": fields.get("day"),
            "tick": fields.get("tick"),
            "type": fields.get("type") or fields.get("event"),
            "severity": fields.get("severity"),
            "primary_id": fields.get("primary_id"),
            "summary": fields.get("summary") or fields.get("outcome"),
            "artifact": str(self._path("CRITICAL_EVENTS.jsonl")),
        })

    def objective_progress(self, **fields: Any) -> None:
        _append(self._path("OBJECTIVE_PROGRESS.jsonl"), {"utc": _utc(), "attempt": self.attempt, **fields})

    def action_outcome(self, **fields: Any) -> None:
        _append(self._path("ACTION_OUTCOMES.jsonl"), {"utc": _utc(), "attempt": self.attempt, **fields})

    def recovery_incident(self, **fields: Any) -> None:
        rec = {"utc": _utc(), "attempt": self.attempt, **fields}
        _append(self._path("RECOVERY_INCIDENTS.jsonl"), rec)
        _append(self.root / "RECOVERY_INCIDENTS.jsonl", rec)

    def colonist_outcome(self, **fields: Any) -> None:
        _append(self._path("COLONIST_OUTCOMES.jsonl"), {"utc": _utc(), "attempt": self.attempt, **fields})

    def write_postmortem(self, payload: dict[str, Any]) -> Path:
        self.pack.mkdir(parents=True, exist_ok=True)
        path = self.pack / "POSTMORTEM.json"
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return path

    def write_run_summary(self, payload: dict[str, Any]) -> Path:
        self.pack.mkdir(parents=True, exist_ok=True)
        path = self.pack / "RUN_SUMMARY.json"
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return path
