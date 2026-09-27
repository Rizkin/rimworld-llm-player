"""Prove Series-4 lock routing without touching Series-3 lock. Offline."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.benchmark import (  # noqa: E402
    assignment_identity_hash,
    lock_path,
)
from rimplayer.benchmark_runner import (  # noqa: E402
    GATE9B_N,
    GATE9B_PARENT_SERIES,
    GATE9B_SERIES,
)
from rimplayer.config import get_settings  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    settings = get_settings()
    series3 = ROOT / "artifacts" / "runs" / "benchmark_lock.json"
    before = sha256(series3)
    s3 = json.loads(series3.read_text(encoding="utf-8"))
    s3_cfg = s3.get("configuration") or {}
    s3_assignments = list(s3_cfg.get("assignments") or [])

    series4_path = lock_path(settings, series=GATE9B_SERIES)
    # Clone offline (same as runner clone path) without RimWorld.
    from rimplayer.benchmark import BenchmarkLock, write_lock, current_code_commit, SUCCESS_CRITERIA, TILE_SELECTION_RULES

    cloned_config = dict(s3_cfg)
    cloned_config["assignments"] = list(s3_assignments)
    cloned_config["ai_mode"] = settings.ai_mode.value
    lock = BenchmarkLock(
        code_commit=current_code_commit(),
        configuration=cloned_config,
        ai_mode=settings.ai_mode.value,
        needle_version=str(settings.needle_generation),
        needle_weights=settings.needle_weights or "heuristic-runtime",
        cloud_model=settings.openrouter_model or None,
        storyteller=str(s3.get("storyteller") or settings.storyteller),
        difficulty=str(s3.get("difficulty") or settings.difficulty_def_name or "Medium"),
        tile_selection_rules=str(s3.get("tile_selection_rules") or TILE_SELECTION_RULES),
        success_criteria=(
            dict(s3["success_criteria"])
            if isinstance(s3.get("success_criteria"), dict)
            else dict(SUCCESS_CRITERIA)
        ),
        n=GATE9B_N,
    )
    written = write_lock(lock, settings, series=GATE9B_SERIES)
    after = sha256(series3)
    s4 = json.loads(written.read_text(encoding="utf-8"))
    s4_cfg = s4.get("configuration") or {}
    s4_assignments = list(s4_cfg.get("assignments") or [])

    matches = 0
    details = []
    for a, b in zip(s3_assignments, s4_assignments, strict=False):
        ha = assignment_identity_hash(
            a,
            world_seed=str(s3_cfg.get("world_seed")),
            storyteller=str(s3.get("storyteller")),
            difficulty=str(s3.get("difficulty")),
            rng_seed=s3_cfg.get("rng_seed"),
        )
        hb = assignment_identity_hash(
            b,
            world_seed=str(s4_cfg.get("world_seed")),
            storyteller=str(s4.get("storyteller")),
            difficulty=str(s4.get("difficulty")),
            rng_seed=s4_cfg.get("rng_seed"),
        )
        ok = ha == hb
        matches += int(ok)
        details.append({"index": a.get("index"), "ok": ok, "hash": ha})

    report = {
        "GATE9B_SERIES": GATE9B_SERIES,
        "GATE9B_PARENT_SERIES": GATE9B_PARENT_SERIES,
        "effective_series": GATE9B_SERIES,
        "effective_lock": str(written).replace("\\", "/"),
        "series3_lock": str(series3).replace("\\", "/"),
        "series3_sha256_before": before,
        "series3_sha256_after": after,
        "series3_unchanged": before == after,
        "parent_series": GATE9B_PARENT_SERIES,
        "runs_started": False,
        "ASSIGNMENTS_IDENTICAL": f"{matches}/{GATE9B_N}",
        "assignment_details": details,
        "routing_ok": (
            GATE9B_SERIES == 4
            and GATE9B_PARENT_SERIES == 3
            and before == after
            and matches == GATE9B_N
            and "series4" in str(written).replace("\\", "/")
            and series3.resolve() != written.resolve()
        ),
    }
    out = ROOT / "artifacts" / "gate9b_run_02"
    out.mkdir(parents=True, exist_ok=True)
    (out / "SERIES4_ROUTING_PROOF.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    return 0 if report["routing_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
