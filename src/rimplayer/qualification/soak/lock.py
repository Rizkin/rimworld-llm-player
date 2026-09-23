"""Immutable soak50 lock (I003–I007). Coordinator registers only after PRE50_READY."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.qualification.soak.constants import (
    ARTIFACT_ROOT_NAME,
    DEFAULT_TARGET_DAYS,
    LOCK_FILENAME,
    SOAK_COMMANDER_DAYS,
    SOAK_GRAND_DAYS,
    SOAK_NEEDLE_HOURS,
    TARGET_ELAPSED_TICKS,
)


class SoakLockError(RuntimeError):
    """Lock missing, immutable violation, or PRE50 gate refused."""


def lock_path(artifacts_dir: Path) -> Path:
    return Path(artifacts_dir) / ARTIFACT_ROOT_NAME / LOCK_FILENAME


def pre50_ready_flag(artifacts_dir: Path) -> bool | None:
    """Read PRE50_READY from report if present. None when report absent."""
    report = Path(artifacts_dir) / "pre50" / "PRE50_READINESS_REPORT.md"
    if not report.is_file():
        return None
    text = report.read_text(encoding="utf-8")
    for line in text.splitlines():
        stripped = line.strip().replace(" ", "").lower()
        if "pre50_ready=true" in stripped or stripped == "pre50_ready:true":
            return True
        if "pre50_ready=false" in stripped or stripped == "pre50_ready:false":
            return False
    marker = Path(artifacts_dir) / "pre50" / "PRE50_READY.json"
    if marker.is_file():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if isinstance(payload, dict) and "PRE50_READY" in payload:
            return bool(payload["PRE50_READY"])
        if isinstance(payload, dict) and "pre50_ready" in payload:
            return bool(payload["pre50_ready"])
    return None


def require_pre50_ready(artifacts_dir: Path) -> None:
    ready = pre50_ready_flag(artifacts_dir)
    if ready is not True:
        raise SoakLockError(
            "PRE50_READY is not true; coordinator must write the readiness report "
            "before soak50_lock registration or live soak start"
        )


def build_lock_payload(
    *,
    world_seed: str,
    tile_id: str,
    storyteller: str,
    difficulty: str,
    dlc_set: list[str],
    ai_mode: str = "hybrid",
    grand_days: int = SOAK_GRAND_DAYS,
    commander_days: float = SOAK_COMMANDER_DAYS,
    needle_hours: float = SOAK_NEEDLE_HOURS,
    rag_grand: str = "shadow",
    rag_commander: str = "shadow",
    rag_needle: str = "off",
    target_days: int = DEFAULT_TARGET_DAYS,
    target_ticks: int = TARGET_ELAPSED_TICKS,
    rimapi_version: str = "1.10.0",
    rimworld_version: str = "1.5.4063",
    corpus_fingerprint: str | None = None,
    repo_fingerprint: str | None = None,
    normal_profile_hash: str | None = None,
    normal_profile_mtime: float | None = None,
    biome: str | None = None,
    climate: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the immutable lock document. Does not write to disk."""
    registered_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload: dict[str, Any] = {
        "schema_version": 1,
        "registered_at": registered_at,
        "world_seed": str(world_seed),
        "tile": str(tile_id),
        "tile_id": str(tile_id),
        "biome": biome,
        "climate": climate,
        "storyteller": str(storyteller),
        "difficulty": str(difficulty),
        "dlc_set": list(dlc_set),
        "ai_mode": str(ai_mode),
        "grand_days": int(grand_days),
        "commander_days": float(commander_days),
        "needle_hours": float(needle_hours),
        "rag_grand": str(rag_grand),
        "rag_commander": str(rag_commander),
        "rag_needle": str(rag_needle),
        "target_days": int(target_days),
        "target_ticks": int(target_ticks),
        "rimapi_version": rimapi_version,
        "rimworld_version": rimworld_version,
        "corpus_fingerprint": corpus_fingerprint,
        "repo_fingerprint": repo_fingerprint,
        "normal_profile_hash": normal_profile_hash,
        "normal_profile_mtime": normal_profile_mtime,
        "reroll_allowed": False,
        "immutable": True,
    }
    if extra:
        for key, value in extra.items():
            if key in payload:
                raise SoakLockError(f"extra lock field collides with reserved key: {key}")
            payload[key] = value
    payload["lock_hash"] = lock_content_hash(payload)
    return payload


def lock_content_hash(payload: dict[str, Any]) -> str:
    """Stable hash excluding lock_hash itself."""
    filtered = {k: v for k, v in payload.items() if k != "lock_hash"}
    blob = json.dumps(filtered, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def write_lock_once(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Write lock if absent. Refuse overwrite (I003, I007)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        raise SoakLockError(f"soak50_lock already exists and is immutable: {path}")
    body = dict(payload)
    if "lock_hash" not in body:
        body["lock_hash"] = lock_content_hash(body)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return body


def load_lock(artifacts_dir: Path) -> dict[str, Any]:
    path = lock_path(artifacts_dir)
    if not path.is_file():
        raise SoakLockError(f"missing soak50_lock: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SoakLockError("soak50_lock is not an object")
    expected = lock_content_hash(payload)
    actual = str(payload.get("lock_hash") or "")
    if actual and actual != expected:
        raise SoakLockError("soak50_lock hash mismatch (file may have been edited)")
    if payload.get("reroll_allowed") is True:
        raise SoakLockError("soak50_lock must set reroll_allowed=false")
    return payload


def assert_lock_unchanged(artifacts_dir: Path, expected: dict[str, Any]) -> None:
    """Fail if on-disk lock diverged from the in-memory snapshot."""
    current = load_lock(artifacts_dir)
    if current.get("lock_hash") != expected.get("lock_hash"):
        raise SoakLockError("soak50_lock changed after registration (immutable violation)")
    for key in (
        "world_seed",
        "tile",
        "tile_id",
        "storyteller",
        "difficulty",
        "ai_mode",
        "target_days",
        "target_ticks",
    ):
        if str(current.get(key)) != str(expected.get(key)):
            raise SoakLockError(f"soak50_lock field changed: {key}")


def register_soak50_lock(
    artifacts_dir: Path,
    payload: dict[str, Any],
    *,
    require_ready: bool = True,
) -> dict[str, Any]:
    """Coordinator-only. Refuses unless PRE50_READY (unless require_ready=False for tests)."""
    if require_ready:
        require_pre50_ready(artifacts_dir)
    return write_lock_once(lock_path(artifacts_dir), payload)


def pick_representative_tile(grid: object) -> dict[str, Any] | None:
    """One temperate (or first Gate-4) tile from live world-grid logic. No hardcoded tile."""
    from rimplayer.tile_select import pick_start_tiles

    picked = pick_start_tiles(grid)
    if not picked:
        return None
    if "temperate" in picked:
        return picked["temperate"]
    # Deterministic fallback: first climate in Gate-4 order present.
    for climate in ("temperate", "arid", "cold", "resource_constrained"):
        if climate in picked:
            return picked[climate]
    return next(iter(picked.values()), None)
