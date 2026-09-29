"""Read-only peek at a run folder: TRACE.jsonl plan/gate/execute records and ledger zone/check rows."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

run = Path(sys.argv[1])
for line in (run / "TRACE.jsonl").read_text(encoding="utf-8").splitlines():
    d = json.loads(line)
    ev = d.get("event") or d.get("kind")
    if ev == "plan":
        keep = ("call", "tick", "retrieval_domain", "meal_tool", "retrieved_tools", "needle_proposals",
                "farm_candidates", "zones", "test_injection", "record_error")
        print("PLAN", json.dumps({k: d.get(k) for k in keep})[:2500])
    elif ev == "gate":
        print("GATE", json.dumps(d)[:600])
    elif ev == "execute":
        keep = ("kind", "idempotency_key", "result", "outcome_class", "category", "body", "before", "after")
        print("EXEC", json.dumps({k: d.get(k) for k in keep})[:2500])
con = sqlite3.connect(f"file:{run / 'ledger' / 'rimplayer.sqlite3'}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
cols = {r[1] for r in con.execute("PRAGMA table_info(actions)")}
print("ACTION COLS", sorted(cols))
for r in con.execute("SELECT * FROM actions WHERE kind IN ('zone_validate','growing_zone_create') ORDER BY game_tick"):
    row = dict(r)
    print("ROW", json.dumps({k: row.get(k) for k in ("game_tick", "idempotency_key", "kind", "result", "category",
                                                      "outcome_class", "args_json", "source")}, default=str)[:900])
