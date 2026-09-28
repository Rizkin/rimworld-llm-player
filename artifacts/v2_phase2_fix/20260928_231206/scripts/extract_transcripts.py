"""Extract the Phase 2 live Council transcripts (sanitized request + raw reply + usage) from the run ledger."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
DB = REPO / "artifacts" / "v2_phase2" / "20260928_215715" / "micro" / "MICRO_RUN_phase2_on" / "ledger" / "rimplayer.sqlite3"
OUT = STAMP / "work" / "transcripts"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    cols = [r[1] for r in con.execute("pragma table_info(council_cycles)")]
    print("council_cycles cols:", cols)
    rows = [dict(r) for r in con.execute("SELECT * FROM council_cycles ORDER BY rowid")]
    con.close()
    for i, row in enumerate(rows):
        call = json.loads(row.get("call_record_json") or "{}")
        req = call.get("sanitized_request") or {}
        text = req.get("text") if isinstance(req, dict) else req
        request = json.loads(text) if isinstance(text, str) else None
        raw = row.get("raw_response") or ""
        rec = {
            "cycle_id": row.get("cycle_id"),
            "game_tick": row.get("game_tick"),
            "outcome": call.get("outcome"),
            "failure_class": call.get("failure_class"),
            "input_tokens": call.get("input_tokens"),
            "output_tokens": call.get("output_tokens"),
            "reported_cost_usd": call.get("reported_cost_usd"),
            "product_result": call.get("product_result"),
            "request": request,
            "raw_response": raw,
            "usage_json": row.get("usage_json"),
        }
        (OUT / f"c{i}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        print(i, rec["cycle_id"], rec["game_tick"], rec["outcome"], rec["input_tokens"], rec["output_tokens"], len(raw))
    return 0


if __name__ == "__main__":
    sys.exit(main())
