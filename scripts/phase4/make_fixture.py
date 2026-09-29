"""Copy a small, fixed subset of the frozen corpus into tests/fixtures (inputs only; no packet text).

Usage: python scripts/phase4/make_fixture.py --corpus <dir>/corpus
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.digest import DigestInputs, build_strategic_digest  # noqa: E402
from rimplayer.digest.recall import critical_facts, packet_recall  # noqa: E402

TARGET = ROOT / "tests" / "fixtures" / "digest_corpus_v1.json"
PICK = (
    "fire_thaw/20260929_145322/L2/ledger/rimplayer.sqlite3#ev:393686",
    "gate_b_reliability/20260927_234603/run_37/ledger/rimplayer.sqlite3#ev:342153",
    "dialog_inject/20260929_214910/attempt_1/ledger/rimplayer.sqlite3#ev:351141",
    "gate_b_reliability/20260927_234603/run_23/ledger/rimplayer.sqlite3#ev:432999",
    "gate_b_reliability/20260927_234603/run_03/ledger/rimplayer.sqlite3#ev:535217",
    "night_run/20260929_191724/step3_fire_l1/ledger/rimplayer.sqlite3#ev:806481",
    "night_run/20260929_220650/step1_commitments/ledger/rimplayer.sqlite3#ev:442817",
    "night_run/20260929_211212/step1_commitments/ledger/rimplayer.sqlite3#cc:5eaafcec:c1",
    "gate_b_reliability/20260927_234603/run_26/ledger/rimplayer.sqlite3#cc:59e7e87d:c1",
    "gate_b_reliability/20260927_234603/run_54/ledger/rimplayer.sqlite3#cc:ee1c7679:c1",
    "night_run/20260929_220650/step1_commitments/ledger/rimplayer.sqlite3#cc:69ea79d7:c0",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True)
    args = parser.parse_args()
    corpus = Path(args.corpus)
    with gzip.open(corpus / "cases.jsonl.gz", "rt", encoding="utf-8") as fh:
        by_id = {c["case_id"]: c for c in (json.loads(line) for line in fh if line.strip())}
    manifest = json.loads((corpus / "MANIFEST.json").read_text(encoding="utf-8"))
    rows = []
    for case_id in PICK:
        case = by_id[case_id]
        inputs = DigestInputs.model_validate(case["inputs"])
        facts = critical_facts(inputs)
        packet = case.get("packet")
        rows.append(
            {
                "case_id": case_id,
                "kind": case["kind"],
                "tags": case["tags"],
                "inputs": case["inputs"],
                "facts": sorted(facts),
                "packet": None
                if not packet
                else {
                    "user_bytes": packet["user_bytes"],
                    "input_tokens": packet["input_tokens"],
                    "recall": packet_recall(packet["user_text"], facts, inputs),
                },
                "digest_sha256": build_strategic_digest(inputs).digest_hash(),
            }
        )
    payload = {
        "schema": "rimplayer.phase4.digest_fixture.v1",
        "corpus_sha256": manifest["cases_sha256_uncompressed"],
        "cases": rows,
    }
    TARGET.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(TARGET, len(rows), TARGET.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
