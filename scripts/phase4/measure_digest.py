"""Phase 4 offline measurement: digest vs recorded Council packet on the same frozen snapshots.

Measures size (bytes, token estimate, recorded provider input_tokens), critical-information recall
(digest structural check vs text search on the recorded packet), determinism, and a byte-budget sweep.
No model calls.

Usage: python scripts/phase4/measure_digest.py --corpus <dir>/corpus --out <dir>/measure
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.digest import DigestInputs, build_strategic_digest  # noqa: E402
from rimplayer.digest.models import DIGEST_BYTE_BUDGET  # noqa: E402
from rimplayer.digest.recall import (  # noqa: E402
    HIGH_SEVERITY,
    critical_facts,
    digest_recall,
    packet_recall,
)

SWEEP = (1024, 1280, 1536, 1792, 2048, 2560, 3072)


def load_cases(corpus: Path) -> list[dict[str, Any]]:
    with gzip.open(corpus / "cases.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return float(ordered[index])


def dist(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    return {
        "n": len(values),
        "min": round(min(values), 2),
        "median": round(statistics.median(values), 2),
        "p95": round(pct(values, 0.95), 2),
        "max": round(max(values), 2),
        "mean": round(statistics.fmean(values), 2),
    }


def shuffled(inputs: DigestInputs, seed: int) -> DigestInputs:
    copy = inputs.model_copy(deep=True)
    rng = random.Random(seed)
    for field in ("alerts", "monitoring", "commitments", "history", "actions", "dialogs"):
        rows = list(getattr(copy, field))
        rng.shuffle(rows)
        setattr(copy, field, rows)
    return copy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--budget", type=int, default=DIGEST_BYTE_BUDGET)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = load_cases(Path(args.corpus))

    rows: list[dict[str, Any]] = []
    fact_hits: dict[str, Counter[str]] = {"digest": Counter(), "packet": Counter(), "total": Counter()}
    fact_hits_cc: dict[str, Counter[str]] = {"digest": Counter(), "packet": Counter(), "total": Counter()}
    high_hits: Counter[str] = Counter()
    nondeterministic: list[str] = []
    misses: list[dict[str, Any]] = []
    bytes_per_token: list[float] = []

    for case in cases:
        inputs = DigestInputs.model_validate(case["inputs"])
        digest = build_strategic_digest(inputs, byte_budget=args.budget)
        again = build_strategic_digest(DigestInputs.model_validate(case["inputs"]), byte_budget=args.budget)
        mixed = build_strategic_digest(shuffled(inputs, 11), byte_budget=args.budget)
        if not (digest.packet_json() == again.packet_json() == mixed.packet_json()):
            nondeterministic.append(case["case_id"])
        facts = critical_facts(inputs)
        d_recall = digest_recall(digest, facts)
        high_facts = critical_facts(inputs, min_alert_severity=HIGH_SEVERITY)
        high_recall = digest_recall(digest, high_facts)
        high_hits["total"] += len(high_recall)
        high_hits["digest"] += sum(high_recall.values())
        packet = case.get("packet")
        p_recall: dict[str, bool] | None = None
        if packet:
            p_recall = packet_recall(packet["user_text"], facts, inputs)
            if packet.get("input_tokens"):
                bytes_per_token.append((packet["system_bytes"] + packet["user_bytes"]) / packet["input_tokens"])
        for fact, hit in d_recall.items():
            family = fact.split(":", 1)[0]
            fact_hits["total"][family] += 1
            fact_hits["digest"][family] += int(hit)
            if p_recall is not None:
                fact_hits_cc["total"][family] += 1
                fact_hits_cc["digest"][family] += int(hit)
                fact_hits_cc["packet"][family] += int(p_recall[fact])
            if not hit:
                misses.append({"case_id": case["case_id"], "fact": fact})
        rows.append(
            {
                "case_id": case["case_id"],
                "kind": case["kind"],
                "tags": case["tags"],
                "tick": case["tick"],
                "digest_bytes": digest.packet_bytes(),
                "digest_tokens_est": digest.token_estimate(),
                "digest_hash": digest.digest_hash(),
                "truncated": digest.truncated,
                "needle_lines_chars": [len(line) for line in digest.needle_lines()],
                "packet_user_bytes": packet["user_bytes"] if packet else None,
                "packet_request_bytes": packet["request_bytes"] if packet else None,
                "packet_input_tokens": packet["input_tokens"] if packet else None,
                "facts": sorted(facts),
                "digest_recall": d_recall,
                "packet_recall": p_recall,
            }
        )

    cc = [r for r in rows if r["kind"] == "council_cycle"]
    sweep: dict[str, Any] = {}
    for budget in SWEEP:
        sizes: list[float] = []
        truncated = 0
        miss = 0
        total = 0
        for case in cases:
            inputs = DigestInputs.model_validate(case["inputs"])
            digest = build_strategic_digest(inputs, byte_budget=budget)
            sizes.append(digest.packet_bytes())
            truncated += int(bool(digest.truncated))
            result = digest_recall(digest, critical_facts(inputs))
            total += len(result)
            miss += sum(1 for v in result.values() if not v)
        sweep[str(budget)] = {
            "max_bytes": max(sizes),
            "over_budget_cases": sum(1 for s in sizes if s > budget),
            "truncated_cases": truncated,
            "critical_facts": total,
            "critical_misses": miss,
        }

    def family_table(hits: dict[str, Counter[str]], with_packet: bool) -> dict[str, Any]:
        table: dict[str, Any] = {}
        for family in sorted(hits["total"]):
            total = hits["total"][family]
            entry = {"facts": total, "digest_hits": hits["digest"][family]}
            if with_packet:
                entry["packet_hits"] = hits["packet"][family]
            table[family] = entry
        return table

    summary = {
        "schema": "rimplayer.phase4.digest_measure.v1",
        "budget_bytes": args.budget,
        "cases": len(rows),
        "council_cycle_cases": len(cc),
        "safety_event_cases": len(rows) - len(cc),
        "size": {
            "digest_bytes_all": dist([r["digest_bytes"] for r in rows]),
            "digest_bytes_council_cases": dist([r["digest_bytes"] for r in cc]),
            "digest_tokens_est_all": dist([r["digest_tokens_est"] for r in rows]),
            "packet_user_bytes": dist([r["packet_user_bytes"] for r in cc]),
            "packet_request_bytes": dist([r["packet_request_bytes"] for r in cc]),
            "packet_input_tokens": dist([r["packet_input_tokens"] for r in cc if r["packet_input_tokens"]]),
            "digest_to_packet_user_ratio": dist([r["digest_bytes"] / r["packet_user_bytes"] for r in cc]),
            "bytes_per_token_recorded": dist(bytes_per_token),
            "over_budget_cases": sum(1 for r in rows if r["digest_bytes"] > args.budget),
            "truncated_cases": sum(1 for r in rows if r["truncated"]),
        },
        "recall": {
            "critical_all_cases": family_table(fact_hits, False),
            "critical_council_cases_digest_vs_packet": family_table(fact_hits_cc, True),
            "digest_critical_misses": misses,
            "digest_high_severity_recall": {"facts": high_hits["total"], "hits": high_hits["digest"]},
        },
        "determinism": {"cases": len(rows), "nondeterministic": nondeterministic},
        "budget_sweep": sweep,
    }
    (out / "METRICS.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with (out / "cases.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    print(json.dumps({k: summary[k] for k in ("size", "determinism", "budget_sweep")}, indent=1))
    print(json.dumps(summary["recall"]["critical_council_cases_digest_vs_packet"], indent=1))
    print(json.dumps(summary["recall"]["critical_all_cases"], indent=1))
    print("digest misses:", len(misses), misses[:10])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
