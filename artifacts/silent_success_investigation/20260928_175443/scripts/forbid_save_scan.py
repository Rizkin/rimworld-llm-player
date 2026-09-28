"""Read-only: resolve Gate B set_forbidden targets against the Gate B base save (XML parse only).

CompForbiddable.PostExposeData scribes `forbidden` with default false, so an absent <forbidden>
element on a saved ThingWithComps means not forbidden at save time.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateb", required=True)
    ap.add_argument("--save", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    submissions: collections.Counter[int] = collections.Counter()
    by_source: dict[str, set[int]] = collections.defaultdict(set)
    first_per_run: collections.Counter[int] = collections.Counter()
    for db in sorted(Path(a.gateb).glob("run_*/ledger/rimplayer.sqlite3")):
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        seen: set[int] = set()
        for args_json, src in con.execute(
            "select args_json, source from actions where semantic = 'set_forbidden' "
            "and outcome_class = 'SUBMITTED_UNVERIFIED' order by created_at"
        ):
            for tid in json.loads(args_json)["body"]["thing_ids"]:
                tid = int(tid)
                submissions[tid] += 1
                by_source[src].add(tid)
                if tid not in seen:
                    first_per_run[tid] += 1
                    seen.add(tid)
        con.close()

    found: dict[int, dict[str, object]] = {}
    for _ev, el in ET.iterparse(a.save):
        if el.tag == "thing":
            m = re.search(r"(\d+)$", el.findtext("id") or "")
            if m and int(m.group(1)) in submissions:
                found[int(m.group(1))] = {
                    "def": el.findtext("def"),
                    "class": el.get("Class"),
                    "forbidden_in_save": (el.findtext("forbidden") or "").strip() == "True",
                    "stack": el.findtext("stackCount"),
                }
            el.clear()

    def summarize(ids: set[int] | list[int]) -> dict[str, object]:
        rows = [found.get(i) for i in ids]
        return {
            "distinct_things": len(list(ids)),
            "missing_from_save": sum(1 for r in rows if r is None),
            "forbidden_in_save": sum(1 for r in rows if r and r["forbidden_in_save"]),
            "not_forbidden_in_save": sum(1 for r in rows if r and not r["forbidden_in_save"]),
            "defs": dict(collections.Counter(str(r["def"]) for r in rows if r).most_common()),
        }

    out = {
        "schema": "RIMPLAYER_SILENT_SUCCESS_FORBID_SAVE_SCAN_V1",
        "save": a.save,
        "delivered_thing_submissions": sum(submissions.values()),
        "distinct_things": len(submissions),
        "first_submission_per_run_total": sum(first_per_run.values()),
        "all": summarize(list(submissions)),
        "by_source": {s: summarize(ids) for s, ids in by_source.items()},
        "effective_first_unforbid_per_run_estimate": sum(
            n for tid, n in first_per_run.items() if found.get(tid, {}).get("forbidden_in_save")
        ),
    }
    Path(a.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
