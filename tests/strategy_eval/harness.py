"""Tier-1 / Tier-2 strategic quality harness (P50-02).

Tier-1: FakeGrand / FakeCommander — CI gate.
Tier-2: real OpenRouter with ≤$5 budget (abort at $4.50) — recorded, not CI gate.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tests.strategy_eval.fake_providers import (
    FakeCommanderProvider,
    FakeGrandProvider,
    ProviderResult,
    StrategyPairCase,
    compile_prompt,
    prompt_fingerprint,
)

ARTIFACT_ROOT = Path("artifacts/pre50/strategic_quality")
LIVE_DIR = ARTIFACT_ROOT / "live_model_eval"

BUDGET_USD = 5.0
ABORT_USD = 4.50


@dataclass
class SpendLedger:
    entries: list[dict[str, Any]] = field(default_factory=list)
    cumulative_usd: float = 0.0
    aborted: bool = False
    abort_reason: str | None = None

    def record(self, *, case_id: str, model: str, cost_usd: float, usage: dict[str, Any]) -> bool:
        """Record spend; return False if abort threshold reached (caller must stop)."""
        self.cumulative_usd += float(cost_usd)
        self.entries.append(
            {
                "case_id": case_id,
                "model": model,
                "cost_usd": float(cost_usd),
                "usage": usage,
                "cumulative_usd": self.cumulative_usd,
                "ts": time.time(),
            }
        )
        if self.cumulative_usd >= ABORT_USD:
            self.aborted = True
            self.abort_reason = f"spend_abort_at_{ABORT_USD}"
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "budget_usd": BUDGET_USD,
            "abort_usd": ABORT_USD,
            "cumulative_usd": self.cumulative_usd,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "entries": list(self.entries),
        }


def build_grand_pair_cases(count: int = 25) -> list[StrategyPairCase]:
    cases: list[StrategyPairCase] = []
    for i in range(count):
        food = 2.0 + (i % 5)
        cases.append(
            StrategyPairCase(
                case_id=f"GRAND-{i:03d}",
                layer="GRAND",
                state={
                    "day": float(i + 1),
                    "population": 3 + (i % 4),
                    "food_days": food,
                    "under_attack": i % 7 == 0,
                    "medicine": 2 if i % 3 else 0,
                },
                required_goal_categories=["SURVIVAL"],
                expected_stable_fields=["doctrine_status"],
                expected_changed_fields=["food_reserve_days"] if i % 2 == 0 else [],
            )
        )
    return cases


def build_commander_pair_cases(count: int = 30) -> list[StrategyPairCase]:
    cases: list[StrategyPairCase] = []
    cats = ["SURVIVAL", "INFRASTRUCTURE", "ECONOMY", "TECHNOLOGY", "COMBAT_DEFENSE"]
    for i in range(count):
        required = [cats[i % len(cats)], cats[(i + 1) % len(cats)], cats[(i + 2) % len(cats)]]
        cases.append(
            StrategyPairCase(
                case_id=f"CMD-{i:03d}",
                layer="COMMANDER",
                state={
                    "day": float(1 + i),
                    "food_days": 3.0 + (i % 6),
                    "population": 3 + (i % 5),
                    "medicine": i % 4,
                    "block_research": i % 5 == 0,
                },
                required_goal_categories=required[:1],
                expected_stable_fields=["epoch_id"],
            )
        )
    return cases


def run_tier1(
    *,
    grand_count: int = 25,
    commander_count: int = 30,
) -> dict[str, Any]:
    grand = FakeGrandProvider()
    commander = FakeCommanderProvider()
    grand_results: list[ProviderResult] = []
    cmd_results: list[ProviderResult] = []

    for case in build_grand_pair_cases(grand_count):
        first = grand.decide(case)
        # Metamorphic stability: identical state → identical fingerprint.
        second = grand.decide(case)
        if first.prompt_fingerprint != second.prompt_fingerprint:
            first.assertions_ok = False
            first.assertion_notes.append("metamorphic_fingerprint_mismatch")
        # Structured changed/stable fields vs prior when requested.
        if case.expected_changed_fields or case.expected_stable_fields:
            prior = dict(first.output)
            if case.expected_changed_fields:
                prior["food_reserve_days"] = float(prior.get("food_reserve_days") or 0) + 1.0
            case.prior_output = prior
            # Re-script without prior mutation of fixture — check stable only on fresh decide.
            stable_check = grand.decide(
                StrategyPairCase(
                    case_id=case.case_id,
                    layer=case.layer,
                    state=case.state,
                    required_goal_categories=case.required_goal_categories,
                    expected_stable_fields=case.expected_stable_fields,
                    prior_output={k: first.output.get(k) for k in case.expected_stable_fields},
                )
            )
            if not stable_check.assertions_ok:
                first.assertions_ok = False
                first.assertion_notes.extend(stable_check.assertion_notes)
        grand_results.append(first)

    for case in build_commander_pair_cases(commander_count):
        first = commander.decide(case)
        second = commander.decide(case)
        if first.prompt_fingerprint != second.prompt_fingerprint:
            first.assertions_ok = False
            first.assertion_notes.append("metamorphic_fingerprint_mismatch")
        cmd_results.append(first)

    grand_ok = sum(1 for r in grand_results if r.assertions_ok)
    cmd_ok = sum(1 for r in cmd_results if r.assertions_ok)
    report = {
        "tier": 1,
        "grand": {
            "count": len(grand_results),
            "passed": grand_ok,
            "failed": len(grand_results) - grand_ok,
            "results": [_result_dict(r) for r in grand_results],
        },
        "commander": {
            "count": len(cmd_results),
            "passed": cmd_ok,
            "failed": len(cmd_results) - cmd_ok,
            "results": [_result_dict(r) for r in cmd_results],
        },
        "metamorphic_stability": "identical compiled prompt fingerprint for identical state",
        "ok": grand_ok == len(grand_results) and cmd_ok == len(cmd_results),
    }
    return report


def _result_dict(result: ProviderResult) -> dict[str, Any]:
    return {
        "case_id": result.case_id,
        "layer": result.layer,
        "prompt_fingerprint": result.prompt_fingerprint,
        "assertions_ok": result.assertions_ok,
        "assertion_notes": list(result.assertion_notes),
        "output_keys": sorted(result.output.keys()),
    }


def estimate_cost_usd(
    *,
    prompt_tokens: int,
    completion_tokens: int,
    pricing: dict[str, Any] | None,
) -> float:
    """Estimate USD from OpenRouter /models pricing fields when present."""
    if not pricing:
        # Conservative fallback when pricing row missing — still track usage.
        return (prompt_tokens * 0.5 + completion_tokens * 1.5) / 1_000_000.0
    prompt_price = float(pricing.get("prompt") or pricing.get("input") or 0.0)
    completion_price = float(pricing.get("completion") or pricing.get("output") or 0.0)
    # OpenRouter often quotes per-token already as dollars.
    return prompt_tokens * prompt_price + completion_tokens * completion_price


def cloud_credentials_present() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENROUTER_API_KEY"))


def run_tier2(
    *,
    grand_sample: int = 8,
    commander_sample: int = 10,
    stability_repeats: int = 5,
) -> dict[str, Any]:
    """Real OpenRouter sample. Aborts at $4.50 cumulative. Never unbounded retry."""
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    ledger = SpendLedger()
    if not cloud_credentials_present():
        report = {
            "tier": 2,
            "status": "NOT_RUN",
            "reason": "credentials_missing",
            "harness_ready": True,
            "budget_usd": BUDGET_USD,
            "abort_usd": ABORT_USD,
            "ledger": ledger.to_dict(),
        }
        (LIVE_DIR / "TIER2_REPORT.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        return report

    try:
        from rimplayer.config import Settings
        from rimplayer.planner.cloud import has_cloud_credentials
        from rimplayer.planner.openrouter_client import persistent_openrouter_client
    except Exception as exc:  # noqa: BLE001 — classify provider failure
        report = {
            "tier": 2,
            "status": "PROVIDER_FAILURE",
            "reason": f"import:{type(exc).__name__}",
            "harness_ready": True,
            "ledger": ledger.to_dict(),
        }
        (LIVE_DIR / "TIER2_REPORT.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        return report

    settings = Settings()
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        report = {
            "tier": 2,
            "status": "NOT_RUN",
            "reason": "settings_cloud_disabled_or_credentials_missing",
            "harness_ready": True,
            "ledger": ledger.to_dict(),
        }
        (LIVE_DIR / "TIER2_REPORT.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        return report

    # Live path: one-shot samples with budget guard (no retry loop).
    results: list[dict[str, Any]] = []
    pricing_cache: dict[str, Any] = {}
    try:
        client, timeout = persistent_openrouter_client(settings)
        pricing_cache = _fetch_pricing(client)
    except Exception as exc:  # noqa: BLE001
        report = {
            "tier": 2,
            "status": "PROVIDER_FAILURE",
            "reason": f"client:{type(exc).__name__}:{exc}"[:200],
            "harness_ready": True,
            "ledger": ledger.to_dict(),
        }
        (LIVE_DIR / "TIER2_REPORT.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        return report

    cases = [
        *[(c, "GRAND", settings.grand_strategy_model) for c in build_grand_pair_cases(grand_sample)],
        *[
            (c, "COMMANDER", settings.commander_model)
            for c in build_commander_pair_cases(commander_sample)
        ],
    ]
    # Stability 5×2 per layer (fingerprint of compiled prompt only — no extra spend).
    for layer in ("GRAND", "COMMANDER"):
        state = {"day": 1.0, "population": 3, "food_days": 5.0}
        fps = [prompt_fingerprint(compile_prompt(layer, state)) for _ in range(stability_repeats)]
        results.append(
            {
                "kind": "metamorphic_stability",
                "layer": layer,
                "repeats": stability_repeats,
                "identical": len(set(fps)) == 1,
                "fingerprint": fps[0],
            }
        )

    for case, layer, model in cases:
        if ledger.aborted:
            break
        prompt = compile_prompt(layer, case.state)
        try:
            response = _one_shot_completion(client, timeout, model=model, prompt=prompt)
        except Exception as exc:  # noqa: BLE001 — classify, do not retry
            results.append(
                {
                    "case_id": case.case_id,
                    "layer": layer,
                    "status": "PROVIDER_FAILURE",
                    "reason": f"{type(exc).__name__}"[:120],
                }
            )
            continue
        usage = response.get("usage") or {}
        cost = float(usage.get("cost") or 0.0)
        if cost <= 0:
            cost = estimate_cost_usd(
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                pricing=pricing_cache.get(model),
            )
        cont = ledger.record(case_id=case.case_id, model=model, cost_usd=cost, usage=usage)
        results.append(
            {
                "case_id": case.case_id,
                "layer": layer,
                "status": "OK",
                "model": model,
                "cost_usd": cost,
                "usage": usage,
            }
        )
        if not cont:
            break

    status = "ABORTED_BUDGET" if ledger.aborted else "COMPLETED"
    if ledger.cumulative_usd > BUDGET_USD:
        status = "BUDGET_EXCEEDED"
    report = {
        "tier": 2,
        "status": status,
        "harness_ready": True,
        "results": results,
        "ledger": ledger.to_dict(),
    }
    (LIVE_DIR / "TIER2_REPORT.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (LIVE_DIR / "spend_ledger.json").write_text(
        json.dumps(ledger.to_dict(), indent=2), encoding="utf-8"
    )
    return report


def _fetch_pricing(client: Any) -> dict[str, Any]:
    """Best-effort GET /models pricing map keyed by model id."""
    try:
        models = client.models.list()
        rows = getattr(models, "data", None) or []
        out: dict[str, Any] = {}
        for row in rows:
            mid = getattr(row, "id", None) or (row.get("id") if isinstance(row, dict) else None)
            pricing = getattr(row, "pricing", None)
            if pricing is None and isinstance(row, dict):
                pricing = row.get("pricing")
            if mid and pricing is not None:
                if hasattr(pricing, "model_dump"):
                    pricing = pricing.model_dump()
                out[str(mid)] = pricing
        return out
    except Exception:  # noqa: BLE001
        return {}


def _one_shot_completion(client: Any, timeout: Any, *, model: str, prompt: str) -> dict[str, Any]:
    """Single completion — caller owns budget abort; no retry loop."""
    import asyncio

    async def _call() -> dict[str, Any]:
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt[:4000]}],
            max_completion_tokens=256,
            timeout=timeout,
        )
        usage = getattr(response, "usage", None)
        usage_dict: dict[str, Any] = {}
        if usage is not None:
            usage_dict = {
                "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                "cost": float(getattr(usage, "cost", 0) or 0),
            }
        text = ""
        if getattr(response, "choices", None):
            text = response.choices[0].message.content or ""
        return {"text": text, "usage": usage_dict, "model": getattr(response, "model", model)}

    return asyncio.get_event_loop().run_until_complete(_call())


def write_tier1_artifacts(report: dict[str, Any]) -> Path:
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    path = ARTIFACT_ROOT / "TIER1_REPORT.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
