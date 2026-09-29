"""Read-only: list ledger tables and their columns."""

import sqlite3
import sys

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({name})")]
    n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    print(name, n, cols)
