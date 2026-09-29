"""Phase 5D/5E Council ablation harness CLI (ADR-V2_1-HIERARCHY-THAW-07 §8).

  harvest   frozen cases from recorded council_cycles rows (no network)
  estimate  call count / cost for a design (no network)
  pilot     paid calls, hard-capped by CALL_LEDGER.jsonl (never retries)
  score     re-score recorded responses offline and aggregate per arm (no network)

Run from the repo root with PYTHONPATH=src. The API key is read from the environment or ``--env-file``
into this process only; it is never printed or written.
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import hashlib
import json
import os
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from rimplayer.council.ablation import (
    ABLATION_PRICES,
    ARMS,
    DEFAULT_CALL_CAP,
    ArmConfig,
    CallCapReached,
    CallLedger,
    FrozenCase,
    arm_request,
    assert_single_variable,
    estimate_cost_usd,
    frozen_case_from_row,
    jaccard,
    pull_history,
    request_sha,
    score_reply,
    scrub_secrets,
)
from rimplayer.council.typed_output import TypedProposalError

OUT = Path("artifacts/phase5_council")
CASES = OUT / "frozen_cases"
LEDGER = OUT / "CALL_LEDGER.jsonl"


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scrub_secrets(value), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_cases(ids: list[str] | None = None) -> list[FrozenCase]:
    cases = [FrozenCase.from_json(json.loads(p.read_text("utf-8"))) for p in sorted(CASES.glob("*.json"))]
    if ids:
        by_id = {c.case_id: c for c in cases}
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise SystemExit(f"unknown case ids: {missing}")
        return [by_id[i] for i in ids]
    return cases


def cmd_harvest(args: argparse.Namespace) -> None:
    root = Path(args.root)
    index: list[dict[str, Any]] = []
    for path in sorted(glob.glob(str(root / "artifacts" / "**" / "rimplayer.sqlite3"), recursive=True)):
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
            if "council_cycles" not in tables:
                continue
            rows = [dict(r) for r in conn.execute("select * from council_cycles order by game_tick, cycle_id")]
        finally:
            conn.close()
        rel = Path(path).resolve().relative_to(root.resolve()).as_posix()
        digest = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:6]
        label = f"{'_'.join(Path(rel).parts[1:3])}_{digest}"
        for row in rows:
            case = frozen_case_from_row(row, source={"ledger": rel, "label": label})
            if case is None:
                continue
            _write_json(CASES / f"{case.case_id}.json", case.to_json())
            rows_ = case.packet.commitment_candidates or []
            index.append(
                {
                    "case_id": case.case_id,
                    "ledger": rel,
                    "cycle_id": row.get("cycle_id"),
                    "game_tick": row.get("game_tick"),
                    "candidate_domains": [r.get("domain") for r in rows_],
                    "active": len(case.packet.active_commitments or []),
                    "signals": len(case.packet.monitoring_signals or []),
                    "recorded_failure_class": json.loads(row.get("provider_metadata_json") or "{}").get(
                        "failure_class"
                    ),
                }
            )
    _write_json(CASES.parent / "frozen_cases_index.json", {"cases": index, "count": len(index)})
    print(f"harvested {len(index)} frozen cases -> {CASES}")


def _tokens_estimate(case: FrozenCase, arm: ArmConfig) -> int:
    body = arm_request(case, arm)
    chars = sum(len(m["content"]) for m in body["messages"])
    return int(chars / 3.6)


def cmd_estimate(args: argparse.Namespace) -> None:
    cases = load_cases()
    arms = [ARMS[a] for a in args.arms]
    out_tokens = args.output_tokens
    rows = []
    for arm in arms:
        ins = [_tokens_estimate(c, arm) for c in cases]
        mean_in = statistics.mean(ins)
        calls_per_trial = 1.0 if not arm.pull else args.pull_calls
        calls = args.trials * calls_per_trial
        cost = calls * estimate_cost_usd(arm.model, int(mean_in * (1.3 if arm.pull else 1.0)), out_tokens)  # type: ignore[operator]
        rows.append(
            {
                "arm": arm.name,
                "model": arm.model,
                "mean_input_tokens_est": round(mean_in),
                "output_tokens_assumed": out_tokens,
                "trials": args.trials,
                "calls": calls,
                "cost_usd": round(cost, 4),
            }
        )
    total_calls = sum(r["calls"] for r in rows)
    total_cost = sum(r["cost_usd"] for r in rows)
    result = {
        "arms": rows,
        "total_calls": total_calls,
        "total_cost_usd": round(total_cost, 4),
        "prices": ABLATION_PRICES,
    }
    print(json.dumps(result, indent=2))
    if args.out:
        _write_json(Path(args.out), result)


def _env_key(env_file: str | None) -> None:
    if os.environ.get("OPENROUTER_API_KEY") or not env_file:
        return
    value = ""
    for line in Path(env_file).read_text("utf-8-sig").splitlines():
        if line.strip().startswith("OPENROUTER_API_KEY="):
            # dotenv semantics: the last assignment wins.
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
    if value:
        os.environ["OPENROUTER_API_KEY"] = value


async def _send(settings: Any, body: dict[str, Any]) -> Any:
    from rimplayer.council.client import _openrouter_complete

    return await _openrouter_complete(settings, body)


async def _one_call(
    settings: Any, ledger: CallLedger, body: dict[str, Any], meta: dict[str, Any]
) -> tuple[str | None, dict[str, Any]]:
    seq = ledger.reserve(model=body["model"], request_sha256=request_sha(body), **meta)
    started = time.perf_counter()
    try:
        completed = await _send(settings, body)
    except Exception as exc:  # noqa: BLE001 - recorded, never retried
        info = {
            "outcome": f"{type(exc).__name__}: {exc}"[:300],
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        ledger.complete(seq, **meta, **info)
        return None, info
    info = {
        "outcome": "ok",
        "response_model": completed.resolved_model,
        "input_tokens": completed.input_tokens,
        "output_tokens": completed.output_tokens,
        "reported_cost_usd": completed.reported_cost_usd,
        "est_cost_usd": estimate_cost_usd(body["model"], completed.input_tokens, completed.output_tokens),
        "latency_ms": round(completed.latency_ms, 1),
        "finish_reason": completed.finish_reason,
    }
    ledger.complete(seq, **meta, **info)
    return completed.content, info


async def _trial(
    settings: Any, ledger: CallLedger, case: FrozenCase, arm: ArmConfig, repeat: int, run: str
) -> dict[str, Any]:
    meta = {"purpose": "pilot", "run": run, "case_id": case.case_id, "arm": arm.name, "repeat": repeat}
    body = arm_request(case, arm)
    calls: list[dict[str, Any]] = []
    content, info = await _one_call(settings, ledger, body, {**meta, "call_kind": "probe" if arm.pull else "final"})
    calls.append(info)
    views: list[str] = []
    probe: str | None = None
    if arm.pull and content is not None and info.get("finish_reason") != "length":
        try:
            payload = json.loads(content)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and "detail_requests" in payload:
            probe = content
            try:
                history, views = pull_history(case, arm, content)
            except TypedProposalError as exc:
                return _trial_row(meta, arm, case, None, calls, views, probe, error=str(exc)[:300])
            body2 = arm_request(case, arm, history=history)
            assert_single_variable(body, body2, {"messages[2]", "messages[3]"})
            content, info = await _one_call(settings, ledger, body2, {**meta, "call_kind": "final"})
            calls.append(info)
    if info.get("finish_reason") == "length":
        return _trial_row(meta, arm, case, None, calls, views, probe, error="MODEL_OUTPUT_TRUNCATED", raw=content)
    return _trial_row(meta, arm, case, content, calls, views, probe)


def _trial_row(
    meta: dict[str, Any],
    arm: ArmConfig,
    case: FrozenCase,
    content: str | None,
    calls: list[dict[str, Any]],
    views: list[str],
    probe: str | None,
    *,
    error: str | None = None,
    raw: str | None = None,
) -> dict[str, Any]:
    score = score_reply(case, content)
    if error is not None:
        score["error"] = error
        score["valid_selection"] = False
    def total(key: str) -> Any:
        values = [c.get(key) for c in calls if c.get(key) is not None]
        return sum(values) if values else None
    return {
        **meta,
        "model": arm.model,
        "analysts": arm.analysts.value,
        "pull": arm.pull,
        "calls": len(calls),
        "detail_requests": views,
        "input_tokens": total("input_tokens"),
        "output_tokens": total("output_tokens"),
        "reported_cost_usd": total("reported_cost_usd"),
        "est_cost_usd": total("est_cost_usd"),
        "latency_ms": total("latency_ms"),
        "score": score,
        "raw_final": content if content is not None else raw,
        "raw_probe": probe,
        "call_rows": calls,
    }


async def _pilot(args: argparse.Namespace) -> None:
    from rimplayer.config import Settings

    _env_key(args.env_file)
    settings = Settings(cloud_enabled=True)
    if not settings.openrouter_api_key:
        raise SystemExit("no OpenRouter key available")
    ledger = CallLedger(LEDGER, cap=args.cap)
    run = args.run or time.strftime("%Y%m%d_%H%M%S")
    out_dir = OUT / "pilot" / run
    cases = load_cases(args.cases)
    arms = [ARMS[a] for a in args.arms]
    # Single-variable guard per case before any paid call.
    for case in cases:
        base = arm_request(case, ARMS["A_C10_flash"])
        for arm in arms:
            allowed: set[str] = set()
            if arm.model != ARMS["A_C10_flash"].model:
                allowed |= {"model"}
            if arm.analysts != ARMS["A_C10_flash"].analysts:
                allowed |= {"user.guardian_summaries"}
            if arm.pull:
                allowed = {"*"}
            if allowed != {"*"}:
                assert_single_variable(base, arm_request(case, arm), allowed)
    planned = [(c, a, r) for r in range(args.repeats) for c in cases for a in arms]
    worst = sum(2 if a.pull else 1 for _, a, _ in planned)
    print(f"planned trials={len(planned)} worst-case calls={worst} ledger remaining={ledger.remaining()}")
    if worst > ledger.remaining() and not args.allow_partial:
        raise SystemExit("worst-case calls exceed the remaining cap; pass --allow-partial to stop at the cap")
    results_path = out_dir / "results.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    for index, (case, arm, repeat) in enumerate(planned):
        if index and args.pace:
            await asyncio.sleep(args.pace)
        try:
            row = await _trial(settings, ledger, case, arm, repeat, run)
        except CallCapReached as exc:
            print(f"STOP: {exc}")
            break
        with results_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(scrub_secrets(row), ensure_ascii=False) + "\n")
        s = row["score"]
        print(
            f"{case.case_id} {arm.name} r{repeat}: calls={row['calls']} parse={s['parse_ok']} "
            f"compile={s['compile_ok']} valid={s['valid_commitments']} aligned={s['top_aligned']} "
            f"in={row['input_tokens']} out={row['output_tokens']} lat={row['latency_ms']} err={s['error']}"
        )
    print(f"ledger sent={ledger.sent()}/{ledger.cap}")


def cmd_score(args: argparse.Namespace) -> None:
    path = Path(args.results)
    cases = {c.case_id: c for c in load_cases()}
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    for row in rows:
        # Offline re-score from the recorded reply (no network).
        rescored = score_reply(cases[row["case_id"]], row.get("raw_final"))
        if row["score"].get("error") in {"MODEL_OUTPUT_TRUNCATED"} or (
            row["score"].get("error") or ""
        ).startswith("MODEL_RESULT_INVALID:detail"):
            rescored["valid_selection"] = False
            rescored["error"] = row["score"]["error"]
        row["score"] = rescored
    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_arm[row["arm"]].append(row)
    summary: dict[str, Any] = {}
    for arm, items in sorted(by_arm.items()):
        n = len(items)

        def rate(key: str, items: list[dict[str, Any]] = items, n: int = n) -> float:
            return round(sum(1 for r in items if r["score"].get(key)) / n, 3)

        def mean(key: str, items: list[dict[str, Any]] = items) -> float | None:
            values = [r[key] for r in items if r.get(key) is not None]
            return round(statistics.mean(values), 1) if values else None

        agreements = [
            r["score"]["assessment_agreement"] for r in items if r["score"]["assessment_agreement"] is not None
        ]
        per_case: dict[str, list[list[str]]] = defaultdict(list)
        for r in items:
            per_case[r["case_id"]].append(r["score"]["accepted"])
        jac = [
            jaccard(a, b)
            for sets in per_case.values()
            for i, a in enumerate(sets)
            for b in sets[i + 1 :]
        ]
        costs = [r.get("reported_cost_usd") or r.get("est_cost_usd") for r in items]
        summary[arm] = {
            "trials": n,
            "provider_calls": sum(r["calls"] for r in items),
            "parse_ok_rate": rate("parse_ok"),
            "compile_ok_rate": rate("compile_ok"),
            "valid_selection_rate": rate("valid_selection"),
            "top_aligned_rate": rate("top_aligned"),
            "commitments_required_missing_rate": rate("commitments_required_missing"),
            "mean_valid_commitments": round(statistics.mean(r["score"]["valid_commitments"] for r in items), 2),
            "mean_rejections": round(statistics.mean(len(r["score"]["rejection_codes"]) for r in items), 2),
            "mean_sections_ok": round(statistics.mean(r["score"]["sections_ok"] for r in items), 2),
            "mean_assessment_agreement": round(statistics.mean(agreements), 3) if agreements else None,
            "mean_input_tokens": mean("input_tokens"),
            "mean_output_tokens": mean("output_tokens"),
            "mean_latency_ms": mean("latency_ms"),
            "latency_sd_ms": (
                round(statistics.pstdev([r["latency_ms"] for r in items if r.get("latency_ms") is not None]), 1)
                if sum(1 for r in items if r.get("latency_ms") is not None) > 1
                else None
            ),
            "mean_cost_usd": round(statistics.mean(c for c in costs if c is not None), 6) if any(costs) else None,
            "detail_reads_per_cycle": round(statistics.mean(len(r.get("detail_requests") or []) for r in items), 2),
            "repeat_jaccard_mean": round(statistics.mean(jac), 3) if jac else None,
            "errors": sorted({str(r["score"]["error"])[:80] for r in items if r["score"]["error"]}),
        }
    out = {"results": str(path), "arms": summary}
    print(json.dumps(out, indent=2))
    _write_json(path.parent / "summary.json", out)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("harvest")
    h.add_argument("--root", default=".")
    e = sub.add_parser("estimate")
    e.add_argument("--arms", nargs="+", default=list(ARMS))
    e.add_argument("--trials", type=int, default=48)
    e.add_argument("--output-tokens", type=int, default=2600)
    e.add_argument("--pull-calls", type=float, default=1.8)
    e.add_argument("--out")
    p = sub.add_parser("pilot")
    p.add_argument("--cases", nargs="+")
    p.add_argument("--arms", nargs="+", default=["A_C10_flash", "B_C1_flash", "C_C10_cheap"])
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--cap", type=int, default=DEFAULT_CALL_CAP)
    p.add_argument("--env-file")
    p.add_argument("--run")
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--pace", type=float, default=0.0, help="seconds between trials (pacing, never a retry)")
    s = sub.add_parser("score")
    s.add_argument("results")
    args = parser.parse_args(argv)
    if args.cmd == "harvest":
        cmd_harvest(args)
    elif args.cmd == "estimate":
        cmd_estimate(args)
    elif args.cmd == "pilot":
        asyncio.run(_pilot(args))
    else:
        cmd_score(args)


if __name__ == "__main__":
    sys.exit(main())
