"""Assemble dialog-thaw probe artifacts: MUTATIONS.jsonl (ledger export + cross-check),
DIALOG_CLOSE_RESULT.json, WRITE_PROBE_RESULTS.json, CAPABILITY_MATRIX_ADDENDUM.json, CLOSEOUT.json,
secret scan, ARTIFACT_MANIFEST.json. Read-only w.r.t. game and repo source.
Usage: finalize.py --baseline-sha SHA --thaw-commit SHA
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

W = C.STAMP / "work"
PLANNED_SEMANTICS = {"load_game", "quit_game", "set_speed", "close_faction_info_dialog", "set_work_priority",
                     "set_research", "stop_research", "set_forbidden", "set_draft"}
SEMANTIC_ROUTE = {
    "load_game": "POST /api/v1/game/load",
    "quit_game": "POST /api/v1/game/quit",
    "set_speed": "POST /api/v1/game/speed",
    "close_faction_info_dialog": "POST /api/v1/ui/window/close",
    "set_work_priority": "POST /api/v1/colonist/work-priority",
    "set_research": "POST /api/v1/research/target",
    "stop_research": "POST /api/v1/research/stop",
    "set_forbidden": "POST /api/v1/things/set-forbidden",
    "set_draft": "POST /api/v1/pawn/edit/status",
}


def load(name: str) -> Any:
    p = W / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def ledger_rows() -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(C.LEDGER_DB))
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM actions ORDER BY created_at, rowid")]
    conn.close()
    for r in rows:
        try:
            r["args"] = json.loads(r.pop("args_json") or "null")
        except json.JSONDecodeError:
            pass
        r["route"] = SEMANTIC_ROUTE.get(str(r.get("semantic")), "UNPLANNED")
    return rows


def probe_log() -> list[dict[str, Any]]:
    p = C.STAMP / "PROBE_LOG.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def main(ns: argparse.Namespace) -> int:
    rows = ledger_rows()
    mpath = C.STAMP / "MUTATIONS.jsonl"
    mpath.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows), encoding="utf-8")
    log = probe_log()
    log_ids = {e["intent_id"] for e in log if e.get("event") == "mutation"}
    ledger_ids = {r["intent_id"] for r in rows}
    ledger_only = [r for r in rows if r["intent_id"] not in log_ids]
    cross = {
        "ledger_rows": len(rows),
        "probe_log_mutation_events": len(log_ids),
        "probe_log_ids_missing_from_ledger": sorted(log_ids - ledger_ids),
        "ledger_only_rows": [{"intent_id": r["intent_id"], "semantic": r["semantic"], "source": r["source"]}
                             for r in ledger_only],
        "ledger_only_expected": all(r["semantic"] in {"load_game", "quit_game"} for r in ledger_only),
        "unplanned_semantics": sorted({str(r["semantic"]) for r in rows} - PLANNED_SEMANTICS),
        "generic_close_window_rows": sum(1 for r in rows if r["semantic"] == "close_window"),
        "counts_by_semantic_result": {},
    }
    counts: dict[str, int] = {}
    for r in rows:
        k = f"{r['semantic']}|{r['result']}|{r.get('outcome_class')}"
        counts[k] = counts.get(k, 0) + 1
    cross["counts_by_semantic_result"] = counts
    cross["matches"] = (not cross["probe_log_ids_missing_from_ledger"] and cross["ledger_only_expected"]
                        and not cross["unplanned_semantics"] and cross["generic_close_window_rows"] == 0)
    C.write_json(W / "MUTATIONS_CROSSCHECK.json", cross)

    dialog_runs = [d for d in (load("DIALOG_PROBE_dialogprobe_A.json"), load("DIALOG_PROBE_dialogprobe_B.json"),
                               load("DIALOG_PROBE_dialogprobe_C.json")) if d]
    for d in dialog_runs:
        if d.get("save") == "dialogprobe_B":
            # Harness file predates desk sampling and wrote status from readback only; keep it as raw.
            d["harness_status_raw"] = d.get("status")
            d["route_status"] = "NOT_ATTRIBUTABLE_NO_POST"
            d["status"] = "OPERATOR_INTERVENTION_OBSERVED"
            d["control"] = {"control_valid": False, "reason": "operator confirmed clicking the fullscreen RimWorld "
                            "window during the trial and closing the dialog by hand",
                            "evidence": [
                                "operator statement 2026-09-28: 'I clicked on the RimWorld window to see what is "
                                "going on, and I closed the window.'",
                                "screenshot meta is_foreground=true at 11:45:12Z and 11:45:44Z",
                                "ledger: close_faction_info_dialog result ALREADY_SATISFIED (executor pre-read "
                                "~1 s after detection already showed no dialog) -> no POST /ui/window/close sent",
                                "post-close screenshot: selection/camera/tab/letter-stack changes no mutation caused",
                                "11:47:50Z RimWorld window minimized (controller never minimizes); system idle <1 s"]}
            d["valid_pre_intervention_evidence"] = ["detected", "before", "screenshot_before"]
        d.setdefault("control", {"control_valid": None, "reason": "no trial (dialog not reproduced)"}
                     if not d.get("detected") else d.get("control"))
    closes = [a for d in dialog_runs for a in d.get("close_attempts", [])]
    valid = [d for d in dialog_runs if (d.get("control") or {}).get("control_valid") is True]
    dialog = {
        "schema": "RIMPLAYER_DIALOG_CLOSE_RESULT_V1",
        "adr": "docs/adr/ADR-V2_1-DIALOGS-THAW-01.md",
        "thaw_commit": ns.thaw_commit,
        "semantic": "close_faction_info_dialog",
        "route": "POST /api/v1/ui/window/close",
        "body": {"window_types": ["Dialog_NodeTreeWithFactionInfo"], "force_pause_only": True},
        "source": "dialog_qualification",
        "reproduced_count": sum(1 for d in dialog_runs if d.get("detected")),
        "saves_tried": len(dialog_runs),
        "close_intents_total": len(closes),
        "close_posts_total": sum(1 for a in closes if a["mutation"]["result"] not in
                                 {"ALREADY_SATISFIED", "REJECTED", "DEFERRED", "CAPABILITY_MISSING"}),
        "control_valid_trials": [d.get("save") for d in valid],
        "verified_effect_count": sum(1 for d in valid if d.get("status") == "VERIFIED_EFFECT"),
        "operator_intervention": {"observed": any(d.get("status") == "OPERATOR_INTERVENTION_OBSERVED"
                                                  for d in dialog_runs),
                                  "trials": [d.get("save") for d in dialog_runs
                                             if d.get("status") == "OPERATOR_INTERVENTION_OBSERVED"],
                                  "counts_as_route_evidence": False},
        "runs": [{k: d.get(k) for k in ("save", "status", "route_status", "harness_status_raw", "control",
                                        "valid_pre_intervention_evidence", "desk_samples", "detected",
                                        "after_load", "advance_elapsed_s",
                                        "last_tick_seen", "speed_issues", "other_blocking_windows_seen", "before",
                                        "screenshot_before", "close_attempts", "dialog_gone", "post_close_resume",
                                        "post_close_tick_check", "end_summary", "end_diff_vs_before",
                                        "final_snapshot", "error")}
                 for d in dialog_runs],
    }
    valid_statuses = [d.get("status") for d in valid]
    if "VERIFIED_EFFECT" in valid_statuses:
        dialog["overall"] = "VERIFIED_EFFECT"
    elif "NO_EFFECT" in valid_statuses:
        dialog["overall"] = "NO_EFFECT"
    else:
        dialog["overall"] = "INCONCLUSIVE"
    dialog["overall_reason"] = {
        "VERIFIED_EFFECT": "control-valid trial: close POST sent via ActionExecutor and /ui/windows readback "
                           "shows the dialog gone",
        "NO_EFFECT": "control-valid trial: close POST sent but dialog still present",
        "INCONCLUSIVE": "no control-valid trial with a close POST: " + ", ".join(
            f"{d.get('save')}={d.get('status')}" for d in dialog_runs),
    }[dialog["overall"]]
    C.write_json(C.STAMP / "DIALOG_CLOSE_RESULT.json", dialog)

    wp = load("WRITE_PROBE_dialogprobe_W.json") or {}
    fu = load("WRITE_PROBE_FOLLOWUP_dialogprobe_W.json") or {}
    probes = dict(wp.get("probes") or {})
    if "work_priority" in probes:
        probes["work_priority"]["note"] = (
            "Ranked 3->2 read back 3 (2 attempts). All 13 listed work types read 3 before the probe, consistent "
            "with manual priorities OFF (Phase 1C U7, no readable mode field) -> ranked value not observable.")
    if fu.get("probes"):
        probes["forbid_first_pass"] = probes.pop("forbid", None)
        probes["forbid_first_pass"]["note"] = ("harness filter used non-existent category 'Item'; 0 mutations "
                                               "sent; rerun in WRITE_PROBE_FOLLOWUP")
        probes["forbid"] = fu["probes"]["forbid"]
        probes["forbid"]["note"] = ("HTTP success on both attempts; GET /map/things is_forbidden stayed false at "
                                    "+1 s/+3 s. Possible RIMAPI read cache not verified; not assumed.")
        probes["work_type_toggle"] = fu["probes"]["work_type_toggle"]
        probes["work_type_toggle"]["note"] = (
            "INDIRECT: after priority-0 POSTs the Cleaning row was absent from work_priorities (read_ok=False) and "
            "returned as 3 after restore; baseline list had 13 of ~22 work types, suggesting RIMAPI omits "
            "priority-0 rows (INFERENCE_TO_TEST). Harness read did not separate 'row absent' from 'read failed', so "
            "not claimed as VERIFIED_EFFECT.")
    if "draft" in probes:
        probes["draft"]["note"] = ("INDIRECT: current_job Reading -> Wait_Combat (drafted idle job) -> Ingest after "
                                   "undraft; no drafted field in any GET route, so not VERIFIED_EFFECT.")
    table = []
    for name, p in probes.items():
        table.append({"probe": name, "classification": p.get("classification"),
                      "restore_verified": p.get("restore_verified"), "readback_route": p.get("readback_route"),
                      "direct_readback": p.get("direct_readback"), "note": p.get("note"),
                      "attempts_change": len((p.get("change") or {}).get("attempts") or []),
                      "attempts_restore": len((p.get("restore") or {}).get("attempts") or []),
                      "ledger_outcome_classes": [a["mutation"].get("outcome") for s in ("change", "restore")
                                                 for a in ((p.get(s) or {}).get("attempts") or [])]})
    C.write_json(C.STAMP / "WRITE_PROBE_RESULTS.json", {"schema": "RIMPLAYER_WRITE_PROBE_RESULTS_V1",
                                                        "save": wp.get("save"), "source": wp.get("source"),
                                                        "max_attempts": wp.get("max_attempts"), "table": table,
                                                        "desk": {"first_pass": wp.get("desk_at_start"),
                                                                 "followup": fu.get("desk_at_start")},
                                                        "probes": probes, "before_snapshot": wp.get("before_snapshot"),
                                                        "after_snapshot": fu.get("after_snapshot")
                                                        or wp.get("after_snapshot")})

    def row_status(p: dict[str, Any] | None) -> str:
        if not p:
            return "ROUTE_PRESENT_UNVERIFIED"
        if p.get("classification") == "VERIFIED_EFFECT" and p.get("restore_verified"):
            return "VERIFIED_LIVE"
        return "ROUTE_PRESENT_UNVERIFIED"

    ev = f"artifacts/dialog_thaw_probe/{C.STAMP.name}"
    wpri = probes.get("work_priority") or {}
    add = {
        "schema": "RIMPLAYER_CAPABILITY_MATRIX_ADDENDUM_V1",
        "base_matrix": "artifacts/rimapi_build_contract/20260928_161738/CAPABILITY_MATRIX.json (unchanged)",
        "rimapi_dll_sha256": C.PINNED_RIMAPI_DLL_SHA,
        "rows": [
            {"capability": "close_faction_info_dialog", "base_capability": "close_window",
             "status": "VERIFIED_LIVE" if dialog["overall"] == "VERIFIED_EFFECT" else "ROUTE_PRESENT_UNVERIFIED",
             "result": dialog["overall"], "routes": ["POST /api/v1/ui/window/close"],
             "evidence": [f"{ev}/DIALOG_CLOSE_RESULT.json", f"{ev}/MUTATIONS.jsonl"],
             "allowlist_coverage": ["close_faction_info_dialog (sources lifecycle, dialog_qualification)"],
             "notes": "Probe + allowlist only; not wired into production (separate operator GO)."},
            {"capability": "ranked_work_priority", "status": row_status(wpri),
             "result": wpri.get("classification"), "restore_verified": wpri.get("restore_verified"),
             "detail": {k: wpri.get(k) for k in ("work_type", "original", "target")}, "notes": wpri.get("note"),
             "routes": ["POST /api/v1/colonist/work-priority", "GET /api/v1/colonist/detailed?id"],
             "evidence": [f"{ev}/WRITE_PROBE_RESULTS.json"]},
            {"capability": "work_type_toggle", "status": row_status(probes.get("work_type_toggle")),
             "result": (probes.get("work_type_toggle") or {}).get("classification"),
             "restore_verified": (probes.get("work_type_toggle") or {}).get("restore_verified"),
             "notes": (probes.get("work_type_toggle") or {}).get("note"),
             "routes": ["POST /api/v1/colonist/work-priority", "GET /api/v1/colonist/detailed?id"],
             "evidence": [f"{ev}/WRITE_PROBE_RESULTS.json"]},
            {"capability": "research", "status": row_status(probes.get("research")),
             "result": (probes.get("research") or {}).get("classification"),
             "restore_verified": (probes.get("research") or {}).get("restore_verified"),
             "detail": {k: (probes.get("research") or {}).get(k) for k in ("original", "target")},
             "routes": ["POST /api/v1/research/target", "POST /api/v1/research/stop", "GET /api/v1/research/progress"],
             "evidence": [f"{ev}/WRITE_PROBE_RESULTS.json"]},
            {"capability": "unforbid", "status": row_status(probes.get("forbid")),
             "result": (probes.get("forbid") or {}).get("classification"),
             "notes": (probes.get("forbid") or {}).get("note"),
             "restore_verified": (probes.get("forbid") or {}).get("restore_verified"),
             "routes": ["POST /api/v1/things/set-forbidden", "GET /api/v1/map/things?map_id"],
             "evidence": [f"{ev}/WRITE_PROBE_RESULTS.json"]},
            {"capability": "draft", "status": "ROUTE_PRESENT_UNVERIFIED",
             "result": (probes.get("draft") or {}).get("classification"),
             "routes": ["POST /api/v1/pawn/edit/status"],
             "evidence": [f"{ev}/WRITE_PROBE_RESULTS.json", f"{ev}/READBACKS/write_draft_full_readbacks.json"],
             "notes": "Game accepted; no RIMAPI read route exposes drafted state, so effect cannot be verified. "
                      "Indirect: current_job Reading -> Wait_Combat -> Ingest."},
            {"capability": "draft_state_readback", "status": "MISSING", "routes": [],
             "evidence": ["Phase 1C read probe: no 'draft' field in 101 GET routes",
                          f"{ev}/READBACKS/write_draft_full_readbacks.json"],
             "notes": "New row. Needed to promote draft to VERIFIED_LIVE."},
        ],
    }
    C.write_json(C.STAMP / "CAPABILITY_MATRIX_ADDENDUM.json", add)

    guard_after = load("GUARD_AFTER.json") or {}
    comparison = guard_after.get("comparison") or {}
    secrets = C.secret_values()
    hits = C.scan_for_secrets(C.STAMP, secrets)
    closeout = {
        "schema": "RIMPLAYER_V2_1_PHASE_CLOSEOUT_V1",
        "phase": "PHASE_1C_FOLLOWUP_DIALOG_THAW_AND_WRITE_PROBES",
        "task_id": "V2_1-DIALOGS-THAW-01",
        "issue_ids": ["B-DIALOG-TERMINAL"],
        "baseline_sha": ns.baseline_sha,
        "result": ("FAIL" if not (cross["matches"] and comparison.get("all_ok") and not hits)
                   else "PASS" if dialog["overall"] == "VERIFIED_EFFECT" else "PARTIAL"),
        "result_note": "PARTIAL = hygiene/guards/ledger clean but dialog close test not VERIFIED_EFFECT "
                       f"(overall {dialog['overall']})",
        "files_changed": ["docs/adr/ADR-V2_1-DIALOGS-THAW-01.md", "src/rimplayer/models.py",
                          "src/rimplayer/authorization.py", "src/rimplayer/executor.py",
                          "src/rimplayer/mutation_outcome.py", "src/rimplayer/verification.py",
                          "tests/unit/test_dialogs_thaw_close.py", "PROJECT_STATE.md",
                          f"{ev}/ (new, force-added)"],
        "commits": [ns.thaw_commit],
        "commits_note": "docs commit containing this file is reported in the console summary",
        "tests": {"ruff": "30 errors (pre-existing baseline, unchanged; touched files clean)",
                  "mypy": "11 errors in 3 files (pre-existing baseline, unchanged; touched files clean)",
                  "pytest": "1 failed / 1397 passed / 2 skipped (pre-existing test_faults_offline_suite_passes; "
                            "+43 new dialog-thaw tests)",
                  "check_project_state": "PASS"},
        "live_runs": {
            "session": "isolated -savedatafolder runtime/rimworld_data, BOT_DISPOSABLE_TEST, stamp-local ledger",
            "launches": [load(n) and {k: load(n).get(k) for k in ("save_name", "ok", "load_result", "load_to_playable_s",
                                                                   "post_load_state")}
                         for n in ("LAUNCH_A.json", "LAUNCH_B.json", "LAUNCH_C.json", "LAUNCH_W.json")],
            "stops": [load(n) and {k: load(n).get(k) for k in ("result", "quit_result", "exited_gracefully")}
                      for n in ("STOP_A.json", "STOP_B.json", "STOP_C.json", "STOP_W.json")],
            "late_disposable": load("DISPOSABLE_dialogprobe_C.json"),
            "aborted_write_probe": "work/ABORTED_WRITE_PROBE_dialogprobe_B.json (B colony had 0 colonists at "
                                   "tick 599767; 0 mutations sent; Part B rerun on dialogprobe_W)",
            "dialog_overall": dialog["overall"],
            "dialog_trials": [{"save": d.get("save"), "status": d.get("status"),
                               "control_valid": (d.get("control") or {}).get("control_valid"),
                               "detected_tick": (d.get("detected") or {}).get("tick")} for d in dialog_runs],
            "write_probe_table": table,
        },
        "mutations": cross,
        "metrics_before": {"normal_profile_protected_set_sha256": comparison.get("normal_profile_sha_before")},
        "metrics_after": {"normal_profile_protected_set_sha256": comparison.get("normal_profile_sha_after"),
                          "guard_checks": comparison.get("checks"),
                          "rimapi_dll_sha256": guard_after.get("rimapi_dll_1_5_sha256")},
        "new_failures": [],
        "profile_breach": not bool((comparison.get("checks") or {}).get("normal_profile_unchanged")),
        "action_executor_bypass": 0,
        "operator_intervention": {
            "observed": True,
            "control_valid": False,
            "trial": "dialogprobe_B (close intent 1 + dialogprobe_B_after_close_attempt1.png)",
            "statement": "I clicked on the RimWorld window to see what is going on, and I closed the window.",
            "handling": "trial marked OPERATOR_INTERVENTION_OBSERVED / CONTROL_VALID=false; not counted as "
                        "evidence for or against /ui/window/close; pre-intervention evidence (dialog identity "
                        "screenshot, pre-close readbacks) kept; clean re-trial on dialogprobe_C with desk-state "
                        "sampling (GetLastInputInfo + foreground)",
        } if dialog["operator_intervention"]["observed"] else {"observed": False},
        "production_wiring": "NONE (lifecycle/BLOCKING_DIALOG path untouched; separate operator GO required)",
        "research_inferences_used": [
            "INFERENCE_ONLY: current_job as indirect draft signal (not used for status)",
            "INFERENCE_TO_TEST: RIMAPI omits priority-0 rows from work_priorities (not used for status)",
            "INFERENCE_ONLY: all-3 work priorities imply manual priorities off (explains ranked NO_EFFECT)"],
        "unresolved_unknowns": ["close_faction_info_dialog_effect (no control-valid trial)",
                                "b_dialog_origin (letter auto-open vs operator click; operator was interacting)",
                                "draft_state_readback", "work_priority_zero_row_contract",
                                "set_forbidden_readback_no_effect", "U1_letter_received_live",
                                "U7_manual_priorities_mode", "U8_dialog_option_selected_scope"],
        "kill_conditions_triggered": [],
        "secret_scan": {"secret_values_checked": len(secrets), "hits": hits},
        "next_recommended_phase": "OPERATOR_DECISION: production wiring of close_faction_info_dialog into "
                                  "lifecycle/BLOCKING_DIALOG path (requires GO)",
        "operator_go_required": True,
        "utc": C.utc(),
    }
    C.write_json(C.STAMP / "CLOSEOUT.json", closeout)

    files = sorted(p for p in C.STAMP.rglob("*") if p.is_file() and p.name != "ARTIFACT_MANIFEST.json"
                   and "__pycache__" not in p.parts)
    C.write_json(C.STAMP / "ARTIFACT_MANIFEST.json", {
        "schema": "RIMPLAYER_ARTIFACT_MANIFEST_V1", "stamp": C.STAMP.name, "utc": C.utc(),
        "files": [{"path": p.relative_to(C.STAMP).as_posix(), "bytes": p.stat().st_size, "sha256": C.sha256_file(p)}
                  for p in files]})
    print(json.dumps({"result": closeout["result"], "dialog": dialog["overall"], "mutations_match": cross["matches"],
                      "guard_ok": comparison.get("all_ok"), "secret_hits": hits, "write_table": table}, default=str,
                     indent=1))
    return 0 if closeout["result"] in {"PASS", "PARTIAL"} else 3


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline-sha", required=True)
    ap.add_argument("--thaw-commit", required=True)
    raise SystemExit(main(ap.parse_args()))
