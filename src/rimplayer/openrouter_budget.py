"""Durable OpenRouter overnight budget guard.

Hard ceiling $6.00 survives process restart by summing provider-call records
in SQLite (council_cycles), never an in-memory-only counter.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

OPENROUTER_OVERNIGHT_BUDGET_USD = 6.00
OPENROUTER_BUDGET_WARNING_USD = 5.00
OPENROUTER_BUDGET_UNCERTAIN_STOP_USD = 5.50

# Frozen closeout pricing for qwen/qwen3.7-flash (USD per 1M tokens).
# Used only when provider does not report cost. Conservative (round up).
FROZEN_MODEL_PRICING: dict[str, dict[str, float]] = {
    "qwen/qwen3.7-flash": {
        "prompt_per_1m": 0.10,
        "completion_per_1m": 0.40,
    },
}

# Conservative bound for the next unpaid call when tokens unknown.
DEFAULT_NEXT_CALL_BOUND_USD = 0.15

CostMethod = Literal[
    "provider_reported",
    "token_estimate",
    "conservative_estimate",
    "unknown_nonzero",
]


@dataclass(frozen=True)
class CallCost:
    usd: float
    method: CostMethod
    input_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None


@dataclass(frozen=True)
class BudgetDecision:
    allowed: bool
    reason: str
    state: str
    current_spend_usd: float
    next_call_bound_usd: float
    remaining_usd: float
    soft_warning: bool


def estimate_call_cost(
    *,
    reported_cost_usd: float | None,
    input_tokens: int | None,
    output_tokens: int | None,
    model: str | None,
) -> CallCost:
    if reported_cost_usd is not None:
        try:
            value = float(reported_cost_usd)
            if value >= 0:
                return CallCost(usd=value, method="provider_reported", model=model,
                                input_tokens=input_tokens, output_tokens=output_tokens)
        except (TypeError, ValueError):
            pass
    pricing = FROZEN_MODEL_PRICING.get(model or "") or FROZEN_MODEL_PRICING.get(
        "qwen/qwen3.7-flash"
    )
    if pricing and input_tokens is not None and output_tokens is not None:
        usd = (
            (max(0, int(input_tokens)) / 1_000_000.0) * pricing["prompt_per_1m"]
            + (max(0, int(output_tokens)) / 1_000_000.0) * pricing["completion_per_1m"]
        )
        # Never treat unknown as zero: if both token counts are 0, still charge a floor.
        if usd <= 0:
            usd = min(DEFAULT_NEXT_CALL_BOUND_USD, 0.01)
        return CallCost(
            usd=usd,
            method="token_estimate",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model=model,
        )
    # Unknown cost is never zero.
    return CallCost(
        usd=DEFAULT_NEXT_CALL_BOUND_USD,
        method="unknown_nonzero" if reported_cost_usd is None else "conservative_estimate",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        model=model,
    )


def next_call_bound_usd(*, model: str | None, known_bound: float | None = None) -> float:
    if known_bound is not None and known_bound > 0:
        return float(known_bound)
    pricing = FROZEN_MODEL_PRICING.get(model or "") or FROZEN_MODEL_PRICING.get(
        "qwen/qwen3.7-flash"
    )
    if pricing:
        # Bound ~150k in + 8k out conservatively for one council call.
        return (
            (150_000 / 1_000_000.0) * pricing["prompt_per_1m"]
            + (8_000 / 1_000_000.0) * pricing["completion_per_1m"]
        )
    return DEFAULT_NEXT_CALL_BOUND_USD


def _parse_usage_blob(raw: object) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def cost_from_cycle_row(row: dict[str, Any]) -> CallCost:
    usage = _parse_usage_blob(row.get("usage_json"))
    call = _parse_usage_blob(row.get("call_record_json"))
    reported = usage.get("reported_cost_usd")
    if reported is None:
        reported = call.get("reported_cost_usd")
    model = (
        usage.get("requested_model")
        or usage.get("response_model")
        or call.get("requested_model")
        or call.get("model")
        or row.get("model")
    )
    return estimate_call_cost(
        reported_cost_usd=float(reported) if reported is not None else None,
        input_tokens=usage.get("input_tokens") or call.get("input_tokens"),
        output_tokens=usage.get("output_tokens") or call.get("output_tokens"),
        model=str(model) if model else None,
    )


def durable_spend_usd(db_path: Path | str, *, run_id: str | None = None) -> dict[str, Any]:
    """Sum spend from durable council_cycles rows. Restart-safe."""
    path = Path(db_path)
    if not path.exists():
        return {
            "reported_spend": 0.0,
            "estimated_spend": 0.0,
            "tracked_spend": 0.0,
            "calls": 0,
            "methods": {},
        }
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        if run_id:
            cur = conn.execute(
                "SELECT usage_json, call_record_json FROM council_cycles WHERE run_id = ?",
                (run_id,),
            )
        else:
            cur = conn.execute("SELECT usage_json, call_record_json FROM council_cycles")
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    reported = 0.0
    estimated = 0.0
    tracked = 0.0
    methods: dict[str, int] = {}
    counted = 0
    for row in rows:
        # Skip rows with no call evidence at all.
        usage = _parse_usage_blob(row.get("usage_json"))
        call = _parse_usage_blob(row.get("call_record_json"))
        if not usage and not call:
            continue
        # Only count rows that look like a provider attempt (tokens/cost/outcome).
        if not any(
            [
                usage.get("reported_cost_usd") is not None,
                call.get("reported_cost_usd") is not None,
                usage.get("total_tokens") is not None,
                call.get("total_tokens") is not None,
                call.get("provider_success") is True,
                call.get("input_tokens") is not None,
            ]
        ):
            continue
        cost = cost_from_cycle_row(row)
        counted += 1
        methods[cost.method] = methods.get(cost.method, 0) + 1
        tracked += cost.usd
        if cost.method == "provider_reported":
            reported += cost.usd
        else:
            estimated += cost.usd
    return {
        "reported_spend": round(reported, 6),
        "estimated_spend": round(estimated, 6),
        "tracked_spend": round(tracked, 6),
        "calls": counted,
        "methods": methods,
    }


def admit_openrouter_call(
    *,
    db_path: Path | str,
    model: str | None,
    run_id: str | None = None,
    known_next_bound: float | None = None,
    budget_usd: float = OPENROUTER_OVERNIGHT_BUDGET_USD,
    warning_usd: float = OPENROUTER_BUDGET_WARNING_USD,
    uncertain_stop_usd: float = OPENROUTER_BUDGET_UNCERTAIN_STOP_USD,
) -> BudgetDecision:
    spend = durable_spend_usd(db_path, run_id=run_id)
    current = float(spend["tracked_spend"])
    bound = next_call_bound_usd(model=model, known_bound=known_next_bound)
    remaining = budget_usd - current
    soft = current >= warning_usd
    confident_bound = known_next_bound is not None and known_next_bound > 0

    if current + bound > budget_usd:
        return BudgetDecision(
            allowed=False,
            reason="OPENROUTER_BUDGET_BLOCKED",
            state="EXHAUSTED" if current >= budget_usd else "BLOCKED_NEXT_CALL",
            current_spend_usd=current,
            next_call_bound_usd=bound,
            remaining_usd=max(0.0, remaining),
            soft_warning=soft,
        )
    if not confident_bound and current >= uncertain_stop_usd:
        return BudgetDecision(
            allowed=False,
            reason="OPENROUTER_BUDGET_BLOCKED",
            state="UNCERTAIN_COST_STOP",
            current_spend_usd=current,
            next_call_bound_usd=bound,
            remaining_usd=max(0.0, remaining),
            soft_warning=True,
        )
    state = "OK"
    if soft:
        state = "WARNING"
    return BudgetDecision(
        allowed=True,
        reason="ADMITTED",
        state=state,
        current_spend_usd=current,
        next_call_bound_usd=bound,
        remaining_usd=max(0.0, remaining),
        soft_warning=soft,
    )


def budget_snapshot(
    *,
    db_path: Path | str,
    model: str | None = "qwen/qwen3.7-flash",
    run_id: str | None = None,
    artifact_path: Path | str | None = None,
) -> dict[str, Any]:
    spend = durable_spend_usd(db_path, run_id=run_id)
    decision = admit_openrouter_call(db_path=db_path, model=model, run_id=run_id)
    snap = {
        "budget_usd": OPENROUTER_OVERNIGHT_BUDGET_USD,
        "warning_usd": OPENROUTER_BUDGET_WARNING_USD,
        "uncertain_stop_usd": OPENROUTER_BUDGET_UNCERTAIN_STOP_USD,
        "reported_spend": spend["reported_spend"],
        "estimated_spend": spend["estimated_spend"],
        "tracked_spend": spend["tracked_spend"],
        "remaining": round(OPENROUTER_OVERNIGHT_BUDGET_USD - spend["tracked_spend"], 6),
        "calls": spend["calls"],
        "pricing_source": "frozen_closeout_FROZEN_MODEL_PRICING",
        "pricing_snapshot": FROZEN_MODEL_PRICING,
        "methods": spend["methods"],
        "last_update": datetime.now(UTC).isoformat(),
        "budget_state": decision.state,
        "next_call_bound_usd": decision.next_call_bound_usd,
        "BUDGET_EXHAUSTED": decision.state in {"EXHAUSTED", "BLOCKED_NEXT_CALL", "UNCERTAIN_COST_STOP"}
        and not decision.allowed,
    }
    if artifact_path is not None:
        path = Path(artifact_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snap, indent=2), encoding="utf-8")
    return snap
