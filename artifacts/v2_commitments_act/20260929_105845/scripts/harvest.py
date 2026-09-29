"""Harvest commitments-act live evidence from the micro-run ledger (read-only on a backup copy).

Writes micro/MICRO_RUN_commitments_act_on/{RUN_METRICS.json, LEDGER_EXTRACT.json, COMMITMENT_TIMELINE.json}.
Link outcomes are cross-checked against the executor's persisted ``actions`` rows (source of truth).
Usage: harvest.py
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
from rimplayer.commitments.ledger import CommitmentLedger  # noqa: E402
from rimplayer.commitments.linkage import LedgerLinkStore  # noqa: E402
from rimplayer.commitments.metrics import commitment_metrics  # noqa: E402
from rimplayer.commitments.store import LedgerCommitmentStore  # noqa: E402
from rimplayer.config import Settings  # noqa: E402
from rimplayer.ledger import Ledger  # noqa: E402
from rimplayer.openrouter_budget import durable_spend_usd  # noqa: E402

RUN_DIR = C.STAMP / "micro" / "MICRO_RUN_commitments_act_on"
DB = RUN_DIR / "ledger" / "rimplayer.sqlite3"
CONTROL_DB = (C.REPO / "artifacts" / "outcome_fixes" / "20260928_203234" / "micro" / "MICRO_RUN_manualprio_on"
              / "ledger" / "rimplayer.sqlite3")
PHASE2_FIX_DB = (C.REPO / "artifacts" / "v2_phase2_fix" / "20260928_231206" / "micro" / "MICRO_RUN_phase2_fix_on"
                 / "ledger" / "rimplayer.sqlite3")
MONITOR_KINDS = {"ACTIVATED", "BLOCKED", "UNBLOCKED", "DONE", "EXPIRED", "REVIEW_DUE", "NEEDLE_NO_ACTION"}
NO_EFFECT_LOOP_MIN = 3
TERMINAL_OK = {"DONE", "ACTIVE", "PLANNED"}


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


def _ro(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    return con


def no_effect_loops(db: Path) -> dict[str, int]:
    con = _ro(db)
    try:
        rows = con.execute("SELECT semantic, args_json FROM actions WHERE outcome_class = 'NO_EFFECT'").fetchall()
    finally:
        con.close()
    keys: Counter[str] = Counter()
    for row in rows:
        parsed = _json(row["args_json"])
        body = parsed.get("body") if isinstance(parsed, dict) else None
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:10]
        keys[f"{row['semantic']}:{digest}"] += 1
    return {k: v for k, v in keys.items() if v >= NO_EFFECT_LOOP_MIN}


def _request_candidates(request: Any) -> int | None:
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
    con = _ro(db)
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
        outcome = str(call.get("outcome") or "")
        cycles.append({
            "cycle_id": row.get("cycle_id"),
            "game_tick": row.get("game_tick"),
            "provider_success": call.get("provider_success"),
            "failure_class": call.get("failure_class"),
            "outcome": call.get("outcome"),
            "output_tokens": call.get("output_tokens"),
            "truncated_or_broken": call.get("failure_class") in {"MODEL_OUTPUT_TRUNCATED", "MODEL_RESULT_INVALID"}
            or "JSONDecodeError" in outcome,
            "eligible_candidates": _request_candidates(call.get("sanitized_request")),
            "commitments_required_missing": product.get("commitments_required_missing"),
            "reused_persisted_response": call.get("reused_persisted_response"),
            "reported_cost_usd": call.get("reported_cost_usd"),
            "proposal_commitments": proposal.get("commitments") if isinstance(proposal, dict) else None,
            "commitment_objective_ids": product.get("commitment_objective_ids"),
            "commitment_rejections": product.get("commitment_rejections"),
        })
    return {"cycles": len(rows), "provider_calls": provider_calls, "tokens": tokens,
            "spend": durable_spend_usd(db, run_id=run_id), "per_cycle": cycles}


def action_rows(db: Path) -> dict[str, dict[str, Any]]:
    con = _ro(db)
    try:
        rows = con.execute(
            "SELECT intent_id, source, semantic, result, outcome_class, game_tick FROM actions"
        ).fetchall()
    finally:
        con.close()
    return {str(r["intent_id"]): dict(r) for r in rows}


def timeline(commitments: list[dict[str, Any]], events: list[dict[str, Any]],
             links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in commitments:
        cid = row["commitment_id"]
        evs = [e for e in events if e.get("commitment_id") == cid]
        lk = [lnk for lnk in links if lnk.get("commitment_id") == cid]
        linked = [lnk for lnk in lk if lnk["verdict"] == "LINKED" and lnk.get("intent_id")]
        verified = [lnk for lnk in linked if lnk.get("final_outcome_class") == "VERIFIED_EFFECT"]
        last_reason = next((e.get("reason") for e in reversed(evs) if (e.get("reason") or "").strip()), None)
        out.append({
            "commitment_id": cid,
            "objective_id": row.get("objective_id"),
            "status": row.get("status"),
            "created_tick": row.get("created_tick"),
            "due_tick": row.get("due_tick"),
            "closed_tick": row.get("closed_tick"),
            "reason": last_reason,
            "paths_attempted": sorted({f"{lnk['tool']}" for lnk in linked}),
            "linked_intents": len(linked),
            "linked_outcomes": dict(Counter(str(lnk.get("final_outcome_class")) for lnk in linked)),
            "verified_effects": len(verified),
            "rejected_links": dict(Counter(str(lnk.get("reason")).split(":", 1)[0] for lnk in lk
                                           if lnk["verdict"] == "REJECTED")),
            "events": [{k: e.get(k) for k in ("tick", "kind", "reason", "evidence")} for e in evs],
        })
    return out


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
    book = CommitmentLedger(LedgerCommitmentStore(ledger), run_id)
    link_records = LedgerLinkStore(ledger).all(run_id)
    report["commitments"] = commitment_metrics(book, now_tick=report["now_tick"], links=link_records)
    events = ledger.list_commitment_events(run_id)
    commitments = ledger.list_commitments(run_id)
    links = ledger.list_commitment_links(run_id)
    actions = action_rows(copy)
    mismatched = 0
    for lnk in links:
        act = actions.get(str(lnk.get("intent_id"))) if lnk.get("intent_id") else None
        lnk["final_outcome_class"] = act["outcome_class"] if act else lnk.get("outcome_class")
        lnk["action_source"] = act["source"] if act else None
        if act and act["outcome_class"] != lnk.get("outcome_class"):
            mismatched += 1
    surfacing = ledger.list_monitoring_surfacing(run_id)
    counters = ledger.list_request_counters(run_id)
    monitor_events = [e for e in events if e["kind"] in MONITOR_KINDS]
    loops = no_effect_loops(copy)
    control_loops = no_effect_loops(CONTROL_DB) if CONTROL_DB.is_file() else {}
    p2fix_loops = no_effect_loops(PHASE2_FIX_DB) if PHASE2_FIX_DB.is_file() else {}
    route_totals: dict[str, int] = counters[-1]["by_route"] if counters else {}
    first_routes: dict[str, int] = counters[0]["by_route"] if counters else {}
    route_delta = {k: v - first_routes.get(k, 0) for k, v in route_totals.items()}
    council = council_extract(copy, run_id)
    tl = timeline(commitments, events, links)
    linked = [lnk for lnk in links if lnk["verdict"] == "LINKED" and lnk.get("intent_id")]
    derived = {
        "typed_proposals_total": sum(len(c["proposal_commitments"] or []) for c in council["per_cycle"]),
        "materialized_commitments": len(commitments),
        "monitor_transitions_by_kind": dict(Counter(e["kind"] for e in monitor_events)),
        "link_rows": len(links),
        "linked_intents": len(linked),
        "linked_final_outcomes": dict(Counter(str(lnk["final_outcome_class"]) for lnk in linked)),
        "linked_verified_effects": sum(1 for lnk in linked if lnk["final_outcome_class"] == "VERIFIED_EFFECT"),
        "linked_action_sources": dict(Counter(str(lnk["action_source"]) for lnk in linked)),
        "link_outcome_mismatch_vs_actions": mismatched,
        "needle_surfacing_calls": sum(1 for s in surfacing if s["consumer"] == "needle"),
        "council_surfacing_calls": sum(1 for s in surfacing if s["consumer"] == "council"),
        "request_route_delta_top": dict(sorted(route_delta.items(), key=lambda kv: -kv[1])[:20]),
        "request_routes_all": sorted(route_totals),
        "no_effect_loops": loops,
        "no_effect_loops_control_flags_off": control_loops,
        "no_effect_loops_phase2_fix": p2fix_loops,
        "new_no_effect_loop_semantics_vs_control": sorted(
            {k.split(":")[0] for k in loops} - {k.split(":")[0] for k in control_loops}),
        "non_done_status_reasons": [
            {"commitment_id": t["commitment_id"], "status": t["status"], "reason": t["reason"]}
            for t in tl if t["status"] != "DONE"
        ],
    }
    C.write_json(RUN_DIR / "RUN_METRICS.json", {**report, "derived": derived})
    C.write_json(RUN_DIR / "COMMITMENT_TIMELINE.json", {"run_id": run_id, "commitments": tl})
    C.write_json(RUN_DIR / "LEDGER_EXTRACT.json", {
        "run_id": run_id,
        "commitments": commitments,
        "commitment_events": events,
        "commitment_links": links,
        "monitoring_surfacing_tail": surfacing[-20:],
        "request_counters_first_last": [counters[0], counters[-1]] if counters else [],
        "request_counters": counters,
        "council": council,
    })
    ledger_ref = getattr(ledger, "_conn", None)
    if ledger_ref is not None:
        ledger_ref.close()
    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"run_id": run_id, "commitments": {k: v for k, v in report["commitments"].items()
                                                        if k not in {"silent_drop_audit", "per_commitment"}},
                      "monitoring": {k: v for k, v in report["monitoring"].items() if k != "per_obligation"},
                      "requests": report["requests"], "derived": derived,
                      "council": {k: v for k, v in council.items() if k != "per_cycle"}}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
