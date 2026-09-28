"""Read-only peek at council_cycles Phase 2 packet fields and the raw commitments reply (no secrets stored there)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

DB = C.STAMP / "micro" / "MICRO_RUN_phase2_on" / "ledger" / "rimplayer.sqlite3"


def main() -> int:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT cycle_id, game_tick, call_record_json, raw_response FROM council_cycles")]
    con.close()
    for row in rows:
        call = json.loads(row["call_record_json"] or "{}")
        req = call.get("sanitized_request")
        text = req if isinstance(req, str) else json.dumps(req)
        start = text.rfind("commitment_candidates")
        print(row["cycle_id"], row["game_tick"], "request_len", len(text))
        print("  candidates snippet:", text[start : start + 1500] if start >= 0 else None)
        sig = text.rfind("monitoring_signals")
        print("  signals snippet:", text[sig : sig + 300] if sig >= 0 else None)
        act = text.rfind("active_commitments")
        print("  active snippet:", text[act : act + 200] if act >= 0 else None)
        raw = row["raw_response"] or ""
        pos = raw.find("commitments")
        print("  raw commitments snippet:", raw[pos : pos + 400] if pos >= 0 else None)
        print("  raw len", len(raw))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
