"""Write CLOSEOUT.json (spec §40 schema), run secret scan, write ARTIFACT_MANIFEST.json.

Usage: finalize.py <stamp_dir> <tests_json_file>
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

PATTERNS = [re.compile(rb"sk-or-v1-[0-9a-f]{16,}"), re.compile(rb"Bearer\s+sk-[A-Za-z0-9_-]{16,}")]


def main(stamp: Path, tests_json: str) -> int:
    rel = lambda p: p.relative_to(C.REPO).as_posix()  # noqa: E731
    probe = json.loads((stamp / "work" / "PROBE_RESULTS.json").read_text(encoding="utf-8"))
    guard = json.loads((stamp / "work" / "GUARD_AFTER.json").read_text(encoding="utf-8"))["comparison"]
    ledger = json.loads((stamp / "work" / "LEDGER_PHASE1C.json").read_text(encoding="utf-8"))
    launch = json.loads((stamp / "work" / "LAUNCH_LOAD.json").read_text(encoding="utf-8"))
    stop = json.loads((stamp / "work" / "STOP.json").read_text(encoding="utf-8"))
    norm = json.loads((stamp / "NORMALIZED_ENDPOINTS.json").read_text(encoding="utf-8"))
    capm = json.loads((stamp / "CAPABILITY_MATRIX.json").read_text(encoding="utf-8"))
    ident = json.loads((stamp / "RIMAPI_BUILD_IDENTITY.json").read_text(encoding="utf-8"))
    unknowns = json.loads((stamp / "UNKNOWN_CAPABILITIES.json").read_text(encoding="utf-8"))["unknowns"]

    secrets = C.secret_values()
    hits = C.scan_for_secrets(stamp, secrets)
    for p in stamp.rglob("*"):
        if p.is_file() and any(pat.search(p.read_bytes()) for pat in PATTERNS):
            hits.append(str(p))
    hits = sorted(set(hits))

    closeout = {
        "schema": "RIMPLAYER_V2_1_PHASE_CLOSEOUT_V1",
        "phase": "PHASE_1C_RIMAPI_BUILD_CONTRACT",
        "task_id": "V2_1-RIMAPI-BUILD-CONTRACT-01",
        "issue_ids": ["RP2-018"],
        "baseline_sha": "5b4a185db49da1c84913730729a207f75602b2d1",
        "result": "PASS" if guard["all_ok"] and not hits and probe["non_get_requests"] == 0 else "FAIL",
        "files_changed": ["PROJECT_STATE.md", rel(stamp) + "/ (new, force-added)"],
        "commits": [],
        "commits_note": "single docs commit 'docs: pin RIMAPI 1.10.0 build contract and capability matrix' contains this file; its SHA is reported in the console summary (a file cannot contain its own commit SHA)",
        "tests": json.loads(Path(tests_json).read_text(encoding="utf-8")),
        "live_runs": {
            "count": 1,
            "session": "isolated -savedatafolder runtime/rimworld_data, BOT_DISPOSABLE_TEST",
            "save": "phase1c_contract_A (byte copy of gateb_frozen_base, sha256 af6a572e...87ff)",
            "load_to_playable_s": launch.get("load_to_playable_s"),
            "post_load_state": launch.get("post_load_state"),
            "probe_requests": probe["requests_total"],
            "probe_non_get_requests": probe["non_get_requests"],
            "sse_window_s": probe["sse"]["window_s"],
            "sse_event_type_counts": probe["sse"]["event_type_counts"],
            "action_executor_mutations": [a["semantic"] for a in ledger["actions"]],
            "stop": {"result": stop.get("result"), "exited_gracefully": stop.get("exited_gracefully"), "elapsed_s": stop.get("elapsed_s")},
        },
        "metrics_before": {"gate_b_endpoint_response_data_sha256": probe["endpoint_catalog"]["gate_b_response_data_sha256"],
                           "gate_b_endpoint_count": 191,
                           "normal_profile_protected_set_sha256": guard["normal_profile_sha_before"]},
        "metrics_after": {
            "endpoint_response_data_sha256": probe["endpoint_catalog"]["response_data_sha256"],
            "endpoint_catalog_matches_gate_b": probe["endpoint_catalog"]["matches_gate_b_response_data"],
            "endpoint_count": norm["count"], "counts_by_class": norm["counts_by_class"],
            "allowlisted_in_catalog": norm["allowlisted_in_catalog"], "forbidden_in_catalog": norm["forbidden_in_catalog"],
            "capability_counts_by_status": capm["counts_by_status"],
            "build_identity_matches_gate_b": ident["gate_b_freeze_comparison"]["build_identity_matches"],
            "rimapi_dll_sha256": ident["rimapi"]["assemblies_sha256"]["1.5/Assemblies/RIMAPI.dll"],
            "normal_profile_protected_set_sha256": guard["normal_profile_sha_after"],
            "guard_checks": guard["checks"],
        },
        "new_failures": [],
        "profile_breach": not guard["checks"]["normal_profile_unchanged"],
        "action_executor_bypass": probe["non_get_requests"],
        "research_inferences_used": [
            "STATIC_BINARY: SSE event names letter_received/dialog_option_selected/... from RIMAPI.dll strings (not verified live)",
            "INFERENCE_TO_TEST: game speed level from tick delta per wall second (~60 ticks/s observed at speed 1)",
            "INFERENCE_TO_TEST: pause cause from is_paused + force_pause windows + pinned Prefs",
        ],
        "unresolved_unknowns": [u["id"] for u in unknowns],
        "kill_conditions_triggered": [],
        "secret_scan": {"secret_values_checked": len(secrets), "pattern_checks": len(PATTERNS), "hits": hits},
        "interface_gap_result": "Only native dialog title/body/options + option choice MISSING (critical). Default NO_BRIDGE; no companion mod started. See INTERFACE_GAP_REPORT.json.",
        "next_recommended_phase": "OPERATOR_DECISION: PHASE_2_TYPED_COMMITMENTS_MONITORING (dialogs stay hold/closeout) OR INTERFACE_GAP_DIALOG_WORK (dialogs-domain thaw ADR + separate GO for companion read route)",
        "operator_go_required": True,
        "utc": C.utc(),
    }
    C.write_json(stamp / "CLOSEOUT.json", closeout)

    files = sorted(p for p in stamp.rglob("*") if p.is_file() and p.name != "ARTIFACT_MANIFEST.json")
    manifest = {"schema": "RIMPLAYER_V2_1_ARTIFACT_MANIFEST_V1", "stamp": stamp.name, "utc": C.utc(),
                "files": [{"path": p.relative_to(stamp).as_posix(), "bytes": p.stat().st_size, "sha256": C.sha256_file(p)} for p in files]}
    C.write_json(stamp / "ARTIFACT_MANIFEST.json", manifest)
    print(json.dumps({"result": closeout["result"], "secret_hits": hits, "files": len(files)}, indent=1))
    return 0 if closeout["result"] == "PASS" else 3


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve(), sys.argv[2]))
