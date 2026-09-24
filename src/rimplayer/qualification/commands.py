"""CLI handlers for `python -m rimplayer qualify …`."""

from __future__ import annotations

from pathlib import Path

from rimplayer.config import AiMode, Settings
from rimplayer.qualification.actions import apply_actions_gate, run_actions_phase
from rimplayer.qualification.cloud import apply_cloud_gate, run_cloud_phase
from rimplayer.qualification.combat import apply_combat_gate, run_combat_phase
from rimplayer.qualification.dashboard import apply_dashboard_gate, run_dashboard_phase
from rimplayer.qualification.dialogs import apply_dialogs_gate, run_dialogs_phase
from rimplayer.qualification.dlc import apply_dlc_gate, run_dlc_phase
from rimplayer.qualification.environment import (
    EnvironmentAbort,
    certify_environment,
    run_environment_phase,
)
from rimplayer.qualification.faults import apply_faults_gate, run_faults_phase
from rimplayer.qualification.five_day import apply_five_day_gate, run_five_day_phase
from rimplayer.qualification.gates import (
    GateBlocked,
    actions_passed,
    cloud_passed,
    combat_passed,
    dashboard_passed,
    dialogs_passed,
    dlc_passed,
    faults_passed,
    hierarchy_passed,
    lifecycle_passed,
    refuse_live_phase,
    require_actions_pass,
    require_cloud_pass,
    require_combat_pass,
    require_dashboard_pass,
    require_dialogs_pass,
    require_dlc_pass,
    require_faults_pass,
    require_hierarchy_pass,
    require_lifecycle_pass,
    require_offline_pass,
)
from rimplayer.qualification.hierarchy import apply_hierarchy_gate, run_hierarchy_phase
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import apply_lifecycle_gate, run_lifecycle_phase
from rimplayer.qualification.offline import run_offline_suite
from rimplayer.qualification.report import run_report_phase
from rimplayer.qualification.run import (
    MatrixRow,
    QualificationRun,
    create_run,
    latest_actions_passed_run,
    latest_cloud_passed_run,
    latest_combat_passed_run,
    latest_dashboard_passed_run,
    latest_dialogs_passed_run,
    latest_dlc_passed_run,
    latest_faults_passed_run,
    latest_hierarchy_passed_run,
    latest_incomplete_run,
    latest_lifecycle_passed_run,
    latest_offline_passed_run,
    load_run,
    update_root_matrix,
)

