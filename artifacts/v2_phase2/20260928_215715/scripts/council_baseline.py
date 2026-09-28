"""Council call outcomes / tokens in Gate B and outcome_fixes ledgers (read-only) vs the Phase 2 run.

Usage: council_baseline.py OUT_JSON
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

GATE_B = C.REPO / "artifacts" / "gate_b_reliability" / "20260927_234603"
OUTCOME = C.REPO / "artifacts" / "outcome_fixes" / "20260928_203234" / "micro"
PHASE2 = C.STAMP / "micro" / "MICRO_RUN_phase2_on"


def cycles(db: Path) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute("SELECT call_record_json FROM council_cycles").fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    out = []
    for (raw,) in rows:
        call = json.loads(raw or "{}")
        if call.get("total_tokens") is None and call.get("provider_success") is None:
            continue
        outcome = str(call.get("outcome") or "")
        out.append({
            "outcome_class": "ok" if outcome == "ok" else outcome.split(":", 1)[0] or "none",
            "input_tokens": call.get("input_tokens"),
            "output_tokens": call.get("output_tokens"),
        })
    return out


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ins = [r["input_tokens"] for r in rows if r["input_tokens"] is not None]
    outs = [r["output_tokens"] for r in rows if r["output_tokens"] is not None]
    return {
        "provider_calls": len(rows),
        "outcomes": dict(Counter(r["outcome_class"] for r in rows)),
        "parse_failure_rate": round(sum(1 for r in rows if r["outcome_class"] != "ok") / len(rows), 4) if rows else None,
        "input_tokens_mean": round(statistics.fmean(ins), 1) if ins else None,
        "output_tokens_mean": round(statistics.fmean(outs), 1) if outs else None,
        "output_tokens_max": max(outs) if outs else None,
    }


def main() -> int:
    gate_b: list[dict[str, Any]] = []
    for run in sorted(GATE_B.glob("run_*")):
        db = run / "ledger" / "rimplayer.sqlite3"
        if db.is_file():
            gate_b.extend(cycles(db))
    outcome: list[dict[str, Any]] = []
    for run in sorted(OUTCOME.glob("MICRO_RUN_*")):
        db = run / "ledger" / "rimplayer.sqlite3"
        if db.is_file():
            outcome.extend(cycles(db))
    phase2 = cycles(PHASE2 / "ledger" / "rimplayer.sqlite3")
    report = {"gate_b": summarize(gate_b), "outcome_fixes_micro": summarize(outcome), "phase2_run": summarize(phase2)}
    C.write_json(Path(sys.argv[1]), report)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
