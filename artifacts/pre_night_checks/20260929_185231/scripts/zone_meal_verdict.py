"""Read-only verdict for a zone_meal run folder: FOOD-THAW-02 §14 gate checks + HIERARCHY-THAW-05 §9.2 meal trigger.

Sources: TRACE.jsonl (controller-process capture), the controller ledger (actions, planner_decisions,
zone_footprints), controller_stdout.log, CLOSEOUT.json. Writes EVIDENCE_SUMMARY.json.

Usage: zone_meal_verdict.py RUN_DIR
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

MEAL = "increase_meal_production"
CATALOGUE_ON = "cb28cb5a0f7acafe1e05671dd56a0443eaf78d0a7e568094df339eddb35dd1d8"
TPS_MIN = 300.0
CHECK_MAX_AGE = 2500
FORBIDDEN_PROMPT_TOKENS = ("35200", "CookMealSimple", "FueledStove", "building_id", "recipe_def_name", "bill_id")


def rows(db: Path, sql: str) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()


def area(body: dict[str, Any]) -> int:
    a, b = body["point_a"], body["point_b"]
    return (abs(int(a["x"]) - int(b["x"])) + 1) * (abs(int(a["z"]) - int(b["z"])) + 1)


def main(run: Path) -> dict[str, Any]:
    trace = [json.loads(line) for line in (run / "TRACE.jsonl").read_text(encoding="utf-8").splitlines() if line]
    plans = [t for t in trace if t.get("event") == "plan"]
    prompts = [t for t in trace if t.get("event") == "needle_prompt"]
    gates = [t for t in trace if t.get("event") == "gate"]
    execs = [t for t in trace if t.get("event") == "execute"]
    db = run / "ledger" / "rimplayer.sqlite3"
    actions = rows(db, "SELECT * FROM actions ORDER BY game_tick, created_at")
    by_id = {a["intent_id"]: a for a in actions}
    decisions = rows(db, "SELECT game_tick, route, proposal_json, result FROM planner_decisions ORDER BY game_tick")
    footprints = rows(db, "SELECT * FROM zone_footprints ORDER BY seq")
    log = (run / "controller_stdout.log").read_text(encoding="utf-8", errors="replace")
    closeout = json.loads((run / "CLOSEOUT.json").read_text(encoding="utf-8"))
    tps = (closeout.get("tps_pre") or {}).get("tps")

    # ---- per-cycle gate evidence: pair each check with the create it guards
    checks = [e for e in execs if e["kind"] == "zone_validate"]
    creates = [e for e in execs if e["kind"] == "growing_zone_create"]
    pairs = []
    for chk in checks:
        create_id = chk["idempotency_key"].split("food-check-zone:", 1)[1]
        create = next((c for c in creates if c["intent_id"] == create_id), None)
        chk_row, cr_row = by_id.get(chk["intent_id"]), by_id.get(create_id)
        gap = (cr_row["game_tick"] - chk_row["game_tick"]) if chk_row and cr_row else None
        new_zones = []
        if create is not None:
            before_ids = {z["id"] for z in (create["before"].get("zones") or [])}
            new_zones = [z for z in (create["after"].get("zones") or []) if z["id"] not in before_ids]
        gate = next((g for g in gates if g["intent_id"] == create_id and g["decision"].startswith("checked:")), None)
        pairs.append({
            "check_key": chk["idempotency_key"], "create_intent_id": create_id,
            "create_key": create["idempotency_key"] if create else None,
            "check_tick": chk_row["game_tick"] if chk_row else None,
            "create_tick": cr_row["game_tick"] if cr_row else None, "tick_gap": gap,
            "gap_ok": gap is not None and 0 <= gap <= CHECK_MAX_AGE,
            "same_rect": create is not None and chk["body"]["point_a"] == create["body"]["point_a"]
            and chk["body"]["point_b"] == create["body"]["point_b"],
            "check_response": chk.get("response_data"),
            "gate_decision": gate["decision"] if gate else None,
            "create_result": create["result"] if create else None,
            "create_outcome": create["outcome_class"] if create else None,
            "create_category": create["category"] if create else None,
            "rect_area": area(chk["body"]),
            "new_zones": new_zones,
            "check_readonly": chk["before"].get("zones") == chk["after"].get("zones")
            and chk["before"].get("buildings_count") == chk["after"].get("buildings_count"),
            "zones_before_check": chk["before"].get("zones"), "buildings_before_after": [
                chk["before"].get("buildings_count"), chk["after"].get("buildings_count")],
        })
    growing_rows = [a for a in actions if a["kind"] == "growing_zone_create"]
    local_refusal = {"GROWING_ZONE_CHECK_MISSING", "GROWING_ZONE_CHECK_STALE", "GROWING_ZONE_CHECK_FAILED",
                     "GROWING_ZONE_CHECK_NOT_CLEAR", "GROWING_ZONE_FREE_AREA_BELOW_MIN"}
    growing_posts = [a for a in growing_rows if a["result"] not in {"ALREADY_SATISFIED", "DEFERRED"}
                     and a["category"] not in local_refusal]
    clear = [p for p in pairs if p["gate_decision"] == "checked:clear"]
    not_clear = [p for p in pairs if p["gate_decision"] == "checked:not_clear"]
    per_cycle_checks: dict[int, int] = {}
    for g in gates:
        if g["decision"].startswith("checked:"):
            per_cycle_checks[g["tick"]] = per_cycle_checks.get(g["tick"], 0) + 1
    cooldown = [g for g in gates if g["decision"] == "check_cooldown"]
    cooldown_rows = [{"key": e["idempotency_key"], "result": e["result"], "category": e["category"]}
                     for e in creates if any(g["intent_id"] == e["intent_id"] for g in cooldown)]
    day0 = [{k: a[k] for k in ("game_tick", "kind", "result", "category", "outcome_class")}
            for a in actions if a["source"] == "day0"]
    day0_zone_check_refusals = [a for a in actions if a["source"] == "day0" and str(a["category"] or "").startswith(
        "GROWING_ZONE_CHECK")]
    gate = {
        "pairs": pairs,
        "clear_case": [{
            "exercised": True,
            "key_is_food_check_zone_create_id": p["check_key"] == f"food-check-zone:{p['create_intent_id']}",
            "check_right_before_create_gap_le_2500": p["gap_ok"], "same_rect": p["same_rect"],
            "success_verified": p["create_result"] == "SUCCESS" and p["create_outcome"] == "VERIFIED_EFFECT",
            "cells_equal_area": bool(p["new_zones"]) and all(z["cells_count"] == p["rect_area"]
                                                               for z in p["new_zones"]),
            "footprint_row": [f for f in footprints if any(int(f["zone_id"]) == int(z["id"])
                                                            for z in p["new_zones"])],
        } for p in clear] or [{"exercised": False}],
        "not_clear_case": [{
            "exercised": True, "rejected_not_clear": p["create_result"] == "REJECTED"
            and p["create_category"] == "GROWING_ZONE_CHECK_NOT_CLEAR", "no_new_zone": not p["new_zones"],
            "check_zone_issue_rows": (p["check_response"] or {}).get("issues") if isinstance(
                p["check_response"], dict) else None,
        } for p in not_clear] or [{"exercised": False}],
        "growing_rows": [{k: a[k] for k in ("game_tick", "result", "category", "outcome_class", "args_json")}
                         for a in growing_rows],
        "growing_posts": len(growing_posts),
        "farm_b_skipped": [g for g in gates if g["decision"] == "skipped_farm_created_this_cycle"],
        "checks_per_cycle": per_cycle_checks, "max_checks_per_cycle_le_2": max(per_cycle_checks.values() or [0]) <= 2,
        "cooldown_decisions": cooldown, "cooldown_creates": cooldown_rows,
        "all_checks_readonly": all(p["check_readonly"] for p in pairs) and bool(pairs),
        "day0_rows": day0, "day0_zone_check_refusals": day0_zone_check_refusals,
        "footprints": footprints,
        "gate_log_lines": re.findall(r"growing zone check .*", log),
    }

    # ---- meal trigger
    prompt_checks = []
    for p in prompts:
        text = p.get("prompt") or ""
        prompt_checks.append({"utc": p["utc"], "meal_tool_in_prompt": MEAL in text,
                              "forbidden_tokens": [t for t in FORBIDDEN_PROMPT_TOKENS if t in text],
                              "tools_line": next((ln for ln in text.splitlines() if ln.startswith("TOOLS ")), None)})
    meal_decisions = [d for d in decisions if '"meal_tool"' in (d.get("proposal_json") or "")]
    meal_log = re.findall(r"needle meal tool .*", log)
    runtime_lines = re.findall(r"Needle 3 loaded .*", log)
    chose = [p for p in plans if any(x.get("tool") == MEAL for x in p.get("needle_proposals") or [])]
    bill_rows = [{k: a[k] for k in ("game_tick", "result", "outcome_class", "args_json")} for a in actions
                 if a["kind"] == "bill_add"]
    meal = {
        "cycles": len(plans),
        "per_cycle": [{"tick": p["tick"], "domain": p.get("retrieval_domain"), "meal_tool": p.get("meal_tool"),
                       "in_retrieved": MEAL in (p.get("retrieved_tools") or []), "runtime": p.get("runtime_status"),
                       "needle_tools": [x.get("tool") for x in p.get("needle_proposals") or []]} for p in plans],
        "every_cycle_shown_table_no_bill": bool(plans) and all(
            p.get("meal_tool") == "shown:trigger_table_no_bill" for p in plans),
        "every_cycle_in_retrieved": bool(plans) and all(MEAL in (p.get("retrieved_tools") or []) for p in plans),
        "router_log_lines": meal_log,
        "every_log_line_presented_true": bool(meal_log) and all(
            "presented=True reason=shown:trigger_table_no_bill" in ln for ln in meal_log),
        "prompts": len(prompt_checks),
        "every_prompt_has_tool": bool(prompt_checks) and all(c["meal_tool_in_prompt"] for c in prompt_checks),
        "prompt_forbidden_tokens": sorted({t for c in prompt_checks for t in c["forbidden_tokens"]}),
        "prompt_tools_line_sample": prompt_checks[0]["tools_line"] if prompt_checks else None,
        "planner_decisions": len(decisions), "planner_decisions_with_meal_tool": len(meal_decisions),
        "planner_decision_meal_tool_values": sorted({json.loads(d["proposal_json"]).get("meal_tool", "")
                                                     if (d.get("proposal_json") or "").startswith("{") else "?"
                                                     for d in meal_decisions}),
        "runtime_log": runtime_lines,
        "needle_chose_meal_tool": bool(chose), "bill_add_rows": bill_rows,
    }
    meta_hash = None
    for t in trace:
        if t.get("event") == "runtime_metadata":
            meta_hash = (t.get("metadata") or {}).get("catalogue_sha256")
    meal["catalogue_sha256_runtime"] = meta_hash
    weak = not isinstance(tps, (int, float)) or tps < TPS_MIN
    summary = {"run": run.name, "tps_pre": tps, "tps_post": (closeout.get("stop_after") or {}).get("tps_post"),
               "weak_evidence_low_tps": weak, "controller": {k: (closeout.get("controller") or {}).get(k) for k in (
                   "stop_reason", "exit_code", "wall_s")},
               "lock_released": closeout.get("lock_released"), "rimworld_pids_after": closeout.get(
                   "rimworld_pids_after"), "base_saves_unchanged": closeout.get("base_saves_unchanged"),
               "profile_unchanged": closeout.get("profile_unchanged"),
               "disposables_deleted": closeout.get("disposables_deleted"), "gate": gate, "meal": meal}
    (run / "EVIDENCE_SUMMARY.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return summary


if __name__ == "__main__":
    s = main(Path(sys.argv[1]).resolve())
    g, m = s["gate"], s["meal"]
    print(json.dumps({"tps": s["tps_pre"], "clear": g["clear_case"], "not_clear": g["not_clear_case"],
                      "growing_posts": g["growing_posts"], "farm_b_skipped": len(g["farm_b_skipped"]),
                      "checks_per_cycle": g["checks_per_cycle"], "cooldown": g["cooldown_creates"],
                      "readonly": g["all_checks_readonly"], "day0": g["day0_rows"][:3],
                      "day0_refusals": g["day0_zone_check_refusals"],
                      "meal": {k: m[k] for k in ("cycles", "every_cycle_shown_table_no_bill", "every_cycle_in_retrieved",
                                                 "every_log_line_presented_true", "every_prompt_has_tool",
                                                 "prompt_forbidden_tokens", "planner_decisions",
                                                 "planner_decisions_with_meal_tool",
                                                 "planner_decision_meal_tool_values", "needle_chose_meal_tool",
                                                 "catalogue_sha256_runtime", "runtime_log")}}, indent=1,
                     default=str))
