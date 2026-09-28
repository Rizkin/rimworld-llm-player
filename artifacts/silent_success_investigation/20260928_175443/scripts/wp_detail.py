"""Read-only: set_work_priority intents whose work name is not a vanilla/DLC WorkTypeDef seen in the
baseline, and delivered rows targeting pawns outside the baseline, grouped by source/outcome."""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
from pathlib import Path

KNOWN_WORK_TYPES = {
    "Firefighter", "Patient", "Doctor", "PatientBedRest", "BasicWorker", "Warden", "Handling",
    "Cooking", "Hunting", "Construction", "Growing", "Mining", "PlantCutting", "Smithing",
    "Tailoring", "Art", "Crafting", "Hauling", "Cleaning", "Research", "Childcare", "DarkStudy",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateb", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    invalid = collections.Counter()
    unknown_pawn = collections.Counter()
    for db in sorted(Path(a.gateb).glob("run_*/ledger/rimplayer.sqlite3")):
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        for args_json, src, result, oc in con.execute(
            "select args_json, source, result, outcome_class from actions where semantic = 'set_work_priority'"
        ):
            body = json.loads(args_json or "{}").get("body") or {}
            work = str(body.get("work"))
            if work not in KNOWN_WORK_TYPES:
                invalid[(src, work, result, oc)] += 1
            if oc == "SUBMITTED_UNVERIFIED" and int(body.get("id") or 0) not in (670, 25414):
                unknown_pawn[(src, body.get("id"), work)] += 1
        con.close()
    out = {
        "invalid_work_name_intents": sum(invalid.values()),
        "invalid_by_source_work_result": [
            {"source": k[0], "work": k[1], "result": k[2], "outcome_class": k[3], "n": n}
            for k, n in invalid.most_common()
        ],
        "invalid_by_source": dict(collections.Counter({k[0]: 0 for k in invalid}) + collections.Counter(
            {src: sum(n for kk, n in invalid.items() if kk[0] == src) for src in {k[0] for k in invalid}}
        )),
        "delivered_unknown_pawn": [
            {"source": k[0], "pawn_id": k[1], "work": k[2], "n": n} for k, n in unknown_pawn.most_common()
        ],
    }
    Path(a.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
