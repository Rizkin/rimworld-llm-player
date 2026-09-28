"""Summarize work/replay/calls.jsonl against the original Phase 2 calls -> REPLAY_RESULTS.json."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

STAMP = Path(__file__).resolve().parents[1]


def main() -> None:
    calls = [
        json.loads(line)
        for line in (STAMP / "work" / "replay" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    originals = []
    for name in ("c0", "c1", "c2"):
        t = json.loads((STAMP / "work" / "transcripts" / f"{name}.json").read_text(encoding="utf-8"))
        originals.append(
            {
                "call": name,
                "outcome": t["outcome"],
                "failure_class": t["failure_class"],
                "output_tokens": t["output_tokens"],
                "commitments_created": len((t.get("product_result") or {}).get("commitment_objective_ids") or []),
            }
        )
    rows = [
        {
            k: c.get(k)
            for k in (
                "round",
                "call",
                "finish_reason",
                "eligible_candidates",
                "commitments",
                "commitment_rejections",
                "valid_proposal",
                "input_tokens",
                "output_tokens",
                "reasoning_tokens",
                "content_chars",
                "cost_usd",
                "latency_ms",
            )
        }
        for c in calls
    ]
    outs = [c["output_tokens"] for c in calls if c.get("output_tokens") is not None]
    summary = {
        "model": "qwen/qwen3.7-flash (provider Alibaba)",
        "request_changes": [
            "required-selection addendum",
            "compact commitment_candidates/active_commitments rows, bounded Phase 2 sections",
            "extra_body.reasoning.max_tokens=2048, max_completion_tokens unchanged at 4096",
        ],
        "prompt_iterations": 0,
        "provider_calls": len(calls),
        "call_cap": 10,
        "total_cost_usd": round(sum(float(c.get("cost_usd") or 0) for c in calls), 6),
        "cost_cap_usd": 1.0,
        "valid_proposal_rate": sum(1 for c in calls if c.get("valid_proposal")) / len(calls),
        "calls_with_eligible_candidates": sum(1 for c in calls if (c.get("eligible_candidates") or 0) > 0),
        "calls_with_ge1_valid_commitment": sum(1 for c in calls if c.get("commitments")),
        "commitments_per_call_mean": round(statistics.fmean(len(c.get("commitments") or []) for c in calls), 2),
        "truncated": sum(1 for c in calls if c.get("finish_reason") == "length"),
        "commitment_rejections_total": sum(len(c.get("commitment_rejections") or []) for c in calls),
        "output_tokens_mean": round(statistics.fmean(outs), 1),
        "output_tokens_max": max(outs),
        "output_headroom_min": 4096 - max(outs),
        "reasoning_tokens_max": max(c.get("reasoning_tokens") or 0 for c in calls),
        "original_phase2_calls": originals,
        "calls": rows,
    }
    (STAMP / "REPLAY_RESULTS.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "calls"}, indent=2))


if __name__ == "__main__":
    main()
