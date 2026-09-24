"""CLI handlers for `python -m rimplayer diagnose …`."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.config import Settings
from rimplayer.diagnostic.bundle import format_bundle_summary, write_debug_bundle
from rimplayer.diagnostic.offline import run_repo_offline
from rimplayer.diagnostic.preflight import run_preflight
from rimplayer.diagnostic.reconcile import write_status_reconciliation
from rimplayer.diagnostic.run import DiagnosticRun, resolve_run, write_latest_pointer
from rimplayer.diagnostic.stages import LIVE_STAGES, STAGE_NAMES, STAGE_SPECS
from rimplayer.logging import get_logger

log = get_logger(__name__)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _artifacts_dir(settings: Settings) -> Path:
    artifacts_dir = settings.artifacts_dir
    if not artifacts_dir.is_absolute():
        return (_repo_root() / artifacts_dir).resolve()
    return artifacts_dir.resolve()


def _ensure_preflight_and_reconcile(run: DiagnosticRun, settings: Settings) -> None:
    repo_root = _repo_root()
    if not run.preflight_done:
        log.info("diagnostic preflight run_id=%s path=%s", run.run_id, run.root)
        run_preflight(run, settings=settings, repo_root=repo_root)
    if not run.reconciliation_done:
        write_status_reconciliation(run, repo_root=repo_root)
    write_latest_pointer(_artifacts_dir(settings), run)


def _write_stub(run: DiagnosticRun, stage: str, *, reason: str) -> None:
    folder: str | None = None
    for name, mapped in STAGE_SPECS:
        if name == stage:
            folder = mapped
            break
    payload = {
        "status": "NOT_RUN",
        "stage": stage,
        "reason": reason,
        "run_id": run.run_id,
    }
    if folder is None:
        run.write_json("readiness_stub.json", payload)
    else:
        run.write_json(f"{folder}/stage_{stage}_NOT_RUN.json", payload)
    if run.stage_status(stage) == "NOT_RUN":
        run.set_stage(stage, "NOT_RUN")


def _run_repo(run: DiagnosticRun) -> int:
    if run.stage_status("repo") == "OFFLINE_PASS" and run.offline_ok:
        print(json.dumps({"stage": "repo", "status": "OFFLINE_PASS", "counts": run.counts}, indent=2))
        return 0
    result = run_repo_offline(run, repo_root=_repo_root())
    print(
        json.dumps(
            {
                "stage": "repo",
                "ok": result.get("ok"),
                "counts": result.get("counts"),
                "live_blocked": run.live_blocked,
                "path": str(run.root.resolve()),
            },
            indent=2,
        )
    )
    return 0 if result.get("ok") else 1


def _stub_remaining(run: DiagnosticRun, *, reason: str) -> None:
    for stage_name in STAGE_NAMES:
        if stage_name in {"repo", "bridge"}:
            continue
        if run.stage_status(stage_name) == "NOT_RUN":
            _write_stub(run, stage_name, reason=reason)


def _run_full(run: DiagnosticRun, settings: Settings) -> int:
    code = _run_repo(run)
    if code != 0:
        _stub_remaining(run, reason="NOT_RUN — offline failed; live campaign stopped")
        run.persist_state()
        write_latest_pointer(_artifacts_dir(settings), run)
        print(
            json.dumps(
                {
                    "ok": False,
                    "stop_reason": run.stop_reason,
                    "path": str(run.root.resolve()),
                    "counts": run.counts,
                },
                indent=2,
            )
        )
        return 1

    _stub_remaining(run, reason="NOT_RUN — awaiting sibling agent / later diagnose stage")
    run.persist_state()
    write_latest_pointer(_artifacts_dir(settings), run)
    print(
        json.dumps(
            {
                "ok": True,
                "offline_ok": run.offline_ok,
                "counts": run.counts,
                "path": str(run.root.resolve()),
                "stages": run.stages,
            },
            indent=2,
        )
    )
    return 0


def _run_bundle(run: DiagnosticRun, settings: Settings, *, probe_rimapi: bool = True) -> int:
    """ACTIVE_DIAGNOSTIC bounded debug bundle — offline-safe, never mutates RIMAPI."""
    payload = write_debug_bundle(run, settings, probe_rimapi=probe_rimapi)
    write_latest_pointer(_artifacts_dir(settings), run)
    print(format_bundle_summary(payload))
    print(
        json.dumps(
            {
                "stage": "bundle",
                "status": "PASS",
                "schema": payload.get("schema"),
                "path": str((run.root / "DEBUG_BUNDLE.json").resolve()),
                "run_id": payload.get("run_id"),
                "timeline_id": payload.get("timeline_id"),
                "game_tick": payload.get("game_tick"),
                "rimapi_status": (payload.get("rimapi") or {}).get("status"),
                "dashboard_health": (payload.get("dashboard") or {}).get("health"),
            },
            indent=2,
        )
    )
    return 0


def cmd_diagnose(
    settings: Settings,
    stage: str,
    *,
    resume: bool = False,
) -> int:
    """Run diagnose full or a single stage. Returns process exit code."""
    artifacts_dir = _artifacts_dir(settings)

    if stage == "full":
        run = resolve_run(artifacts_dir, resume=resume)
    elif stage == "bundle":
        # Fresh snapshot by default; --resume attaches to LATEST incomplete run.
        run = resolve_run(artifacts_dir, resume=resume)
        write_latest_pointer(artifacts_dir, run)
        print(json.dumps({"diagnostic_run": run.run_id, "path": str(run.root.resolve())}, indent=2))
        return _run_bundle(run, settings)
    else:
        # Stage subcommands attach to LATEST / incomplete run (create if none).
        run = resolve_run(artifacts_dir, resume=True)

    write_latest_pointer(artifacts_dir, run)
    _ensure_preflight_and_reconcile(run, settings)

    print(json.dumps({"diagnostic_run": run.run_id, "path": str(run.root.resolve())}, indent=2))

    if stage == "full":
        return _run_full(run, settings)

    if stage not in STAGE_NAMES:
        print(f"unknown diagnose stage: {stage}")
        return 2

    if stage in LIVE_STAGES and (run.live_blocked or run.offline_ok is False):
        _write_stub(
            run,
            stage,
            reason="live stage blocked because offline/repo failed or is not yet PASS",
        )
        print(f"stage {stage} blocked: offline failed or live_blocked")
        return 2

    if stage in {"repo", "bridge"}:
        # Bridge is produced by the offline repo suite.
        code = _run_repo(run)
        if stage == "bridge":
            status = run.stage_status("bridge")
            print(json.dumps({"stage": "bridge", "status": status}, indent=2))
            return 0 if status == "OFFLINE_PASS" else 1
        return code

    _write_stub(run, stage, reason="stub for sibling agent; not implemented in diag-harness/offline-now")
    print(json.dumps({"stage": stage, "status": "NOT_RUN"}, indent=2))
    return 0
