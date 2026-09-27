#!/usr/bin/env python3
"""GRAND-MODEL-SPACE-BUNNY-01 end-to-end runner (NOT_PRODUCT).

Offline OpenRouter Grand benchmark only. No RimWorld / RIMAPI / Commander /
Needle / Gate 9B / soak / SYN-REPLAY / judge LLM.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from tools.grand_model_space_bunny import (  # noqa: E402
    CONCURRENCY,
    CONCURRENCY_CAP,
    DATASET_SHA256,
    DISCOVERED_BASELINE,
    EXPECTED_CASES,
    GLOBAL_OPENROUTER_MODEL,
    HISTORICAL_BLOCKED_MODEL,
    NOT_PRODUCT,
    RETIRED,
    TARGET_MODEL,
    TASK_ID,
)
from tools.grand_model_space_bunny.dossiers import (  # noqa: E402
    build_all_dossiers,
    build_one_dossier,
)
from tools.grand_model_space_bunny.harness import call_grand_case  # noqa: E402
from tools.grand_model_space_bunny.kpis import (  # noqa: E402
    compute_kpis,
    failure_taxonomy,
    write_call_results,
    write_counterfactual_review,
    write_report,
    write_sample_outputs,
)
from tools.grand_model_space_bunny.manifest import (  # noqa: E402
    build_case_manifest,
    freeze_manifest,
    select_preflight_case_ids,
)
from tools.grand_model_space_bunny.paths import (  # noqa: E402
    ARTIFACTS_ROOT,
    now_iso,
    sha256_file,
    utc_stamp,
    verify_f4_lock,
    write_json,
)
from tools.grand_model_space_bunny.store import BenchmarkStore  # noqa: E402

assert NOT_PRODUCT
REPO_ROOT = ROOT


def _env_grand_model() -> str | None:
    env_path = REPO_ROOT / ".env"
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        if raw.upper().startswith("GRAND_STRATEGY_MODEL="):
            return raw.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _ensure_env_grand_model(target: str) -> dict[str, Any]:
    """Read-only Grand model lookup. Never rewrite .env (Space Bunny retired)."""
    del target
    env_path = REPO_ROOT / ".env"
    current = _env_grand_model()
    return {
        "ENV_GRAND_MODEL": current,
        "env_action": "read_only_retired",
        "env_path_present": env_path.is_file(),
    }


def resolve_effective_model() -> dict[str, Any]:
    from rimplayer.config import Settings
    from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL
    from rimplayer.strategy.commander import COMMANDER_MODEL

    env_info = _ensure_env_grand_model(TARGET_MODEL)
    settings = Settings()
    effective = (settings.grand_strategy_model or "").strip()
    code_default = Settings.model_fields["grand_strategy_model"].default
    payload = {
        "CODE_DEFAULT_GRAND_MODEL": code_default,
        "CLIENT_CONSTANT": GRAND_STRATEGY_MODEL,
        "ENV_GRAND_MODEL": env_info["ENV_GRAND_MODEL"],
        "env_action": env_info["env_action"],
        "EFFECTIVE_GRAND_MODEL": effective,
        "commander_model_effective": settings.commander_model,
        "commander_model_const": COMMANDER_MODEL,
        "openrouter_model_effective": settings.openrouter_model,
        "openrouter_model_default": Settings.model_fields["openrouter_model"].default,
        "commander_unchanged": settings.commander_model == COMMANDER_MODEL
        and Settings.model_fields["commander_model"].default == COMMANDER_MODEL,
        "openrouter_unchanged": settings.openrouter_model == GLOBAL_OPENROUTER_MODEL,
        "gate_pass": effective == TARGET_MODEL,
        "resolved_at": now_iso(),
    }
    return payload


def write_discovery(out_dir: Path, f4: dict[str, Any]) -> dict[str, Any]:
    discovery = {
        "task": TASK_ID,
        "not_product": True,
        "REQUESTED_OPERATOR_TRANSITION": "replace Grand from Luna to Space Bunny",
        "DISCOVERED_ACTUAL_GRAND_BASELINE": DISCOVERED_BASELINE,
        "ACTUAL_CODE_TRANSITION": f"{DISCOVERED_BASELINE} → {TARGET_MODEL}",
        "GLOBAL_OPENROUTER_MODEL": GLOBAL_OPENROUTER_MODEL,
        "MODEL_BASELINE_DISCREPANCY": True,
        "eligible_grand_cases": EXPECTED_CASES,
        "dataset_sha256": DATASET_SHA256,
        "f4": f4,
        "prompt_schema": "GrandStrategyWirePlan via grand_request_body / request_grand_plan",
        "validation": "parse + wire schema + wire_to_grand_plan domain conversion",
        "no_rimworld": True,
        "no_commander_needle": True,
        "created_at": now_iso(),
    }
    write_json(out_dir / "DISCOVERY.json", discovery)
    return discovery


def load_dossier_meta(out_dir: Path) -> dict[str, dict[str, Any]]:
    index = json.loads((out_dir / "DOSSIER_INDEX.json").read_text(encoding="utf-8"))
    return {c["case_id"]: c for c in index["cases"]}


async def run_cases(
    *,
    settings: Any,
    cases: list[dict[str, Any]],
    dossier_meta: dict[str, dict[str, Any]],
    store: BenchmarkStore,
    phase: str,
    concurrency: int,
    completer: Any | None = None,
    paid: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    sem = asyncio.Semaphore(max(1, min(concurrency, CONCURRENCY_CAP)))
    results: list[dict[str, Any]] = []
    resumed = 0
    lock = asyncio.Lock()

    async def one(case: dict[str, Any]) -> None:
        nonlocal resumed
        meta = dossier_meta[case["case_id"]]
        input_hash = meta["input_hash"]
        prior = store.get_success(case["case_id"], input_hash, TARGET_MODEL)
        if prior is not None:
            async with lock:
                resumed += 1
                tagged = {**prior, "resumed": True, "phase": prior.get("phase", phase)}
                results.append(tagged)
            return
        async with sem:
            built = build_one_dossier(case)
            result = await call_grand_case(
                settings=settings,
                dossier=built["dossier"],
                case=case,
                input_hash=input_hash,
                stamp=built["stamp"],
                map_id=built["map_id"],
                phase=phase,
                completer=completer,
            )
            result["tags"] = case.get("tags") or []
            result["paid"] = paid if completer is None else False
            if completer is not None:
                result["paid"] = False
            store.checkpoint(
                case_id=case["case_id"],
                input_hash=input_hash,
                requested_model=TARGET_MODEL,
                logical_id=case["logical_id"],
                status=result["status"] if result.get("OUTPUT_CONTRACT_VALID") else "failed",
                paid=bool(result.get("paid")),
                phase=phase,
                result=result,
                created_at=now_iso(),
            )
            # Normalize status
            if result.get("OUTPUT_CONTRACT_VALID"):
                result["status"] = "success"
            async with lock:
                results.append(result)

    await asyncio.gather(*(one(c) for c in cases))
    results.sort(key=lambda r: r["case_id"])
    return results, resumed


def print_console_summary(
    *,
    out_dir: Path,
    model_change: dict[str, Any],
    kpis: dict[str, Any],
    preflight: dict[str, Any],
    completed: int,
    store_meta: dict[str, Any],
) -> None:
    print()
    print("=" * 72)
    print("FINAL CONSOLE SUMMARY")
    print("=" * 72)
    print(f"TASK: {TASK_ID}")
    print(f"ARTIFACT: {out_dir}")
    print(f"EFFECTIVE_GRAND_MODEL: {model_change.get('EFFECTIVE_GRAND_MODEL')}")
    print(f"REQUESTED_MODEL: {TARGET_MODEL}")
    print(f"CASES_COMPLETED: {completed}/{EXPECTED_CASES}")
    print(f"OUTPUT_CONTRACT_VALID_rate: {kpis.get('OUTPUT_CONTRACT_VALID_rate')}")
    print(f"SAME_MATERIAL_OFFLINE_VALID_rate: {kpis.get('SAME_MATERIAL_OFFLINE_VALID_rate')}")
    print(f"OFFLINE_INSTALLABLE_rate: {kpis.get('OFFLINE_INSTALLABLE_rate')}")
    print(f"LATENCY_P50_MS: {kpis.get('latency_ms', {}).get('p50')}")
    print(f"LATENCY_P95_MS: {kpis.get('latency_ms', {}).get('p95')}")
    print(f"COST_TOTAL_USD: {kpis.get('cost_usd', {}).get('total')}")
    print(f"COST_PREFLIGHT_5: {preflight.get('actual_cost_5')}")
    print(f"COST_PROJECTED_300: {preflight.get('projected_total_cost_300')}")
    print(f"SCHEMA_VALID_OUTPUTS_PER_USD: {kpis.get('SCHEMA_VALID_OUTPUTS_PER_USD')}")
    print(f"PRODUCTION_VALID_OUTPUTS_PER_USD: {kpis.get('PRODUCTION_VALID_OUTPUTS_PER_USD')}")
    print(f"SCHEMA_VALID_OUTPUTS_PER_MINUTE: {kpis.get('SCHEMA_VALID_OUTPUTS_PER_MINUTE')}")
    print(f"PRODUCTION_VALID_OUTPUTS_PER_MINUTE: {kpis.get('PRODUCTION_VALID_OUTPUTS_PER_MINUTE')}")
    print(f"MODEL_COMPATIBILITY: {kpis.get('MODEL_COMPATIBILITY')}")
    print(f"DUPLICATE_PAID_SUCCESS_CALLS: {store_meta.get('DUPLICATE_PAID_SUCCESS_CALLS')}")
    print("REAL_GRAND_INSTALL: UNPROVEN (unchanged; offline run must not upgrade)")
    print("=" * 72)


def update_project_state(out_dir: Path, model_change: dict[str, Any], kpis: dict[str, Any]) -> None:
    path = REPO_ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    section = f"""## GRAND-MODEL-SPACE-BUNNY-01

