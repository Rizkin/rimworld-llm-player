"""Soak artifact layout under ``artifacts/soak50/<timestamp>/`` (I008, I015–I040)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.qualification.soak.constants import (
    ARTIFACT_ROOT_NAME,
    CHECKPOINT_DAYS,
    CHECKPOINTS_DIRNAME,
    CONTROLLER_HEALTH_FILENAME,
    CRASH_ARTIFACT_FILENAME,
    DASHBOARD_HEALTH_FILENAME,
    FAILURES_FILENAME,
    FINAL_STATE_FILENAME,
    IN_FLIGHT_FILENAME,
    MANIFEST_FILENAME,
    METRICS_FILENAME,
    PROGRESS_FILENAME,
    REPORT_FILENAME,
)
from rimplayer.qualification.soak.elapsed import checkpoint_day_reached, elapsed_days


def _utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _json_dump(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def progress_row(
    *,
    wall_time: str | None = None,
    run_id: str | None = None,
    timeline_id: str | None = None,
    elapsed_days_value: float = 0.0,
    tick: int = 0,
    population: int = 0,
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
    failure_count: int = 0,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One progress.jsonl row (I016)."""
    row: dict[str, Any] = {
        "wall_time": wall_time or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_id": run_id,
        "timeline_id": timeline_id,
        "elapsed_days": round(float(elapsed_days_value), 4),
        "tick": int(tick),
        "population": int(population),
        "food_days": food_days,
        "threat": threat,
        "power": power,
        "temperature_danger": temperature_danger,
        "alerts": alerts,
        "grand": grand,
        "commander": commander,
        "needle": needle,
        "rag_mode": rag_mode,
        "dashboard_health": dashboard_health,
        "save_status": save_status,
        "failure_count": int(failure_count),
    }
    if extra:
        row.update(extra)
    return row


@dataclass
class SoakArtifactDir:
    """Timestamped soak run directory. Never overwrites prior checkpoint files (I020)."""

    root: Path
    started_at: float = field(default_factory=time.time)
    _fired_checkpoints: set[int] = field(default_factory=set)

    @classmethod
    def create(cls, artifacts_dir: Path, *, stamp: str | None = None) -> SoakArtifactDir:
        stamp = stamp or _utc_stamp()
        root = Path(artifacts_dir) / ARTIFACT_ROOT_NAME / stamp
        root.mkdir(parents=True, exist_ok=True)
        (root / CHECKPOINTS_DIRNAME).mkdir(exist_ok=True)
        return cls(root=root)

    @property
    def progress_path(self) -> Path:
        return self.root / PROGRESS_FILENAME

    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_FILENAME

    @property
    def in_flight_path(self) -> Path:
        return self.root / IN_FLIGHT_FILENAME

    @property
    def checkpoints_dir(self) -> Path:
        return self.root / CHECKPOINTS_DIRNAME

    def write_manifest(self, payload: dict[str, Any]) -> None:
        _json_dump(self.manifest_path, payload)

    def write_in_flight(self, payload: dict[str, Any]) -> None:
        """In-flight marker before the game timer starts (I008)."""
        body = dict(payload)
        body.setdefault("in_flight", True)
        body.setdefault("marked_at", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        _json_dump(self.in_flight_path, body)

    def clear_in_flight(self) -> None:
        if self.in_flight_path.is_file():
            self.in_flight_path.unlink()

    def append_progress(self, row: dict[str, Any]) -> None:
        self.progress_path.parent.mkdir(parents=True, exist_ok=True)
        with self.progress_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, default=str) + "\n")

    def append_jsonl(self, filename: str, row: dict[str, Any]) -> None:
        path = self.root / filename
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, default=str) + "\n")

    def append_dashboard_health(self, row: dict[str, Any]) -> None:
        self.append_jsonl(DASHBOARD_HEALTH_FILENAME, row)

    def append_controller_health(self, row: dict[str, Any]) -> None:
        self.append_jsonl(CONTROLLER_HEALTH_FILENAME, row)

    def checkpoint_report_path(self, day: int) -> Path:
        return self.checkpoints_dir / f"day_{int(day):02d}_report.json"

    def checkpoint_save_name(self, day: int) -> str:
        return f"soak50_day_{int(day):02d}"

    def write_checkpoint_report(
        self,
        day: int,
        report: dict[str, Any],
        *,
        overwrite: bool = False,
    ) -> Path:
        path = self.checkpoint_report_path(day)
        if path.is_file() and not overwrite:
            raise FileExistsError(f"checkpoint already exists (no overwrite): {path}")
        _json_dump(path, report)
        self._fired_checkpoints.add(int(day))
        return path

    def due_checkpoints(self, *, current_tick: int, start_tick: int) -> list[int]:
        """Checkpoint days reached but not yet persisted this run."""
        day = elapsed_days(current_tick=current_tick, start_tick=start_tick)
        due: list[int] = []
        for checkpoint in CHECKPOINT_DAYS:
            if checkpoint in self._fired_checkpoints:
                continue
            if self.checkpoint_report_path(checkpoint).is_file():
                self._fired_checkpoints.add(checkpoint)
                continue
            if checkpoint_day_reached(elapsed_day=day, checkpoint_day=checkpoint):
                due.append(checkpoint)
        return due

    def write_crash_artifact(self, payload: dict[str, Any]) -> Path:
        path = self.root / CRASH_ARTIFACT_FILENAME
        body = dict(payload)
        body.setdefault("crashed_at", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        _json_dump(path, body)
        return path

    def write_final_state(self, payload: dict[str, Any]) -> Path:
        path = self.root / FINAL_STATE_FILENAME
        _json_dump(path, payload)
        return path

    def write_metrics(self, payload: dict[str, Any]) -> Path:
        path = self.root / METRICS_FILENAME
        _json_dump(path, payload)
        return path

    def write_failures(self, payload: object) -> Path:
        path = self.root / FAILURES_FILENAME
        _json_dump(path, payload)
        return path

    def write_report_md(self, text: str) -> Path:
        path = self.root / REPORT_FILENAME
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return path

    def verify_save_exists(self, save_path: Path | None) -> bool:
        """I021: checkpoint save file must exist on disk."""
        return save_path is not None and Path(save_path).is_file()

    def wall_clock_duration_s(self) -> float:
        return round(time.time() - self.started_at, 3)


def render_soak_report_md(summary: dict[str, Any]) -> str:
    lines = [
        "# SOAK50 report",
        "",
        f"- result_class: `{summary.get('result_class')}`",
        f"- elapsed_days: `{summary.get('elapsed_days')}`",
        f"- elapsed_ticks: `{summary.get('elapsed_ticks')}`",
        f"- target_ticks: `{summary.get('target_ticks')}`",
        f"- population_start: `{summary.get('population_start')}`",
        f"- population_end: `{summary.get('population_end')}`",
        f"- wall_clock_s: `{summary.get('wall_clock_s')}`",
        f"- controller_stayed_up: `{summary.get('controller_stayed_up')}`",
        f"- dashboard_restarts: `{summary.get('dashboard_restarts')}`",
        f"- process_recovery_used: `{summary.get('process_recovery_used')}`",
        f"- rollback_used: `{summary.get('rollback_used')}`",
        f"- manual_intervention: `{summary.get('manual_intervention')}`",
        f"- max_no_progress_s: `{summary.get('max_no_progress_s')}`",
        f"- failure_count: `{summary.get('failure_count')}`",
        f"- artifact: `{summary.get('artifact_dir')}`",
        "",
        "End-of-run report is written even on failure (I040).",
        "",
    ]
    return "\n".join(lines)
