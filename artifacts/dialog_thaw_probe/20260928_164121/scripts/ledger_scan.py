"""Read-only: recent action rows in a ledger (default: production runtime ledger)."""

from __future__ import annotations

import sqlite3
import sys

db = sys.argv[1] if len(sys.argv) > 1 else "runtime/data/rimplayer.sqlite3"
since = sys.argv[2] if len(sys.argv) > 2 else "2026-09-28T10:00"
conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
print(db, conn.execute("SELECT count(*), max(created_at) FROM actions").fetchall())
for row in conn.execute(
    "SELECT created_at, run_id, source, semantic, result, outcome_class FROM actions WHERE created_at > ? "
    "ORDER BY created_at",
    (since,),
):
    print(row)
