"""Harvest Phase 2 fix live evidence from the micro-run ledger (read-only on the run DB copy).

Usage: harvest.py  (writes micro/MICRO_RUN_phase2_fix_on/PHASE2_METRICS.json and LEDGER_EXTRACT.json)
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))
from rimplayer.config import Settings  # noqa: E402
from rimplayer.ledger import Ledger  # noqa: E402
from rimplayer.openrouter_budget import durable_spend_usd  # noqa: E402

RUN_DIR = C.STAMP / "micro" / "MICRO_RUN_phase2_fix_on"
DB = RUN_DIR / "ledger" / "rimplayer.sqlite3"
OUTCOME_ON_DB = (C.REPO / "artifacts" / "outcome_fixes" / "20260928_203234" / "micro" / "MICRO_RUN_manualprio_on"
                 / "ledger" / "rimplayer.sqlite3")
MONITOR_KINDS = {"ACTIVATED", "BLOCKED", "UNBLOCKED", "DONE", "EXPIRED", "REVIEW_DUE"}
NO_EFFECT_LOOP_MIN = 3


def _load_phase2_metrics() -> Any:
    spec = importlib.util.spec_from_file_location("phase2_metrics", C.REPO / "scripts" / "phase2_metrics.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["phase2_metrics"] = module
    spec.loader.exec_module(module)
    return module


def _json(raw: Any) -> Any:
    if raw in (None, ""):
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def no_effect_loops(db: Path) -> dict[str, int]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute("SELECT semantic, args_json FROM actions WHERE outcome_class = 'NO_EFFECT'").fetchall()
    finally:
        con.close()
    keys: Counter[str] = Counter()
    for semantic, args in rows:
        body = (_json(args) or {}).get("body") if isinstance(_json(args), dict) else None
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:10]
        keys[f"{semantic}:{digest}"] += 1
    return {k: v for k, v in keys.items() if v >= NO_EFFECT_LOOP_MIN}


def _request_candidates(request: Any) -> int | None:
    """Number of commitment_candidates actually sent in the Council request (None if not recoverable)."""
    req = _json(request) if isinstance(request, str) else request
    if isinstance(req, dict) and "messages" not in req and isinstance(req.get("text"), str):
        req = _json(req["text"])
    if not isinstance(req, dict):
        return None
    messages = req.get("messages") or []
    if len(messages) < 2:
        return None
    user = messages[1].get("content") if isinstance(messages[1], dict) else None
    packet = _json(user) if isinstance(user, str) else user
    if not isinstance(packet, dict) or packet.get("commitment_candidates") is None:
        return None
    return len(packet["commitment_candidates"])


def council_extract(db: Path, run_id: str) -> dict[str, Any]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute("SELECT * FROM council_cycles WHERE run_id = ?", (run_id,))]
    finally:
        con.close()
    cycles = []
    tokens = {"input": 0, "output": 0, "total": 0}
    provider_calls = 0
    for row in rows:
        call = _json(row.get("call_record_json")) or {}
        product = call.get("product_result") or {}
        if call.get("provider_success") is not None or call.get("total_tokens") is not None:
            provider_calls += 0 if call.get("reused_persisted_response") else 1
        for key, name in (("input_tokens", "input"), ("output_tokens", "output"), ("total_tokens", "total")):
            tokens[name] += int(call.get(key) or 0)
        proposal = _json(row.get("proposal_json")) or {}
        request_text = json.dumps(call.get("sanitized_request") or "")
        outcome = str(call.get("outcome") or "")
        cycles.append({
            "cycle_id": row.get("cycle_id"),
            "game_tick": row.get("game_tick"),
            "install_source": row.get("install_source"),
            "provider_success": call.get("provider_success"),
            "failure_class": call.get("failure_class"),
            "outcome": call.get("outcome"),
            "output_tokens": call.get("output_tokens"),
            "truncated_or_broken": call.get("failure_class") in {"MODEL_OUTPUT_TRUNCATED", "MODEL_RESULT_INVALID"}
            or "JSONDecodeError" in outcome,
            "eligible_candidates": _request_candidates(call.get("sanitized_request")),
            "commitments_required_missing": product.get("commitments_required_missing"),
            "request_reasoning_capped": "reasoning" in request_text and "max_tokens" in request_text,
            "reused_persisted_response": call.get("reused_persisted_response"),
            "reported_cost_usd": call.get("reported_cost_usd"),
            "total_tokens": call.get("total_tokens"),
            "proposal_commitments": proposal.get("commitments") if isinstance(proposal, dict) else None,
            "commitment_objective_ids": product.get("commitment_objective_ids"),
            "commitment_rejections": product.get("commitment_rejections"),
            "request_has_candidates": "commitment_candidates" in request_text,
            "request_has_signals": "monitoring_signals" in request_text,
        })
    return {"cycles": len(rows), "provider_calls": provider_calls, "tokens": tokens,
            "spend": durable_spend_usd(db, run_id=run_id), "per_cycle": cycles}


def main() -> int:
    if not DB.is_file():
        print("no run ledger")
        return 2
    work = RUN_DIR / "harvest"
    work.mkdir(exist_ok=True)
    copy = work / "rimplayer_copy.sqlite3"
    src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    dst = sqlite3.connect(copy)
    src.backup(dst)
    src.close()
    dst.close()
    module = _load_phase2_metrics()
    run_id = module._latest_run_id(copy)
    if run_id is None:
        print("no Phase 2 rows")
        return 2
    ledger = Ledger(copy, settings=Settings())
    report = module.phase2_report(ledger, run_id)
    events = ledger.list_commitment_events(run_id)
    commitments = ledger.list_commitments(run_id)
    surfacing = ledger.list_monitoring_surfacing(run_id)
    counters = ledger.list_request_counters(run_id)
    monitor_events = [e for e in events if e["kind"] in MONITOR_KINDS]
    with_evidence = [e for e in monitor_events if e.get("evidence")]
    loops = no_effect_loops(copy)
    baseline_loops = no_effect_loops(OUTCOME_ON_DB) if OUTCOME_ON_DB.is_file() else {}
    route_totals: dict[str, int] = counters[-1]["by_route"] if counters else {}
    first_routes: dict[str, int] = counters[0]["by_route"] if counters else {}
    route_delta = {k: v - first_routes.get(k, 0) for k, v in route_totals.items()}
    council = council_extract(copy, run_id)
    extract = {
        "run_id": run_id,
        "commitments": commitments,
        "commitment_events": events,
        "monitoring_surfacing_tail": surfacing[-20:],
        "request_counters_first_last": [counters[0], counters[-1]] if counters else [],
        "council": council,
    }
    derived = {
        "typed_proposals_total": sum(len(c["proposal_commitments"] or []) for c in council["per_cycle"]),
        "cycles_with_candidates_in_request": sum(1 for c in council["per_cycle"] if c["request_has_candidates"]),
        "cycles_with_signals_in_request": sum(1 for c in council["per_cycle"] if c["request_has_signals"]),
        "materialized_commitments": len(commitments),
        "monitor_transitions": len(monitor_events),
        "monitor_transitions_with_evidence": len(with_evidence),
        "monitor_transitions_by_kind": dict(Counter(e["kind"] for e in monitor_events)),
        "needle_surfacing_calls": sum(1 for s in surfacing if s["consumer"] == "needle"),
        "council_surfacing_calls": sum(1 for s in surfacing if s["consumer"] == "council"),
        "request_route_delta_top": dict(sorted(route_delta.items(), key=lambda kv: -kv[1])[:15]),
        "no_effect_loops": loops,
        "no_effect_loops_baseline_outcome_fixes_on": baseline_loops,
        "new_no_effect_loop_semantics": sorted({k.split(":")[0] for k in loops} - {k.split(":")[0] for k in baseline_loops}),
    }
    C.write_json(RUN_DIR / "PHASE2_METRICS.json", {**report, "derived": derived})
    C.write_json(RUN_DIR / "LEDGER_EXTRACT.json", extract)
    ledger_ref = getattr(ledger, "_conn", None)
    if ledger_ref is not None:
        ledger_ref.close()
    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"run_id": run_id, "commitments": report["commitments"], "monitoring": {
        k: v for k, v in report["monitoring"].items() if k != "per_obligation"}, "requests": report["requests"],
        "derived": derived, "council": {k: v for k, v in council.items() if k != "per_cycle"}}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
