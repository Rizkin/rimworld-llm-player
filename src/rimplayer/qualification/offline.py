"""Phase 1 — full offline suite. Does not edit production code on failure."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from rimplayer.cloud.failures import classify_http_failure
from rimplayer.cloud.strict_schema import dump_provider_schema_report, validate_provider_schema
from rimplayer.grand_strategy.wire import grand_wire_provider_schema
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun


def _run_logged(command: list[str], *, cwd: Path, log_path: Path, timeout: int = 1800) -> dict[str, Any]:
    completed = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    log_path.write_text(
        f"$ {' '.join(command)}\nexit={completed.returncode}\n\n"
        f"--- stdout ---\n{completed.stdout}\n\n--- stderr ---\n{completed.stderr}\n",
        encoding="utf-8",
    )
    return {
        "command": command,
        "cwd": str(cwd),
        "exit_code": completed.returncode,
        "log": str(log_path.as_posix()),
        "ok": completed.returncode == 0,
    }


def _schema_audit(run: QualificationRun, repo_root: Path) -> dict[str, Any]:
    out = run.phase_dir("01_offline")
    grand = grand_wire_provider_schema()
    report = dump_provider_schema_report(
        internal_schema=__import__(
            "rimplayer.grand_strategy.models", fromlist=["GrandStrategyPlan"]
        ).GrandStrategyPlan.model_json_schema(),
        provider_schema=grand,
        out_dir=out / "schema",
    )
    (out / "grand_schema.json").write_text(json.dumps(grand, indent=2), encoding="utf-8")

    commander_schema: dict[str, Any] | None = None
    commander_ok = True
    commander_error: str | None = None
    try:
        from rimplayer.strategy.models import StrategicEpochPlan

        raw = StrategicEpochPlan.model_json_schema()
        from rimplayer.cloud.strict_schema import make_provider_strict_schema

        commander_schema = make_provider_strict_schema(raw)
        validate_provider_schema(commander_schema)
        (out / "commander_schema.json").write_text(json.dumps(commander_schema, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 — record for qualification
        commander_ok = False
        commander_error = str(exc)
        (out / "commander_schema.json").write_text(
            json.dumps({"ok": False, "error": commander_error}, indent=2),
            encoding="utf-8",
        )

    class _Bad(Exception):
        status_code = 400

    schema_class = classify_http_failure(
        _Bad("Error code: 400 - Invalid schema for response_format Missing 'protect_roles'")
    )
    audit = {
        "grand": report,
        "commander_ok": commander_ok,
        "commander_error": commander_error,
        "protect_roles_required": "protect_roles" in grand.get("required", []),
        "http_400_schema_class": schema_class,
        "http_400_not_rate_limit": schema_class == "SCHEMA_REJECTED",
        "ok": bool(report.get("ok"))
        and commander_ok
        and "protect_roles" in grand.get("required", [])
        and schema_class == "SCHEMA_REJECTED",
    }
    (out / "schema_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    del repo_root
    return audit


def _architecture_guard_summary(run: QualificationRun, repo_root: Path) -> dict[str, Any]:
    """Summarize existing import-guard tests; pytest remains the source of PASS/FAIL."""
    summary = {
        "guards": [
            "tests/unit/test_grand_strategy.py::test_grand_package_does_not_import_rimapi_or_intents",
            "tests/unit/test_blocking_dialogs.py::test_dialog_package_does_not_import_a_mutation_client",
            "tests/unit/test_controller_config.py::test_dashboard_package_does_not_import_mutation_writers",
            "tests/unit/test_architecture_guards.py::test_only_action_executor_owns_mutation_transport",
        ],
        "note": "Architecture guards are enforced inside pytest -q; this file records the expected set.",
        "repo_root": str(repo_root),
    }
    run.write_json("01_offline/architecture_guard.json", summary)
    return summary


def _bridge_build(run: QualificationRun, repo_root: Path) -> dict[str, Any]:
    csproj = repo_root / "mods" / "RimPlayerBridge" / "Source" / "RimPlayerBridge.csproj"
    log_path = run.phase_dir("01_offline") / "bridge_build.log"
    if not csproj.is_file():
        payload = {"ok": False, "status": EvidenceLevel.SKIPPED.value, "reason": "csproj missing"}
        run.write_json("01_offline/bridge_build.json", payload)
        return payload
    if shutil.which("dotnet") is None:
        payload = {"ok": False, "status": EvidenceLevel.SKIPPED.value, "reason": "dotnet not on PATH"}
        run.write_json("01_offline/bridge_build.json", payload)
        log_path.write_text("dotnet not on PATH\n", encoding="utf-8")
        return payload
    result = _run_logged(
        ["dotnet", "build", str(csproj), "-c", "Release"],
        cwd=csproj.parent,
        log_path=log_path,
        timeout=600,
    )
    result["status"] = EvidenceLevel.OFFLINE_PASS.value if result["ok"] else EvidenceLevel.FAIL.value
    run.write_json("01_offline/bridge_build.json", result)
    return result


def _npm_command(script: list[str]) -> list[str]:
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if npm is None:
        return []
    # Prefer .cmd on Windows; bare `npm` is often a shell stub CreateProcess cannot run.
    if sys.platform.startswith("win") and not npm.lower().endswith((".cmd", ".exe", ".bat")):
        candidate = Path(npm).with_suffix(".cmd")
        if candidate.is_file():
            npm = str(candidate)
        else:
            return []
    return [npm, *script]


def run_offline_suite(run: QualificationRun, *, repo_root: Path) -> dict[str, Any]:
    offline = run.phase_dir("01_offline")
    (offline / "NOT_RUN.json").unlink(missing_ok=True)
    results: dict[str, Any] = {"commands": []}

    steps: list[tuple[str, list[str], Path]] = [
        ("ruff", [sys.executable, "-m", "ruff", "check", "."], repo_root),
        ("mypy", [sys.executable, "-m", "mypy", "src/rimplayer"], repo_root),
        ("pytest", [sys.executable, "-m", "pytest", "-q"], repo_root),
    ]
    dashboard = repo_root / "dashboard"
    if (dashboard / "package.json").is_file():
        test_cmd = _npm_command(["test", "--", "--run"])
        build_cmd = _npm_command(["run", "build"])
        if test_cmd:
            steps.append(("npm_test", test_cmd, dashboard))
        else:
            results["commands"].append(
                {
                    "name": "npm_test",
                    "ok": False,
                    "status": EvidenceLevel.SKIPPED.value,
                    "reason": "npm not on PATH",
                }
            )
        if build_cmd:
            steps.append(("npm_build", build_cmd, dashboard))
        elif test_cmd:
            results["commands"].append(
                {
                    "name": "npm_build",
                    "ok": False,
                    "status": EvidenceLevel.SKIPPED.value,
                    "reason": "npm not on PATH",
                }
            )

    failed = False
    for name, command, cwd in steps:
        log_path = offline / f"{name}.log"
        try:
            outcome = _run_logged(command, cwd=cwd, log_path=log_path)
        except subprocess.TimeoutExpired as exc:
            outcome = {
                "command": command,
                "cwd": str(cwd),
                "exit_code": -1,
                "ok": False,
                "error": f"timeout: {exc}",
                "log": str(log_path.as_posix()),
            }
            log_path.write_text(f"TIMEOUT\n{exc}\n", encoding="utf-8")
        results["commands"].append({"name": name, **outcome})
        run.upsert_row(
            MatrixRow(
                feature=f"Offline:{name}",
                implemented=True,
                offline=EvidenceLevel.OFFLINE_PASS.value if outcome["ok"] else EvidenceLevel.FAIL.value,
                result=EvidenceLevel.OFFLINE_PASS.value if outcome["ok"] else EvidenceLevel.FAIL.value,
                artifact=f"01_offline/{name}.log",
                run_id=run.run_id,
            )
        )
        if not outcome["ok"]:
            failed = True
            run.add_failure(
                feature=f"offline.{name}",
                expected="exit 0",
                actual=f"exit {outcome.get('exit_code')}",
                classification="OFFLINE_SUITE",
                artifact=f"01_offline/{name}.log",
            )
            break

    _architecture_guard_summary(run, repo_root)
    schema = _schema_audit(run, repo_root)
    results["schema_audit"] = schema
    run.upsert_row(
        MatrixRow(
            feature="Provider schema + HTTP classification",
            implemented=True,
            offline=EvidenceLevel.OFFLINE_PASS.value if schema["ok"] else EvidenceLevel.FAIL.value,
            result=EvidenceLevel.OFFLINE_PASS.value if schema["ok"] else EvidenceLevel.FAIL.value,
            artifact="01_offline/schema_audit.json",
            run_id=run.run_id,
        )
    )
    if not schema["ok"]:
        failed = True
        run.add_failure(
            feature="offline.schema_audit",
            expected="provider schema compatible + SCHEMA_REJECTED for schema 400",
            actual=json.dumps({k: schema.get(k) for k in ("ok", "commander_ok", "http_400_schema_class")}),
            classification="OFFLINE_SUITE",
            artifact="01_offline/schema_audit.json",
        )

    if not failed:
        bridge = _bridge_build(run, repo_root)
        results["bridge"] = bridge
        run.upsert_row(
            MatrixRow(
                feature="RimPlayerBridge compile",
                implemented=True,
                offline=str(bridge.get("status")),
                result=str(bridge.get("status")),
                artifact="01_offline/bridge_build.json",
                run_id=run.run_id,
                known_limitation=str(bridge.get("reason") or ""),
            )
        )
        if bridge.get("status") == EvidenceLevel.FAIL.value:
            failed = True
            run.add_failure(
                feature="offline.bridge_build",
                expected="dotnet build exit 0",
                actual=f"exit {bridge.get('exit_code')}",
                classification="OFFLINE_SUITE",
                artifact="01_offline/bridge_build.json",
            )

    # Needle semantic registry coverage stub (offline inventory only).
    try:
        from rimplayer.planner.semantic_registry import SEMANTIC_REGISTRY

        coverage = {
            "registered": len(SEMANTIC_REGISTRY),
            "routed": sum(1 for item in SEMANTIC_REGISTRY if getattr(item, "routed", False)),
            "presented_eligible": sum(
                1 for item in SEMANTIC_REGISTRY if getattr(item, "routed", False)
            ),
            "domains": sorted({item.domain for item in SEMANTIC_REGISTRY}),
            "note": "LIVE presentation/selection counts require later Needle qualification phases.",
        }
        run.write_json("01_offline/semantic_action_registry.json", coverage)
        run.upsert_row(
            MatrixRow(
                feature="Needle semantic registry (inventory)",
                implemented=True,
                offline=EvidenceLevel.OFFLINE_PASS.value,
                result=EvidenceLevel.OFFLINE_PASS.value,
                artifact="01_offline/semantic_action_registry.json",
                run_id=run.run_id,
                known_limitation="not live exercised",
            )
        )
        results["semantic_registry"] = coverage
    except Exception as exc:  # noqa: BLE001
        results["semantic_registry_error"] = str(exc)

    results["ok"] = not failed
    run.write_json("01_offline/summary.json", results)
    if failed:
        run.set_gate("offline", EvidenceLevel.FAIL.value)
        run.stopped = True
        run.stop_reason = "offline suite failed"
    else:
        run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    return results
