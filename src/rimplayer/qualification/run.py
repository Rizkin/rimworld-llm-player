"""Timestamped qualification run directories, matrix, failures, and report writers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.qualification.levels import PHASE_DIRS, EvidenceLevel

ROOT_MATRIX_NAME = "QUALIFICATION_MATRIX.md"


@dataclass
class MatrixRow:
    feature: str
    implemented: bool
    offline: str = EvidenceLevel.NOT_RUN.value
    live_observed: str = EvidenceLevel.NOT_RUN.value
    live_exercised: str = EvidenceLevel.NOT_RUN.value
    e2e: str = EvidenceLevel.NOT_RUN.value
    artifact: str = ""
    run_id: str = ""
    result: str = EvidenceLevel.NOT_RUN.value
    known_limitation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature": self.feature,
            "implemented": self.implemented,
            "offline": self.offline,
            "live_observed": self.live_observed,
            "live_exercised": self.live_exercised,
            "e2e": self.e2e,
            "artifact": self.artifact,
            "run_id": self.run_id,
            "result": self.result,
            "known_limitation": self.known_limitation,
        }


@dataclass
class FailureRecord:
    failure_id: str
    run: str
    tick: int | None
    feature: str
    expected: str
    actual: str
    classification: str
    artifact: str
    fixed: bool = False
    retest_artifact: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.failure_id,
            "run": self.run,
            "tick": self.tick,
            "feature": self.feature,
            "expected": self.expected,
            "actual": self.actual,
            "classification": self.classification,
            "artifact": self.artifact,
            "fixed": self.fixed,
            "retest_artifact": self.retest_artifact,
        }


@dataclass
class QualificationRun:
    root: Path
    run_id: str
    created_at: str
    gates: dict[str, str] = field(default_factory=dict)
    rows: list[MatrixRow] = field(default_factory=list)
    failures: list[FailureRecord] = field(default_factory=list)
    ready_for_gate_9b: bool = False
    stopped: bool = False
    stop_reason: str = ""

    @property
    def path(self) -> Path:
        return self.root

    def phase_dir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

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

    def set_gate(self, name: str, status: str) -> None:
        self.gates[name] = status
        self._persist_manifest()

    def gate_status(self, name: str) -> str:
        return self.gates.get(name, EvidenceLevel.NOT_RUN.value)

    def offline_passed(self) -> bool:
        return self.gates.get("offline") == EvidenceLevel.OFFLINE_PASS.value

    def next_failure_id(self) -> str:
        return f"Q-{len(self.failures) + 1:03d}"

    def add_failure(
        self,
        *,
        feature: str,
        expected: str,
        actual: str,
        classification: str,
        artifact: str,
        tick: int | None = None,
    ) -> FailureRecord:
        record = FailureRecord(
            failure_id=self.next_failure_id(),
            run=self.run_id,
            tick=tick,
            feature=feature,
            expected=expected,
            actual=actual,
            classification=classification,
            artifact=artifact,
        )
        self.failures.append(record)
        self._write_failures()
        return record

    def upsert_row(self, row: MatrixRow) -> None:
        for index, existing in enumerate(self.rows):
            if existing.feature == row.feature:
                self.rows[index] = row
                self._write_matrix()
                return
        self.rows.append(row)
        self._write_matrix()

    def _persist_manifest(self) -> None:
        self.write_json(
            "manifest.json",
            {
                "run_id": self.run_id,
                "created_at": self.created_at,
                "gates": self.gates,
                "ready_for_gate_9b": self.ready_for_gate_9b,
                "stopped": self.stopped,
                "stop_reason": self.stop_reason,
            },
        )

    def _write_matrix(self) -> None:
        self.write_json("MATRIX.json", {"run_id": self.run_id, "rows": [row.to_dict() for row in self.rows]})

    def _write_failures(self) -> None:
        lines = ["# FAILURES", ""]
        for item in self.failures:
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
        self.write_text("FAILURES.md", "\n".join(lines) if self.failures else "# FAILURES\n\nNone.\n")
        self.write_json("FAILURES.json", [item.to_dict() for item in self.failures])

    def write_report(self, *, executive_summary: str, next_command: str | None) -> Path:
        lines = [
            "# Qualification REPORT",
            "",
            "## EXECUTIVE SUMMARY",
            "",
            executive_summary,
            "",
            f"- run_id: `{self.run_id}`",
            f"- created_at: `{self.created_at}`",
            f"- READY_FOR_GATE_9B: `{str(self.ready_for_gate_9b).lower()}`",
            f"- stopped: `{self.stopped}`",
            f"- stop_reason: `{self.stop_reason or 'none'}`",
            "",
            "## GATES",
            "",
        ]
        for name, status in self.gates.items():
            lines.append(f"- `{name}`: `{status}`")
        lines.extend(["", "## LIVE FEATURE MATRIX", ""])
        for row in self.rows:
            lines.append(
                f"- `{row.feature}`: result=`{row.result}` offline=`{row.offline}` "
                f"e2e=`{row.e2e}` limitation=`{row.known_limitation or 'none'}`"
            )
        lines.extend(["", "## FAILURES FOUND", ""])
        if not self.failures:
            lines.append("None.")
        else:
            for item in self.failures:
                lines.append(f"- `{item.failure_id}` `{item.feature}`: {item.actual}")
        lines.extend(
            [
                "",
                "## NEXT",
                "",
                next_command or "Fix recorded failures, then `python -m rimplayer qualify offline --resume`.",
                "",
            ]
        )
        path = self.write_text("REPORT.md", "\n".join(lines))
        self._persist_manifest()
        self._write_matrix()
        self._write_failures()
        return path


def create_run(artifacts_dir: Path) -> QualificationRun:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root = artifacts_dir / "qualification" / stamp
    if root.exists():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        root = artifacts_dir / "qualification" / stamp
    root.mkdir(parents=True, exist_ok=False)
    for name in PHASE_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "NOT_RUN.json").write_text(
            json.dumps({"status": EvidenceLevel.NOT_RUN.value}, indent=2),
            encoding="utf-8",
        )
    run = QualificationRun(root=root, run_id=stamp, created_at=datetime.now(UTC).isoformat())
    for gate in (
        "offline",
        "environment",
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
    ):
        run.gates[gate] = EvidenceLevel.NOT_RUN.value
    run._persist_manifest()
    run._write_matrix()
    run._write_failures()
    return run


def load_run(path: Path) -> QualificationRun:
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    matrix = json.loads((path / "MATRIX.json").read_text(encoding="utf-8")) if (path / "MATRIX.json").is_file() else {}
    failures_path = path / "FAILURES.json"
    failures_raw = json.loads(failures_path.read_text(encoding="utf-8")) if failures_path.is_file() else []
    rows = [MatrixRow(**row) for row in matrix.get("rows", [])]
    failures = [
        FailureRecord(
            failure_id=str(item["id"]),
            run=str(item["run"]),
            tick=item.get("tick"),
            feature=str(item["feature"]),
            expected=str(item["expected"]),
            actual=str(item["actual"]),
            classification=str(item["classification"]),
            artifact=str(item["artifact"]),
            fixed=bool(item.get("fixed", False)),
            retest_artifact=str(item.get("retest_artifact") or ""),
        )
        for item in failures_raw
    ]
    return QualificationRun(
        root=path,
        run_id=str(manifest["run_id"]),
        created_at=str(manifest["created_at"]),
        gates=dict(manifest.get("gates") or {}),
        rows=rows,
        failures=failures,
        ready_for_gate_9b=bool(manifest.get("ready_for_gate_9b", False)),
        stopped=bool(manifest.get("stopped", False)),
        stop_reason=str(manifest.get("stop_reason") or ""),
    )


def latest_incomplete_run(artifacts_dir: Path) -> QualificationRun | None:
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if not run.offline_passed() or any(
            status in {EvidenceLevel.NOT_RUN.value, EvidenceLevel.FAIL.value} for status in run.gates.values()
        ):
            return run
    return None


def latest_offline_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped qualification run whose offline gate is OFFLINE_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if run.offline_passed():
            return run
    return None


def latest_cloud_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline OFFLINE_PASS and cloud LIVE_EXERCISED."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
        ):
            return run
    return None


def latest_lifecycle_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline, cloud, and lifecycle LIVE_EXERCISED."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
        ):
            return run
    return None


def latest_dialogs_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline, cloud, lifecycle, and dialogs E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_actions_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline→dialogs plus actions E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_combat_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline→actions plus combat E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_hierarchy_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline→combat plus hierarchy E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_dashboard_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline→hierarchy plus dashboard E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("dashboard") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_faults_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with offline→dashboard plus faults E2E_PASS."""
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("dashboard") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("faults") == EvidenceLevel.E2E_PASS.value
        ):
            return run
    return None


