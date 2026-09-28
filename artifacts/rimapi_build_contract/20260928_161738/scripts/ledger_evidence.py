"""Aggregate prior live ActionExecutor evidence on the pinned build (Gate B ledgers, read-only).

Gate B ran on the same RIMAPI DLL (FREEZE.json dll sha256) so its ledgers are live evidence for the
pinned build. Only rows written by ActionExecutor are in `actions`.
Usage: ledger_evidence.py <out_json>
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def cols(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f"pragma table_info({table})")]


def main(out: Path) -> int:
    dbs = sorted(C.GATE_B.glob("run_*/ledger/rimplayer.sqlite3"))
    by_sem: dict[str, Counter[str]] = defaultdict(Counter)
    by_sem_route: dict[str, Counter[str]] = defaultdict(Counter)
    verified_examples: dict[str, list[dict[str, object]]] = defaultdict(list)
    schema: list[str] = []
    for db in dbs:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            c = cols(con, "actions")
            if not schema:
                schema = c
            sem_col = "semantic" if "semantic" in c else ("kind" if "kind" in c else None)
            route_col = "route" if "route" in c else None
            oc_col = "outcome_class" if "outcome_class" in c else None
            status_col = "status" if "status" in c else ("result" if "result" in c else None)
            if sem_col is None:
                continue
            sel = ", ".join(x for x in (sem_col, route_col, oc_col, status_col) if x)
            for row in con.execute(f"select {sel} from actions"):
                vals = dict(zip([x for x in (sem_col, route_col, oc_col, status_col) if x], row, strict=True))
                sem = str(vals.get(sem_col))
                oc = str(vals.get(oc_col)) if oc_col else "NA"
                by_sem[sem][f"outcome_class={oc}"] += 1
                if status_col:
                    by_sem[sem][f"status={vals.get(status_col)}"] += 1
                if route_col:
                    by_sem_route[sem][str(vals.get(route_col))] += 1
                if oc == "VERIFIED_EFFECT" and len(verified_examples[sem]) < 3:
                    verified_examples[sem].append({"run": db.parents[1].name})
        finally:
            con.close()
    rec = {
        "schema": "rimplayer/phase1c/ledger_evidence/1",
        "utc": C.utc(),
        "source": str(C.GATE_B),
        "build_link": "Gate B FREEZE.json rimapi.dll_sha256 == pinned RIMAPI_DLL.sha256 (same build)",
        "ledgers_read": len(dbs),
        "actions_columns": schema,
        "by_semantic": {k: dict(v) for k, v in sorted(by_sem.items())},
        "routes_by_semantic": {k: dict(v) for k, v in sorted(by_sem_route.items())},
        "verified_effect_examples": dict(verified_examples),
    }
    C.write_json(out, rec)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk.startswith("outcome_class")}
                      for k, v in rec["by_semantic"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
