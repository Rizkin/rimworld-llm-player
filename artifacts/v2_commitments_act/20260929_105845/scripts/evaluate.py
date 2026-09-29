"""Evaluate the predeclared LIVE_CRITERIA against harvested evidence; writes LIVE_VALIDATION.json.

Inputs: micro/MICRO_RUN_commitments_act_on/{RUN_CLOSEOUT,RUN_METRICS,COMMITMENT_TIMELINE}.json,
RATE_COMPARISON.json, work/GUARD_AFTER.json, work/STATIC_C7.txt, the run ledger (read-only).
Usage: evaluate.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))
from rimplayer.authorization import allowed_mutations  # noqa: E402

RUN_DIR = C.STAMP / "micro" / "MICRO_RUN_commitments_act_on"
DB = RUN_DIR / "ledger" / "rimplayer.sqlite3"
PHASE2_FIX_DB = C.REPO / "artifacts" / "v2_phase2_fix" / "20260928_231206" / "micro" / \
    "MICRO_RUN_phase2_fix_on" / "ledger" / "rimplayer.sqlite3"
PHASE2_FIX_REQ_PER_MIN = 326.59
RATE_LIMIT = 0.10


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def phase2_fix_routes() -> set[str]:
    if not PHASE2_FIX_DB.is_file():
        return set()
    con = sqlite3.connect(f"file:{PHASE2_FIX_DB}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute("SELECT by_route_json FROM request_counters").fetchall()
    finally:
        con.close()
    routes: set[str] = set()
    for (raw,) in rows:
        routes.update((json.loads(raw or "{}") or {}).keys())
    return routes


def oscillations(db: Path) -> dict[str, Any]:
    """Needle-set work priority reversed by another source and re-applied by Needle (per pawn+work)."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute(
            "SELECT game_tick, source, args_json, result FROM actions WHERE semantic = 'set_work_priority' "
            "AND result IN ('SUCCESS') ORDER BY game_tick, created_at"
        ).fetchall()
    finally:
        con.close()
    seq: dict[tuple[Any, Any], list[tuple[int, str, Any]]] = defaultdict(list)
    for tick, source, args, _result in rows:
        body = (json.loads(args or "{}") or {}).get("body") or {}
        seq[(body.get("id"), body.get("work"))].append((int(tick or 0), str(source), body.get("priority")))
    events = []
    reversals = 0
    for key, items in seq.items():
        for i in range(len(items) - 2):
            a, b, c = items[i], items[i + 1], items[i + 2]
            if a[1] == "planner:needle" and b[1] != "planner:needle" and b[2] != a[2]:
                reversals += 1
                if c[1] == "planner:needle" and c[2] == a[2]:
                    events.append({"pawn": key[0], "work": key[1], "ticks": [a[0], b[0], c[0]],
                                   "sources": [a[1], b[1], c[1]], "priorities": [a[2], b[2], c[2]]})
    return {"needle_writes_reversed_by_other_source": reversals, "oscillations": events}