def latest_dlc_passed_run(artifacts_dir: Path) -> QualificationRun | None:
    """Newest non-stopped run with faults PASS plus dlc OFFLINE_PASS+."""
    accepted = {
        EvidenceLevel.OFFLINE_PASS.value,
        EvidenceLevel.LIVE_OBSERVED.value,
        EvidenceLevel.LIVE_EXERCISED.value,
        EvidenceLevel.E2E_PASS.value,
    }
    base = artifacts_dir / "qualification"
    if not base.is_dir():
        return None
    candidates = sorted([path for path in base.iterdir() if path.is_dir()], reverse=True)
    for path in candidates:
        if not (path / "manifest.json").is_file():
            continue
        run = load_run(path)
        if run.stopped:
            continue
        if (
            run.offline_passed()
            and run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
            and run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("dashboard") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("faults") == EvidenceLevel.E2E_PASS.value
            and run.gate_status("dlc") in accepted
        ):
            return run
    return None


def update_root_matrix(repo_root: Path, run: QualificationRun) -> Path | None:
    """Update repo QUALIFICATION_MATRIX.md only for in-tree artifact runs."""
    try:
        run.root.resolve().relative_to((repo_root / "artifacts" / "qualification").resolve())
    except ValueError:
        return None
    path = repo_root / ROOT_MATRIX_NAME
    header = (
        "# QUALIFICATION_MATRIX\n\n"
        "Authoritative pre-Gate-9B evidence summary. Timestamped runs under "
        "`artifacts/qualification/<timestamp>/` are never overwritten.\n\n"
    )
    section = [
        f"## Run `{run.run_id}`",
        "",
        f"- READY_FOR_GATE_9B: `{str(run.ready_for_gate_9b).lower()}`",
        f"- artifact: `{run.root.as_posix()}`",
        "",
        "| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in run.rows:
        section.append(
            f"| {row.feature} | {row.implemented} | {row.offline} | {row.live_observed} | "
            f"{row.live_exercised} | {row.e2e} | {row.result} | {row.known_limitation or ''} |"
        )
    section.append("")
    body = "\n".join(section)
    if path.is_file():
        existing = path.read_text(encoding="utf-8")
        if f"## Run `{run.run_id}`" in existing:
            # Replace only this run's section.
            start = existing.index(f"## Run `{run.run_id}`")
            rest = existing[start + 1 :]
            next_header = rest.find("\n## Run `")
            if next_header >= 0:
                end = start + 1 + next_header
                path.write_text(existing[:start] + body + existing[end:], encoding="utf-8")
            else:
                path.write_text(existing[:start] + body, encoding="utf-8")
        else:
            path.write_text(existing.rstrip() + "\n\n" + body, encoding="utf-8")
    else:
        path.write_text(header + body, encoding="utf-8")
    return path
