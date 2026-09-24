"""Phase 1 — STATUS_RECONCILIATION.md with truth classifications."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rimplayer.diagnostic.run import DiagnosticRun

UI_DASHBOARD_PASS_RUN = "20260922T220709Z"
LATEST_QUAL_READY_RUN = "20260922T224448Z"


def _load_manifest(qual_dir: Path) -> dict[str, Any] | None:
    path = qual_dir / "manifest.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return {str(key): value for key, value in payload.items()}


def _doc_header_claims(repo_root: Path) -> dict[str, str]:
    claims: dict[str, str] = {}
    status_path = repo_root / "IMPLEMENTATION_STATUS.md"
    if status_path.is_file():
        text = status_path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines()[:40]:
            if line.startswith("current_gate:") or line.startswith("status:"):
                key, _, value = line.partition(":")
                claims[key.strip()] = value.strip()
    checklist = repo_root / "CHECKLIST.md"
    if checklist.is_file():
        claims["CHECKLIST.md"] = "present"
    return claims


def write_status_reconciliation(run: DiagnosticRun, *, repo_root: Path) -> Path:
    artifacts = repo_root / "artifacts" / "qualification"
    ui_manifest = _load_manifest(artifacts / UI_DASHBOARD_PASS_RUN) if artifacts.is_dir() else None
    ready_manifest = _load_manifest(artifacts / LATEST_QUAL_READY_RUN) if artifacts.is_dir() else None

    doc_claims = _doc_header_claims(repo_root)

    rows: list[dict[str, str]] = [
        {
            "subsystem": "dashboard_ui",
            "latest_artifact": f"artifacts/qualification/{UI_DASHBOARD_PASS_RUN}/18_dashboard/",
            "latest_pass": UI_DASHBOARD_PASS_RUN,
            "latest_fail": "none_recorded_in_this_reconciliation",
            "pass_superseded_fail": "n/a",
            "newer_regression": "reported_operator_UI_break_unverified",
            "doc_claim": doc_claims.get("status", "unknown"),
            "truth": "HISTORICAL_PASS_REGRESSION_REOPENED",
            "notes": (
                f"Dashboard E2E was E2E_PASS in {UI_DASHBOARD_PASS_RUN}; "
                "fresh UI failure reported — treat as regression until new probe."
            ),
        },
        {
            "subsystem": "offline_suite",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}/01_offline/",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "none_in_latest_ready_run",
            "pass_superseded_fail": "yes_historically",
            "newer_regression": "unknown_pending_today_rerun",
            "doc_claim": doc_claims.get("status", "unknown"),
            "truth": "CURRENT_UNKNOWN",
            "notes": "Re-run under this diagnostic 01_repo before trusting.",
        },
        {
            "subsystem": "hierarchy",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "historical_compressed_smoke_cab98cb4",
            "pass_superseded_fail": "yes_in_qualification_artifact",
            "newer_regression": "not_rerun_this_campaign",
            "doc_claim": "mixed (PENDING header vs later ready prose)",
            "truth": "CURRENT_UNKNOWN",
            "notes": "Do not copy Sep 22 PASS forward; requalify later.",
        },
        {
            "subsystem": "dialogs",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "none_in_latest_ready_run",
            "pass_superseded_fail": "yes",
            "newer_regression": "not_rerun",
            "doc_claim": "mixed",
            "truth": "CURRENT_UNKNOWN",
            "notes": "Historical E2E_PASS; fresh diagnostic pending.",
        },
        {
            "subsystem": "combat",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "none_in_latest_ready_run",
            "pass_superseded_fail": "yes",
            "newer_regression": "not_rerun",
            "doc_claim": "mixed",
            "truth": "CURRENT_UNKNOWN",
            "notes": "Full live combat not started by diag-harness/offline-now.",
        },
        {
            "subsystem": "faults",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "none_in_latest_ready_run",
            "pass_superseded_fail": "yes",
            "newer_regression": "not_rerun",
            "doc_claim": "mixed",
            "truth": "CURRENT_UNKNOWN",
            "notes": "",
        },
        {
            "subsystem": "five_day",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}/21_qualification/",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "none_in_latest_ready_run",
            "pass_superseded_fail": "yes",
            "newer_regression": "not_rerun",
            "doc_claim": "mixed",
            "truth": "CURRENT_UNKNOWN",
            "notes": "6/6 claimed historically; Gate 9B not started this campaign.",
        },
        {
            "subsystem": "gate9b_readiness",
            "latest_artifact": f"artifacts/qualification/{LATEST_QUAL_READY_RUN}/GATE9B_READINESS.json",
            "latest_pass": LATEST_QUAL_READY_RUN,
            "latest_fail": "n/a",
            "pass_superseded_fail": "n/a",
            "newer_regression": "UI_regression_reopens_readiness",
            "doc_claim": (
                f"manifest ready_for_gate_9b="
                f"{(ready_manifest or {}).get('ready_for_gate_9b')}; "
                f"IMPLEMENTATION_STATUS status={doc_claims.get('status')}"
            ),
            "truth": "HISTORICAL_PASS_REGRESSION_REOPENED",
            "notes": (
                "Historical READY_FOR_GATE_9B=true is immutable under qualification/; "
                "new diagnostic GATE9B_READINESS starts false until evidenced."
            ),
        },
        {
            "subsystem": "benchmark_lock",
            "latest_artifact": "artifacts/runs/benchmark_lock.json + series3/SERIES.json",
            "latest_pass": "registered_not_started",
            "latest_fail": "n/a",
            "pass_superseded_fail": "n/a",
            "newer_regression": "ai_mode_none_vs_product_hybrid",
            "doc_claim": "series 3 registered; product path hybrid",
            "truth": "CURRENT_UNKNOWN",
            "notes": "runs_started=false; do not start Gate 9B; lock AI mode needs explicit decision later.",
        },
        {
            "subsystem": "needle_tools",
            "latest_artifact": "archived NEEDLE_TOOL_MATRIX + semantic registry",
            "latest_pass": "inventory_only",
            "latest_fail": "C-10 meal bills path unverified",
            "pass_superseded_fail": "no",
            "newer_regression": "unknown",
            "doc_claim": "matrix present",
            "truth": "CURRENT_UNKNOWN",
            "notes": "Sibling defect-reaudit owns live tool hide/show.",
        },
    ]

    lines = [
        "# STATUS_RECONCILIATION",
        "",
        f"- diagnostic_run: `{run.run_id}`",
        f"- run_path: `{run.root.resolve()}`",
        f"- ui_historical_pass_run: `{UI_DASHBOARD_PASS_RUN}` "
        f"(dashboard gate={(ui_manifest or {}).get('gates', {}).get('dashboard')})",
        f"- latest_qualification_ready_run: `{LATEST_QUAL_READY_RUN}` "
        f"(ready_for_gate_9b={(ready_manifest or {}).get('ready_for_gate_9b')})",
        "",
        "## Truth classes",
        "",
        "- `CURRENT_PASS`",
        "- `CURRENT_FAIL`",
        "- `CURRENT_UNKNOWN`",
        "- `HISTORICAL_FAIL_FIXED`",
        "- `HISTORICAL_PASS_REGRESSION_REOPENED`",
        "- `NOT_TESTABLE`",
        "- `NOT_IMPLEMENTED`",
        "",
        "## Living doc header claims",
        "",
    ]
    for key, value in doc_claims.items():
        lines.append(f"- `{key}`: `{value}`")
    lines.extend(["", "## Subsystems", ""])
    for row in rows:
        lines.extend(
            [
                f"### {row['subsystem']}",
                f"- latest_artifact: `{row['latest_artifact']}`",
                f"- latest_PASS: `{row['latest_pass']}`",
                f"- latest_FAIL: `{row['latest_fail']}`",
                f"- PASS_superseded_FAIL: `{row['pass_superseded_fail']}`",
                f"- newer_regression: `{row['newer_regression']}`",
                f"- doc_claim: {row['doc_claim']}",
                f"- truth: `{row['truth']}`",
                f"- notes: {row['notes']}",
                "",
            ]
        )
    lines.extend(
        [
            "## Campaign rule",
            "",
            "Do not promote historical qualification PASS into this diagnostic run.",
            "UI starts as `HISTORICAL_PASS_REGRESSION_REOPENED` until a fresh UI probe says otherwise.",
            "",
        ]
    )
    path = run.write_text("STATUS_RECONCILIATION.md", "\n".join(lines))
    run.write_json("STATUS_RECONCILIATION.json", {"rows": rows, "doc_claims": doc_claims})
    run.reconciliation_done = True
    run.persist_state()
    return path
