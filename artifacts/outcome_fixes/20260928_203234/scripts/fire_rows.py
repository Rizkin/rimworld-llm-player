"""Read-only: Firefighter reflex rows per run (Gate B trial ledgers vs micro-runs)."""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

GATE_B = C.REPO / "artifacts" / "gate_b_reliability" / "20260927_234603"
SQL = ("select count(*), sum(outcome_class in ('SUBMITTED_UNVERIFIED','VERIFIED_EFFECT','NO_EFFECT','GAME_REJECTED')) "
       "from actions where semantic='set_work_priority' and args_json like '%\"Firefighter\"%'")


def rows(db: Path) -> tuple[int, int]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        n, sent = con.execute(SQL).fetchone()
    finally:
        con.close()
    return int(n or 0), int(sent or 0)


gb = []
for db in sorted(GATE_B.glob("run_*/ledger/rimplayer.sqlite3")):
    rc = db.parent.parent / "RUN_CLOSEOUT.json"
    if rc.is_file() and json.loads(rc.read_text(encoding="utf-8")).get("trial_index") is not None:
        gb.append(rows(db))
out = {"gate_b_runs": len(gb), "gate_b_firefighter_rows_mean": round(sum(r[0] for r in gb) / len(gb), 1),
       "gate_b_firefighter_rows_max": max(r[0] for r in gb),
       "gate_b_firefighter_sent_mean": round(sum(r[1] for r in gb) / len(gb), 1)}
for label in ("manualprio_off", "manualprio_on"):
    db = C.STAMP / "micro" / f"MICRO_RUN_{label}" / "ledger" / "rimplayer.sqlite3"
    if db.is_file():
        out[label] = dict(zip(("firefighter_rows", "firefighter_sent"), rows(db), strict=True))
C.write_json(C.STAMP / "micro" / "FIREFIGHTER_COMPARISON.json", out)
print(json.dumps(out))
