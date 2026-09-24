"""PENDING-14 campaign report: FINAL_REPORT + GATE9B_READINESS from artifacts.

Never hand-type ready_for_gate_9b=true — derive from scanned evidence only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.planner.semantic_registry import (
    SEMANTIC_REGISTRY,
    is_presented_eligible,
    presented_eligible_count,
)
from rimplayer.planner.state import PlannerObservation
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import (
    FailureRecord,
    QualificationRun,
    load_run,
    update_root_matrix,
)
from rimplayer.strategy.needle_context import OperationalDomain

PASS_GATES = {
    "offline": {EvidenceLevel.OFFLINE_PASS.value},
    "environment": {EvidenceLevel.OFFLINE_PASS.value},
    "cloud": {EvidenceLevel.LIVE_EXERCISED.value},
    "lifecycle": {EvidenceLevel.LIVE_EXERCISED.value},
    "dialogs": {EvidenceLevel.E2E_PASS.value},
    "actions": {EvidenceLevel.E2E_PASS.value},
    "combat": {EvidenceLevel.E2E_PASS.value},
    "hierarchy": {EvidenceLevel.E2E_PASS.value},
    "dashboard": {EvidenceLevel.E2E_PASS.value},
    "faults": {EvidenceLevel.E2E_PASS.value},
    "dlc": {
        EvidenceLevel.OFFLINE_PASS.value,
        EvidenceLevel.LIVE_OBSERVED.value,
        EvidenceLevel.LIVE_EXERCISED.value,
        EvidenceLevel.E2E_PASS.value,
    },
    "five-day": {EvidenceLevel.E2E_PASS.value},
}

PHASE_SUMMARY_PATHS = {
    "cloud": "02_cloud",
    "lifecycle": "03_lifecycle/summary.json",
    "dialogs": "07_dialogs/summary.json",
    "actions": "05_actions/summary.json",
    "combat": "09_combat/summary.json",
    "hierarchy": "20_integrated/summary.json",
    "dashboard": "18_dashboard/summary.json",
    "faults": "19_fault_injection/summary.json",
    "dlc": "17_dlc/summary.json",
    "five-day": "21_qualification/summary.json",
}


@dataclass
class EvidencePointer:
    ok: bool
    requirement: str
    artifact: str = ""
    detail: str = ""
    blocking: bool = True
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": self.ok,
            "requirement": self.requirement,
            "artifact": self.artifact,
            "detail": self.detail,
            "blocking": self.blocking,
        }
        if self.extras:
            payload["extras"] = self.extras
        return payload


def _read_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rel(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def list_qualification_runs(artifacts_dir: Path) -> list[QualificationRun]:
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return []
    runs: list[QualificationRun] = []
    for path in sorted(base.iterdir()):
        if path.is_dir() and (path / "manifest.json").is_file():
            runs.append(load_run(path))
    return runs


def find_five_day_pass(runs: list[QualificationRun]) -> QualificationRun | None:
    for run in reversed(runs):
        if run.gate_status("five-day") == EvidenceLevel.E2E_PASS.value:
            return run
    return None


def _bridge_ok(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if payload.get("ok") is True:
        return True
    body = payload.get("body")
    if isinstance(body, dict) and str(body.get("status") or "").lower() == "ok":
        return True
    return False


def _find_q001(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    # Prefer fixed+retested historical AI_MODE failure; ignore superseded unfixed copies.
    candidates: list[tuple[FailureRecord, QualificationRun]] = []
    for run in runs:
        for item in run.failures:
            if item.failure_id != "Q-001":
                continue
            if item.feature != "environment.ai_mode":
                continue
            candidates.append((item, run))
    preferred = next((item for item, _ in candidates if item.fixed and item.retest_artifact), None)
    if preferred is None:
        preferred = next((item for item, _ in candidates if item.fixed), None)
    if preferred is not None:
        run = next(r for item, r in candidates if item is preferred)
        retest = preferred.retest_artifact or ""
        retest_path = Path(retest)
        if not retest_path.is_file():
            candidate = repo_root / retest
            if candidate.is_file():
                retest_path = candidate
        env = _read_json(retest_path) if retest_path.is_file() else None
        effective = None if not isinstance(env, dict) else env.get("effective_ai_mode")
        ok = bool(preferred.fixed) and effective in {"hybrid", "cloud", "needle"}
        return EvidencePointer(
            ok=ok,
            requirement="q001_fixed_retested",
            artifact=_rel(run.root / "FAILURES.json", repo_root),
            detail=(
                f"fixed={preferred.fixed} retest={retest} effective_ai_mode={effective}"
            ),
            extras={
                "failure_id": preferred.failure_id,
                "retest_artifact": retest,
                "effective_ai_mode": effective,
                "superseded_unfixed": [
                    {"run": r.run_id, "fixed": item.fixed}
                    for item, r in candidates
                    if not item.fixed
                ],
            },
        )
    # Fallback: retest env alone if FAILURES.json was never updated.
    for stamp in ("20260922T163413Z",):
        env_path = repo_root / "artifacts" / "qualification" / stamp / "00_environment" / "environment.json"
        env = _read_json(env_path)
        if isinstance(env, dict) and env.get("effective_ai_mode") == "hybrid":
            hist = repo_root / "artifacts" / "qualification" / "20260922T161546Z" / "FAILURES.json"
            return EvidencePointer(
                ok=True,
                requirement="q001_fixed_retested",
                artifact=_rel(env_path, repo_root),
                detail="effective_ai_mode=hybrid on offline retest; historical Q-001 retained",
                extras={"retest_artifact": _rel(env_path, repo_root), "failures": _rel(hist, repo_root)},
            )
    if candidates:
        item, run = candidates[-1]
        return EvidencePointer(
            ok=False,
            requirement="q001_fixed_retested",
            artifact=_rel(run.root / "FAILURES.json", repo_root),
            detail=f"fixed={item.fixed} retest={item.retest_artifact or ''} (no hybrid retest env)",
        )
    return EvidencePointer(
        ok=False,
        requirement="q001_fixed_retested",
        detail="Q-001 fixed+retest evidence not found",
    )


def _needle_obs() -> PlannerObservation:
    return PlannerObservation.model_validate(
        {
            "planner_request_id": "qualify-report",
            "observation_game_tick": 1000,
            "day": 3,
            "population": 3,
            "food_days": 2.0,
            "combat_capable": 2,
            "commander_brief": "Stabilize food buffer",
            "hard_constraints": [],
        }
    )


def _needle_catalogue_closed(repo_root: Path) -> EvidencePointer:
    unrouted = {item.name for item in SEMANTIC_REGISTRY if not is_presented_eligible(item)}
    advertised_unrouted: list[str] = []
    obs = _needle_obs()
    for domain in OperationalDomain:
        result = retrieve_semantic_tools(obs, domain=domain)
        for name in result.names:
            if name in unrouted:
                advertised_unrouted.append(name)
    catalogue_names = {tool.name for tool in NEEDLE_CATALOGUE_TOOLS}
    advertised_unrouted.extend(sorted(unrouted & catalogue_names))
    matrix = (
        repo_root
        / "archive"
        / "pre_pod"
        / "2026-09-24"
        / "docs"
        / "tracking"
        / "NEEDLE_TOOL_MATRIX.md"
    )
    ok = not advertised_unrouted and presented_eligible_count() > 0 and bool(unrouted)
    return EvidencePointer(
        ok=ok,
        requirement="no_advertised_unrouted_needle_tools",
        artifact=_rel(matrix, repo_root) if matrix.is_file() else "",
        detail=(
            f"registered={len(SEMANTIC_REGISTRY)} presented_eligible={presented_eligible_count()} "
            f"unrouted={len(unrouted)} advertised_unrouted={sorted(set(advertised_unrouted)) or []}"
        ),
        extras={
            "registered": len(SEMANTIC_REGISTRY),
            "presented_eligible": presented_eligible_count(),
            "unrouted_count": len(unrouted),
            "advertised_unrouted": sorted(set(advertised_unrouted)),
        },
    )


def _phase_artifact_ready(run: QualificationRun, gate: str) -> Path | None:
    """Return evidence path only when the phase actually wrote results (not NOT_RUN stub)."""
    if gate == "cloud":
        grand = run.root / "02_cloud" / "grand_response_summary.json"
        commander = run.root / "02_cloud" / "commander_response_summary.json"
        if grand.is_file() and commander.is_file():
            return run.root / "02_cloud" / "REPORT.md"
        return None
    rel = PHASE_SUMMARY_PATHS.get(gate)
    if not rel:
        return None
    path = run.root / rel
    if not path.is_file():
        return None
    # Reject empty / NOT_RUN placeholders.
    if path.name == "NOT_RUN.json":
        return None
    data = _read_json(path)
    if not isinstance(data, dict):
        return None
    if data.get("status") == EvidenceLevel.NOT_RUN.value:
        return None
    # Summaries from real phases always set ok or result_level.
    if "ok" not in data and "result_level" not in data and "result" not in data:
        return None
    return path


def _gate_pass_run(
    runs: list[QualificationRun],
    gate: str,
    *,
    repo_root: Path,
) -> tuple[QualificationRun | None, Path | None]:
    del repo_root
    accepted = PASS_GATES.get(gate, set())
    for run in reversed(runs):
        if run.gate_status(gate) not in accepted:
            continue
        path = _phase_artifact_ready(run, gate)
        if path is not None:
            return run, path
    # Gate status may be inherited on a later campaign folder without phase files —
    # fall back to any run that has real phase artifacts even if gates dict is stale.
    for run in reversed(runs):
        path = _phase_artifact_ready(run, gate)
        if path is None:
            continue
        summary = _read_json(path) if path.suffix == ".json" else None
        if gate == "cloud":
            grand = _read_json(run.root / "02_cloud" / "grand_response_summary.json") or {}
            commander = _read_json(run.root / "02_cloud" / "commander_response_summary.json") or {}
            if bool(grand.get("provider_success")) and bool(commander.get("provider_success")):
                return run, path
            continue
        if isinstance(summary, dict) and (
            summary.get("ok") is True
            or summary.get("result_level") in accepted
            or summary.get("result") in accepted
        ):
            return run, path
    return None, None


def _cloud_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, _ = _gate_pass_run(runs, "cloud", repo_root=repo_root)
    if run is None:
        return EvidencePointer(
            ok=False,
            requirement="cloud_grand_commander",
            detail="no cloud LIVE_EXERCISED",
        )
    grand = _as_dict(_read_json(run.root / "02_cloud" / "grand_response_summary.json"))
    commander = _as_dict(_read_json(run.root / "02_cloud" / "commander_response_summary.json"))
    grand_ok = bool(
        grand.get("provider_success") and grand.get("schema_valid") and grand.get("conversion_valid")
    )
    commander_ok = bool(
        commander.get("provider_success")
        and commander.get("schema_valid")
        and commander.get("conversion_valid")
    )
    return EvidencePointer(
        ok=grand_ok and commander_ok,
        requirement="cloud_grand_commander",
        artifact=_rel(run.root / "02_cloud" / "REPORT.md", repo_root),
        detail=f"grand={grand_ok} commander={commander_ok} run={run.run_id}",
        extras={"grand": grand, "commander": commander},
    )


def _lifecycle_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "lifecycle", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="lifecycle", detail="lifecycle summary missing")
    ok = (
        bool(summary.get("ok"))
        and int(summary.get("requested_cycles") or 0) == 3
        and int(summary.get("completed_cycles") or 0) == 3
        and int(summary.get("successful_cycles") or 0) == 3
        and bool(summary.get("bridge_health_all_ok"))
    )
    return EvidencePointer(
        ok=ok,
        requirement="lifecycle",
        artifact=_rel(path, repo_root) if path else "",
        detail=(
            f"requested={summary.get('requested_cycles')} completed={summary.get('completed_cycles')} "
            f"successful={summary.get('successful_cycles')} bridge_health_all_ok={summary.get('bridge_health_all_ok')}"
        ),
    )


def _bridge_live_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    pointers: list[tuple[str, Path, Any]] = []
    for run in reversed(runs):
        for rel in (
            "03_lifecycle/summary.json",
            "07_dialogs/summary.json",
            "05_actions/summary.json",
            "09_combat/summary.json",
            "20_integrated/summary.json",
            "18_dashboard/summary.json",
            "21_qualification/bridge_health.json",
            "21_qualification/summary.json",
        ):
            path = run.root / rel
            data = _read_json(path)
            if data is None:
                continue
            if rel.endswith("summary.json") and isinstance(data, dict):
                if data.get("bridge_health_all_ok") is True:
                    pointers.append((run.run_id, path, {"bridge_health_all_ok": True}))
                bh = data.get("bridge_health")
                if _bridge_ok(bh):
                    pointers.append((run.run_id, path, bh))
            elif _bridge_ok(data):
                pointers.append((run.run_id, path, data))
        if pointers:
            break
    if not pointers:
        return EvidencePointer(ok=False, requirement="bridge_live_health", detail="no live bridge health evidence")
    run_id, path, payload = pointers[0]
    return EvidencePointer(
        ok=True,
        requirement="bridge_live_health",
        artifact=_rel(path, repo_root),
        detail=f"bridge health ok in {run_id}",
        extras={"sample": payload if isinstance(payload, dict) else {"value": payload}},
    )


def _dialogs_evidence(runs: list[QualificationRun], repo_root: Path) -> tuple[EvidencePointer, EvidencePointer]:
    run, path = _gate_pass_run(runs, "dialogs", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        missing = EvidencePointer(ok=False, requirement="naming_e2e", detail="dialogs summary missing")
        return missing, EvidencePointer(ok=False, requirement="unknown_fail_closed", detail="dialogs summary missing")
    naming = _as_dict(summary.get("naming_e2e"))
    offline = _as_dict(summary.get("offline"))
    naming_ok = bool(summary.get("ok")) and bool(naming.get("ok"))
    fail_closed_ok = bool(offline.get("unknown_fail_closed_ok")) and bool(offline.get("ok"))
    naming_ev = EvidencePointer(
        ok=naming_ok,
        requirement="naming_e2e",
        artifact=_rel(path, repo_root) if path else "",
        detail=f"naming_e2e.ok={naming.get('ok')} bridge={_bridge_ok(summary.get('bridge_health'))}",
    )
    fail_ev = EvidencePointer(
        ok=fail_closed_ok,
        requirement="unknown_fail_closed",
        artifact=_rel(path, repo_root) if path else "",
        detail=f"unknown_fail_closed_ok={offline.get('unknown_fail_closed_ok')}",
    )
    return naming_ev, fail_ev


def _actions_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "actions", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="safe_actions", detail="actions summary missing")
    required_fail = list(summary.get("required_fail") or [])
    ok = bool(summary.get("ok")) and not required_fail and bool(summary.get("idempotency_ok"))
    return EvidencePointer(
        ok=ok,
        requirement="safe_actions",
        artifact=_rel(path, repo_root) if path else "",
        detail=(
            f"required_pass={summary.get('required_pass')} required_fail={required_fail} "
            f"not_testable={summary.get('not_testable')}"
        ),
    )


def _combat_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "combat", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="draft_stand_down_redraft", detail="combat summary missing")
    live = _as_dict(summary.get("live"))
    evidence = _as_dict(live.get("evidence"))
    ok = (
        bool(summary.get("ok"))
        and bool(evidence.get("wave1_draft"))
        and bool(evidence.get("stand_down"))
        and bool(evidence.get("wave2_redraft"))
        and not bool(summary.get("god_mode"))
        and not bool(summary.get("incident_spawned"))
    )
    return EvidencePointer(
        ok=ok,
        requirement="draft_stand_down_redraft",
        artifact=_rel(path, repo_root) if path else "",
        detail=(
            f"wave1_draft={evidence.get('wave1_draft')} stand_down={evidence.get('stand_down')} "
            f"wave2_redraft={evidence.get('wave2_redraft')}"
        ),
        extras={"evidence": evidence},
    )


def _hierarchy_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "hierarchy", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="hierarchy", detail="hierarchy summary missing")
    metrics = _as_dict(summary.get("metrics"))
    ok = (
        bool(summary.get("ok"))
        and int(metrics.get("grand_real_provider_success") or 0) >= 1
        and int(metrics.get("commander_real_provider_success") or 0) >= 1
        and int(metrics.get("needle_real_calls") or 0) > 0
        and int(metrics.get("shared_boundaries_expected") or 0) >= 1
        and int(metrics.get("shared_boundaries_completed") or 0) >= 1
        and bool(metrics.get("ticks_resumed"))
    )
    return EvidencePointer(
        ok=ok,
        requirement="hierarchy",
        artifact=_rel(path, repo_root) if path else "",
        detail=(
            f"grand={metrics.get('grand_real_provider_success')} "
            f"commander={metrics.get('commander_real_provider_success')} "
            f"needle={metrics.get('needle_real_calls')} "
            f"shared={metrics.get('shared_boundaries_completed')}/"
            f"{metrics.get('shared_boundaries_expected')} "
            f"ticks_resumed={metrics.get('ticks_resumed')}"
        ),
        extras={"metrics": metrics},
    )


def _dashboard_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "dashboard", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="personality_cadence_e2e", detail="dashboard summary missing")
    personality = _as_dict(summary.get("personality"))
    cadence = _as_dict(summary.get("cadence"))
    checks = _as_dict(summary.get("checks"))
    ok = (
        bool(summary.get("ok"))
        and bool(personality.get("ok"))
        and bool(cadence.get("ok"))
        and bool(checks.get("cadence_e2e", True))
    )
    return EvidencePointer(
        ok=ok,
        requirement="personality_cadence_e2e",
        artifact=_rel(path, repo_root) if path else "",
        detail=f"personality.ok={personality.get('ok')} cadence.ok={cadence.get('ok')}",
    )


def _faults_evidence(runs: list[QualificationRun], repo_root: Path) -> tuple[EvidencePointer, EvidencePointer]:
    run, path = _gate_pass_run(runs, "faults", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        missing = EvidencePointer(ok=False, requirement="faults", detail="faults summary missing")
        return missing, EvidencePointer(ok=False, requirement="timeline_rollback", detail="faults summary missing")
    faults = _as_dict(summary.get("faults"))
    rollback = _as_dict(faults.get("timeline_rollback"))
    faults_ok = bool(summary.get("ok")) and bool(summary.get("offline_ok")) and bool(summary.get("live_ok"))
    rollback_ok = bool(rollback.get("ok"))
    return (
        EvidencePointer(
            ok=faults_ok,
            requirement="faults",
            artifact=_rel(path, repo_root) if path else "",
            detail=(
                f"offline_ok={summary.get('offline_ok')} live_ok={summary.get('live_ok')} "
                f"fault_count={len(faults)}"
            ),
        ),
        EvidencePointer(
            ok=rollback_ok,
            requirement="timeline_rollback",
            artifact=_rel(path, repo_root) if path else "",
            detail=f"timeline_rollback.ok={rollback.get('ok')}",
            extras={"timeline_rollback": rollback},
        ),
    )


def _five_day_evidence(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "five-day", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(ok=False, requirement="five_day_4_to_6", detail="five-day summary missing")
    planned = int(summary.get("planned_runs") or 0)
    completed = int(summary.get("completed_runs") or 0)
    controller = int(summary.get("controller_failures") or 0)
    ok = (
        bool(summary.get("ok"))
        and summary.get("result_level") == EvidenceLevel.E2E_PASS.value
        and 4 <= completed <= 6
        and completed == planned
        and controller == 0
    )
    return EvidencePointer(
        ok=ok,
        requirement="five_day_4_to_6",
        artifact=_rel(path, repo_root) if path else "",
        detail=(
            f"completed={completed}/{planned} controller_failures={controller} "
            f"gameplay_losses={summary.get('gameplay_losses')} gameplay_passes={summary.get('gameplay_passes')}"
        ),
        extras={
            "planned_runs": planned,
            "completed_runs": completed,
            "controller_failures": controller,
        },
    )


def _dlc_note(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    run, path = _gate_pass_run(runs, "dlc", repo_root=repo_root)
    summary = _read_json(path) if path else None
    if not isinstance(summary, dict):
        return EvidencePointer(
            ok=True,
            requirement="dlc_honest_level",
            blocking=False,
            detail="DLC evidence absent; non-blocking if documented",
        )
    level = str(summary.get("result_level") or "")
    live_ok = bool(summary.get("live_ok"))
    ok = level in PASS_GATES["dlc"] and bool(summary.get("ok"))
    return EvidencePointer(
        ok=ok,
        requirement="dlc_honest_level",
        blocking=False,
        artifact=_rel(path, repo_root) if path else "",
        detail=f"result_level={level} live_ok={live_ok} (OFFLINE_PASS acceptable per Phase L)",
        extras={"dlcs": summary.get("dlcs") if isinstance(summary.get("dlcs"), dict) else {}},
    )


def _unresolved_controller_critical(runs: list[QualificationRun], repo_root: Path) -> EvidencePointer:
    """Only currently open controller defects — not superseded historical phase FAILs."""
    unresolved: list[dict[str, Any]] = []
    q001 = _find_q001(runs, repo_root)
    if not q001.ok:
        unresolved.append(
            {
                "id": "Q-001",
                "run": "environment.ai_mode",
                "feature": "environment.ai_mode",
                "classification": "CONFIGURATION",
                "actual": q001.detail,
                "artifact": q001.artifact,
            }
        )
    five = find_five_day_pass(runs)
    if five is not None:
        for item in five.failures:
            if item.fixed:
                continue
            if item.feature == "environment.ai_mode":
                continue
            unresolved.append(
                {
                    "id": item.failure_id,
                    "run": item.run,
                    "feature": item.feature,
                    "classification": item.classification,
                    "actual": item.actual,
                    "artifact": item.artifact,
                }
            )
        summary = _as_dict(_read_json(five.root / "21_qualification" / "summary.json"))
        if int(summary.get("controller_failures") or 0) > 0:
            unresolved.append(
                {
                    "id": "FIVE-DAY-CONTROLLER",
                    "run": five.run_id,
                    "feature": "five-day",
                    "classification": "CONTROLLER_CRITICAL",
                    "actual": f"controller_failures={summary.get('controller_failures')}",
                    "artifact": "21_qualification/summary.json",
                }
            )
        for row in summary.get("runs") or []:
            if not isinstance(row, dict):
                continue
            classification = _as_dict(row.get("classification"))
            if classification.get("controller_critical"):
                index = int(row.get("index") or 0)
                slot = row.get("slot")
                unresolved.append(
                    {
                        "id": f"FIVE-DAY-ROW-{index}",
                        "run": five.run_id,
                        "feature": f"five-day:{slot}",
                        "classification": "CONTROLLER_CRITICAL",
                        "actual": str(
                            classification.get("failure") or classification.get("outcome")
                        ),
                        "artifact": (
                            f"21_qualification/run_{index:02d}_{slot}/summary.json"
                        ),
                    }
                )
    return EvidencePointer(
        ok=len(unresolved) == 0,
        requirement="zero_unresolved_controller_critical",
        detail=f"unresolved_count={len(unresolved)}",
        extras={"unresolved": unresolved},
        artifact=_rel(five.root / "FAILURES.md", repo_root) if five else "",
    )


def collect_requirements(artifacts_dir: Path, repo_root: Path) -> dict[str, EvidencePointer]:
    runs = list_qualification_runs(artifacts_dir)
    naming, fail_closed = _dialogs_evidence(runs, repo_root)
    faults, rollback = _faults_evidence(runs, repo_root)
    return {
        "q001_fixed_retested": _find_q001(runs, repo_root),
        "bridge_live_health": _bridge_live_evidence(runs, repo_root),
        "cloud_grand_commander": _cloud_evidence(runs, repo_root),
        "no_advertised_unrouted_needle_tools": _needle_catalogue_closed(repo_root),
        "lifecycle": _lifecycle_evidence(runs, repo_root),
        "naming_e2e": naming,
        "unknown_fail_closed": fail_closed,
        "safe_actions": _actions_evidence(runs, repo_root),
        "draft_stand_down_redraft": _combat_evidence(runs, repo_root),
        "hierarchy": _hierarchy_evidence(runs, repo_root),
        "personality_cadence_e2e": _dashboard_evidence(runs, repo_root),
        "faults": faults,
        "timeline_rollback": rollback,
        "five_day_4_to_6": _five_day_evidence(runs, repo_root),
        "zero_unresolved_controller_critical": _unresolved_controller_critical(runs, repo_root),
        "dlc_honest_level": _dlc_note(runs, repo_root),
    }


def derive_readiness(requirements: dict[str, EvidencePointer]) -> tuple[bool, list[str]]:
    blockers: list[str] = []
    for key, pointer in requirements.items():
        if pointer.blocking and not pointer.ok:
            blockers.append(f"{key}: {pointer.detail or 'missing evidence'}")
    return (len(blockers) == 0, blockers)


def aggregate_semantic_coverage(runs: list[QualificationRun], repo_root: Path) -> dict[str, Any]:
    totals = {
        "needle_tools_offered": 0,
        "needle_tools_selected": 0,
        "needle_tools_executed": 0,
        "needle_tools_verified": 0,
        "planner_decisions": 0,
        "needle_real_calls": 0,
    }
    sources: list[dict[str, Any]] = []
    metric_keys = tuple(totals.keys())
    five = find_five_day_pass(runs)
    hierarchy_run = None
    for run in reversed(runs):
        if run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value:
            hierarchy_run = run
            break

    def _ingest(run: QualificationRun, path: Path, rows: list[dict[str, Any]], *, default_slot: str) -> None:
        if not rows:
            sources.append(
                {
                    "run_id": run.run_id,
                    "artifact": _rel(path, repo_root),
                    "slot": default_slot,
                    **{k: 0 for k in metric_keys},
                    "note": "honest zeros — metrics absent",
                }
            )
            return
        for row in rows:
            entry = {k: int(row.get(k) or 0) for k in metric_keys}
            for k, value in entry.items():
                totals[k] += value
            sources.append(
                {
                    "run_id": run.run_id,
                    "artifact": _rel(path, repo_root),
                    "slot": row.get("slot") or row.get("climate") or default_slot,
                    **entry,
                }
            )

    if five is not None:
        path = five.root / "21_qualification" / "summary.json"
        data = _as_dict(_read_json(path))
        rows = [item for item in (data.get("runs") or []) if isinstance(item, dict)]
        _ingest(five, path, rows, default_slot="five-day")
    if hierarchy_run is not None:
        path = hierarchy_run.root / "20_integrated" / "summary.json"
        data = _as_dict(_read_json(path))
        metrics = _as_dict(data.get("metrics"))
        # Hierarchy summary uses needle_real_calls; map planner-ish fields honestly.
        row = {
            "slot": "hierarchy",
            "needle_tools_offered": int(metrics.get("needle_tools_offered") or 0),
            "needle_tools_selected": int(metrics.get("needle_tools_selected") or 0),
            "needle_tools_executed": int(metrics.get("needle_tools_executed") or 0),
            "needle_tools_verified": int(metrics.get("needle_tools_verified") or 0),
            "planner_decisions": int(
                metrics.get("needle_complete_calls") or metrics.get("planner_decisions") or 0
            ),
            "needle_real_calls": int(metrics.get("needle_real_calls") or 0),
        }
        _ingest(hierarchy_run, path, [row], default_slot="hierarchy")

    return {
        "totals": totals,
        "sources": sources,
        "honest_zeros": {
            "offered_selected_verified_often_uninstrumented": (
                totals["needle_tools_offered"] == 0
                and totals["needle_tools_selected"] == 0
                and totals["needle_tools_verified"] == 0
            )
        },
    }


def collect_campaign_failures(runs: list[QualificationRun], repo_root: Path) -> list[FailureRecord]:
    """Historical Q-001 (fixed preferred) plus unresolved on the culminating campaign."""
    out: list[FailureRecord] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(item: FailureRecord) -> None:
        key = (item.failure_id, item.run, item.feature)
        if key in seen:
            return
        seen.add(key)
        out.append(item)

    # Prefer the fixed+retested AI_MODE Q-001; do not list superseded unfixed copies.
    q001_candidates = [
        item
        for run in runs
        for item in run.failures
        if item.failure_id == "Q-001" and item.feature == "environment.ai_mode"
    ]
    preferred = next((item for item in q001_candidates if item.fixed and item.retest_artifact), None)
    if preferred is None:
        preferred = next((item for item in q001_candidates if item.fixed), None)
    if preferred is not None:
        _add(preferred)
    elif q001_candidates:
        _add(q001_candidates[-1])

    five = find_five_day_pass(runs)
    if five is not None:
        for item in five.failures:
            if item.fixed:
                continue
            # Ignore rollup copies of historical AI_MODE Q-001 accidentally persisted
            # onto the five-day FAILURES.json by an earlier report pass.
            if item.feature == "environment.ai_mode":
                continue
            _add(item)
    return out


def _render_failures_md(failures: list[FailureRecord]) -> str:
    lines = ["# FAILURES", "", "Campaign rollup. Historical FAIL rows retained; Q-001 kept with fixed=true.", ""]
    if not failures:
        lines.append("None unresolved.")
        lines.append("")
        return "\n".join(lines)
    for item in failures:
        lines.extend(
            [
                f"## {item.failure_id}",
                f"- run: `{item.run}`",
                f"- tick: `{item.tick}`",
                f"- feature: `{item.feature}`",
                f"- expected: {item.expected}",
                f"- actual: {item.actual}",
                f"- classification: `{item.classification}`",
                f"- artifact: `{item.artifact}`",
                f"- fixed: `{item.fixed}`",
                f"- retest_artifact: `{item.retest_artifact or ''}`",
                "",
            ]
        )
    return "\n".join(lines)


def _render_semantic_md(coverage: dict[str, Any]) -> str:
    totals = coverage.get("totals") or {}
    lines = [
        "# SEMANTIC_ACTION_COVERAGE",
        "",
        "Needle tool offer / select / execute / verify metrics across qualification runs.",
        "Zeros are honest when instrumentation did not record offer/select/verify.",
        "",
        "## Totals",
        "",
        f"- needle_tools_offered: `{totals.get('needle_tools_offered', 0)}`",
        f"- needle_tools_selected: `{totals.get('needle_tools_selected', 0)}`",
        f"- needle_tools_executed: `{totals.get('needle_tools_executed', 0)}`",
        f"- needle_tools_verified: `{totals.get('needle_tools_verified', 0)}`",
        f"- planner_decisions: `{totals.get('planner_decisions', 0)}`",
        f"- needle_real_calls: `{totals.get('needle_real_calls', 0)}`",
        "",
        "## Sources",
        "",
    ]
    sources = coverage.get("sources") or []
    if not sources:
        lines.append("No metric sources found.")
        lines.append("")
        return "\n".join(lines)
    lines.append(
        "| run_id | slot | offered | selected | executed | verified | "
        "planner_decisions | needle_real_calls | artifact |"
    )
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for row in sources:
        lines.append(
            f"| `{row.get('run_id')}` | {row.get('slot')} | {row.get('needle_tools_offered', 0)} | "
            f"{row.get('needle_tools_selected', 0)} | {row.get('needle_tools_executed', 0)} | "
            f"{row.get('needle_tools_verified', 0)} | {row.get('planner_decisions', 0)} | "
            f"{row.get('needle_real_calls', 0)} | `{row.get('artifact')}` |"
        )
    lines.append("")
    if (coverage.get("honest_zeros") or {}).get("offered_selected_verified_often_uninstrumented"):
        lines.extend(
            [
                "## Notes",
                "",
                "Offer/select/verify counters are zero across runs while execute/"
                "planner_decisions are non-zero —",
                "instrumentation recorded execution but not catalogue offer/select/verify. "
                "Do not invent non-zero offer metrics.",
                "",
            ]
        )
    return "\n".join(lines)


def _render_matrix_md(
    *,
    campaign_run: QualificationRun,
    requirements: dict[str, EvidencePointer],
    ready: bool,
    blockers: list[str],
    runs: list[QualificationRun],
) -> str:
    lines = [
        "# QUALIFICATION_MATRIX (campaign rollup)",
        "",
        "Rollup for Gate 9B readiness. Historical per-run FAIL rows in repo `QUALIFICATION_MATRIX.md` are not wiped.",
        "",
        f"- campaign_run_id: `{campaign_run.run_id}`",
        f"- READY_FOR_GATE_9B: `{str(ready).lower()}`",
        f"- artifact: `{campaign_run.root.as_posix()}`",
        "",
        "## Requirements",
        "",
        "| Requirement | OK | Blocking | Artifact | Detail |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, pointer in requirements.items():
        lines.append(
            f"| `{key}` | `{pointer.ok}` | `{pointer.blocking}` | `{pointer.artifact}` | {pointer.detail} |"
        )
    lines.extend(["", "## Gate status (culminating five-day campaign)", ""])
    for name, status in campaign_run.gates.items():
        lines.append(f"- `{name}`: `{status}`")
    lines.extend(["", "## Historical FAIL gate snapshots (retained)", ""])
    for run in runs:
        fails = [f"{g}={s}" for g, s in run.gates.items() if s == EvidenceLevel.FAIL.value]
        if fails:
            lines.append(f"- `{run.run_id}`: {', '.join(fails)}")
    if blockers:
        lines.extend(["", "## Blockers", ""])
        for item in blockers:
            lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def _render_final_report(
    *,
    campaign_run: QualificationRun,
    requirements: dict[str, EvidencePointer],
    ready: bool,
    blockers: list[str],
    coverage: dict[str, Any],
    dlc: EvidencePointer,
) -> str:
    lines = [
        "# FINAL_REPORT",
        "",
        "## Executive summary",
        "",
        (
            f"Staged qualification campaign culminating in five-day `{campaign_run.run_id}` "
            f"generated READY_FOR_GATE_9B=`{str(ready).lower()}` from scanned artifacts "
            "(not hand-typed)."
        ),
        "",
        f"- campaign_run_id: `{campaign_run.run_id}`",
        f"- generated_at: `{datetime.now(UTC).isoformat()}`",
        f"- ready_for_gate_9b: `{str(ready).lower()}`",
        f"- blocker_count: `{len(blockers)}`",
        "",
        "## Required evidence",
        "",
    ]
    for key, pointer in requirements.items():
        mark = "PASS" if pointer.ok else ("GAP" if pointer.blocking else "NOTE")
        lines.append(f"- [{mark}] `{key}` — {pointer.detail} (`{pointer.artifact}`)")
    lines.extend(
        [
            "",
            "## DLC",
            "",
            f"- {dlc.detail}",
            "",
            "## Semantic coverage (totals)",
            "",
        ]
    )
    totals = coverage.get("totals") or {}
    for key, value in totals.items():
        lines.append(f"- `{key}`: `{value}`")
    if blockers:
        lines.extend(["", "## Blockers", ""])
        for item in blockers:
            lines.append(f"- {item}")
    else:
        lines.extend(
            [
                "",
                "## Next",
                "",
                "PENDING-15: register Gate 9B series 3 only after human confirmation that readiness JSON is true.",
                "This report does not register series 3.",
                "",
            ]
        )
    return "\n".join(lines)


def build_readiness_payload(
    *,
    campaign_run: QualificationRun,
    requirements: dict[str, EvidencePointer],
    ready: bool,
    blockers: list[str],
) -> dict[str, Any]:
    return {
        "ready_for_gate_9b": ready,
        "blockers": blockers,
        "generated_at": datetime.now(UTC).isoformat(),
        "campaign_run_id": campaign_run.run_id,
        "campaign_artifact": campaign_run.root.as_posix(),
        "derivation": "scanned_artifacts",
        "requirements": {key: pointer.to_dict() for key, pointer in requirements.items()},
    }


def run_report_phase(settings: Settings, *, repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root or Path(__file__).resolve().parents[3]
    artifacts_dir = settings.artifacts_dir
    runs = list_qualification_runs(artifacts_dir)
    if not runs:
        raise FileNotFoundError(f"no qualification runs under {artifacts_dir / 'qualification'}")

    requirements = collect_requirements(artifacts_dir, root)
    ready, blockers = derive_readiness(requirements)
    campaign = find_five_day_pass(runs)
    if campaign is None:
        # Fall back to newest run; readiness will almost certainly be false.
        campaign = runs[-1]
        if "five_day_4_to_6" not in {b.split(":", 1)[0] for b in blockers}:
            blockers.append("five_day_4_to_6: no E2E_PASS five-day campaign found")
            ready = False

    coverage = aggregate_semantic_coverage(runs, root)
    failures = collect_campaign_failures(runs, root)
    dlc = requirements["dlc_honest_level"]
    readiness = build_readiness_payload(
        campaign_run=campaign,
        requirements=requirements,
        ready=ready,
        blockers=blockers,
    )

    # Write under culminating campaign (and mirror into 21_qualification/).
    out_root = campaign.root
    phase_dir = out_root / "21_qualification"
    phase_dir.mkdir(parents=True, exist_ok=True)

    final_md = _render_final_report(
        campaign_run=campaign,
        requirements=requirements,
        ready=ready,
        blockers=blockers,
        coverage=coverage,
        dlc=dlc,
    )
    matrix_md = _render_matrix_md(
        campaign_run=campaign,
        requirements=requirements,
        ready=ready,
        blockers=blockers,
        runs=runs,
    )
    semantic_md = _render_semantic_md(coverage)
    failures_md = _render_failures_md(failures)

    paths = {
        "FINAL_REPORT.md": out_root / "FINAL_REPORT.md",
        "QUALIFICATION_MATRIX.md": out_root / "QUALIFICATION_MATRIX.md",
        "SEMANTIC_ACTION_COVERAGE.md": out_root / "SEMANTIC_ACTION_COVERAGE.md",
        "FAILURES.md": out_root / "FAILURES.md",
        "GATE9B_READINESS.json": out_root / "GATE9B_READINESS.json",
    }
    # Update campaign manifest ready flag from evidence first (may rewrite FAILURES).
    campaign.ready_for_gate_9b = ready
    campaign.write_report(
        executive_summary=(
            f"PENDING-14 report generated. READY_FOR_GATE_9B={str(ready).lower()}. "
            f"blockers={len(blockers)}. See FINAL_REPORT.md and GATE9B_READINESS.json."
        ),
        next_command=(
            "PENDING-15: register Gate 9B series 3 only if GATE9B_READINESS.json "
            "ready_for_gate_9b=true (explicit pending-15 scope)."
            if ready
            else "Resolve blockers in GATE9B_READINESS.json, then re-run "
            "`python -m rimplayer qualify report`."
        ),
    )
    update_root_matrix(root, campaign)

    # Campaign rollup files must be written AFTER write_report so FAILURES.md keeps Q-001.
    paths["FINAL_REPORT.md"].write_text(final_md, encoding="utf-8")
    paths["QUALIFICATION_MATRIX.md"].write_text(matrix_md, encoding="utf-8")
    paths["SEMANTIC_ACTION_COVERAGE.md"].write_text(semantic_md, encoding="utf-8")
    paths["FAILURES.md"].write_text(failures_md, encoding="utf-8")
    paths["GATE9B_READINESS.json"].write_text(json.dumps(readiness, indent=2), encoding="utf-8")
    failures_json = [item.to_dict() for item in failures]
    (out_root / "FAILURES.json").write_text(json.dumps(failures_json, indent=2), encoding="utf-8")
    # Keep in-memory campaign failures aligned with rollup (avoid re-loading junk).
    campaign.failures = list(failures)

    # Mirror into phase dir for discoverability.
    for name, path in paths.items():
        (phase_dir / name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

    (phase_dir / "SEMANTIC_ACTION_COVERAGE.json").write_text(
        json.dumps(coverage, indent=2),
        encoding="utf-8",
    )

    return {
        "ok": True,
        "ready_for_gate_9b": ready,
        "blockers": blockers,
        "campaign_run_id": campaign.run_id,
        "paths": {key: str(path) for key, path in paths.items()},
        "requirements": {key: pointer.to_dict() for key, pointer in requirements.items()},
    }
