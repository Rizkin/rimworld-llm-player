"""Harness tests for the diagnostic campaign (no RimWorld, no network)."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.config import Settings
from rimplayer.diagnostic.reconcile import write_status_reconciliation
from rimplayer.diagnostic.run import create_run, load_run, read_latest_pointer, resolve_run
from rimplayer.diagnostic.stages import PHASE_DIRS, STAGE_NAMES


def test_create_run_writes_phase_stubs_and_latest(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    run = create_run(settings.artifacts_dir)
    assert run.root.is_dir()
    assert (run.root / "diagnostic_state.json").is_file()
    assert (run.root / "FAILURES.md").is_file()
    assert (run.root / "GATE9B_READINESS.json").is_file()
    for name in PHASE_DIRS:
        assert (run.root / name / "NOT_RUN.json").is_file()
    for stage in STAGE_NAMES:
        assert run.stage_status(stage) == "NOT_RUN"
    pointed = read_latest_pointer(settings.artifacts_dir)
    assert pointed == run.root.resolve()


def test_second_run_does_not_overwrite_first(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    first = create_run(settings.artifacts_dir)
    second = create_run(settings.artifacts_dir)
    assert first.root != second.root
    assert (first.root / "diagnostic_state.json").is_file()
    assert (second.root / "diagnostic_state.json").is_file()
    assert read_latest_pointer(settings.artifacts_dir) == second.root.resolve()


def test_resolve_resume_loads_latest_incomplete(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    created = create_run(settings.artifacts_dir)
    loaded = resolve_run(settings.artifacts_dir, resume=True)
    assert loaded.run_id == created.run_id
    assert loaded.root == created.root
    again = load_run(created.root)
    assert again.run_id == created.run_id


def test_status_reconciliation_marks_ui_reopened(tmp_path: Path, monkeypatch: object) -> None:
    del monkeypatch
    settings = Settings(artifacts_dir=tmp_path)
    run = create_run(settings.artifacts_dir)
    # Point reconcile at a fake repo root that has IMPLEMENTATION_STATUS-like claims.
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "IMPLEMENTATION_STATUS.md").write_text(
        "current_gate: QUALIFICATION_CAMPAIGN\nstatus: PENDING_01_02_PASS\n",
        encoding="utf-8",
    )
    qual = repo / "artifacts" / "qualification" / "20260922T220709Z"
    qual.mkdir(parents=True)
    (qual / "manifest.json").write_text(
        json.dumps({"run_id": "20260922T220709Z", "gates": {"dashboard": "E2E_PASS"}}),
        encoding="utf-8",
    )
    path = write_status_reconciliation(run, repo_root=repo)
    text = path.read_text(encoding="utf-8")
    assert "HISTORICAL_PASS_REGRESSION_REOPENED" in text
    assert "dashboard_ui" in text
    assert run.reconciliation_done is True
