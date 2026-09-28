"""Read-only SQL against a run ledger: python ledger_query.py <db> "<sql>" ..."""

from __future__ import annotations

import sqlite3
import sys


def main() -> int:
    con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=5.0)
    for sql in sys.argv[2:]:
        print(sql)
        for row in con.execute(sql).fetchall()[:60]:
            print("  ", row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
