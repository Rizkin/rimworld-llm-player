"""Gate chain enforcement for qualify subcommands."""

from __future__ import annotations

from rimplayer.qualification.levels import REQUIRES_OFFLINE, EvidenceLevel
from rimplayer.qualification.run import QualificationRun

# Phases that require cloud LIVE_EXERCISED before they may run.
REQUIRES_CLOUD = frozenset(
    {
        "lifecycle",
        "dialogs",
        "actions",
        "combat",
        "hierarchy",
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require lifecycle LIVE_EXERCISED before they may run.
REQUIRES_LIFECYCLE = frozenset(
    {
        "dialogs",
        "actions",
        "combat",
        "hierarchy",
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require dialogs E2E_PASS before they may run.
REQUIRES_DIALOGS = frozenset(
    {
        "actions",
        "combat",
        "hierarchy",
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require actions E2E_PASS before they may run.
REQUIRES_ACTIONS = frozenset(
    {
        "combat",
        "hierarchy",
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require combat E2E_PASS before they may run.
REQUIRES_COMBAT = frozenset(
    {
        "hierarchy",
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require hierarchy E2E_PASS before they may run.
REQUIRES_HIERARCHY = frozenset(
    {
        "dashboard",
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require dashboard E2E_PASS before they may run.
REQUIRES_DASHBOARD = frozenset(
    {
        "faults",
        "dlc",
        "five-day",
    }
)

# Phases that require faults E2E_PASS before they may run.
REQUIRES_FAULTS = frozenset(
    {
        "dlc",
        "five-day",
    }
)

# Phases that require dlc OFFLINE_PASS or LIVE_OBSERVED before they may run.
REQUIRES_DLC = frozenset(
    {
        "five-day",
    }
)


class GateBlocked(RuntimeError):
    """Raised when a later qualify phase is requested before an earlier gate PASS."""


def require_offline_pass(run: QualificationRun, phase: str) -> None:
    if phase not in REQUIRES_OFFLINE:
        return
    if run.offline_passed():
        return
    status = run.gate_status("offline")
    raise GateBlocked(
        f"qualify {phase} blocked: offline gate is {status}; "
        "run `python -m rimplayer qualify offline` until OFFLINE_PASS"
    )


def cloud_passed(run: QualificationRun) -> bool:
    return run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value


def lifecycle_passed(run: QualificationRun) -> bool:
    return run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value


def require_cloud_pass(run: QualificationRun, phase: str) -> None:
    require_offline_pass(run, phase)
    if phase not in REQUIRES_CLOUD:
        return
    if cloud_passed(run):
        return
    status = run.gate_status("cloud")
    raise GateBlocked(
        f"qualify {phase} blocked: cloud gate is {status}; "
        "run `python -m rimplayer qualify cloud` until LIVE_EXERCISED"
    )


def require_lifecycle_pass(run: QualificationRun, phase: str) -> None:
    require_cloud_pass(run, phase)
    if phase not in REQUIRES_LIFECYCLE:
        return
    if lifecycle_passed(run):
        return
    status = run.gate_status("lifecycle")
    raise GateBlocked(
        f"qualify {phase} blocked: lifecycle gate is {status}; "
        "run `python -m rimplayer qualify lifecycle` until LIVE_EXERCISED"
    )


def dialogs_passed(run: QualificationRun) -> bool:
    return run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value


def require_dialogs_pass(run: QualificationRun, phase: str) -> None:
    require_lifecycle_pass(run, phase)
    if phase not in REQUIRES_DIALOGS:
        return
    if dialogs_passed(run):
        return
    status = run.gate_status("dialogs")
    raise GateBlocked(
        f"qualify {phase} blocked: dialogs gate is {status}; "
        "run `python -m rimplayer qualify dialogs` until E2E_PASS"
    )


def actions_passed(run: QualificationRun) -> bool:
    return run.gate_status("actions") == EvidenceLevel.E2E_PASS.value


def require_actions_pass(run: QualificationRun, phase: str) -> None:
    require_dialogs_pass(run, phase)
    if phase not in REQUIRES_ACTIONS:
        return
    if actions_passed(run):
        return
    status = run.gate_status("actions")
    raise GateBlocked(
        f"qualify {phase} blocked: actions gate is {status}; "
        "run `python -m rimplayer qualify actions` until E2E_PASS"
    )


def combat_passed(run: QualificationRun) -> bool:
    return run.gate_status("combat") == EvidenceLevel.E2E_PASS.value


def require_combat_pass(run: QualificationRun, phase: str) -> None:
    require_actions_pass(run, phase)
    if phase not in REQUIRES_COMBAT:
        return
    if combat_passed(run):
        return
    status = run.gate_status("combat")
    raise GateBlocked(
        f"qualify {phase} blocked: combat gate is {status}; "
        "run `python -m rimplayer qualify combat` until E2E_PASS"
    )


def hierarchy_passed(run: QualificationRun) -> bool:
    return run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value


def require_hierarchy_pass(run: QualificationRun, phase: str) -> None:
    require_combat_pass(run, phase)
    if phase not in REQUIRES_HIERARCHY:
        return
    if hierarchy_passed(run):
        return
    status = run.gate_status("hierarchy")
    raise GateBlocked(
        f"qualify {phase} blocked: hierarchy gate is {status}; "
        "run `python -m rimplayer qualify hierarchy` until E2E_PASS"
    )


def dashboard_passed(run: QualificationRun) -> bool:
    return run.gate_status("dashboard") == EvidenceLevel.E2E_PASS.value


def require_dashboard_pass(run: QualificationRun, phase: str) -> None:
    require_hierarchy_pass(run, phase)
    if phase not in REQUIRES_DASHBOARD:
        return
    if dashboard_passed(run):
        return
    status = run.gate_status("dashboard")
    raise GateBlocked(
        f"qualify {phase} blocked: dashboard gate is {status}; "
        "run `python -m rimplayer qualify dashboard` until E2E_PASS"
    )


def faults_passed(run: QualificationRun) -> bool:
    return run.gate_status("faults") == EvidenceLevel.E2E_PASS.value


def require_faults_pass(run: QualificationRun, phase: str) -> None:
    require_dashboard_pass(run, phase)
    if phase not in REQUIRES_FAULTS:
        return
    if faults_passed(run):
        return
    status = run.gate_status("faults")
    raise GateBlocked(
        f"qualify {phase} blocked: faults gate is {status}; "
        "run `python -m rimplayer qualify faults` until E2E_PASS"
    )


def dlc_passed(run: QualificationRun) -> bool:
    status = run.gate_status("dlc")
    return status in {
        EvidenceLevel.OFFLINE_PASS.value,
        EvidenceLevel.LIVE_OBSERVED.value,
        EvidenceLevel.LIVE_EXERCISED.value,
        EvidenceLevel.E2E_PASS.value,
    }


def require_dlc_pass(run: QualificationRun, phase: str) -> None:
    require_faults_pass(run, phase)
    if phase not in REQUIRES_DLC:
        return
    if dlc_passed(run):
        return
    status = run.gate_status("dlc")
    raise GateBlocked(
        f"qualify {phase} blocked: dlc gate is {status}; "
        "run `python -m rimplayer qualify dlc` until OFFLINE_PASS"
    )


def refuse_live_phase(phase: str, run: QualificationRun | None) -> str:
    """Message for registered-but-not-executed live phases on this landing."""
    if run is None:
        return f"qualify {phase}: no qualification run found; run offline first"
    try:
        if phase in REQUIRES_DLC:
            require_dlc_pass(run, phase)
        elif phase in REQUIRES_FAULTS:
            require_faults_pass(run, phase)
        elif phase in REQUIRES_DASHBOARD:
            require_dashboard_pass(run, phase)
        elif phase in REQUIRES_HIERARCHY:
            require_hierarchy_pass(run, phase)
        elif phase in REQUIRES_COMBAT:
            require_combat_pass(run, phase)
        elif phase in REQUIRES_ACTIONS:
            require_actions_pass(run, phase)
        elif phase in REQUIRES_DIALOGS:
            require_dialogs_pass(run, phase)
        elif phase in REQUIRES_LIFECYCLE:
            require_lifecycle_pass(run, phase)
        elif phase in REQUIRES_CLOUD:
            require_cloud_pass(run, phase)
        else:
            require_offline_pass(run, phase)
    except GateBlocked as exc:
        return str(exc)
    if phase == "cloud":
        return (
            f"qualify cloud: offline PASS recorded for run {run.run_id}, "
            f"but cloud handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "lifecycle":
        return (
            f"qualify lifecycle: cloud PASS recorded for run {run.run_id}, "
            f"but lifecycle handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "dialogs":
        return (
            f"qualify dialogs: lifecycle PASS recorded for run {run.run_id}, "
            f"but dialogs handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "actions":
        return (
            f"qualify actions: dialogs PASS recorded for run {run.run_id}, "
            f"but actions handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "combat":
        return (
            f"qualify combat: actions PASS recorded for run {run.run_id}, "
            f"but combat handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "hierarchy":
        return (
            f"qualify hierarchy: combat PASS recorded for run {run.run_id}, "
            f"but hierarchy handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "dashboard":
        return (
            f"qualify dashboard: hierarchy PASS recorded for run {run.run_id}, "
            f"but dashboard handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "faults":
        return (
            f"qualify faults: dashboard PASS recorded for run {run.run_id}, "
            f"but faults handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "dlc":
        return (
            f"qualify dlc: faults PASS recorded for run {run.run_id}, "
            f"but dlc handler was not invoked (status={run.gate_status(phase)})."
        )
    if phase == "five-day":
        return (
            f"qualify five-day: dlc PASS recorded for run {run.run_id}, "
            f"but five-day handler was not invoked (status={run.gate_status(phase)})."
        )
    return (
        f"qualify {phase}: prior gates PASS for run {run.run_id}, "
        f"but live phase `{phase}` is not enabled on this landing "
        f"(status={run.gate_status(phase)}). Do not start Gate 9B."
    )


def mark_not_run_phases(run: QualificationRun) -> None:
    for name, status in list(run.gates.items()):
        if name == "offline":
            continue
        if status == EvidenceLevel.NOT_RUN.value:
            run.phase_dir(
                {
                    "cloud": "02_cloud",
                    "lifecycle": "03_lifecycle",
                    "dialogs": "07_dialogs",
                    "actions": "05_actions",
                    "combat": "09_combat",
                    "hierarchy": "20_integrated",
                    "dashboard": "18_dashboard",
                    "faults": "19_fault_injection",
                    "dlc": "17_dlc",
                    "five-day": "21_qualification",
                }.get(name, "21_qualification")
            )
