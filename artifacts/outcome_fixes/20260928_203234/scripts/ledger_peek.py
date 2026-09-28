"""Read-only peek at a ledger's tables / work-priority / forbid rows. Usage: ledger_peek.py DB"""

import sqlite3
import sys

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
for (name,) in con.execute("select name from sqlite_master where type='table' order by name"):
    n = con.execute(f"select count(*) from {name}").fetchone()[0]
    cols = [r[1] for r in con.execute(f"pragma table_info({name})")]
    if n:
        print(name, n, cols)
print(con.execute("select * from dashboard_metric_samples order by id limit 1").fetchone())
for r in con.execute(
    "select source, semantic, result, outcome_class, count(*) c from actions "
    "where semantic in ('set_work_priority','set_forbidden') group by 1,2,3,4 order by c desc limit 20"
):
    print(r)