def main() -> int:
    closeout = load(RUN_DIR / "RUN_CLOSEOUT.json") or {}
    metrics = load(RUN_DIR / "RUN_METRICS.json") or {}
    timeline = (load(RUN_DIR / "COMMITMENT_TIMELINE.json") or {}).get("commitments", [])
    rate = load(C.STAMP / "RATE_COMPARISON.json") or {}
    guard = (load(C.STAMP / "work" / "GUARD_AFTER.json") or {}).get("comparison") or {}
    static_txt = (C.STAMP / "work" / "STATIC_C7.txt")
    static_ok = static_txt.is_file() and " passed" in static_txt.read_text(encoding="utf-8") and \
        "failed" not in static_txt.read_text(encoding="utf-8")
    cm = metrics.get("commitments") or {}
    mon = metrics.get("monitoring") or {}
    der = metrics.get("derived") or {}
    req = metrics.get("requests") or {}
    council = load(RUN_DIR / "LEDGER_EXTRACT.json") or {}
    cycles = (council.get("council") or {}).get("per_cycle", [])
    logs = closeout.get("log_counts") or {}

    eligible = [c for c in cycles if (c.get("eligible_candidates") or 0) >= 1]
    c1_bad = [c["cycle_id"] for c in eligible if not (c.get("commitment_objective_ids") or [])]
    truncated = [c["cycle_id"] for c in cycles if c.get("truncated_or_broken")]

    done = [t for t in timeline if t["status"] == "DONE"]
    done_with_evidence = [
        t for t in done if any(e["kind"] == "DONE" and e.get("evidence") for e in t["events"])
    ]

    def accounted(t: dict[str, Any]) -> bool:
        status = t["status"]
        if status in {"DONE", "ACTIVE", "PLANNED"}:
            return True
        last = next((e for e in reversed(t["events"]) if e["kind"] == status or
                     (status == "BLOCKED" and e["kind"] in {"BLOCKED"})), None)
        if status == "EXPIRED":
            return bool(last and last.get("evidence"))
        return bool(last and (last.get("reason") or "").strip())

    unaccounted = [t["commitment_id"] for t in timeline if not accounted(t)]

    mutation_routes = {route for (_method, route) in allowed_mutations()}
    routes = set(der.get("request_routes_all") or [])
    p2_routes = phase2_fix_routes()
    new_read_routes = sorted(r for r in routes - mutation_routes if r not in p2_routes)
    used_mutation_routes = sorted(routes & mutation_routes)
    delta_of = rate.get("delta_vs_outcome_fixes_on") or {}
    rpm = req.get("requests_per_min")
    c7b_proxy = all(delta_of.get(k) is not None and delta_of[k] <= RATE_LIMIT
                    for k in ("dashboard_samples_per_min", "actions_per_min"))
    c7b_measured = rpm is not None and rpm <= PHASE2_FIX_REQ_PER_MIN * (1 + RATE_LIMIT)
    action_sources = der.get("linked_action_sources") or {}
    c7_failures = int(logs.get("commitment_failures") or 0) + int(logs.get("monitoring_failures") or 0) + \
        int(logs.get("commitment_action_failures") or 0)

    spend_before = float((closeout.get("spend_before_controller") or {}).get("tracked_spend") or 0.0)
    spend_after = float((closeout.get("spend_after_controller") or {}).get("tracked_spend") or 0.0)
    run_spend = round(spend_after - spend_before, 6)
    osc = oscillations(DB) if DB.is_file() else {}

    criteria = {
        "C1_COUNCIL_COMMITS": {"pass": bool(eligible) and not c1_bad, "eligible_calls": len(eligible),
                               "calls_without_commitment": c1_bad, "council_cycles": len(cycles)},
        "C2_NO_TRUNCATION": {"pass": not truncated and int(logs.get("council_truncated") or 0) == 0,
                             "truncated_cycles": truncated, "log_lines": logs.get("council_truncated")},
        "C3_DONE_PRIMARY": {"pass": bool(done_with_evidence), "done": len(done),
                            "done_with_predicate_evidence": len(done_with_evidence),
                            "cer_6h": cm.get("cer_6h"), "cer_6h_eligible": cm.get("cer_6h_eligible"),
                            "cer_1d": cm.get("cer_1d"), "cer_1d_eligible": cm.get("cer_1d_eligible")},
        "C4_NO_SILENT_DROP": {"pass": not unaccounted and cm.get("silent_drop_count") == 0,
                              "unaccounted": unaccounted, "silent_drop_count": cm.get("silent_drop_count"),
                              "by_status": cm.get("by_status")},
        "C5_NEEDLE_LINKED": {"pass": (der.get("linked_intents") or 0) >= 1
                             and (der.get("linked_verified_effects") or 0) >= 1,
                             "linked_intents": der.get("linked_intents"),
                             "linked_verified_effects": der.get("linked_verified_effects"),
                             "linked_final_outcomes": der.get("linked_final_outcomes"),
                             "link_verdicts": cm.get("link_verdicts"),
                             "link_rejections_by_reason": cm.get("link_rejections_by_reason")},
        "C6_CRITICAL_STALE": {"pass": mon.get("critical_signal_stale_rate") is not None
                              and mon["critical_signal_stale_rate"] <= 0.05,
                              "critical_signal_stale_rate": mon.get("critical_signal_stale_rate"),
                              "per_evaluation": mon.get("critical_signal_stale_rate_per_evaluation"),
                              "critical_slots": mon.get("critical_slots"),
                              "critical_unhealthy_slots": mon.get("critical_unhealthy_slots")},
        "C7_RIMAPI_REDECLARED": {
            "pass": static_ok and not new_read_routes and c7_failures == 0 and c7b_proxy and c7b_measured
            and set(action_sources) <= {"planner:needle"},
            "a_static_tests_pass": static_ok,
            "a_new_read_routes_vs_phase2_fix": new_read_routes,
            "a_commitment_monitoring_failure_logs": c7_failures,
            "b_proxy_delta_vs_flags_off_control": delta_of,
            "b_proxy_pass": c7b_proxy,
            "b_measured_requests_per_min": rpm,
            "b_measured_vs_phase2_fix_limit": round(PHASE2_FIX_REQ_PER_MIN * (1 + RATE_LIMIT), 2),
            "b_measured_pass": c7b_measured,
            "c_mutation_routes_used_all_allowlisted": used_mutation_routes,
            "c_linked_action_sources": action_sources,
        },
        "C8_COVERAGE": {"pass": (mon.get("monitoring_coverage_rate") or 0) >= 0.95,
                        "monitoring_coverage_rate": mon.get("monitoring_coverage_rate")},
        "C9_NO_STALL": {"pass": closeout.get("classification") not in {"ENGINEERING_STALL", None}
                        and not closeout.get("stall_incident_files"),
                        "classification": closeout.get("classification"),
                        "stall_incident_files": closeout.get("stall_incident_files")},
        "C10_NO_NEW_NO_EFFECT_LOOPS": {"pass": not der.get("new_no_effect_loop_semantics_vs_control"),
                                       "new": der.get("new_no_effect_loop_semantics_vs_control"),
                                       "loops": der.get("no_effect_loops")},
        "C11_COST": {"pass": run_spend <= 2.0, "run_spend_usd": run_spend},
        "C12_ISOLATION": {"pass": bool(guard.get("all_ok")), "guard_checks": guard.get("checks")},
    }
    kill = {
        "needle_fights_or_oscillates": osc,
        "tracebacks": logs.get("traceback"),
        "controller_crash": logs.get("controller_crash"),
        "free_form_predicates_needed": False,
    }
    primary = criteria["C3_DONE_PRIMARY"]["pass"]
    report = {
        "schema": "V2_COMMITMENTS_ACT_LIVE_VALIDATION_V1",
        "criteria_file": "LIVE_CRITERIA.json",
        "classification": closeout.get("classification"),
        "controller": closeout.get("controller"),
        "criteria": criteria,
        "all_pass": all(v["pass"] for v in criteria.values()),
        "primary_pass": primary,
        "failed": [k for k, v in criteria.items() if not v["pass"]],
        "kill_condition_inputs": kill,
        "utc": C.utc(),
    }
    C.write_json(C.STAMP / "LIVE_VALIDATION.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "criteria"}, indent=1, default=str))
    for k, v in criteria.items():
        print(k, "PASS" if v["pass"] else "FAIL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
