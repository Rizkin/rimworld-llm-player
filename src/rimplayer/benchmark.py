from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.models import GameplayOutcome

TILE_SELECTION_RULES = (
    "live GET /api/v1/world/grid; climate-cycled pick_benchmark_assignments; "
    "relative temp/rain/hilliness fill for desert/hot; no production seed/tile ids"
)

SUCCESS_CRITERIA = {
    "days": 15,
    "HEALTHY_COLONY_PASS": "day>=15 pop>=3 food_days>=1",
    "SURVIVAL_PASS": "day>=15 pop>=1",
    "COLONY_WIPE": "pop==0",
    "engineering": "ended without gameplay outcome",
}


@dataclass
class BenchmarkLock:
    code_commit: str
    configuration: dict[str, Any]
    ai_mode: str
    needle_version: str | None
    needle_weights: str | None
    cloud_model: str | None
    storyteller: str
    difficulty: str
    tile_selection_rules: str
    success_criteria: dict[str, Any]
    n: int


@dataclass
class BenchmarkResult:
    lock: BenchmarkLock
    attempts: int = 0
    healthy: int = 0
    survival: int = 0
    wipe: int = 0
    engineering: int = 0
    populations: list[int] = field(default_factory=list)
    food_days: list[float] = field(default_factory=list)
    api_failures: int = 0
    restarts: int = 0
    save_recoveries: int = 0
    needle_calls: int = 0
    needle_latency_ms: list[float] = field(default_factory=list)
    needle_escalations: int = 0
    cloud_calls: int = 0
    cloud_tokens: int = 0
    cloud_cost: float = 0.0
    research: list[str] = field(default_factory=list)
    runs: list[dict[str, Any]] = field(default_factory=list)

    def record(self, outcome: str, population: int, food: float) -> None:
        self.attempts += 1
        self.populations.append(population)
        self.food_days.append(food)
        if outcome == GameplayOutcome.HEALTHY_COLONY_PASS.value:
            self.healthy += 1
            self.survival += 1
        elif outcome == GameplayOutcome.SURVIVAL_PASS.value:
            self.survival += 1
        elif outcome == GameplayOutcome.COLONY_WIPE.value:
            self.wipe += 1
        else:
            self.engineering += 1

    def summary(self) -> dict[str, Any]:
        n = max(self.attempts, 1)
        return {
            "attempts": self.attempts,
            "HEALTHY_COLONY_PASS_rate": self.healthy / n,
            "SURVIVAL_PASS_rate": self.survival / n,
            "COLONY_WIPE_rate": self.wipe / n,
            "engineering_failure_rate": self.engineering / n,
            "median_population": _median(self.populations),
            "median_food_days": _median(self.food_days),
            "research_progression": self.research,
            "api_failure_count": self.api_failures,
            "restarts": self.restarts,
            "save_recoveries": self.save_recoveries,
            "needle_calls": self.needle_calls,
            "needle_latency": _median(self.needle_latency_ms),
            "needle_escalation_rate": self.needle_escalations / max(self.needle_calls, 1),
            "cloud_calls": self.cloud_calls,
            "cloud_token_usage": self.cloud_tokens,
            "approximate_cloud_cost": self.cloud_cost,
        }


def _median(values: list[Any]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return float(ordered[mid - 1] + ordered[mid]) / 2.0


def lock_path(settings: Settings | None = None, *, series: int | None = None) -> Path:
    cfg = settings or get_settings()
    if series is None:
        return cfg.artifacts_dir / "runs" / "benchmark_lock.json"
    return series_dir(series, cfg) / "benchmark_lock.json"


def progress_path(settings: Settings | None = None, *, series: int | None = None) -> Path:
    cfg = settings or get_settings()
    if series is None:
        return cfg.artifacts_dir / "runs" / "benchmark_progress.json"
    return series_dir(series, cfg) / "benchmark_progress.json"


def assignment_identity_hash(
    assignment: dict[str, Any],
    *,
    world_seed: str | None,
    storyteller: str | None,
    difficulty: str | None,
    rng_seed: object,
) -> str:
    """Frozen setup identity for Series-3/4 equivalence (excludes series/runtime fields)."""
    import hashlib

    payload = {
        "index": assignment.get("index"),
        "climate": assignment.get("climate"),
        "tile_id": str(assignment.get("tile_id")),
        "biome": assignment.get("biome"),
        "temperature": assignment.get("temperature"),
        "rainfall": assignment.get("rainfall"),
        "hilliness": assignment.get("hilliness"),
        "match": assignment.get("match"),
        "world_seed": world_seed,
        "storyteller": storyteller,
        "difficulty": difficulty,
        "rng_seed": rng_seed,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def series_dir(series: int, settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    return cfg.artifacts_dir / "runs" / f"series{series}"


def series_meta_path(series: int, settings: Settings | None = None) -> Path:
    return series_dir(series, settings) / "SERIES.json"


def write_series_registration(
    payload: dict[str, Any],
    *,
    series: int,
    settings: Settings | None = None,
) -> Path:
    path = series_meta_path(series, settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def current_code_commit() -> str:
    root = Path(__file__).resolve().parents[2]
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "uncommitted"
    if not sha:
        return "uncommitted"
    return f"{sha}-dirty" if dirty else sha


def write_lock(
    lock: BenchmarkLock,
    settings: Settings | None = None,
    *,
    series: int | None = None,
) -> Path:
    path = lock_path(settings, series=series)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "locked_at": datetime.now(UTC).isoformat(),
        **lock.__dict__,
    }
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def load_lock(
    settings: Settings | None = None, *, series: int | None = None
) -> dict[str, Any] | None:
    path = lock_path(settings, series=series)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def write_progress(
    payload: dict[str, Any],
    settings: Settings | None = None,
    *,
    series: int | None = None,
) -> Path:
    path = progress_path(settings, series=series)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def load_progress(
    settings: Settings | None = None, *, series: int | None = None
) -> dict[str, Any] | None:
    path = progress_path(settings, series=series)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None
