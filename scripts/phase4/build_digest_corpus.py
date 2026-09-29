"""Freeze the Phase 4 digest snapshot corpus from recorded live ledgers (read-only).

Cases:
- council_cycle: every recorded Council call with a stored request (same tick → the pre-Phase-4 packet).
- safety_event: the first live occurrence of each safety-critical condition per ledger (fire, starvation,
  medical, downed, dialog, lethal temperature, hostiles/raid peaks).

Usage: python scripts/phase4/build_digest_corpus.py --out artifacts/v2_phase4/<stamp>/corpus
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.digest.corpus import inputs_from_ledger, open_ledger, recorded_packets, safety_event_ticks  # noqa: E402

LEDGER_ROOT = Path(r"D:\Rim_worldplayer\artifacts")
SOURCES = (
    "gate_b_reliability",
    "outcome_fixes",
    "v2_phase2",
    "v2_phase2_fix",
    "v2_commitments_act",
    "night_run",
    "pre_night_checks",
    "fire_thaw",
    "dialog_inject",
    "lp04_fresh_day0",
    "zone_footprint_attach",
    "food_thaw_02",
    "food_flag_blockers",
    "needle_meal_unhide",
    "worktable_bill_probe",
    "sliver_zone_fix",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ledgers() -> list[Path]:
    found: list[Path] = []
    for source in SOURCES:
        base = LEDGER_ROOT / source
        if base.is_dir():
            found.extend(sorted(base.rglob("rimplayer.sqlite3")))
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases: list[dict[str, object]] = []
    sources: list[dict[str, object]] = []
    for path in ledgers():
        rel = path.relative_to(LEDGER_ROOT).as_posix()
        conn = open_ledger(path)
        try:
            packets = recorded_packets(conn)
            events = safety_event_ticks(conn)
            before = len(cases)
            for packet in packets:
                inputs = inputs_from_ledger(conn, packet.tick, run_id=packet.run_id)
                cases.append(
                    {
                        "case_id": f"{rel}#cc:{packet.run_id[:8]}:{packet.cycle_id}",
                        "ledger": rel,
                        "kind": "council_cycle",
                        "tags": [],
                        "tick": packet.tick,
                        "run_id": packet.run_id,
                        "inputs": inputs.model_dump(mode="json"),
                        "packet": {
                            "user_text": packet.user_text,
                            "user_bytes": packet.user_bytes,
                            "system_bytes": packet.system_bytes,
                            "request_bytes": packet.request_bytes,
                            "input_tokens": packet.input_tokens,
                            "truncated": packet.truncated,
                        },
                    }
                )
            by_tick: dict[tuple[int, str | None], list[str]] = {}
            for tick, tag, run_id in events:
                by_tick.setdefault((tick, run_id), []).append(tag)
            for (tick, run_id), tags in sorted(by_tick.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
                inputs = inputs_from_ledger(conn, tick, run_id=run_id)
                cases.append(
                    {
                        "case_id": f"{rel}#ev:{tick}",
                        "ledger": rel,
                        "kind": "safety_event",
                        "tags": sorted(tags),
                        "tick": tick,
                        "run_id": run_id,
                        "inputs": inputs.model_dump(mode="json"),
                        "packet": None,
                    }
                )
            if len(cases) > before:
                sources.append({"ledger": rel, "sha256": _sha256(path), "cases": len(cases) - before})
        finally:
            conn.close()
    cases.sort(key=lambda c: str(c["case_id"]))
    data = "\n".join(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cases).encode("utf-8")
    target = out / "cases.jsonl.gz"
    with target.open("wb") as raw, gzip.GzipFile(filename="cases.jsonl", mode="wb", fileobj=raw, mtime=0) as fh:
        fh.write(data)
    code_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT, check=False
    ).stdout.strip()
    manifest = {
        "schema": "rimplayer.phase4.digest_corpus.v1",
        "code_sha": code_sha,
        "cases": len(cases),
        "council_cycle_cases": sum(1 for c in cases if c["kind"] == "council_cycle"),
        "safety_event_cases": sum(1 for c in cases if c["kind"] == "safety_event"),
        "cases_sha256_uncompressed": hashlib.sha256(data).hexdigest(),
        "sources": sources,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "sources"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
