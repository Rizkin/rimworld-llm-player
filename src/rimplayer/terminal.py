"""Structured engineering terminal closeout for bounded lifecycle terminals (RP2-005).

Pure payload building + one JSON write. Never calls RIMAPI.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.lifecycle import INCIDENT_BLOCKING_DIALOG, SimulationStalledError
from rimplayer.models import EngineeringFailure

CLOSEOUT_SCHEMA = "rimplayer.engineering_closeout.v1"
ENGINEERING_EXIT_CODE = 2

_TELEMETRY_KEYS = (
    "recovery_level",
    "tick_before",
    "tick_after",
    "deadline_slip_ms",
    "restart_attempted",
    "save_loaded",
    "pause_owner",
    "blocking_dialog_types",
)


def stall_run_outcome(exc: SimulationStalledError) -> str:
    if getattr(exc, "incident_class", None) == INCIDENT_BLOCKING_DIALOG:
        return EngineeringFailure.UNHANDLED_DIALOG.value
    return EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value


def lifecycle_incident_id(lifecycle: object) -> str | None:
    recorder = getattr(lifecycle, "stall_recorder", None)
    if recorder is None:
        return None
    active = getattr(recorder, "active", None)
    if active is not None and getattr(active, "incident_id", None):
        return str(active.incident_id)
    last_dir = getattr(recorder, "last_incident_dir", None)
    return last_dir.name if isinstance(last_dir, Path) else None


def build_stall_closeout(
    exc: SimulationStalledError,
    *,
    run_id: str | None,
    incident_id: str | None,
    telemetry: dict[str, object] | None = None,
) -> dict[str, Any]:
    tele = telemetry or {}
    return {
        "schema": CLOSEOUT_SCHEMA,
        "created_utc": datetime.now(UTC).isoformat(),
        "run_outcome": stall_run_outcome(exc),
        "reason": str(exc) or EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value,
        "subreason": getattr(exc, "subreason", None),
        "deadline_stage": getattr(exc, "deadline_stage", None),
        "incident_class": getattr(exc, "incident_class", None),
        "incident_id": incident_id,
        "run_id": run_id,
        "exit_code": ENGINEERING_EXIT_CODE,
        "telemetry": {key: tele.get(key) for key in _TELEMETRY_KEYS if key in tele},
    }


def write_stall_closeout(artifacts_dir: Path, payload: dict[str, Any]) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    name = f"{payload.get('run_id') or 'run'}_{stamp}_ENGINEERING_CLOSEOUT.json"
    path = Path(artifacts_dir) / "run_closeout" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path
