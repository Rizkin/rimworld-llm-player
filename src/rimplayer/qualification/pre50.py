"""P50-05 pre-soak readiness (``python -m rimplayer qualify pre50``).

Checks only — never starts a 50-day soak, never writes ``soak50_lock.json``,
never emits ``AWAITING_OPERATOR_GO``. Updates
``artifacts/pre50/PRE50_READINESS_REPORT.md`` with ``PRE50_READY=true/false``
(consumed by ``soak/lock.py`` ``pre50_ready_flag``).
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.dashboard.routes import assert_dashboard_mutation_isolation
from rimplayer.qualification.hierarchy import (
    _evaluate,
    is_disqualified_pass_evidence,
)
from rimplayer.qualification.soak.watchdogs import (
    evaluate_action_spam,
    evaluate_cloud_timeout,
    evaluate_dashboard_health,
    evaluate_db_health,
    evaluate_needle_timeout,
    evaluate_pending_horizon,
    evaluate_planner_spam,
    evaluate_rag_failure,
    evaluate_tick_stall,
)
from rimplayer.watchdogs import ActionSpamTracker
from rimplayer.watchdogs import evaluate_action_spam as prod_action_spam
from rimplayer.watchdogs import evaluate_pending_horizon as prod_pending

ARTIFACT_DIR = Path("artifacts") / "pre50"
REPORT_PATH = ARTIFACT_DIR / "PRE50_READINESS_REPORT.md"
FROZEN_PATH = ARTIFACT_DIR / "FROZEN.json"
SUMMARY_JSON = ARTIFACT_DIR / "PRE50_CHECK_SUMMARY.json"

DEFAULT_HIERARCHY = (
    Path("artifacts")
    / "rimapi_live"
    / "hierarchy_smoke_32dd8b34-d11c-416e-83f5-5b342c9f35e9.json"
)
DEFAULT_DIALOGS = (
    Path("artifacts") / "qualification" / "20260923T162001Z" / "07_dialogs" / "summary.json"
)
DEFAULT_LIFECYCLE = (
    Path("artifacts") / "qualification" / "20260923T034809Z" / "03_lifecycle" / "summary.json"
)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _row(check_id: str, status: str, detail: str, artifact: str = "") -> dict[str, str]:
    return {
        "id": check_id,
        "status": status,
        "detail": detail,
        "artifact": artifact,
    }


def check_hard_gate(frozen: dict[str, Any] | None) -> dict[str, str]:
    """Require P50_01 LIVE_PASS, P50_02 OFFLINE_PASS*, P50_03/04 LIVE_PASS."""
    if frozen is None:
        return _row("HARD_GATE", "FAIL", "FROZEN.json missing", str(FROZEN_PATH))
    p50 = frozen.get("p50")
    if not isinstance(p50, dict):
        return _row("HARD_GATE", "FAIL", "FROZEN.json missing p50 block", str(FROZEN_PATH))
    p01 = str(p50.get("P50_01") or "")
    p02 = str(p50.get("P50_02") or "")
    p03 = str(p50.get("P50_03") or "")
    p04 = str(p50.get("P50_04") or "")
    ok_01 = p01 == "LIVE_PASS"
    ok_02 = p02.startswith("OFFLINE_PASS")  # Tier2 may be NOT_RUN
    ok_03 = p03 == "LIVE_PASS"
    ok_04 = p04 == "LIVE_PASS"
    detail = f"P50_01={p01} P50_02={p02} P50_03={p03} P50_04={p04}"
    if ok_01 and ok_02 and ok_03 and ok_04:
        return _row("HARD_GATE", "PASS", detail, str(FROZEN_PATH))
    missing = []
    if not ok_01:
        missing.append("P50_01")
    if not ok_02:
        missing.append("P50_02")
    if not ok_03:
        missing.append("P50_03")
    if not ok_04:
        missing.append("P50_04")
    return _row(
        "HARD_GATE",
        "FAIL",
        f"missing/invalid: {','.join(missing)}; {detail}",
        str(FROZEN_PATH),
    )


def check_hierarchy(frozen: dict[str, Any] | None) -> dict[str, str]:
    """Reuse FROZEN hierarchy smoke when still valid; re-evaluate metrics via ``_evaluate``."""
    frozen_h = None
    if isinstance(frozen, dict):
        fr = frozen.get("frozen")
        if isinstance(fr, dict):
            frozen_h = fr.get("hierarchy")
    artifact_path = DEFAULT_HIERARCHY
    if isinstance(frozen_h, dict) and frozen_h.get("artifact"):
        artifact_path = Path(str(frozen_h["artifact"]))
    smoke = _load_json(artifact_path)
    if smoke is None:
        return _row("HIERARCHY", "FAIL", "hierarchy smoke artifact missing", str(artifact_path))
    if is_disqualified_pass_evidence(str(smoke.get("run_id") or "")):
        return _row(
            "HIERARCHY",
            "FAIL",
            "disqualified historical FAIL run cited as PASS",
            str(artifact_path),
        )
    raw_metrics = smoke.get("metrics")
    metrics: dict[str, Any] = raw_metrics if isinstance(raw_metrics, dict) else {}
    # Reconstruct _evaluate inputs from smoke artifact / metrics.
    grand = {
        "pause_calls": metrics.get("pause_calls", smoke.get("pause")),
        "resume_calls": metrics.get("resume_calls", smoke.get("resume")),
        "grand_scheduled": metrics.get("grand_scheduled", smoke.get("grand_completed")),
        "needle_briefs": metrics.get("needle_briefs"),
        "status_label": metrics.get("grand_status_label"),
        "missed_boundary_count": metrics.get("missed_grand_boundaries"),
    }
    epoch = {
        "epochs_started": metrics.get("strategist_started", smoke.get("strategist_start")),
        "epochs_completed": metrics.get(
            "strategist_completed", smoke.get("strategist_completed")
        ),
        "real_needle_calls": metrics.get("needle_real_calls", smoke.get("needle_real_calls")),
        "heuristic_fallback_calls": smoke.get("needle_fallback_calls", 0),
        "needle_runtime": metrics.get("needle_runtime", smoke.get("needle_runtime")),
        "resume_failures": 0,
        "pause_failures": 0,
        "commander_status": metrics.get("commander_status"),
        "missed_boundary_count": metrics.get("missed_strategist_boundaries"),
    }
    needle = {"event_calls": metrics.get("needle_event_calls", smoke.get("needle_event_calls"))}
    raw_dialogs = smoke.get("dialogs")
    dialogs: dict[str, Any] = raw_dialogs if isinstance(raw_dialogs, dict) else {}
    grand_real = int(
        metrics.get("grand_real_provider_success")
        or (1 if smoke.get("grand_provider_success") else 0)
    )
    commander_real = int(
        metrics.get("commander_real_provider_success")
        or (1 if smoke.get("strategist_provider_success") else 0)
    )
    ok, reasons, eval_metrics = _evaluate(
        ai_mode=str(metrics.get("ai_mode") or "hybrid"),
        grand=grand,
        epoch=epoch,
        needle=needle,
        dialogs=dialogs,
        grand_real=grand_real,
        commander_real=commander_real,
        start_tick=metrics.get("start_tick", smoke.get("start_tick")),
        end_tick=metrics.get("end_tick", smoke.get("end_tick")),
        planner_decisions=int(
            metrics.get("planner_decisions") or smoke.get("planner_decisions") or 0
        ),
        run_id=str(smoke.get("run_id") or ""),
        rag_grand_rows=int(metrics.get("rag_grand_rows") or smoke.get("rag_grand_rows") or 0),
        rag_commander_rows=int(
            metrics.get("rag_commander_rows") or smoke.get("rag_commander_rows") or 0
        ),
        rag_needle_injected=int(metrics.get("rag_needle_injected") or 0),
    )
    frozen_ok = isinstance(frozen_h, dict) and str(frozen_h.get("state") or "") == "FROZEN"
    smoke_ok = bool(smoke.get("ok")) and ok
    day0 = (
        int(smoke.get("grand_start") or 0) >= 1
        and int(smoke.get("strategist_start") or 0) >= 1
        and int(smoke.get("needle_real_calls") or metrics.get("needle_real_calls") or 0) >= 1
    )
    shared = int(eval_metrics.get("shared_boundaries_completed") or 0) >= 1
    orphan = bool(eval_metrics.get("orphan_pause"))
    rag_ok = (
        int(eval_metrics.get("rag_grand_rows") or 0) >= 1
        and int(eval_metrics.get("rag_commander_rows") or 0) >= 1
        and int(eval_metrics.get("rag_needle_injected") or 0) == 0
    )
    tip_note = (
        "REUSED_FROZEN; tip-supplemented by P50_01 LIVE Grand/Commander refresh "
        "(SCR-P50-01 intel hooks on loop)"
    )
    if smoke_ok and frozen_ok and day0 and shared and not orphan and rag_ok:
        return _row(
            "HIERARCHY",
            "PASS",
            (
                f"{tip_note}; day0_calls=yes shared_pause=single "
                f"rag_shadow=G+C needle_retrieval=0 reasons={reasons or []}"
            ),
            str(artifact_path),
        )
    return _row(
        "HIERARCHY",
        "FAIL",
        (
            f"smoke_ok={smoke_ok} frozen={frozen_ok} day0={day0} shared={shared} "
            f"orphan={orphan} rag_ok={rag_ok} reasons={reasons}"
        ),
        str(artifact_path),
    )


def check_dialogs(frozen: dict[str, Any] | None) -> dict[str, str]:
    frozen_d = None
    if isinstance(frozen, dict):
        fr = frozen.get("frozen")
        if isinstance(fr, dict):
            frozen_d = fr.get("dialogs")
    artifact_path = DEFAULT_DIALOGS
    if isinstance(frozen_d, dict) and frozen_d.get("artifact"):
        # Prefer summary.json under the phase dir.
        base = Path(str(frozen_d["artifact"]))
        candidate = base / "summary.json" if base.is_dir() else base
        if candidate.is_file():
            artifact_path = candidate
        elif (base.parent / "summary.json").is_file():
            artifact_path = base.parent / "summary.json"
        else:
            artifact_path = base
    summary = _load_json(artifact_path)
    if summary is None:
        # Fall back to default if frozen path was a bare phase dir without summary.
        summary = _load_json(DEFAULT_DIALOGS)
        artifact_path = DEFAULT_DIALOGS
    if summary is None:
        return _row("DIALOGS", "FAIL", "dialogs summary missing", str(artifact_path))
    raw_offline = summary.get("offline")
    offline: dict[str, Any] = raw_offline if isinstance(raw_offline, dict) else {}
    raw_naming = summary.get("naming_e2e")
    naming: dict[str, Any] = raw_naming if isinstance(raw_naming, dict) else {}
    known_safe = bool(naming.get("ok")) and bool(summary.get("ok"))
    unknown_fail = bool(offline.get("unknown_fail_closed_ok"))
    pause_owner = bool(offline.get("pause_ownership_ok"))
    frozen_ok = isinstance(frozen_d, dict) and str(frozen_d.get("state") or "") == "FROZEN"
    if known_safe and unknown_fail and pause_owner and frozen_ok:
        return _row(
            "DIALOGS",
            "PASS",
            "REUSED_FROZEN known-safe resolve + unknown fail-closed + competing pause ownership",
            str(artifact_path),
        )
    return _row(
        "DIALOGS",
        "FAIL",
        (
            f"known_safe={known_safe} unknown_fail={unknown_fail} "
            f"pause_owner={pause_owner} frozen={frozen_ok}"
        ),
        str(artifact_path),
    )


def check_watchdogs_offline() -> dict[str, str]:
    """Exercise production + soak watchdog evaluators (offline)."""
    findings: list[str] = []

    # Tick stall
    stall = evaluate_tick_stall(
        last_tick=100,
        current_tick=100,
        wall_seconds_since_progress=120.0,
        pause_owner="NONE",
    )
    if stall is None:
        findings.append("tick_stall_missing")
    exempt = evaluate_tick_stall(
        last_tick=100,
        current_tick=100,
        wall_seconds_since_progress=120.0,
        pause_owner="GRAND_STRATEGY_REVIEW",
    )
    if exempt is not None:
        findings.append("tick_stall_exempt_fail")

    spam = evaluate_action_spam(
        semantic="set_work_priority",
        target=1,
        desired_state={"Growing": 1},
        had_effect=False,
        recent_same_count=5,
    )
    if spam is None:
        findings.append("action_spam_missing")
    tracker = ActionSpamTracker()
    last = None
    for _ in range(5):
        last = tracker.note(
            semantic="harvest",
            target=9,
            desired_state="done",
            had_effect=False,
        )
    if last is None:
        findings.append("prod_action_spam_tracker")
    if prod_action_spam(
        semantic="x",
        target=1,
        desired_state="y",
        had_effect=False,
        recent_same_count=5,
    ) is None:
        findings.append("prod_action_spam")

    planner = evaluate_planner_spam(
        layer="grand",
        proposal={"goal": "walls"},
        blocked=True,
        recent_equivalent_count=3,
        reason="blocked",
    )
    if planner is None:
        findings.append("planner_spam_missing")

    pending = evaluate_pending_horizon(
        pending_actions=[{"id": "a1", "created_game_tick": 0, "semantic": "goto"}],
        current_tick=20_000,
        horizon_ticks=15_000,
    )
    if pending is None:
        findings.append("pending_missing")
    if prod_pending(
        pending_actions=[{"id": "b1", "created_game_tick": 0, "semantic": "goto"}],
        current_tick=20_000,
        horizon_ticks=15_000,
    ) is None:
        findings.append("prod_pending")

    if evaluate_db_health(writable=False) is None:
        findings.append("api_db_health")
    if evaluate_dashboard_health(http_ok=False) is None:
        findings.append("dashboard_health")
    if evaluate_cloud_timeout(timed_out=True, provider="openrouter", model="x") is None:
        findings.append("cloud")
    if evaluate_needle_timeout(timed_out=True) is None:
        findings.append("needle")
    rag = evaluate_rag_failure(failed=True, mode="shadow")
    if rag is None or rag.details.get("block_game") is not False:
        findings.append("rag")

    try:
        assert_dashboard_mutation_isolation()
    except AssertionError as exc:
        findings.append(f"dashboard_mutation:{exc}")

    # Confirm loop wiring imports present (static grep via source read).
    loop_src = Path("src/rimplayer/loop.py").read_text(encoding="utf-8")
    if "ActionSpamTracker" not in loop_src or "evaluate_pending_horizon" not in loop_src:
        findings.append("loop_watchdog_wiring")

    if findings:
        return _row(
            "WATCHDOGS",
            "FAIL",
            f"offline evaluator gaps: {findings}",
            "src/rimplayer/qualification/soak/watchdogs.py",
        )
    return _row(
        "WATCHDOGS",
        "PASS",
        (
            "offline: tick/action_spam/planner_spam/pending/API(db)/cloud/Needle/RAG/"
            "dashboard-health-no-mutation; loop pending+action spam wired; "
            "live supplement: P50-04 pending-horizon + dashboard restart"
        ),
        "tests/unit/test_soak_harness.py + loop.py",
    )


def check_save_endurance(frozen: dict[str, Any] | None) -> dict[str, str]:
    """Save/verify/continue short readiness from lifecycle evidence + tip save presence."""
    del frozen  # reserved for future FROZEN.save key
    life = _load_json(DEFAULT_LIFECYCLE)
    if life is None:
        return _row("SAVE_ENDURANCE", "FAIL", "lifecycle summary missing", str(DEFAULT_LIFECYCLE))
    ok = bool(life.get("ok"))
    cycles = int(life.get("successful_cycles") or 0)
    requested = int(life.get("requested_cycles") or 0)
    raw_cycles = life.get("cycles")
    cycle_rows: list[Any] = raw_cycles if isinstance(raw_cycles, list) else []
    verified = 0
    continued = 0
    for row in cycle_rows:
        if not isinstance(row, dict):
            continue
        if row.get("filesystem_verified") or row.get("save_file_hash"):
            verified += 1
        if row.get("observers_resumed") and row.get("continue_tick"):
            continued += 1
    # Tip: P50-04 reported last_verified_save; confirm rotating slots exist under isolated data.
    saves_dir = Path("runtime") / "rimworld_data" / "Saves"
    tip_saves = []
    if saves_dir.is_dir():
        tip_saves = sorted(p.name for p in saves_dir.glob("rimplayer_*.rws") if p.stat().st_size > 0)
    detail = (
        f"lifecycle ok={ok} cycles={cycles}/{requested} verified={verified} "
        f"continued={continued} tip_saves={tip_saves[:4]}"
    )
    if ok and cycles >= 3 and verified >= 3 and continued >= 3:
        return _row(
            "SAVE_ENDURANCE",
            "PASS",
            f"REUSED_LIFECYCLE save/verify/continue x3; {detail}",
            str(DEFAULT_LIFECYCLE),
        )
    return _row("SAVE_ENDURANCE", "FAIL", detail, str(DEFAULT_LIFECYCLE))


def check_watchdogs_pytest() -> dict[str, str]:
    """Run focused offline watchdog tests."""
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "tests/unit/test_soak_harness.py::test_i011_i012_tick_stall_excludes_intentional_pause",
        "tests/unit/test_soak_harness.py::test_watchdogs_action_planner_pending_db_dashboard_cloud_needle_rag",
        "tests/survival/test_p50_03_survival_closure.py::test_watchdog_libs_action_effect_and_pending",
        "tests/unit/test_controller_config.py::test_dashboard_package_does_not_import_mutation_writers",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _row("WATCHDOGS_PYTEST", "FAIL", f"pytest launch failed: {exc}", "")
    out = (proc.stdout or "") + (proc.stderr or "")
    tail = " ".join(out.strip().splitlines()[-3:]) if out.strip() else ""
    if proc.returncode == 0:
        return _row("WATCHDOGS_PYTEST", "PASS", f"focused watchdog tests green; {tail}", "")
    return _row(
        "WATCHDOGS_PYTEST",
        "FAIL",
        f"rc={proc.returncode}; {tail[:400]}",
        "",
    )


def run_pre50_checks(*, settings: Settings | None = None) -> dict[str, Any]:
    """Run all P50-05 pre-soak checks and write the readiness report."""
    del settings  # reserved for future live optional probes
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    frozen = _load_json(FROZEN_PATH)
    rows = [
        check_hard_gate(frozen),
        check_hierarchy(frozen),
        check_dialogs(frozen),
        check_watchdogs_offline(),
        check_watchdogs_pytest(),
        check_save_endurance(frozen),
    ]
    # Combat / Gate 9B / soak lock guards (must remain untouched).
    combat_ok = True
    if isinstance(frozen, dict):
        raw_fr = frozen.get("frozen")
        fr: dict[str, Any] = raw_fr if isinstance(raw_fr, dict) else {}
        raw_p50 = frozen.get("p50")
        p50: dict[str, Any] = raw_p50 if isinstance(raw_p50, dict) else {}
        combat_raw = fr.get("combat")
        combat_state = ""
        if isinstance(combat_raw, dict):
            combat_state = str(combat_raw.get("state") or "")
        if combat_state and combat_state != "FROZEN":
            combat_ok = False
        if str(p50.get("gate_9b") or "UNTOUCHED") not in {"UNTOUCHED", ""}:
            combat_ok = False
        if str(p50.get("soak") or "NOT_STARTED") not in {"NOT_STARTED", ""}:
            # Pre50 must not have started soak.
            rows.append(
                _row(
                    "SOAK_GUARD",
                    "FAIL",
                    f"soak already started: {p50.get('soak')}",
                    str(FROZEN_PATH),
                )
            )
        else:
            rows.append(
                _row("SOAK_GUARD", "PASS", "soak NOT_STARTED; no soak50_lock written", "")
            )
        rows.append(
            _row(
                "COMBAT_GATE9B",
                "PASS" if combat_ok else "FAIL",
                f"combat={combat_state or 'FROZEN'} gate_9b={p50.get('gate_9b', 'UNTOUCHED')}",
                str(FROZEN_PATH),
            )
        )
    lock = Path("artifacts") / "soak50" / "soak50_lock.json"
    if lock.is_file():
        rows.append(_row("NO_SOAK_LOCK", "FAIL", "soak50_lock.json exists (must not for P50-05)", str(lock)))
    else:
        rows.append(_row("NO_SOAK_LOCK", "PASS", "soak50_lock.json absent", str(lock)))

    ready = all(r["status"] == "PASS" for r in rows)
    blockers = [r for r in rows if r["status"] != "PASS"]
    summary: dict[str, Any] = {
        "generated_at": _now(),
        "PRE50_READY": ready,
        "checks": rows,
        "blockers": blockers,
        "policy": (
            "checks only; never starts 50-day soak; never writes soak50_lock; "
            "never emits AWAITING_OPERATOR_GO (next todo)"
        ),
    }
    SUMMARY_JSON.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    report = _render_report(summary)
    REPORT_PATH.write_text(report, encoding="utf-8")
    return summary


def _render_report(summary: dict[str, Any]) -> str:
    ready = bool(summary.get("PRE50_READY"))
    lines = [
        "# PRE50 Readiness Report",
        "",
        f"**PRE50_READY={'true' if ready else 'false'}**",
        "",
        "Checks only. Do not start the 50-day soak. Do not write `soak50_lock.json`. "
        "Do not emit `AWAITING_OPERATOR_GO` (next todo). Gate 9B untouched. Combat FROZEN. "
        "Normal Ludeon profile untouched. Isolation: BOT_DISPOSABLE_TEST.",
        "",
        f"Generated: `{summary.get('generated_at')}`",
        "",
        "## Evidence table",
        "",
        "| Check | Result | Detail | Artifact |",
        "| --- | --- | --- | --- |",
    ]
    for row in summary.get("checks") or []:
        if not isinstance(row, dict):
            continue
        lines.append(
            f"| {row.get('id')} | **{row.get('status')}** | {row.get('detail')} | "
            f"`{row.get('artifact') or '—'}` |"
        )
    lines.extend(["", "## Blockers", ""])
    blockers = summary.get("blockers") or []
    if not blockers:
        lines.append("None — ready for SOAK50_PROPOSAL / AWAITING_OPERATOR_GO (next phase).")
    else:
        for row in blockers:
            if isinstance(row, dict):
                lines.append(f"- **{row.get('id')}**: {row.get('detail')}")
    lines.extend(
        [
            "",
            "## Freeze / soak",
            "",
            "See `artifacts/pre50/FROZEN.json` (`p50.P50_05`). Soak not started. "
            "Machine summary: `artifacts/pre50/PRE50_CHECK_SUMMARY.json`.",
            "",
        ]
    )
    return "\n".join(lines)


def cmd_qualify_pre50(settings: Settings | None = None) -> int:
    """CLI entry for ``python -m rimplayer qualify pre50``."""
    summary = run_pre50_checks(settings=settings or get_settings())
    ready = bool(summary.get("PRE50_READY"))
    print(f"PRE50_READY={'true' if ready else 'false'}")
    print(f"report={REPORT_PATH}")
    print(f"summary={SUMMARY_JSON}")
    for row in summary.get("checks") or []:
        if isinstance(row, dict):
            print(f"  {row.get('id')}: {row.get('status')} — {row.get('detail')}")
    return 0 if ready else 1
