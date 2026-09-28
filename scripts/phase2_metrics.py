"""Compute Phase 2 commitment + monitoring metrics from a run ledger.

Usage: python scripts/phase2_metrics.py --db PATH [--run-id ID] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.metrics import commitment_metrics
from rimplayer.commitments.store import LedgerCommitmentStore
from rimplayer.config import Settings
from rimplayer.ledger import Ledger
from rimplayer.monitoring.metrics import monitoring_metrics, request_rate


def _latest_run_id(db: Path) -> str | None:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        for table in ("monitoring_evaluations", "commitment_events"):
            row = conn.execute(f"SELECT run_id FROM {table} ORDER BY id DESC LIMIT 1").fetchone()  # noqa: S608
            if row:
                return str(row[0])
    finally:
        conn.close()
    return None


def phase2_report(ledger: Ledger, run_id: str) -> dict[str, Any]:
    evaluations = ledger.list_monitoring_evaluations(run_id)
    surfacing = ledger.list_monitoring_surfacing(run_id)
    counters = ledger.list_request_counters(run_id)
    commitments = CommitmentLedger(LedgerCommitmentStore(ledger), run_id)
    events = commitments.store.events(run_id)
    ticks = [int(r["tick"]) for r in evaluations] + [e.tick for e in events]
    now_tick = max(ticks) if ticks else 0
    return {
        "run_id": run_id,
        "now_tick": now_tick,
        "commitments": commitment_metrics(commitments, now_tick=now_tick),
        "monitoring": monitoring_metrics(evaluations, surfacing, now_tick=now_tick),
        "requests": request_rate(counters),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    run_id = args.run_id or _latest_run_id(args.db)
    if run_id is None:
        print("no Phase 2 rows in ledger", file=sys.stderr)
        return 2
    report = phase2_report(Ledger(args.db, settings=Settings()), run_id)
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