LIVE_PHASES = (
    "cloud",
    "lifecycle",
    "dialogs",
    "actions",
    "combat",
    "hierarchy",
    "dashboard",
    "faults",
    "dlc",
    "five-day",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _resolve_run(settings: Settings, *, resume: bool) -> QualificationRun:
    if resume:
        existing = latest_incomplete_run(settings.artifacts_dir)
        if existing is not None:
            return existing
    return create_run(settings.artifacts_dir)


def _resolve_cloud_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Cloud requires an offline PASS. Default creates a new timestamp inheriting that gate."""
    prior = latest_offline_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify cloud blocked: no offline OFFLINE_PASS run found; "
            "run `python -m rimplayer qualify offline` until OFFLINE_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if incomplete is not None and incomplete.offline_passed():
            require_offline_pass(incomplete, "cloud")
            return incomplete
        require_offline_pass(prior, "cloud")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    require_offline_pass(run, "cloud")
    return run


def _mode_value(mode: AiMode | str | None) -> str:
    if mode is None:
        return ""
    if hasattr(mode, "value"):
        return str(mode.value)
    return str(mode)


def _resolve_lifecycle_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Lifecycle requires cloud LIVE_EXERCISED (and offline). New timestamp inherits gates."""
    prior = latest_cloud_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify lifecycle blocked: no cloud LIVE_EXERCISED run found; "
            "run `python -m rimplayer qualify cloud` until LIVE_EXERCISED"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if incomplete is not None and incomplete.offline_passed() and cloud_passed(incomplete):
            require_cloud_pass(incomplete, "lifecycle")
            return incomplete
        require_cloud_pass(prior, "lifecycle")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    require_cloud_pass(run, "lifecycle")
    return run


def _cmd_qualify_cloud(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_cloud_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_cloud_phase(settings, run)
    apply_cloud_gate(run, result)
    ok = bool(result.get("ok"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    run.write_report(
        executive_summary=(
            "Cloud providers PASS: real GrandStrategyWirePlan→GrandStrategyPlan and "
            f"StrategicEpochPlan. grand={result.get('grand_provider_success')} "
            f"commander={result.get('commander_provider_success')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                "Cloud providers FAIL. "
                f"grand={result.get('grand_provider_success')} "
                f"commander={result.get('commander_provider_success')} "
                f"failure_class={failure}. Fallback doctrine is not PASS."
            )
        ),
        next_command=(
            "python -m rimplayer qualify lifecycle"
            if ok
            else "Fix provider/schema issues, then `python -m rimplayer qualify cloud --resume`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"cloud {'PASS' if ok else 'FAIL'} "
        f"grand_provider_success={result.get('grand_provider_success')} "
        f"commander_provider_success={result.get('commander_provider_success')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _cmd_qualify_lifecycle(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_lifecycle_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_lifecycle_phase(settings, run)
    apply_lifecycle_gate(run, result)
    ok = bool(result.get("ok"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    run.write_report(
        executive_summary=(
            "Lifecycle PASS: 3/3 isolated cold→Playing→save→quit→restart→load→continue "
            f"cycles with bridge health ok. "
            f"requested={result.get('requested_cycles')} "
            f"completed={result.get('completed_cycles')} "
            f"successful={result.get('successful_cycles')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                "Lifecycle FAIL. "
                f"requested={result.get('requested_cycles')} "
                f"completed={result.get('completed_cycles')} "
                f"successful={result.get('successful_cycles')} "
                f"bridge_health_all_ok={result.get('bridge_health_all_ok')} "
                f"failure_class={failure}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify dialogs"
            if ok
            else "Fix lifecycle isolation/bridge/PID issues, then `python -m rimplayer qualify lifecycle`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"lifecycle {'PASS' if ok else 'FAIL'} "
        f"requested={result.get('requested_cycles')} "
        f"completed={result.get('completed_cycles')} "
        f"successful={result.get('successful_cycles')} "
        f"bridge_health_all_ok={result.get('bridge_health_all_ok')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_dialogs_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Dialogs requires lifecycle LIVE_EXERCISED (and cloud/offline). New timestamp inherits gates."""
    prior = latest_lifecycle_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify dialogs blocked: no lifecycle LIVE_EXERCISED run found; "
            "run `python -m rimplayer qualify lifecycle` until LIVE_EXERCISED"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
        ):
            require_lifecycle_pass(incomplete, "dialogs")
            return incomplete
        require_lifecycle_pass(prior, "dialogs")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    require_lifecycle_pass(run, "dialogs")
    return run


def _cmd_qualify_dialogs(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_dialogs_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_dialogs_phase(settings, run)
    apply_dialogs_gate(run, result)
    ok = bool(result.get("ok"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    naming_raw = result.get("naming_e2e")
    offline_raw = result.get("offline")
    bridge_raw = result.get("bridge_health")
    naming_d: dict[str, object] = naming_raw if isinstance(naming_raw, dict) else {}
    offline_d: dict[str, object] = offline_raw if isinstance(offline_raw, dict) else {}
    bridge_d: dict[str, object] = bridge_raw if isinstance(bridge_raw, dict) else {}
    run.write_report(
        executive_summary=(
            "Dialogs PASS: bridge live, naming E2E, unknown fail-closed, pause ownership. "
            f"naming_ok={naming_d.get('ok')} bridge_ok={bridge_d.get('ok')} "
            f"offline_ok={offline_d.get('ok')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                "Dialogs FAIL. "
                f"naming_ok={naming_d.get('ok')} bridge_ok={bridge_d.get('ok')} "
                f"offline_ok={offline_d.get('ok')} failure_class={failure}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify actions"
            if ok
            else "Fix dialog naming/bridge/fail-closed issues, then `python -m rimplayer qualify dialogs`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"dialogs {'PASS' if ok else 'FAIL'} "
        f"naming_e2e={naming_d.get('ok')} "
        f"bridge_health={bridge_d.get('ok')} "
        f"unknown_fail_closed={offline_d.get('unknown_fail_closed_ok')} "
        f"pause_ownership={offline_d.get('pause_ownership_ok')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_actions_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Actions requires dialogs E2E_PASS (and lifecycle/cloud/offline). New timestamp inherits gates."""
    prior = latest_dialogs_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify actions blocked: no dialogs E2E_PASS run found; "
            "run `python -m rimplayer qualify dialogs` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
        ):
            require_dialogs_pass(incomplete, "actions")
            return incomplete
        require_dialogs_pass(prior, "actions")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    require_dialogs_pass(run, "actions")
    return run


def _cmd_qualify_actions(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_actions_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_actions_phase(settings, run)
    apply_actions_gate(run, result)
    ok = bool(result.get("ok"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    actions_raw = result.get("actions")
    actions_d: dict[str, object] = actions_raw if isinstance(actions_raw, dict) else {}
    per_action = {
        name: (row.get("status") if isinstance(row, dict) else row)
        for name, row in actions_d.items()
    }
    run.write_report(
        executive_summary=(
            "Actions PASS: required safe mutations verified with fresh state; "
            f"idempotency_ok={result.get('idempotency_ok')} "
            f"not_testable={result.get('not_testable')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                "Actions FAIL. "
                f"required_fail={result.get('required_fail')} "
                f"idempotency_ok={result.get('idempotency_ok')} "
                f"failure_class={failure}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify combat"
            if ok
            else "Fix safe-action verification issues, then `python -m rimplayer qualify actions`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"actions {'PASS' if ok else 'FAIL'} "
        f"required_pass={result.get('required_pass')} "
        f"required_fail={result.get('required_fail')} "
        f"not_testable={result.get('not_testable')} "
        f"idempotency_ok={result.get('idempotency_ok')} "
        f"write_timeout_reconcile_ok={result.get('write_timeout_reconcile_ok')} "
        f"failure_class={failure} "
        f"per_action={per_action} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_combat_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Combat requires actions E2E_PASS (and dialogs/lifecycle/cloud/offline). New timestamp inherits gates."""
    prior = latest_actions_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify combat blocked: no actions E2E_PASS run found; "
            "run `python -m rimplayer qualify actions` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
        ):
            require_actions_pass(incomplete, "combat")
            return incomplete
        require_actions_pass(prior, "combat")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    require_actions_pass(run, "combat")
    return run


def _cmd_qualify_combat(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_combat_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_combat_phase(settings, run)
    apply_combat_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("E2E_PASS" if ok else "FAIL"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    live_raw = result.get("live")
    live_d: dict[str, object] = live_raw if isinstance(live_raw, dict) else {}
    evidence_raw = live_d.get("evidence")
    evidence: dict[str, object] = evidence_raw if isinstance(evidence_raw, dict) else {}
    run.write_report(
        executive_summary=(
            "Combat PASS: natural threat wave1 draft → stand-down → wave2 re-draft. "
            f"waves={evidence.get('wave_ids')} "
            f"stand_down={evidence.get('stand_down_reason')} "
            f"keys_disjoint={evidence.get('keys_disjoint')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                f"Combat {level}. "
                f"wave1={evidence.get('wave1_draft')} stand_down={evidence.get('stand_down')} "
                f"wave2={evidence.get('wave2_redraft')} "
                f"failure_class={failure} reason={live_d.get('reason')}. "
                "NOT_TESTABLE means no second natural threat within the bound — not a fake PASS."
            )
        ),
        next_command=(
            "python -m rimplayer qualify hierarchy"
            if ok
            else (
                "Wait for a natural threat / use a save with hostiles, then "
                "`python -m rimplayer qualify combat`."
                if level == "NOT_TESTABLE"
                else "Fix combat policy/isolation issues, then `python -m rimplayer qualify combat`."
            )
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"combat {level} "
        f"ok={ok} "
        f"wave1={evidence.get('wave1_draft')} "
        f"stand_down={evidence.get('stand_down')} "
        f"wave2={evidence.get('wave2_redraft')} "
        f"waves={evidence.get('wave_ids')} "
        f"keys_disjoint={evidence.get('keys_disjoint')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_hierarchy_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Hierarchy requires combat E2E_PASS (and actions/dialogs/lifecycle/cloud/offline)."""
    prior = latest_combat_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify hierarchy blocked: no combat E2E_PASS run found; "
            "run `python -m rimplayer qualify combat` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
            and combat_passed(incomplete)
        ):
            require_combat_pass(incomplete, "hierarchy")
            return incomplete
        require_combat_pass(prior, "hierarchy")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    run.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    require_combat_pass(run, "hierarchy")
    return run


def _cmd_qualify_hierarchy(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_hierarchy_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_hierarchy_phase(settings, run)
    apply_hierarchy_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("E2E_PASS" if ok else "FAIL"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    metrics_raw = result.get("metrics")
    metrics: dict[str, object] = metrics_raw if isinstance(metrics_raw, dict) else {}
    run.write_report(
        executive_summary=(
            "Hierarchy PASS: hybrid 3-day compressed Grand/Strategist/Needle. "
            f"grand_real={metrics.get('grand_real_provider_success')} "
            f"commander_real={metrics.get('commander_real_provider_success')} "
            f"needle_real={metrics.get('needle_real_calls')} "
            f"shared={metrics.get('shared_boundaries_completed')}/"
            f"{metrics.get('shared_boundaries_expected')} "
            f"ticks_resumed={metrics.get('ticks_resumed')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                f"Hierarchy {level}. "
                f"grand_real={metrics.get('grand_real_provider_success')} "
                f"commander_real={metrics.get('commander_real_provider_success')} "
                f"needle_real={metrics.get('needle_real_calls')} "
                f"shared={metrics.get('shared_boundaries_completed')}/"
                f"{metrics.get('shared_boundaries_expected')} "
                f"failure_class={failure} reasons={result.get('failure_reasons')}. "
                "Fallback doctrine alone is not PASS."
            )
        ),
        next_command=(
            "python -m rimplayer qualify dashboard"
            if ok
            else "Fix hierarchy provider/shared-boundary/Needle issues, then "
            "`python -m rimplayer qualify hierarchy`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"hierarchy {level} "
        f"ok={ok} "
        f"grand_real={metrics.get('grand_real_provider_success')} "
        f"commander_real={metrics.get('commander_real_provider_success')} "
        f"needle_real={metrics.get('needle_real_calls')} "
        f"needle_runtime={metrics.get('needle_runtime')} "
        f"shared={metrics.get('shared_boundaries_completed')}/"
        f"{metrics.get('shared_boundaries_expected')} "
        f"ticks_resumed={metrics.get('ticks_resumed')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_dashboard_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Dashboard requires hierarchy E2E_PASS (and prior live gates)."""
    prior = latest_hierarchy_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify dashboard blocked: no hierarchy E2E_PASS run found; "
            "run `python -m rimplayer qualify hierarchy` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
            and combat_passed(incomplete)
            and hierarchy_passed(incomplete)
        ):
            require_hierarchy_pass(incomplete, "dashboard")
            return incomplete
        require_hierarchy_pass(prior, "dashboard")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    run.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    run.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    require_hierarchy_pass(run, "dashboard")
    return run


def _cmd_qualify_dashboard(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_dashboard_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_dashboard_phase(settings, run)
    apply_dashboard_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("E2E_PASS" if ok else "FAIL"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    checks_raw = result.get("checks")
    checks: dict[str, object] = checks_raw if isinstance(checks_raw, dict) else {}
    run.write_report(
        executive_summary=(
            "Dashboard PASS: live routes, changing fields, personality Moderate→Survivalist, "
            f"cadence next_due, kill-dashboard-only, heartbeat. "
            f"personality={checks.get('personality_e2e')} cadence={checks.get('cadence_e2e')} "
            f"heartbeat={checks.get('heartbeat_paused_ai_review')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                f"Dashboard {level}. "
                f"checks={checks} failure_class={failure} "
                f"reasons={result.get('failure_reasons')}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify faults"
            if ok
            else "Fix dashboard personality/cadence/heartbeat issues, then "
            "`python -m rimplayer qualify dashboard`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"dashboard {level} "
        f"ok={ok} "
        f"routes={checks.get('routes_ok')} "
        f"live={checks.get('live_fields_change')} "
        f"personality={checks.get('personality_e2e')} "
        f"cadence={checks.get('cadence_e2e')} "
        f"kill={checks.get('kill_dashboard_only')} "
        f"restart={checks.get('restart_reconstructs')} "
        f"heartbeat={checks.get('heartbeat_paused_ai_review')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_faults_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Faults requires dashboard E2E_PASS (and prior live gates)."""
    prior = latest_dashboard_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify faults blocked: no dashboard E2E_PASS run found; "
            "run `python -m rimplayer qualify dashboard` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
            and combat_passed(incomplete)
            and hierarchy_passed(incomplete)
            and dashboard_passed(incomplete)
        ):
            require_dashboard_pass(incomplete, "faults")
            return incomplete
        require_dashboard_pass(prior, "faults")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    run.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    run.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    run.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    require_dashboard_pass(run, "faults")
    return run


def _cmd_qualify_faults(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_faults_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_faults_phase(settings, run)
    apply_faults_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("E2E_PASS" if ok else "FAIL"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    faults_raw = result.get("faults")
    faults: dict[str, object] = faults_raw if isinstance(faults_raw, dict) else {}
    passed = sum(1 for row in faults.values() if isinstance(row, dict) and row.get("ok"))
    run.write_report(
        executive_summary=(
            "Faults PASS: Grand/Commander degrade+resume, Needle truthful fallback, "
            f"RIMAPI no blind writes, dashboard stop safe, timeline rollback. "
            f"passed={passed}/{len(faults)} offline_ok={result.get('offline_ok')} "
            f"live_ok={result.get('live_ok')}. READY_FOR_GATE_9B=false."
            if ok
            else (
                f"Faults {level}. "
                f"passed={passed}/{len(faults)} failure_class={failure} "
                f"reasons={result.get('failure_reasons')}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify dlc"
            if ok
            else "Fix fault-injection failures, then `python -m rimplayer qualify faults`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"faults {level} "
        f"ok={ok} "
        f"passed={passed}/{len(faults)} "
        f"offline_ok={result.get('offline_ok')} "
        f"live_ok={result.get('live_ok')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_dlc_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """DLC requires faults E2E_PASS (and prior live gates)."""
    prior = latest_faults_passed_run(settings.artifacts_dir)
    if prior is None:
        raise GateBlocked(
            "qualify dlc blocked: no faults E2E_PASS run found; "
            "run `python -m rimplayer qualify faults` until E2E_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
            and combat_passed(incomplete)
            and hierarchy_passed(incomplete)
            and dashboard_passed(incomplete)
            and faults_passed(incomplete)
        ):
            require_faults_pass(incomplete, "dlc")
            return incomplete
        require_faults_pass(prior, "dlc")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    run.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    run.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    run.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    run.set_gate("faults", EvidenceLevel.E2E_PASS.value)
    require_faults_pass(run, "dlc")
    return run


def _cmd_qualify_dlc(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_dlc_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_dlc_phase(settings, run)
    apply_dlc_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("OFFLINE_PASS" if ok else "FAIL"))
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    dlcs_raw = result.get("dlcs")
    dlcs: dict[str, object] = dlcs_raw if isinstance(dlcs_raw, dict) else {}
    levels = {
        name: (row.get("level") if isinstance(row, dict) else None) for name, row in dlcs.items()
    }
    run.write_report(
        executive_summary=(
            "DLC PASS: Royalty/Ideology/Biotech/Anomaly observation+planning compatibility "
            f"at honest levels {levels}. offline_ok={result.get('offline_ok')} "
            f"live_ok={result.get('live_ok')}. No E2E without natural target. "
            "READY_FOR_GATE_9B=false."
            if ok
            else (
                f"DLC {level}. levels={levels} failure_class={failure} "
                f"reasons={result.get('failure_reasons')}."
            )
        ),
        next_command=(
            "python -m rimplayer qualify five-day"
            if ok
            else "Fix DLC compatibility failures, then `python -m rimplayer qualify dlc`."
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"dlc {level} "
        f"ok={ok} "
        f"levels={levels} "
        f"offline_ok={result.get('offline_ok')} "
        f"live_ok={result.get('live_ok')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    return 0 if ok else 2


def _resolve_five_day_run(settings: Settings, *, resume: bool) -> QualificationRun:
    """Five-day requires dlc OFFLINE_PASS+ (and prior live gates including faults)."""
    prior = latest_dlc_passed_run(settings.artifacts_dir)
    if prior is None:
        # Allow faults PASS as fallback gate evidence when dlc row is missing on an older run.
        faults_prior = latest_faults_passed_run(settings.artifacts_dir)
        if faults_prior is None:
            raise GateBlocked(
                "qualify five-day blocked: no dlc (or faults) PASS run found; "
                "run `python -m rimplayer qualify dlc` until OFFLINE_PASS"
            )
        raise GateBlocked(
            "qualify five-day blocked: no dlc OFFLINE_PASS run found; "
            "run `python -m rimplayer qualify dlc` until OFFLINE_PASS"
        )
    if resume:
        incomplete = latest_incomplete_run(settings.artifacts_dir)
        if (
            incomplete is not None
            and incomplete.offline_passed()
            and cloud_passed(incomplete)
            and lifecycle_passed(incomplete)
            and dialogs_passed(incomplete)
            and actions_passed(incomplete)
            and combat_passed(incomplete)
            and hierarchy_passed(incomplete)
            and dashboard_passed(incomplete)
            and faults_passed(incomplete)
            and dlc_passed(incomplete)
        ):
            require_dlc_pass(incomplete, "five-day")
            return incomplete
        require_dlc_pass(prior, "five-day")
        return prior
    run = create_run(settings.artifacts_dir)
    run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    run.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    run.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    run.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    run.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    run.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    run.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    run.set_gate("faults", EvidenceLevel.E2E_PASS.value)
    run.set_gate("dlc", EvidenceLevel.OFFLINE_PASS.value)
    require_dlc_pass(run, "five-day")
    return run


def _cmd_qualify_five_day(settings: Settings, *, resume: bool) -> int:
    repo_root = _repo_root()
    try:
        run = _resolve_five_day_run(settings, resume=resume)
    except GateBlocked as exc:
        print(str(exc))
        return 2

    result = run_five_day_phase(settings, run)
    apply_five_day_gate(run, result)
    ok = bool(result.get("ok"))
    level = str(result.get("result_level") or ("E2E_PASS" if ok else "FAIL"))
    status = str(result.get("campaign_status") or level)
    run.ready_for_gate_9b = False
    failure = result.get("failure_class")
    run.write_report(
        executive_summary=(
            "Five-day PASS: "
            f"{result.get('completed_runs')}/{result.get('planned_runs')} colonies at "
            f"production cadence Grand {result.get('intervals', {}).get('grand_days')}d / "
            f"Strategist {result.get('intervals', {}).get('strategist_days')}d / "
            f"Needle {result.get('intervals', {}).get('needle_hours')}h. "
            f"controller_failures={result.get('controller_failures')} "
            f"gameplay_losses={result.get('gameplay_losses')} "
            f"gameplay_passes={result.get('gameplay_passes')}. "
            "READY_FOR_GATE_9B=false. Next: PENDING-14 report generation."
            if ok
            else (
                f"Five-day {status}/{level}. "
                f"completed={result.get('completed_runs')}/{result.get('planned_runs')} "
                f"controller_failures={result.get('controller_failures')} "
                f"gameplay_losses={result.get('gameplay_losses')} "
                f"failure_class={failure} failure_id={result.get('failure_id')}. "
                "READY_FOR_GATE_9B=false."
            )
        ),
        next_command=(
            "python -m rimplayer qualify report  # PENDING-14 FINAL_REPORT / GATE9B_READINESS"
            if ok
            else (
                "Fix controller-critical failure, then "
                "`python -m rimplayer qualify five-day --resume` "
                "(no gameplay rerolls of completed attempts)."
                if status == "FAIL"
                else "`python -m rimplayer qualify five-day --resume` to finish incomplete colonies."
            )
        ),
    )
    update_root_matrix(repo_root, run)
    print(
        f"five-day {status} "
        f"level={level} "
        f"ok={ok} "
        f"completed={result.get('completed_runs')}/{result.get('planned_runs')} "
        f"controller_failures={result.get('controller_failures')} "
        f"gameplay_losses={result.get('gameplay_losses')} "
        f"gameplay_passes={result.get('gameplay_passes')} "
        f"failure_class={failure} "
        f"artifact={run.root}"
    )
    if status == "INCOMPLETE":
        return 2
    return 0 if ok else 2


def _cmd_qualify_report(settings: Settings) -> int:
    """PENDING-14: derive FINAL_REPORT / GATE9B_READINESS from campaign artifacts."""
    try:
        result = run_report_phase(settings, repo_root=_repo_root())
    except FileNotFoundError as exc:
        print(str(exc))
        return 2
    ready = bool(result.get("ready_for_gate_9b"))
    blockers = list(result.get("blockers") or [])
    paths = result.get("paths") or {}
    print(
        f"report ok ready_for_gate_9b={str(ready).lower()} "
        f"blockers={len(blockers)} campaign={result.get('campaign_run_id')}"
    )
    print(f"FINAL_REPORT={paths.get('FINAL_REPORT.md')}")
    print(f"GATE9B_READINESS={paths.get('GATE9B_READINESS.json')}")
    if blockers:
        for item in blockers:
            print(f"blocker: {item}")
    return 0 if ready else 2


def _cmd_qualify_scenario(settings: Settings, scenario_name: str | None) -> int:
    """Qualification-only scenario harness. Not run / benchmark / Gate 9B / five-day."""
    if scenario_name == "raid":
        from rimplayer.qualification.scenarios.raid import (
            format_scenario_banner,
            run_raid_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_raid_scenario(settings)
    elif scenario_name == "medical":
        from rimplayer.qualification.scenarios.medical import (
            format_scenario_banner,
            run_medical_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_medical_scenario(settings)
    elif scenario_name == "fire":
        from rimplayer.qualification.scenarios.fire import (
            format_scenario_banner,
            run_fire_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_fire_scenario(settings)
    elif scenario_name == "food":
        from rimplayer.qualification.scenarios.food import (
            format_scenario_banner,
            run_food_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_food_scenario(settings)
    elif scenario_name == "combat-waves":
        from rimplayer.qualification.scenarios.combat_waves import (
            format_scenario_banner,
            run_combat_waves_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_combat_waves_scenario(settings)
    elif scenario_name == "temperature":
        from rimplayer.qualification.scenarios.temperature import (
            format_scenario_banner,
            run_temperature_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_temperature_scenario(settings, safe_fixture=False)
    elif scenario_name == "temperature-safe":
        from rimplayer.qualification.scenarios.temperature import (
            format_scenario_banner,
            run_temperature_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print(
            "Temperature-safe (P004/C029): qualification shelter fixture + Goto. "
            "Not production ActionExecutor routes."
        )
        result = run_temperature_scenario(settings, safe_fixture=True)
    elif scenario_name == "power":
        from rimplayer.qualification.scenarios.power import (
            format_scenario_banner,
            run_power_scenario,
        )

        print(format_scenario_banner("RUNNING"))
        print("This is a qualification scenario. It is not `run`, `benchmark`, or Gate 9B.")
        result = run_power_scenario(settings)
    elif scenario_name == "survival-pack":
        from rimplayer.qualification.scenarios.survival_pack import (
            format_survival_pack_banner,
            run_survival_pack,
        )

        print(format_survival_pack_banner("RUNNING"))
        print(
            "Survival-pack: food -> combat-waves -> temperature -> power. "
            "Not `run`, `benchmark`, Gate 9B, or five-day."
        )
        result = run_survival_pack(settings)
        verdict = str(result.get("runner_verdict") or result.get("verdict") or "FAIL")
        print(format_survival_pack_banner(verdict))
        print(f"runner_verdict={verdict}")
        print(f"functional_results={result.get('functional_results')}")
        print(f"defects={len(result.get('defects') or [])}")
        print(f"stopped_early={str(result.get('stopped_early')).lower()}")
        print(f"artifact={result.get('artifact_dir')}")
        print(f"Gate 9B touched: {str(result.get('gate_9b_touched')).lower()}")
        print(f"Normal profile touched: {str(result.get('normal_profile_touched')).lower()}")
        if verdict == "RESET_FAIL":
            return 1
        if verdict == "PASS":
            return 0
        return 1
    elif scenario_name == "survival-open":
        from rimplayer.qualification.scenarios.survival_pack import (
            format_survival_open_banner,
            run_survival_open,
        )

        print(format_survival_open_banner("RUNNING"))
        print(
            "Survival-open: food -> temperature -> power only. "
            "Combat FROZEN (not re-run). Not Gate 9B / soak."
        )
        result = run_survival_open(settings)
        verdict = str(result.get("runner_verdict") or result.get("verdict") or "FAIL")
        print(format_survival_open_banner(verdict))
        print(f"runner_verdict={verdict}")
        print(f"functional_results={result.get('functional_results')}")
        print(f"defects={len(result.get('defects') or [])}")
        print(f"stopped_early={str(result.get('stopped_early')).lower()}")
        print(f"artifact={result.get('artifact_dir')}")
        print(f"Gate 9B touched: {str(result.get('gate_9b_touched')).lower()}")
        print(f"Normal profile touched: {str(result.get('normal_profile_touched')).lower()}")
        if verdict == "RESET_FAIL":
            return 1
        if verdict == "PASS":
            return 0
        return 1
    else:
        print(
            "usage: python -m rimplayer qualify scenario "
            "{raid|medical|fire|food|combat-waves|temperature|temperature-safe|power|"
            "survival-pack|survival-open}"
        )
        return 2
    verdict = str(result.get("verdict") or "FAIL")
    runner = str(result.get("runner_verdict") or "FAIL")
    print(format_scenario_banner(verdict))
    print(f"runner_verdict={runner}")
    print(f"functional_verdict={verdict}")
    print(f"reason={result.get('reason')}")
    print(f"artifact={result.get('artifact_dir')}")
    print(f"Gate 9B touched: {str(result.get('gate_9b_touched')).lower()}")
    print(f"Normal profile touched: {str(result.get('normal_profile_touched')).lower()}")
    if runner == "RESET_FAIL":
        return 1
    if verdict == "PASS" and runner == "PASS":
        return 0
    if verdict in {
        "INCONCLUSIVE",
        "BLOCKED_API_CAPABILITY",
        "BLOCKED_CLEANUP_CAPABILITY",
        "BLOCKED",
    }:
        return 2
    return 1

def _cmd_qualify_soak(
    settings: Settings,
    *,
    days: int | None = 50,
    live: bool = False,
) -> int:
    """Track I soak harness. Default offline self-check only; never registers soak50_lock."""
    from rimplayer.qualification.soak.runner import run_soak_phase

    result = run_soak_phase(
        settings,
        days=days,
        offline_only=not live,
        register_lock=False,
    )
    ok = bool(result.get("ok"))
    print(
        f"soak result_class={result.get('result_class')} "
        f"ok={str(ok).lower()} "
        f"offline_only={str(not live).lower()} "
        f"target_days={result.get('target_days')} "
        f"target_ticks={result.get('target_ticks')} "
        f"live_soak_executed={str(result.get('live_soak_executed')).lower()} "
        f"soak50_lock_registered={str(result.get('soak50_lock_registered')).lower()}"
    )
    if result.get("reasons"):
        for reason in result["reasons"]:
            print(f"refused: {reason}")
    if result.get("reason"):
        print(f"reason: {result.get('reason')}")
    if result.get("artifact_dir"):
        print(f"artifact={result.get('artifact_dir')}")
    checks = result.get("checks")
    if isinstance(checks, list):
        failed = [c for c in checks if isinstance(c, dict) and not c.get("ok")]
        print(f"harness_checks={len(checks)} failed={len(failed)}")
    return 0 if ok else 2


def cmd_qualify(
    settings: Settings,
    phase: str,
    *,
    resume: bool = False,
    repair: bool = False,
    configured_ai_mode: AiMode | str | None = None,
    scenario_name: str | None = None,
    days: int | None = None,
    live: bool = False,
) -> int:
    repo_root = _repo_root()
    if phase == "scenario":
        return _cmd_qualify_scenario(settings, scenario_name)
    if phase == "soak":
        return _cmd_qualify_soak(settings, days=days if days is not None else 50, live=live)
    if phase == "cloud":
        return _cmd_qualify_cloud(settings, resume=resume)
    if phase == "lifecycle":
        return _cmd_qualify_lifecycle(settings, resume=resume)
    if phase == "dialogs":
        return _cmd_qualify_dialogs(settings, resume=resume)
    if phase == "actions":
        return _cmd_qualify_actions(settings, resume=resume)
    if phase == "combat":
        return _cmd_qualify_combat(settings, resume=resume)
    if phase == "hierarchy":
        return _cmd_qualify_hierarchy(settings, resume=resume)
    if phase == "dashboard":
        return _cmd_qualify_dashboard(settings, resume=resume)
    if phase == "faults":
        return _cmd_qualify_faults(settings, resume=resume)
    if phase == "dlc":
        return _cmd_qualify_dlc(settings, resume=resume)
    if phase == "five-day":
        return _cmd_qualify_five_day(settings, resume=resume)
    if phase == "report":
        return _cmd_qualify_report(settings)
    if phase == "intelligence":
        from rimplayer.qualification.intelligence import cmd_qualify_intelligence

        return cmd_qualify_intelligence(settings)
    if phase == "intelligence-runtime":
        from rimplayer.intelligence.qualify_runtime import cmd_qualify_intelligence_runtime

        return cmd_qualify_intelligence_runtime(settings)
    if phase == "pre50":
        from rimplayer.qualification.pre50 import cmd_qualify_pre50

        return cmd_qualify_pre50(settings)

    if phase in LIVE_PHASES:
        run = latest_incomplete_run(settings.artifacts_dir)
        if run is None:
            base = settings.artifacts_dir / "qualification"
            if base.is_dir():
                for path in sorted(base.iterdir(), reverse=True):
                    if (path / "manifest.json").is_file():
                        run = load_run(path)
                        break
        message = refuse_live_phase(phase, run)
        print(message)
        return 2

    run = _resolve_run(settings, resume=resume)

    if phase == "environment":
        try:
            payload = run_environment_phase(
                settings,
                run,
                repo_root=repo_root,
                repair=repair,
                configured_ai_mode=configured_ai_mode,
            )
        except EnvironmentAbort as exc:
            run.stopped = True
            run.stop_reason = str(exc)
            run.set_gate("environment", EvidenceLevel.FAIL.value)
            run.add_failure(
                feature="environment.isolation",
                expected="BOT_DISPOSABLE_TEST isolated savedatafolder",
                actual=str(exc),
                classification="CAMPAIGN_STOP",
                artifact="00_environment/environment_sync.json",
            )
            run.write_report(
                executive_summary=f"Environment phase aborted: {exc}",
                next_command="Fix isolation, then `python -m rimplayer qualify environment`.",
            )
            update_root_matrix(repo_root, run)
            print(f"ABORT: {exc}")
            print(f"artifact={run.root}")
            return 2

        ok = payload.get("result") == EvidenceLevel.OFFLINE_PASS.value
        run.ready_for_gate_9b = False
        run.write_report(
            executive_summary=(
                "Isolated ModsConfig / bridge disk PASS. READY_FOR_GATE_9B=false."
                if ok
                else "Isolated ModsConfig / bridge disk FAIL. See FAILURES.md."
            ),
            next_command=(
                "python -m rimplayer qualify cloud"
                if ok
                else "python -m rimplayer qualify environment --repair"
            ),
        )
        update_root_matrix(repo_root, run)
        print(
            f"environment {'PASS' if ok else 'FAIL'} "
            f"bridge_present={payload.get('bridge_present')} "
            f"missing_mods={payload.get('missing_mods')} "
            f"artifact={run.root}"
        )
        return 0 if ok else 1

    if phase in {"offline", "full"}:
        try:
            env = certify_environment(
                settings,
                run,
                repo_root=repo_root,
                configured_ai_mode=configured_ai_mode,
            )
        except EnvironmentAbort as exc:
            run.stopped = True
            run.stop_reason = str(exc)
            run.set_gate("offline", EvidenceLevel.FAIL.value)
            run.add_failure(
                feature="environment.isolation",
                expected="BOT_DISPOSABLE_TEST isolated savedatafolder",
                actual=str(exc),
                classification="CAMPAIGN_STOP",
                artifact="00_environment/environment.json",
            )
            run.write_report(
                executive_summary=f"Campaign aborted: {exc}",
                next_command="Fix isolation, then re-run qualify offline.",
            )
            update_root_matrix(repo_root, run)
            print(f"ABORT: {exc}")
            print(f"artifact={run.root}")
            return 2

        if env.get("result") == EvidenceLevel.FAIL.value and env.get("ai_mode_is_none"):
            # Configuration defect is recorded; continue offline suite so evidence is complete.
            # Offline gate cannot PASS while AI_MODE=none.
            pass
        elif env.get("result") == EvidenceLevel.FAIL.value:
            run.stopped = True
            run.stop_reason = "environment certification failed"
            run.set_gate("offline", EvidenceLevel.FAIL.value)
            run.write_report(
                executive_summary="Environment certification FAIL (see FAILURES.md).",
                next_command="Fix configuration, then `python -m rimplayer qualify offline`.",
            )
            update_root_matrix(repo_root, run)
            print("environment FAIL")
            print(f"artifact={run.root}")
            return 1

        offline = run_offline_suite(run, repo_root=repo_root)
        suite_ok = bool(offline.get("ok"))
        if env.get("ai_mode_is_none"):
            offline = {**offline, "ok": False}
            run.set_gate("offline", EvidenceLevel.FAIL.value)
            run.stopped = True
            run.stop_reason = "AI_MODE=none blocks offline PASS"
        for name in LIVE_PHASES:
            run.upsert_row(
                MatrixRow(
                    feature=f"Live phase:{name}",
                    implemented=True,
                    offline=EvidenceLevel.NOT_RUN.value,
                    e2e=EvidenceLevel.NOT_RUN.value,
                    result=EvidenceLevel.NOT_RUN.value,
                    run_id=run.run_id,
                    known_limitation="not started on this landing",
                )
            )
        run.ready_for_gate_9b = False
        if offline.get("ok"):
            run.write_report(
                executive_summary=(
                    "Phase 0 environment and Phase 1 offline suite PASS. "
                    f"effective_ai_mode={_mode_value(settings.ai_mode)}. "
                    "READY_FOR_GATE_9B=false. Live phases not started."
                ),
                next_command="python -m rimplayer qualify environment",
            )
            update_root_matrix(repo_root, run)
            print(f"offline PASS artifact={run.root}")
            if phase == "full":
                print("full stopped after offline (gated; live phases not invoked)")
            return 0

        summary = (
            "Offline suite tools PASS, but offline gate FAIL because AI_MODE=none. "
            "Set AI_MODE=hybrid and re-run qualify offline. READY_FOR_GATE_9B=false."
            if suite_ok and env.get("ai_mode_is_none")
            else "Offline qualification FAIL. See FAILURES.md. Do not start live phases or Gate 9B."
        )
        run.write_report(
            executive_summary=summary,
            next_command=(
                "Set AI_MODE=hybrid in .env, then `python -m rimplayer qualify offline`."
                if env.get("ai_mode_is_none")
                else "Fix recorded failures separately, then `python -m rimplayer qualify offline --resume`."
            ),
        )
        update_root_matrix(repo_root, run)
        print(f"offline FAIL artifact={run.root}")
        return 1

    print(f"unknown qualify phase: {phase}")
    return 2


def assert_cloud_blocked_without_offline(settings: Settings) -> None:
    run = create_run(settings.artifacts_dir)
    try:
        require_offline_pass(run, "cloud")
    except GateBlocked:
        return
    raise AssertionError("cloud should be blocked when offline is NOT_RUN")