- Status: `COMPLETE` (NOT_PRODUCT offline OpenRouter Grand benchmark)
- EFFECTIVE_GRAND_MODEL: `{model_change.get("EFFECTIVE_GRAND_MODEL")}`
- Artifact: `{out_dir.relative_to(REPO_ROOT).as_posix()}`
- Cases: {kpis.get("cases")}/{EXPECTED_CASES} completed
- OUTPUT_CONTRACT_VALID_rate: {kpis.get("OUTPUT_CONTRACT_VALID_rate")}
- SAME_MATERIAL_OFFLINE_VALID_rate: {kpis.get("SAME_MATERIAL_OFFLINE_VALID_rate")}
- OFFLINE_INSTALLABLE_rate: {kpis.get("OFFLINE_INSTALLABLE_rate")}
- Latency p50/p95 ms: {kpis.get("latency_ms", {}).get("p50")} / {kpis.get("latency_ms", {}).get("p95")}
- Tokens (mean in/out): {kpis.get("tokens", {}).get("input_mean")} / {kpis.get("tokens", {}).get("output_mean")}
- Cost total USD: {kpis.get("cost_usd", {}).get("total")}
- CF contract rate: {kpis.get("cf_contract_valid_rate")}
- SCHEMA_VALID_OUTPUTS_PER_USD: {kpis.get("SCHEMA_VALID_OUTPUTS_PER_USD")}
- PRODUCTION_VALID_OUTPUTS_PER_USD: {kpis.get("PRODUCTION_VALID_OUTPUTS_PER_USD")}
- SCHEMA_VALID_OUTPUTS_PER_MINUTE: {kpis.get("SCHEMA_VALID_OUTPUTS_PER_MINUTE")}
- PRODUCTION_VALID_OUTPUTS_PER_MINUTE: {kpis.get("PRODUCTION_VALID_OUTPUTS_PER_MINUTE")}
- MODEL_COMPATIBILITY: `{kpis.get("MODEL_COMPATIBILITY")}`
- REAL_GRAND_INSTALL: unchanged (`UNPROVEN`) — offline run must not upgrade live install status
- Next: operator KPI review of Space Bunny absolute rates (no fabricated Luna/Sol comparison)

