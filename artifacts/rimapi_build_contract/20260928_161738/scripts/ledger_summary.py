"""Read-only summary of the Phase 1C ActionExecutor ledger. Usage: ledger_summary.py <stamp_dir>"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path


def main(stamp: Path) -> int:
    db = stamp / "ledger" / "phase1c_ledger.sqlite3"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
    rows = [dict(zip(("semantic", "kind", "result", "outcome_class", "game_tick", "created_at"), r))
            for r in con.execute("select semantic, kind, result, outcome_class, game_tick, created_at from actions order by created_at")]
    out = {"ledger": str(db.relative_to(stamp)), "tables": tables, "actions": rows, "n_actions": len(rows)}
    (stamp / "work" / "LEDGER_PHASE1C.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
