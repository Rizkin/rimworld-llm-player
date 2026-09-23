"""Timestamped diagnostic run directories, state, and FAILURES writers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.diagnostic.stages import PHASE_DIRS, STAGE_NAMES, STAGE_SPECS

STATE_NAME = "diagnostic_state.json"
LATEST_POINTER = "LATEST"


@dataclass
class FailureRecord:
    failure_id: str
    run: str
    feature: str
    expected: str
    actual: str
    classification: str
    artifact: str
    subsystem: str = ""
    files_changed: str = ""
    test_added: str = ""
    fix: str = ""
    retest_artifact: str = ""
    status: str = "OPEN"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.failure_id,
            "run": self.run,
            "feature": self.feature,
            "expected": self.expected,
            "actual": self.actual,
            "classification": self.classification,
            "artifact": self.artifact,
            "subsystem": self.subsystem,
            "files_changed": self.files_changed,
            "test_added": self.test_added,
            "fix": self.fix,
            "retest_artifact": self.retest_artifact,
            "status": self.status,
        }


@dataclass
class DiagnosticRun:
    root: Path
    run_id: str
    created_at: str
    stages: dict[str, str] = field(default_factory=dict)
    preflight_done: bool = False
    reconciliation_done: bool = False
    offline_ok: bool | None = None
    live_blocked: bool = False
    stopped: bool = False
    stop_reason: str = ""
    failures: list[FailureRecord] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return self.root

    def phase_dir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def stage_dir(self, stage: str) -> Path | None:
        for name, folder in STAGE_SPECS:
            if name == stage:
                if folder is None:
                    return self.root
                return self.phase_dir(folder)
        return None

    def write_json(self, relative: str, payload: dict[str, Any] | list[Any]) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    def write_text(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def set_stage(self, name: str, status: str) -> None:
        self.stages[name] = status
        self.persist_state()

    def stage_status(self, name: str) -> str:
        return self.stages.get(name, "NOT_RUN")

    def next_failure_id(self) -> str:
        return f"D-20260923-{len(self.failures) + 1:03d}"

    def add_failure(
        self,
        *,
        feature: str,
        expected: str,
        actual: str,
        classification: str,
        artifact: str,
        subsystem: str = "",
    ) -> FailureRecord:
        record = FailureRecord(
            failure_id=self.next_failure_id(),
            run=self.run_id,
            feature=feature,
            expected=expected,
            actual=actual,
            classification=classification,
            artifact=artifact,
            subsystem=subsystem,
        )
        self.failures.append(record)
        self._write_failures()
        self.persist_state()
        return record

    def persist_state(self) -> None:
        payload = {
            "run_id": self.run_id,
            "created_at": self.created_at,
            "run_path": str(self.root.resolve()),
            "preflight_done": self.preflight_done,
            "reconciliation_done": self.reconciliation_done,
            "offline_ok": self.offline_ok,
            "live_blocked": self.live_blocked,
            "stopped": self.stopped,
            "stop_reason": self.stop_reason,
            "stages": self.stages,
            "counts": self.counts,
            "failure_ids": [item.failure_id for item in self.failures],
        }
        self.write_json(STATE_NAME, payload)

    def _write_failures(self) -> None:
        lines = ["# FAILURES", ""]
        if not self.failures:
            lines.append("None.")
            lines.append("")
        else:
            for item in self.failures:
                lines.extend(
                    [
                        f"## {item.failure_id}",
                        f"- run: `{item.run}`",
                        f"- feature: `{item.feature}`",
                        f"- subsystem: `{item.subsystem or 'n/a'}`",
                        f"- expected: {item.expected}",
                        f"- actual: {item.actual}",
                        f"- classification: `{item.classification}`",
                        f"- artifact: `{item.artifact}`",
                        f"- files_changed: `{item.files_changed or ''}`",
                        f"- test_added: `{item.test_added or ''}`",
                        f"- fix: `{item.fix or ''}`",
                        f"- retest_artifact: `{item.retest_artifact or ''}`",
                        f"- status: `{item.status}`",
                        "",
                    ]
                )
        self.write_text("FAILURES.md", "\n".join(lines))
        self.write_json("FAILURES.json", [item.to_dict() for item in self.failures])


def diagnostic_root(artifacts_dir: Path) -> Path:
    return artifacts_dir / "diagnostic"


def write_latest_pointer(artifacts_dir: Path, run: DiagnosticRun) -> Path:
    base = diagnostic_root(artifacts_dir)
    base.mkdir(parents=True, exist_ok=True)
    pointer = base / LATEST_POINTER
    pointer.write_text(str(run.root.resolve()) + "\n", encoding="utf-8")
    # Also store a small JSON sibling for agents that prefer structured paths.
    (base / "LATEST.json").write_text(
        json.dumps(
            {
                "run_id": run.run_id,
                "path": str(run.root.resolve()),
                "updated_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return pointer


def read_latest_pointer(artifacts_dir: Path) -> Path | None:
    pointer = diagnostic_root(artifacts_dir) / LATEST_POINTER
    if not pointer.is_file():
        return None
    text = pointer.read_text(encoding="utf-8").strip()
    if not text:
        return None
    path = Path(text)
    return path if path.is_dir() else None


def create_run(artifacts_dir: Path) -> DiagnosticRun:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root = diagnostic_root(artifacts_dir) / stamp
    if root.exists():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        root = diagnostic_root(artifacts_dir) / stamp
    root.mkdir(parents=True, exist_ok=False)
    for name in PHASE_DIRS:
        phase = root / name
        phase.mkdir(parents=True, exist_ok=True)
        (phase / "NOT_RUN.json").write_text(
            json.dumps({"status": "NOT_RUN", "phase": name}, indent=2),
            encoding="utf-8",
        )
    run = DiagnosticRun(root=root, run_id=stamp, created_at=datetime.now(UTC).isoformat())
    for stage_name, _folder in STAGE_SPECS:
        run.stages[stage_name] = "NOT_RUN"
    # readiness stub at root
    run.write_json(
        "GATE9B_READINESS.json",
        {
            "status": "NOT_RUN",
            "ready_for_gate_9b": False,
            "note": "New diagnostic run; historical qualification READY remains immutable.",
        },
    )
    run.write_text("FINAL_REPORT.md", "# FINAL_REPORT\n\nNOT_RUN — campaign in progress.\n")
    run._write_failures()
    run.persist_state()
    write_latest_pointer(artifacts_dir, run)
    return run


def load_run(path: Path) -> DiagnosticRun:
    state_path = path / STATE_NAME
    if not state_path.is_file():
        raise FileNotFoundError(f"missing {STATE_NAME} under {path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    failures_path = path / "FAILURES.json"
    failures_raw = json.loads(failures_path.read_text(encoding="utf-8")) if failures_path.is_file() else []
    failures = [
        FailureRecord(
            failure_id=str(item["id"]),
            run=str(item["run"]),
            feature=str(item["feature"]),
            expected=str(item["expected"]),
            actual=str(item["actual"]),
            classification=str(item["classification"]),
            artifact=str(item["artifact"]),
            subsystem=str(item.get("subsystem") or ""),
            files_changed=str(item.get("files_changed") or ""),
            test_added=str(item.get("test_added") or ""),
            fix=str(item.get("fix") or ""),
            retest_artifact=str(item.get("retest_artifact") or ""),
            status=str(item.get("status") or "OPEN"),
        )
        for item in failures_raw
    ]
    stages = dict(state.get("stages") or {})
    for name in STAGE_NAMES:
        stages.setdefault(name, "NOT_RUN")
    return DiagnosticRun(
        root=path,
        run_id=str(state["run_id"]),
        created_at=str(state["created_at"]),
        stages=stages,
        preflight_done=bool(state.get("preflight_done", False)),
        reconciliation_done=bool(state.get("reconciliation_done", False)),
        offline_ok=state.get("offline_ok"),
        live_blocked=bool(state.get("live_blocked", False)),
        stopped=bool(state.get("stopped", False)),
        stop_reason=str(state.get("stop_reason") or ""),
        failures=failures,
        counts=dict(state.get("counts") or {}),
    )


def latest_incomplete_run(artifacts_dir: Path) -> DiagnosticRun | None:
    pointed = read_latest_pointer(artifacts_dir)
    if pointed is not None and (pointed / STATE_NAME).is_file():
        run = load_run(pointed)
        # Offline RED sets stopped=True; still resume that campaign until offline is green.
        if not run.stopped or run.offline_ok is False:
            return run
    base = diagnostic_root(artifacts_dir)
    if not base.is_dir():
        return None
    candidates = sorted(
        [path for path in base.iterdir() if path.is_dir() and (path / STATE_NAME).is_file()],
        reverse=True,
    )
    for path in candidates:
        run = load_run(path)
        if not run.stopped or run.offline_ok is False:
            return run
    return None


def resolve_run(artifacts_dir: Path, *, resume: bool) -> DiagnosticRun:
    if resume:
        existing = latest_incomplete_run(artifacts_dir)
        if existing is not None:
            write_latest_pointer(artifacts_dir, existing)
            return existing
    run = create_run(artifacts_dir)
    return run