"""
    marker = "## GRAND-MODEL-SPACE-BUNNY-01"
    if marker in text:
        # Replace existing section through next ## or EOF
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        # Insert after LIVE-HIERARCHY-CONFIRM-01 block if present, else append
        anchor = "## SYN-00 HISTORICAL-CORPUS"
        if anchor in text:
            text = text.replace(anchor, section + anchor, 1)
        else:
            text = text.rstrip() + "\n\n" + section
    # Bump last-updated line lightly
    text = re.sub(
        r"(Last updated: )[0-9]{4}-[0-9]{2}-[0-9]{2}",
        r"\g<1>2026-09-24",
        text,
        count=1,
    )
    path.write_text(text, encoding="utf-8")


async def async_main(args: argparse.Namespace) -> int:
    stamp = args.stamp or utc_stamp()
    out_dir = Path(args.out_dir) if args.out_dir else ARTIFACTS_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[{TASK_ID}] artifact dir: {out_dir}")

    # --- SB-01 Discovery ---
    f4 = verify_f4_lock()
    discovery = write_discovery(out_dir, f4)

    # --- SB-02 Model change + hard gate ---
    if args.force_grand_model:
        # Process-local Settings override (does not rewrite code defaults / .env).
        os.environ["GRAND_STRATEGY_MODEL"] = args.force_grand_model
    model_change = resolve_effective_model()
    if args.force_grand_model:
        model_change["force_grand_model"] = args.force_grand_model
        model_change["EFFECTIVE_GRAND_MODEL"] = args.force_grand_model
        model_change["gate_pass"] = args.force_grand_model == TARGET_MODEL
    write_json(out_dir / "MODEL_CHANGE.json", model_change)
    if not model_change["gate_pass"] and not args.force_grand_model:
        write_json(
            out_dir / "MODEL_COMPATIBILITY_BLOCKER.json",
            {
                "reason": "EFFECTIVE_GRAND_MODEL mismatch",
                "effective": model_change["EFFECTIVE_GRAND_MODEL"],
                "required": TARGET_MODEL,
            },
        )
        print("BLOCKED: EFFECTIVE_GRAND_MODEL != stealth/space-bunny-alpha")
        print(f"  effective={model_change['EFFECTIVE_GRAND_MODEL']}")
        return 2
    if args.force_grand_model and args.force_grand_model != TARGET_MODEL:
        print("BLOCKED: --force-grand-model must equal stealth/space-bunny-alpha")
        return 2
    if not model_change["commander_unchanged"] or not model_change["openrouter_unchanged"]:
        print("BLOCKED: Commander or OPENROUTER_MODEL changed unexpectedly")
        return 2
    print(f"EFFECTIVE_GRAND_MODEL gate PASS: {model_change['EFFECTIVE_GRAND_MODEL']}")

    if args.relax_require_parameters:
        from rimplayer.planner import openrouter_client as or_client

        patched = dict(or_client.PROVIDER_ROUTING)
        patched["require_parameters"] = False
        or_client.PROVIDER_ROUTING = patched
        write_json(
            out_dir / "PROVIDER_ROUTING_OVERRIDE.json",
            {
                "benchmark_only": True,
                "production_source_unchanged": True,
                "override": {"require_parameters": False},
                "reason": (
                    "Production require_parameters=true 404s Space Bunny for "
                    "GrandStrategyWirePlan; override enables quality measurement only."
                ),
            },
        )
        print("BENCHMARK OVERRIDE: PROVIDER_ROUTING.require_parameters=False (in-process)")

    # --- SB-03 Manifest + dossiers (before any paid call) ---
    cases, _ds = build_case_manifest()
    meta = freeze_manifest(out_dir, cases)
    print(f"CASE_MANIFEST frozen: {meta['case_count']} sha={meta['manifest_sha256'][:12]}…")

    dossier_summary = build_all_dossiers(cases, out_dir)
    print(f"DOSSIERS_BUILT={dossier_summary['DOSSIERS_BUILT']}")
    if not dossier_summary["ok"] or dossier_summary["DOSSIERS_BUILT"] != EXPECTED_CASES:
        write_json(
            out_dir / "DOSSIER_BUILD_STOP.json",
            dossier_summary,
        )
        print("STOP: DOSSIERS_BUILT != 300 — no paid OpenRouter calls")
        return 3

    dossier_meta = load_dossier_meta(out_dir)
    by_id = {c["case_id"]: c for c in cases}

    from rimplayer.config import Settings
    from rimplayer.planner.cloud import has_cloud_credentials

    settings = Settings()
    if args.force_grand_model:
        settings.grand_strategy_model = args.force_grand_model
    if not args.dry_run and (
        not settings.cloud_enabled or not has_cloud_credentials(settings)
    ):
        print("BLOCKED: no OpenRouter credentials")
        return 4
    # Re-assert gate immediately before paid work
    if (settings.grand_strategy_model or "").strip() != TARGET_MODEL:
        print("BLOCKED: Settings.grand_strategy_model drifted before paid calls")
        return 2

    store = BenchmarkStore(out_dir / "benchmark.sqlite")
    store.set_meta("dataset_sha256", DATASET_SHA256)
    store.set_meta("requested_model", TARGET_MODEL)
    completer = None
    paid = True
    if args.dry_run:
        paid = False
        completer = _make_fake_completer()

    concurrency = max(1, min(int(args.concurrency), CONCURRENCY_CAP))

    # --- SB-05 Cost preflight (5 cases) ---
    preflight_ids = select_preflight_case_ids(cases)
    write_json(out_dir / "PREFLIGHT_CASE_IDS.json", {"case_ids": preflight_ids})
    preflight_cases = [by_id[i] for i in preflight_ids]
    print(f"Cost preflight cases: {preflight_ids}")
    pre_results, pre_resumed = await run_cases(
        settings=settings,
        cases=preflight_cases,
        dossier_meta=dossier_meta,
        store=store,
        phase="preflight",
        concurrency=min(concurrency, 2),
        completer=completer,
        paid=paid,
    )
    costs = [
        float(r["cost_usd"])
        for r in pre_results
        if isinstance(r.get("cost_usd"), (int, float))
    ]
    actual_5 = sum(costs) if costs else None
    projected = (actual_5 / len(costs) * EXPECTED_CASES) if costs else None
    preflight = {
        "case_ids": preflight_ids,
        "results_n": len(pre_results),
        "actual_cost_5": actual_5,
        "projected_total_cost_300": projected,
        "cost_samples_n": len(costs),
        "resumed_skips": pre_resumed,
        "contract_valid": sum(1 for r in pre_results if r.get("OUTPUT_CONTRACT_VALID")),
        "created_at": now_iso(),
    }
    write_json(out_dir / "COST_PREFLIGHT.json", preflight)
    print()
    print("*" * 72)
    print(f"COST PREFLIGHT actual_cost_5={actual_5}")
    print(f"COST PREFLIGHT projected_total_cost_300={projected}")
    print("*" * 72)
    print()

    max_usd_raw = os.environ.get("GRAND_BENCHMARK_MAX_USD", "").strip()
    if max_usd_raw and projected is not None:
        max_usd = float(max_usd_raw)
        if projected > max_usd:
            msg = {
                "USER_ACTION_REQUIRED": True,
                "TRACK": TASK_ID,
                "WHAT_IS_REQUIRED": (
                    f"Raise GRAND_BENCHMARK_MAX_USD above {projected:.4f} "
                    f"or unset it to authorize the remaining calls"
                ),
                "WHY": "projected_total_cost_300 exceeds GRAND_BENCHMARK_MAX_USD",
                "CURRENT_EVIDENCE": str(out_dir / "COST_PREFLIGHT.json"),
                "WHAT_WILL_HAPPEN_AFTER": "Resume runner to complete remaining 295 cases",
                "projected_total_cost_300": projected,
                "GRAND_BENCHMARK_MAX_USD": max_usd,
            }
            write_json(out_dir / "USER_ACTION_REQUIRED.json", msg)
            print("USER_ACTION_REQUIRED")
            print(f"TRACK: {TASK_ID}")
            print(f"WHAT IS REQUIRED: {msg['WHAT_IS_REQUIRED']}")
            print(f"WHY: {msg['WHY']}")
            return 5

    if args.preflight_only:
        print("preflight_only set — stopping before full run")
        store.close()
        return 0

    # --- SB-06 Full run ---
    remaining = [c for c in cases if c["case_id"] not in set(preflight_ids)]
    # Also re-include preflight in final KPI set via store
    print(f"Full run remaining cases: {len(remaining)} (concurrency={concurrency})")
    full_results, full_resumed = await run_cases(
        settings=settings,
        cases=remaining,
        dossier_meta=dossier_meta,
        store=store,
        phase="full",
        concurrency=concurrency,
        completer=completer,
        paid=paid,
    )

    # Assemble final results: prefer store successes for all 300
    all_results: list[dict[str, Any]] = []
    for c in cases:
        meta_row = dossier_meta[c["case_id"]]
        row = store.get_success(c["case_id"], meta_row["input_hash"], TARGET_MODEL)
        if row is None:
            # Pull latest from store even if failed
            found = None
            for r in store.all_results():
                if r.get("case_id") == c["case_id"]:
                    found = r
            if found is None:
                found = {
                    "case_id": c["case_id"],
                    "status": "missing",
                    "OUTPUT_CONTRACT_VALID": False,
                    "SAME_MATERIAL_OFFLINE_VALID": False,
                    "OFFLINE_INSTALLABLE": False,
                    "tags": c.get("tags") or [],
                }
            all_results.append(found)
        else:
            all_results.append({**row, "tags": c.get("tags") or row.get("tags") or []})

    store_meta = {
        "DUPLICATE_PAID_SUCCESS_CALLS": store.duplicate_paid_success_calls(),
        "resumed_skips": pre_resumed + full_resumed,
        "success_count": store.success_count(),
    }
    store.set_meta("store_meta", store_meta)
    store.close()

    write_call_results(out_dir, all_results)
    kpis = compute_kpis(all_results)
    write_json(out_dir / "KPIS.json", kpis)
    write_json(out_dir / "FAILURE_TAXONOMY.json", failure_taxonomy(all_results))
    write_sample_outputs(out_dir, all_results)
    write_counterfactual_review(out_dir, cases, all_results)
    write_report(
        out_dir,
        discovery=discovery,
        model_change=model_change,
        kpis=kpis,
        preflight=preflight,
        store_meta=store_meta,
    )

    frozen = {
        "task": TASK_ID,
        "status": "COMPLETE",
        "frozen_at": now_iso(),
        "not_product": True,
        "output_dir": out_dir.relative_to(REPO_ROOT).as_posix(),
        "dataset_sha256": DATASET_SHA256,
        "EFFECTIVE_GRAND_MODEL": model_change["EFFECTIVE_GRAND_MODEL"],
        "cases": len(all_results),
        "DOSSIERS_BUILT": EXPECTED_CASES,
        "MODEL_COMPATIBILITY": kpis.get("MODEL_COMPATIBILITY"),
        "OUTPUT_CONTRACT_VALID_rate": kpis.get("OUTPUT_CONTRACT_VALID_rate"),
        "OFFLINE_INSTALLABLE_rate": kpis.get("OFFLINE_INSTALLABLE_rate"),
        "DUPLICATE_PAID_SUCCESS_CALLS": store_meta["DUPLICATE_PAID_SUCCESS_CALLS"],
        "REAL_GRAND_INSTALL_UPGRADED": False,
        "manifest_sha256": meta["manifest_sha256"],
        "kpis_sha256": sha256_file(out_dir / "KPIS.json"),
    }
    write_json(out_dir / "FROZEN.json", frozen)

    if not args.skip_project_state:
        update_project_state(out_dir, model_change, kpis)

    # Leave Grand configured as Space Bunny (already true unless BLOCKED)
    final_settings = Settings()
    print(
        f"Post-run Grand remains: {final_settings.grand_strategy_model} "
        f"(leave as Space Bunny unless BLOCKED)"
    )

    print_console_summary(
        out_dir=out_dir,
        model_change=model_change,
        kpis=kpis,
        preflight=preflight,
        completed=len(all_results),
        store_meta=store_meta,
    )
    # Silence unused
    _ = full_results
    return 0


def _make_fake_completer() -> Any:
    from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
    from rimplayer.grand_strategy.client import _Completion
    from rimplayer.grand_strategy.wire import plan_to_wire
    from rimplayer.strategy.models import PersonalityPreset
    from rimplayer.strategy.profiles import preset_profile

    async def completer(request: dict[str, Any]) -> Any:
        profile = preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2.0)
        plan = baseline_grand_doctrine(
            profile=profile,
            start_tick=0,
            colony_day=0,
            population=3,
            food_days=5.0,
            grand_days=10,
            epoch_days=2,
        )
        content = plan_to_wire(plan).model_dump_json()
        return _Completion(
            content=content,
            input_tokens=100,
            cached_tokens=0,
            output_tokens=50,
            ttft_ms=10.0,
            latency_ms=25.0,
            cost_usd=0.001,
            resolved_model=TARGET_MODEL,
            provider="fake",
            http_status=200,
        )

    return completer


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=TASK_ID)
    p.add_argument("--stamp", default=None)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--concurrency", type=int, default=CONCURRENCY)
    p.add_argument("--preflight-only", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="Fake completer; no OpenRouter")
    p.add_argument("--skip-project-state", action="store_true")
    p.add_argument(
        "--relax-require-parameters",
        action="store_true",
        help=(
            "Benchmark-only: set PROVIDER_ROUTING.require_parameters=False in-process "
            "(does not edit production source). Needed when Space Bunny endpoints omit "
            "structured-output ads and production routing 404s."
        ),
    )
    p.add_argument(
        "--force-grand-model",
        default=None,
        help="Override Settings.grand_strategy_model for this process (bench only).",
    )
    return p


def main() -> int:
    if RETIRED:
        print(
            f"RETIRED: {TASK_ID} closed. Historical blocked model "
            f"{HISTORICAL_BLOCKED_MODEL!r} must not be selected. "
            f"Grand stays {DISCOVERED_BASELINE!r}. "
            "Evidence: artifacts/grand_model_space_bunny_01/20260924T152718Z"
        )
        return 2
    args = build_parser().parse_args()
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
