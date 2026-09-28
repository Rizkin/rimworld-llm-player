"""Offline replay of the captured Phase 2 Council requests with the fixed prompt/schema/budget.

Usage (from repo root): replay.py ROUND_LABEL c0 c1 c2
Hard caps across all rounds: 10 provider calls, $1.00 reported cost (checked before every call).
Appends one line per call to work/replay/calls.jsonl; never retries.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from packet_measure import rebuild_request  # noqa: E402

from rimplayer.config import Settings  # noqa: E402
from rimplayer.council.client import (  # noqa: E402
    MODEL_OUTPUT_TRUNCATED,
    CouncilOutputTruncatedError,
    _openrouter_complete,
    parse_proposal,
)
from rimplayer.council.models import COMMITMENTS_REQUIRED  # noqa: E402

MAX_CALLS = 10
MAX_COST_USD = 1.00
# Worst case per call at list price: ~4k input * $0.03/M + 4096 output * $0.13/M < $0.001.
PER_CALL_BOUND_USD = 0.01
LOG = STAMP / "work" / "replay" / "calls.jsonl"


def _history() -> list[dict[str, Any]]:
    if not LOG.is_file():
        return []
    return [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]


def _evaluate(content: str, user: dict[str, Any]) -> dict[str, Any]:
    rows = user.get("commitment_candidates") or []
    result: dict[str, Any] = {"json_ok": False}
    try:
        proposal = parse_proposal(content, allow_commitments=True, commitment_candidates=rows)
    except (json.JSONDecodeError, ValueError) as exc:
        result["parse_error"] = f"{type(exc).__name__}: {exc}"[:300]
        return result
    known = {c.get("objective_id") for c in user.get("candidates") or []}
    plan_ids = [e.objective_id for e in proposal.objective_plan]
    errors = [r.error for r in proposal.commitment_rejections]
    result.update(
        json_ok=True,
        eligible_candidates=len(rows),
        commitments=[c.objective_id for c in proposal.commitments],
        commitment_rejections=errors,
        required_missing=any(e.startswith(COMMITMENTS_REQUIRED) for e in errors),
        plan_ids_known=all(pid in known for pid in plan_ids),
        plan_len=len(plan_ids),
    )
    result["valid_proposal"] = bool(
        result["plan_ids_known"] and plan_ids and (proposal.commitments or not rows)
    )
    return result


async def _call(settings: Settings, label: str, name: str) -> dict[str, Any]:
    transcript = json.loads((STAMP / "work" / "transcripts" / f"{name}.json").read_text(encoding="utf-8"))
    request = rebuild_request(transcript)
    user = json.loads(request["messages"][1]["content"])
    row: dict[str, Any] = {"round": label, "call": name, "ts": time.time()}
    try:
        completed = await _openrouter_complete(settings, request)
    except CouncilOutputTruncatedError as exc:
        row.update(outcome=MODEL_OUTPUT_TRUNCATED, error=str(exc), cost_usd=PER_CALL_BOUND_USD)
        return row
    except Exception as exc:  # noqa: BLE001 - recorded, never retried
        row.update(outcome="PROVIDER_ERROR", error=f"{type(exc).__name__}: {exc}"[:300], cost_usd=0.0)
        return row
    usage = (completed.raw_dump or {}).get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    message = ((completed.raw_dump or {}).get("choices") or [{}])[0].get("message") or {}
    row.update(
        outcome=MODEL_OUTPUT_TRUNCATED if completed.finish_reason == "length" else "completed",
        finish_reason=completed.finish_reason,
        input_tokens=completed.input_tokens,
        output_tokens=completed.output_tokens,
        reasoning_tokens=details.get("reasoning_tokens"),
        reasoning_chars=len(str(message.get("reasoning") or "")),
        content_chars=len(completed.content),
        cost_usd=completed.reported_cost_usd,
        latency_ms=round(completed.latency_ms),
        provider=completed.provider,
        model=completed.resolved_model,
        content=completed.content,
    )
    row.update(_evaluate(completed.content, user))
    return row


async def main() -> int:
    label, names = sys.argv[1], sys.argv[2:]
    settings = Settings()
    if not settings.openrouter_api_key:
        print("no OpenRouter key in settings")
        return 3
    LOG.parent.mkdir(parents=True, exist_ok=True)
    for name in names:
        history = _history()
        spent = sum(float(r.get("cost_usd") or PER_CALL_BOUND_USD) for r in history)
        if len(history) >= MAX_CALLS or spent + PER_CALL_BOUND_USD > MAX_COST_USD:
            print(f"CAP REACHED calls={len(history)} spent={spent:.6f}; skipping {name}")
            return 2
        row = await _call(settings, label, name)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        brief = {k: v for k, v in row.items() if k != "content"}
        print(json.dumps(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
