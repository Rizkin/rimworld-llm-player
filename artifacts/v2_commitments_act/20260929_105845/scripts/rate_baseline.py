"""Loop/RIMAPI-rate proxy baseline: dashboard samples, actions and ticks per controller wall-minute.

Gate B ledgers carry no transport request counts, so the predeclared comparison uses per-run
dashboard samples/min (one per loop cycle with fresh observer data) and actions/min, vs the Gate B
mean over qualifying runs, and also vs the outcome_fixes manualprio_on micro-run (same base save).
Read-only SQLite. Usage: rate_baseline.py OUT_JSON [PHASE2_RUN_DIR]
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

GATE_B = C.REPO / "artifacts" / "gate_b_reliability" / "20260927_234603"
OUTCOME_ON = C.REPO / "artifacts" / "outcome_fixes" / "20260928_203234" / "micro" / "MICRO_RUN_manualprio_on"


def run_rates(run_dir: Path) -> dict[str, Any] | None:
    closeout = run_dir / "RUN_CLOSEOUT.json"
    db = run_dir / "ledger" / "rimplayer.sqlite3"
    if not closeout.is_file() or not db.is_file():
        return None
    rec = json.loads(closeout.read_text(encoding="utf-8"))
    wall = float(((rec.get("controller") or {}).get("wall_s")) or 0.0)
    if wall <= 60:
        return None
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        samples = con.execute("SELECT COUNT(*), MIN(game_tick), MAX(game_tick) FROM dashboard_metric_samples").fetchone()
        actions = con.execute("SELECT COUNT(*) FROM actions").fetchone()[0]
    finally:
        con.close()
    minutes = wall / 60.0
    ticks = (samples[2] or 0) - (samples[1] or 0)
    return {
        "run": run_dir.name,
        "classification": rec.get("classification"),
        "wall_s": wall,
        "dashboard_samples_per_min": round(samples[0] / minutes, 3),
        "actions_per_min": round(actions / minutes, 3),
        "ticks_per_min": round(ticks / minutes, 1),
    }


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(rows)}
    for key in ("dashboard_samples_per_min", "actions_per_min", "ticks_per_min"):
        vals = [r[key] for r in rows]
        out[key] = {"mean": round(statistics.fmean(vals), 3), "stdev": round(statistics.pstdev(vals), 3)} if vals else None
    return out


def main() -> int:
    out = Path(sys.argv[1])
    gate_b = [r for r in (run_rates(p) for p in sorted(GATE_B.glob("run_*"))) if r]
    qualifying = [r for r in gate_b if str(r["classification"]).startswith("COMPLETED")]
    report: dict[str, Any] = {
        "method": __doc__,
        "gate_b_all": summary(gate_b),
        "gate_b_completed": summary(qualifying),
        "outcome_fixes_manualprio_on": run_rates(OUTCOME_ON),
        "gate_b_runs": gate_b,
    }
    if len(sys.argv) > 2:
        p2 = run_rates(Path(sys.argv[2]))
        report["phase2_run"] = p2
        base = report["gate_b_completed"]
        if p2 and base.get("dashboard_samples_per_min"):
            report["delta_vs_gate_b"] = {
                key: round(p2[key] / base[key]["mean"] - 1.0, 4)
                for key in ("dashboard_samples_per_min", "actions_per_min")
                if base[key]["mean"]
            }
        of = report["outcome_fixes_manualprio_on"]
        if p2 and of:
            report["delta_vs_outcome_fixes_on"] = {
                key: round(p2[key] / of[key] - 1.0, 4) for key in ("dashboard_samples_per_min", "actions_per_min") if of[key]
            }
    C.write_json(out, report)
    print(json.dumps({k: v for k, v in report.items() if k not in {"gate_b_runs", "method"}}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
