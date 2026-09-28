"""Read-only: every delivered (non-skipped) mutation row. Usage: sent_rows.py DB"""

import sqlite3
import sys

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
for r in con.execute(
    "select created_at, source, semantic, substr(args_json,1,120), result, outcome_class, category from actions "
    "where outcome_class not in ('UNCHANGED','REJECTED_PRECONDITION') order by created_at"
):
    print(r)
