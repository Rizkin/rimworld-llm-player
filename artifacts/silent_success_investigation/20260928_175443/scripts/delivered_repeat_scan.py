"""Read-only: per delivered semantic, how many submissions repeat an identical payload already
delivered earlier in the same Gate B run (upper bound on idempotent-state no-ops)."""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
from pathlib import Path

DELIVERED = ("SUBMITTED_UNVERIFIED", "VERIFIED_EFFECT")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateb", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    delivered: collections.Counter[str] = collections.Counter()
    repeats: collections.Counter[str] = collections.Counter()
    by_src: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    research_targets: collections.Counter[str] = collections.Counter()
    for db in sorted(Path(a.gateb).glob("run_*/ledger/rimplayer.sqlite3")):
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        seen: set[tuple[str, str]] = set()
        for sem, args_json, src in con.execute(
            "select semantic, args_json, source from actions where outcome_class in (?, ?) order by created_at",
            DELIVERED,
        ):
            delivered[sem] += 1
            by_src[sem][src] += 1
            key = (sem, args_json or "")
            if key in seen:
                repeats[sem] += 1
            seen.add(key)
            if sem == "set_research":
                body = json.loads(args_json or "{}")
                research_targets[json.dumps(body, sort_keys=True)[:160]] += 1
        con.close()

    out = {
        "schema": "RIMPLAYER_SILENT_SUCCESS_DELIVERED_REPEAT_SCAN_V1",
        "delivered_total": sum(delivered.values()),
        "per_semantic": {
            sem: {
                "delivered": n,
                "identical_payload_repeat_in_run": repeats[sem],
                "sources": dict(by_src[sem].most_common()),
            }
            for sem, n in delivered.most_common()
        },
        "set_research_payloads": dict(research_targets.most_common(15)),
    }
    Path(a.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
