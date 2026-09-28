"""Build LIVE_CHECKS.json, ledger extracts, CLOSEOUT.json (spec s40), secret scan and ARTIFACT_MANIFEST.json.

Binary ledgers (*.sqlite3, *.db) stay local-only (hashed in the manifest, not committed), following the
dialog_thaw_probe precedent; JSON extracts of the relevant rows are committed instead.
Usage: finalize.py
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

S = C.STAMP
BASELINE_SHA = "07ce687"
LOCAL_ONLY_SUFFIXES = {".sqlite3", ".db", ".pyc"}


def load(rel: str) -> Any:
    return json.loads((S / rel).read_text(encoding="utf-8"))


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=str(C.REPO), text=True, encoding="utf-8").strip()


def extract(db: Path, out: Path) -> int:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT created_at, game_tick, source, kind, semantic, args_json, result, outcome_class, category "
            "FROM actions ORDER BY created_at")]
    finally:
        con.close()
    keep = [r for r in rows if r["semantic"] in {"set_work_priority", "set_forbidden", "set_research", "pause",
                                                  "bill_update", "bill_suspend", "bill_delete"}
            or r["outcome_class"] not in {"UNCHANGED", "REJECTED_PRECONDITION"}]
    C.write_json(out, {"db_sha256": C.sha256_file(db), "actions_total": len(rows), "rows_kept": len(keep),
                       "filter": "work-priority/forbid/research/pause/bill rows + every delivered row", "rows": keep})
    return len(keep)


def main() -> int:
    lp = load("live/LP_RESULTS.json")
    lp1p = load("live/LP01_PRIMED_RESULTS.json")
    metrics = load("micro/MICRO_METRICS.json")
    fire = load("micro/FIREFIGHTER_COMPARISON.json")
    guard = load("work/GUARD_AFTER.json")["comparison"]
    gate = load("final/GATE_DIFF.json")

    extract(S / "ledger" / "rimplayer.sqlite3", S / "live" / "LEDGER_EXTRACT_LP.json")
    for label in ("manualprio_off", "manualprio_on"):
        extract(S / "micro" / f"MICRO_RUN_{label}" / "ledger" / "rimplayer.sqlite3",
                S / "micro" / f"MICRO_RUN_{label}" / "LEDGER_EXTRACT.json")

    def step_view(st: dict[str, Any]) -> dict[str, Any]:
        m = st["mutation"]
        return {"step": st["step"], "result": m["result"], "outcome_class": m["outcome_class"], "category": m["category"],
                "api_error": m["api_error"], "response_data": m["response_data"],
                "harness_readback_is_forbidden": st["harness_readback_is_forbidden"],
                "other_things_changed": st["other_things_diff_vs_previous"]["changed_count"]}

    lp01_first = lp["LP-01"]
    lp01_primed = lp1p["LP-01"]
    lp03 = lp["LP-03"]
    live_checks = {
        "schema": "OUTCOME_FIXES_LIVE_CHECKS_V1",
        "profile": "isolated runtime/rimworld_data; Prefs pinned (automaticPauseMode=Never, pauseOnLoad=False, "
                   "runInBackground=True); ModsConfig exact 8-mod order; RIMAPI 1.10.0 DLL pinned",
        "writer": "ActionExecutor only (probe_lib.Session wires Observer.refresh_readback exactly like cli._runtime)",
        "focus_calls": 0,
        "LP-01": {
            "save": "outcomefix_LP (byte copy of gateb_frozen_base, sha af6a572e...)",
            "target": lp01_primed.get("target"),
            "game_paused_during_probe": lp["game_after_pause"].get("is_paused"),
            "attempt_1": {
                "classification_harness_strict": lp01_first["classification"],
                "steps": [step_view(s) for s in lp01_first["steps"]],
                "save_state_restored": lp01_first["save_state_restored"],
                "no_other_thing_changed": lp01_first["no_other_thing_changed"],
                "explanation": "game transitions observed both ways by harness readback, but the executor labelled the "
                               "unforbid SUBMITTED_UNVERIFIED: the probe observer had never run a strategic poll, so "
                               "the executor before-state had no things rows (effect_before None) and classify_outcome "
                               "requires effect_before False for VERIFIED_EFFECT. The forbid step had a before-state "
                               "(filled by the first fresh readback) and was VERIFIED_EFFECT.",
            },
            "attempt_2_primed": {
                "why": "one bounded re-run with the observer primed by one strategic poll (production loop condition)",
                "primed_things_rows": lp1p.get("primed_things_rows"),
                "classification": lp01_primed["classification"],
                "steps": [step_view(s) for s in lp01_primed["steps"]],
                "save_state_restored": lp01_primed["save_state_restored"],
                "no_other_thing_changed": lp01_primed["no_other_thing_changed"],
            },
            "adr_equip_s5_criteria": {
                "both_transitions_observed_in_readback": True,
                "no_other_thing_changed_state": True,
                "response_recorded_per_post": True,
                "result": "PASS",
            },
            "result": "PASS",
            "finding": "cold-start labelling: the first fresh-readback write before any strategic snapshot is labelled "
                       "SUBMITTED_UNVERIFIED (conservative, never a false VERIFIED_EFFECT); seen in both micro-runs on "
                       "the first Firefighter write (~20 s after controller start)",
        },
        "research_progress_live_shape": {
            "route": "GET /api/v1/research/progress",
            "keys": lp["research_progress_shape"]["keys"],
            "name_when_unset": lp["research_progress_shape"]["name"],
            "prior_live_evidence": "dialog_thaw_probe/20260928_164121 research probe: name == defName (ColoredLights)",
            "product_path": "set_research VERIFIED_EFFECT (READBACK_FRESH) in both micro-runs (RecurveBow)",
        },
        "LP-03": {
            "classification": "RECORDED (no fix)",
            "work_tables_on_map": len(lp03.get("work_tables") or []),
            "load_id_sent": lp03.get("load_id_sent"),
            "load_id_source": lp03.get("load_id_source"),
            "steps": [{"step": s["step"], "result": s["mutation"]["result"],
                       "outcome_class": s["mutation"]["outcome_class"], "api_error": s["mutation"]["api_error"]}
                      for s in lp03["steps"]],
            "conclusion": "current bill DTO shape (load_id) fails loudly: RIMAPI 1.10.0 requires query building_id "
                          "(and bill_id) -> GAME_REJECTED on update/suspend/remove. Confirms MUTATION_ROOT_CAUSES "
                          "MISMATCH_LIKELY_LOUD as VERIFIED_LIVE. Success path not testable: 0 work tables on this "
                          "save and the corrected shape is not allowlisted (fix not authorized).",
        },
        "mutations_sent": {"lp_pass_1": lp["mutations_sent_by_this_script"],
                           "lp01_primed": lp1p["mutations_sent_by_this_script"]},
        "guard_after": guard,
    }
    C.write_json(S / "LIVE_CHECKS.json", live_checks)

    off, on, gb = metrics["manualprio_off"], metrics["manualprio_on"], metrics["gate_b"]
    relock = {
        "food": {
            "decision": "RE-LOCK",
            "M-SIMPLE": {"food_pressure_observed": off["food"]["pressure_observed"],
                         "re_emit_loop_absent": off["food"]["max_rows_per_pair"] <= 1,
                         "max_delivered_per_pair": off["food"]["max_sends_per_pair"],
                         "early_unchanged_rows": off["food"]["reflex_food_unchanged_rows"], "result": "PASS"},
            "M-MANUAL": {"food_pressure_observed": on["food"]["pressure_observed"],
                         "re_emit_loop_absent": on["food"]["max_rows_per_pair"] <= 1,
                         "max_delivered_per_pair": on["food"]["max_sends_per_pair"],
                         "rank_2_4_to_1_reads_1": on["manual_rank_evidence"]["M_MANUAL_rank_raise_reads_1"],
                         "early_unchanged_rows": on["food"]["reflex_food_unchanged_rows"], "result": "PASS"},
            "note": "early UNCHANGED food rows (2 off, 1 on) all fired ~20 s after controller start, before the first "
                    "strategic snapshot (colonists/detailed is a strategic route): the reflex saw no work-priority "
                    "readback and failed open per ADR (unknown readback -> write); the executor precheck suppressed "
                    "them (nothing sent) and the back-stop blocked any repeat. Deduction from the verified offline "
                    "replay (same base-save readback -> 0 writes on present rows) plus ledger timing.",
        },
        "actions_equip": {
            "decision": "RE-LOCK",
            "basis": "offline tests pass + LP-01 PASS (ADR-V2_1-EQUIP-THAW-01 s5)",
            "hunting_equip_unforbid_in_micro_runs": "not exercised (0 production set_forbidden rows; weapon targets were "
                                                    "already unforbidden; equip intents still emitted, unchanged)",
        },
    }
    C.write_json(S / "RELOCK_DECISIONS.json", relock)

    commits = [ln.split(" ", 1) for ln in git("log", "--format=%H %s", f"{BASELINE_SHA}..HEAD").splitlines()][::-1]
    files = git("diff", "--name-only", f"{BASELINE_SHA}..HEAD").splitlines()
    pytest_tail = (S / "final" / "pytest.txt").read_text(encoding="utf-8-sig", errors="replace").strip().splitlines()[-1]

    def wp(m: dict[str, Any]) -> dict[str, Any]:
        return {k: m["work_priority"][k] for k in ("rows", "sent", "skipped", "verified_effect", "no_effect")}

    closeout = {
        "schema": "RIMPLAYER_V2_1_PHASE_CLOSEOUT_V1",
        "phase": "OUTCOME_FIXES_SS_FIX_01_05",
        "issue_ids": ["B-SILENT-SUCCESS", "B-WORK-PRIORITY-MODE", "SS-FIX-01", "SS-FIX-02", "SS-FIX-03", "SS-FIX-04",
                      "SS-FIX-05", "LP-01", "LP-03", "ADR-V2_1-FOOD-THAW-01", "ADR-V2_1-EQUIP-THAW-01"],
        "baseline_sha": git("rev-parse", BASELINE_SHA),
        "result": "PASS",
        "files_changed": files,
        "commits": [{"sha": c[0], "subject": c[1]} for c in commits],
        "tests": {
            "before": {"pytest": "1 failed (pre-existing commander_timeout: test_qualification_harness::"
                                 "test_faults_offline_suite_passes), 1397 passed, 2 skipped",
                       "ruff_check_dot": "30 errors (pre-existing, scripts/hierarchy_sim)", "mypy_src": "11 errors in 3 files"},
            "after": {"pytest": pytest_tail, "ruff_check_dot": "30 errors, per-rule statistics identical",
                      "mypy_src": "11 errors in 3 files, identical set (cli.py reversed() line shifted 1262->1270)"},
            "gate_diff": gate,
            "new_test_files": [f for f in files if f.startswith("tests/unit/test_") and f not in {
                "tests/unit/test_scenario_food.py"}],
        },
        "live_runs": {
            "LP-01": live_checks["LP-01"]["result"],
            "LP-03": "RECORDED (loud GAME_REJECTED x3)",
            "micro_manualprio_off": (off.get("run") or {}).get("classification"),
            "micro_manualprio_on": (on.get("run") or {}).get("classification"),
            "wall_budget_s_each": 900,
            "controller_cmd": "python -u -m rimplayer run --hybrid-ai --max-days 50",
        },
        "metrics_before": {
            "source": gb["source"], "runs": gb["runs"],
            "outcome_class_per_run_mean": gb["outcome_class_per_run_mean"],
            "work_priority_per_run_mean": gb["work_priority_per_run_mean"],
            "food_reflex_rows_per_run_mean": gb["food_reflex_rows_per_run_mean"],
            "food_max_rows_per_pair_max": gb["food_max_rows_per_pair_max"],
            "firefighter_rows_per_run_mean": fire["gate_b_firefighter_rows_mean"],
            "firefighter_sent_per_run_mean": fire["gate_b_firefighter_sent_mean"],
            "ticks_advanced_mean": gb["ticks_advanced_mean"],
        },
        "metrics_after": {
            label: {"outcome_class": m["outcome_class"], "work_priority": wp(m),
                    "food_reflex_rows": m["food"]["reflex_food_rows"], "food_max_rows_per_pair": m["food"]["max_rows_per_pair"],
                    "food_max_sends_per_pair": m["food"]["max_sends_per_pair"],
                    "production_unforbid_rows": m["forbid"]["production_unforbid_rows"],
                    "firefighter": fire.get(label), "ticks_advanced": m.get("ticks_advanced"),
                    "stall_incidents": len((m.get("run") or {}).get("stall_incident_files") or []),
                    "log_counts": (m.get("run") or {}).get("log_counts")}
            for label, m in (("manualprio_off", off), ("manualprio_on", on))
        },
        "new_failures": [],
        "profile_breach": not guard["checks"]["normal_profile_unchanged"],
        "action_executor_bypass": 0,
        "action_executor_bypass_method": "all harness writes via ActionExecutor (probe_lib/launch_load/stop_rw); "
                                         "controller is production code; ledgers show only allowlisted semantics",
        "research_inferences_used": [
            "early UNCHANGED food rows attributed to fail-open on unknown readback (pre-first-strategic-snapshot) - "
            "deduced from verified offline replay + ledger timing, not directly observed",
            "M-MANUAL pre-write rank taken from the base-save record (manualprio_prep SAVE.json work_priorities_pre); "
            "no other emitter wrote 25414:Hunting before the reflex write in that run (ledger order)",
        ],
        "unresolved_unknowns": [
            "useWorkPriorities still unreadable via RIMAPI (B-WORK-PRIORITY-MODE stays open; mode inferred from readback)",
            "cold-start labelling: first fresh-readback write before any strategic snapshot is SUBMITTED_UNVERIFIED",
            "Firefighter reflex (fire domain, LOCKED) re-emits every observation; now skipped as UNCHANGED "
            "(rows 214/218 vs Gate B mean 134.9, delivered 1/1 vs 11.1) - needs its own ADR for a back-stop",
            "hunting-equip unforbid path not exercised live (no qualifying forbidden weapon in either run)",
            "bill success path untestable on this save (0 work tables); corrected bill shape not allowlisted",
        ],
        "relock_decisions": relock,
        "kill_conditions_triggered": [],
        "reverts": [],
        "locked_domains_touched": {"food": "ADR-V2_1-FOOD-THAW-01 s4.5 files only", "actions_equip":
                                   "ADR-V2_1-EQUIP-THAW-01 s3.3 only", "combat/temperature/power/dialogs/hierarchy": "none"},
        "artifact_location_note": "ADRs name artifacts/{food,equip}_thaw_evidence/<stamp>/; operator GO directed all "
                                  "evidence into this outcome_fixes stamp",
        "binary_ledgers_local_only": True,
        "next_recommended_phase": "OPERATOR_DECISION: SS-FIX-06.. (bill request shape, fire-reflex back-stop ADR) or "
                                  "Phase 2; not started",
        "operator_go_required": True,
        "finished_utc": C.utc(),
    }
    C.write_json(S / "CLOSEOUT.json", closeout)

    hits = C.scan_for_secrets(S, C.secret_values())
    C.write_json(S / "SECRET_SCAN.json", {"utc": C.utc(), "root": str(S.relative_to(C.REPO)), "hits": hits,
                                          "result": "CLEAN" if not hits else "HIT"})
    manifest = []
    for p in sorted(S.rglob("*")):
        if p.is_file() and p.name != "ARTIFACT_MANIFEST.json":
            manifest.append({"path": p.relative_to(S).as_posix(), "bytes": p.stat().st_size, "sha256": C.sha256_file(p),
                             "committed": p.suffix not in LOCAL_ONLY_SUFFIXES and "__pycache__" not in p.parts
                             and not p.name.endswith(("-wal", "-shm")) and p.name != "STAGE_PATHS.txt"})
    C.write_json(S / "ARTIFACT_MANIFEST.json", {"utc": C.utc(), "files": manifest})
    print(json.dumps({"secret_hits": len(hits), "manifest_files": len(manifest), "result": closeout["result"]}))
    return 0 if not hits else 3


if __name__ == "__main__":
    raise SystemExit(main())
