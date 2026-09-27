"""KPI aggregation + report artifacts for Space Bunny (NOT_PRODUCT)."""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from tools.grand_model_space_bunny import TARGET_MODEL
from tools.grand_model_space_bunny.harness import model_compatibility
from tools.grand_model_space_bunny.paths import now_iso, write_json


def _rate(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return num / den


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    ordered = sorted(vals)
    if len(ordered) == 1:
        return ordered[0]
    k = (len(ordered) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(ordered) - 1)
    if f == c:
        return ordered[f]
    return ordered[f] + (ordered[c] - ordered[f]) * (k - f)


def compute_kpis(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results)
    contract = sum(1 for r in results if r.get("OUTPUT_CONTRACT_VALID"))
    same = sum(1 for r in results if r.get("SAME_MATERIAL_OFFLINE_VALID"))
    installable = sum(1 for r in results if r.get("OFFLINE_INSTALLABLE"))
    model_ok = sum(1 for r in results if r.get("MODEL_RESULT_VALID"))
    mismatch = sum(1 for r in results if r.get("TARGET_MODEL_MISMATCH"))
    fallback = sum(1 for r in results if r.get("fallback_served"))
    cf = [r for r in results if "counterfactual" in (r.get("tags") or [])]

    latencies = [
        float(r["latency_ms"])
        for r in results
        if isinstance(r.get("latency_ms"), (int, float))
    ]
    costs = [
        float(r["cost_usd"])
        for r in results
        if isinstance(r.get("cost_usd"), (int, float))
    ]
    in_tok = [
        int(r["input_tokens"])
        for r in results
        if isinstance(r.get("input_tokens"), int)
    ]
    out_tok = [
        int(r["output_tokens"])
        for r in results
        if isinstance(r.get("output_tokens"), int)
    ]

    total_cost = sum(costs) if costs else None
    total_latency_ms = sum(latencies) if latencies else None
    total_minutes = (total_latency_ms / 60000.0) if total_latency_ms else None

    schema_per_usd: float | str | None
    prod_per_usd: float | str | None
    if total_cost is None or total_cost <= 0:
        schema_per_usd = "UNKNOWN"
        prod_per_usd = "UNKNOWN"
    else:
        schema_per_usd = contract / total_cost
        prod_per_usd = installable / total_cost

    schema_per_min: float | None = None
    prod_per_min: float | None = None
    if total_minutes and total_minutes > 0:
        schema_per_min = contract / total_minutes
        prod_per_min = installable / total_minutes

    return {
        "cases": n,
        "requested_model": TARGET_MODEL,
        "OUTPUT_CONTRACT_VALID_count": contract,
        "OUTPUT_CONTRACT_VALID_rate": _rate(contract, n),
        "SAME_MATERIAL_OFFLINE_VALID_count": same,
        "SAME_MATERIAL_OFFLINE_VALID_rate": _rate(same, n),
        "OFFLINE_INSTALLABLE_count": installable,
        "OFFLINE_INSTALLABLE_rate": _rate(installable, n),
        "MODEL_RESULT_VALID_count": model_ok,
        "MODEL_RESULT_VALID_rate": _rate(model_ok, n),
        "TARGET_MODEL_MISMATCH_count": mismatch,
        "fallback_served_count": fallback,
        "cf_cases": len(cf),
        "cf_contract_valid_rate": _rate(
            sum(1 for r in cf if r.get("OUTPUT_CONTRACT_VALID")), len(cf)
        )
        if cf
        else None,
        "latency_ms": {
            "n": len(latencies),
            "mean": statistics.fmean(latencies) if latencies else None,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
            "max": max(latencies) if latencies else None,
        },
        "tokens": {
            "input_mean": statistics.fmean(in_tok) if in_tok else None,
            "output_mean": statistics.fmean(out_tok) if out_tok else None,
            "input_total": sum(in_tok) if in_tok else None,
            "output_total": sum(out_tok) if out_tok else None,
        },
        "cost_usd": {
            "n_known": len(costs),
            "total": total_cost,
            "mean": statistics.fmean(costs) if costs else None,
        },
        "SCHEMA_VALID_OUTPUTS_PER_USD": schema_per_usd,
        "PRODUCTION_VALID_OUTPUTS_PER_USD": prod_per_usd,
        "SCHEMA_VALID_OUTPUTS_PER_MINUTE": schema_per_min,
        "PRODUCTION_VALID_OUTPUTS_PER_MINUTE": prod_per_min,
        "MODEL_COMPATIBILITY": model_compatibility(results),
        "BASELINE_AVAILABLE": False,
    }


def failure_taxonomy(results: list[dict[str, Any]]) -> dict[str, Any]:
    buckets: dict[str, int] = {}
    samples: dict[str, list[str]] = {}
    for r in results:
        if r.get("OUTPUT_CONTRACT_VALID"):
            continue
        key = str(r.get("failure_class") or r.get("outcome") or "UNKNOWN")[:120]
        buckets[key] = buckets.get(key, 0) + 1
        samples.setdefault(key, [])
        if len(samples[key]) < 5:
            samples[key].append(r.get("case_id", "?"))
    return {"counts": buckets, "samples": samples, "failed": sum(buckets.values())}


def write_call_results(out_dir: Path, results: list[dict[str, Any]]) -> None:
    path = out_dir / "CALL_RESULTS.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def write_sample_outputs(out_dir: Path, results: list[dict[str, Any]]) -> None:
    ok = [r for r in results if r.get("OUTPUT_CONTRACT_VALID")][:5]
    bad = [r for r in results if not r.get("OUTPUT_CONTRACT_VALID")][:5]
    lines = ["# SAMPLE_OUTPUTS", "", "## Contract-valid", ""]
    for r in ok:
        lines.append(
            f"- `{r['case_id']}` model={r.get('response_model')} "
            f"latency_ms={r.get('latency_ms')} thesis={r.get('thesis_preview')!r}"
        )
    lines += ["", "## Failures", ""]
    for r in bad:
        lines.append(
            f"- `{r['case_id']}` class={r.get('failure_class')} outcome={r.get('outcome')!r}"
        )
    (out_dir / "SAMPLE_OUTPUTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_counterfactual_review(
    out_dir: Path, cases: list[dict[str, Any]], results: list[dict[str, Any]]
) -> None:
    by_id = {r["case_id"]: r for r in results}
    pairs: dict[str, list[str]] = {}
    for c in cases:
        pid = c.get("counterfactual_pair_id")
        if pid:
            pairs.setdefault(str(pid), []).append(c["case_id"])
    lines = [
        "# COUNTERFACTUAL_REVIEW",
        "",
        "Frozen pair comparison only — no extra API calls.",
        "",
    ]
    for pid, members in sorted(pairs.items())[:20]:
        lines.append(f"## Pair `{pid}`")
        for mid in members:
            r = by_id.get(mid, {})
            lines.append(
                f"- `{mid}` contract={r.get('OUTPUT_CONTRACT_VALID')} "
                f"installable={r.get('OFFLINE_INSTALLABLE')} "
                f"latency_ms={r.get('latency_ms')} cost={r.get('cost_usd')}"
            )
        lines.append("")
    (out_dir / "COUNTERFACTUAL_REVIEW.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def write_report(
    out_dir: Path,
    *,
    discovery: dict[str, Any],
    model_change: dict[str, Any],
    kpis: dict[str, Any],
    preflight: dict[str, Any],
    store_meta: dict[str, Any],
) -> None:
    lines = [
        "# GRAND-MODEL-SPACE-BUNNY-01 REPORT",
        "",
        f"Generated: {now_iso()}",
        "",
        "## Baseline language",
        "",
        "```",
        f"REQUESTED_OPERATOR_TRANSITION: {discovery.get('REQUESTED_OPERATOR_TRANSITION')}",
        f"DISCOVERED_ACTUAL_GRAND_BASELINE: {discovery.get('DISCOVERED_ACTUAL_GRAND_BASELINE')}",
        f"ACTUAL_CODE_TRANSITION: {discovery.get('ACTUAL_CODE_TRANSITION')}",
        f"GLOBAL OPENROUTER_MODEL: {discovery.get('GLOBAL_OPENROUTER_MODEL')} (unchanged)",
        f"MODEL_BASELINE_DISCREPANCY: {discovery.get('MODEL_BASELINE_DISCREPANCY')}",
        "```",
        "",
        "## Effective model",
        "",
        f"- EFFECTIVE_GRAND_MODEL: `{model_change.get('EFFECTIVE_GRAND_MODEL')}`",
        f"- CODE_DEFAULT: `{model_change.get('CODE_DEFAULT_GRAND_MODEL')}`",
        f"- ENV_GRAND_MODEL: `{model_change.get('ENV_GRAND_MODEL')}`",
        "",
        "## Cost preflight",
        "",
        f"- actual_cost_5: {preflight.get('actual_cost_5')}",
        f"- projected_total_cost_300: {preflight.get('projected_total_cost_300')}",
        "",
        "## KPIs (absolute Space Bunny; no fabricated Luna/Sol comparison)",
        "",
        f"- cases: {kpis.get('cases')}",
        f"- OUTPUT_CONTRACT_VALID_rate: {kpis.get('OUTPUT_CONTRACT_VALID_rate')}",
        f"- SAME_MATERIAL_OFFLINE_VALID_rate: {kpis.get('SAME_MATERIAL_OFFLINE_VALID_rate')}",
        f"- OFFLINE_INSTALLABLE_rate: {kpis.get('OFFLINE_INSTALLABLE_rate')}",
        f"- latency p50/p95: {kpis.get('latency_ms', {}).get('p50')} / {kpis.get('latency_ms', {}).get('p95')}",
        f"- cost total: {kpis.get('cost_usd', {}).get('total')}",
        f"- SCHEMA_VALID_OUTPUTS_PER_USD: {kpis.get('SCHEMA_VALID_OUTPUTS_PER_USD')}",
        f"- PRODUCTION_VALID_OUTPUTS_PER_USD: {kpis.get('PRODUCTION_VALID_OUTPUTS_PER_USD')}",
        f"- SCHEMA_VALID_OUTPUTS_PER_MINUTE: {kpis.get('SCHEMA_VALID_OUTPUTS_PER_MINUTE')}",
        f"- PRODUCTION_VALID_OUTPUTS_PER_MINUTE: {kpis.get('PRODUCTION_VALID_OUTPUTS_PER_MINUTE')}",
        f"- MODEL_COMPATIBILITY: {kpis.get('MODEL_COMPATIBILITY')}",
        "",
        "## Resume / safety",
        "",
        f"- DUPLICATE_PAID_SUCCESS_CALLS: {store_meta.get('DUPLICATE_PAID_SUCCESS_CALLS')}",
        f"- resumed_skips: {store_meta.get('resumed_skips')}",
        "",
        "Do **not** upgrade REAL_GRAND_INSTALL from this offline run.",
        "",
    ]
    (out_dir / "SPACE_BUNNY_01_REPORT.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    write_json(out_dir / "KPIS.json", kpis)
