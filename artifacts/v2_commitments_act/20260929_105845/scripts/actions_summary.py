"""Read-only action semantics / outcome summary for the commitments-act run vs the same-save outcome_fixes control.

Usage: actions_summary.py OUT_JSON
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

RUNS = {
    "phase2_on": C.STAMP / "micro" / "MICRO_RUN_commitments_act_on" / "ledger" / "rimplayer.sqlite3",
    "outcome_fixes_manualprio_on": C.REPO / "artifacts" / "outcome_fixes" / "20260928_203234" / "micro"
    / "MICRO_RUN_manualprio_on" / "ledger" / "rimplayer.sqlite3",
}


def summary(db: Path) -> dict[str, Any]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute("SELECT source, semantic, outcome_class FROM actions").fetchall()
    finally:
        con.close()
    return {
        "actions": len(rows),
        "by_semantic": dict(sorted(Counter(str(r[1]) for r in rows).items())),
        "by_source": dict(sorted(Counter(str(r[0]) for r in rows).items())),
        "outcome_class": dict(sorted(Counter(str(r[2]) for r in rows).items())),
    }


def main() -> int:
    report = {name: summary(db) for name, db in RUNS.items() if db.is_file()}
    p2 = set(report.get("phase2_on", {}).get("by_semantic", {}))
    base = set(report.get("outcome_fixes_manualprio_on", {}).get("by_semantic", {}))
    report["semantics_new_vs_control"] = sorted(p2 - base)
    C.write_json(Path(sys.argv[1]), report)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
