"""RP2-005: bounded lifecycle terminal -> one structured closeout JSON, exit 2, no crash wording."""

from __future__ import annotations

import inspect
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from rimplayer import cli
from rimplayer.classify import DiagnosticSignals, classify_run
from rimplayer.lifecycle import (
    BLOCKING_DIALOG_WAIT,
    ENGINEERING_SIMULATION_STALLED,
    GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
    INCIDENT_BLOCKING_DIALOG,
    START_WAIT_PLAYABLE,
    SimulationStalledError,
)
from rimplayer.models import EngineeringFailure, RunStatus
from rimplayer.state import ColonyState, compute_derived
from rimplayer.terminal import (
    CLOSEOUT_SCHEMA,
    build_stall_closeout,
    lifecycle_incident_id,
    write_stall_closeout,
)

REQUIRED = {"run_outcome", "subreason", "deadline_stage", "incident_id", "run_id", "exit_code"}


def _stall() -> SimulationStalledError:
    return SimulationStalledError(
        ENGINEERING_SIMULATION_STALLED,
        subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
        deadline_stage=START_WAIT_PLAYABLE,
    )


def test_stall_closeout_has_required_fields() -> None:
    payload = build_stall_closeout(
        _stall(), run_id="run-1", incident_id="stall_1_abc", telemetry={"tick_after": 5, "x": 1}
    )
    assert REQUIRED <= payload.keys()
    assert payload["schema"] == CLOSEOUT_SCHEMA
    assert payload["run_outcome"] == EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value
    assert payload["subreason"] == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert payload["deadline_stage"] == START_WAIT_PLAYABLE
    assert payload["incident_id"] == "stall_1_abc"
    assert payload["run_id"] == "run-1"
    assert payload["exit_code"] == 2
    assert payload["telemetry"] == {"tick_after": 5}
    assert "crash" not in json.dumps(payload).lower()


def test_blocking_dialog_terminal_maps_to_unhandled_dialog() -> None:
    exc = SimulationStalledError(
        subreason=GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
        deadline_stage=BLOCKING_DIALOG_WAIT,
        incident_class=INCIDENT_BLOCKING_DIALOG,
    )
    payload = build_stall_closeout(exc, run_id="r", incident_id=None)
    assert payload["run_outcome"] == EngineeringFailure.UNHANDLED_DIALOG.value
    assert payload["incident_class"] == INCIDENT_BLOCKING_DIALOG
    assert payload["deadline_stage"] == BLOCKING_DIALOG_WAIT


def test_incident_id_from_recorder(tmp_path: Path) -> None:
    active = SimpleNamespace(incident_id="stall_9_live")
    assert lifecycle_incident_id(SimpleNamespace(stall_recorder=SimpleNamespace(active=active))) == (
        "stall_9_live"
    )
    finished = SimpleNamespace(active=None, last_incident_dir=tmp_path / "stall_7_done")
    assert lifecycle_incident_id(SimpleNamespace(stall_recorder=finished)) == "stall_7_done"
    assert lifecycle_incident_id(SimpleNamespace(stall_recorder=None)) is None


def test_cli_stall_terminal_writes_one_closeout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    settings = SimpleNamespace(artifacts_dir=tmp_path)
    lifecycle = SimpleNamespace(
        stall_recorder=SimpleNamespace(active=SimpleNamespace(incident_id="stall_3_x")),
        last_recovery_telemetry={"recovery_level": "engineering"},
    )
    with caplog.at_level(logging.DEBUG):
        code = cli._stall_terminal(
            settings,  # type: ignore[arg-type]
            _stall(),
            run_id="run-42",
            lifecycle=lifecycle,
        )
    assert code == 2
    files = list((tmp_path / "run_closeout").glob("*_ENGINEERING_CLOSEOUT.json"))
    assert len(files) == 1
    written = json.loads(files[0].read_text(encoding="utf-8"))
    assert written["run_id"] == "run-42"
    assert written["incident_id"] == "stall_3_x"
    assert written["exit_code"] == 2
    printed = json.loads(capsys.readouterr().out)
    assert printed["closeout_path"] == str(files[0])
    assert "controller crash" not in caplog.text.lower()


def test_cmd_run_catches_stall_before_generic_crash() -> None:
    src = inspect.getsource(cli.cmd_run)
    assert src.index("except SimulationStalledError") < src.index("except Exception")


def test_write_closeout_creates_single_file(tmp_path: Path) -> None:
    payload = build_stall_closeout(_stall(), run_id=None, incident_id=None)
    path = write_stall_closeout(tmp_path, payload)
    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["exit_code"] == 2


def test_classify_simulation_stalled_is_ended_engineering() -> None:
    state = ColonyState(day=2, pawns=[{"id": 1}])
    state.derived = compute_derived(state)
    result = classify_run(state, signals=DiagnosticSignals(simulation_stalled=True))
    assert result.ended is True
    assert result.status == RunStatus.ENGINEERING
    assert result.failure == EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value
    both = classify_run(
        state, signals=DiagnosticSignals(simulation_stalled=True, unhandled_dialog=True)
    )
    assert both.failure == EngineeringFailure.UNHANDLED_DIALOG.value
