"""Phase 2 / stage `repo` — offline static suite into 01_repo/ (+ bridge under 06_bridge/)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from rimplayer.diagnostic.run import DiagnosticRun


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
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def npm_command(script: list[str]) -> list[str]:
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


def _parse_pytest_counts(stdout: str) -> dict[str, int | None]:
    # e.g. "347 passed, 1 skipped in 12.3s"
    passed = skipped = failed = None
    match = re.search(
        r"(?:(\d+)\s+failed)?[,\s]*(?:(\d+)\s+passed)?[,\s]*(?:(\d+)\s+skipped)?",
        stdout.strip().splitlines()[-1] if stdout.strip() else "",
    )
    # Prefer a more specific line search
    for line in reversed(stdout.splitlines()):
        if "passed" in line or "failed" in line or "skipped" in line:
            p = re.search(r"(\d+)\s+passed", line)
            s = re.search(r"(\d+)\s+skipped", line)
            f = re.search(r"(\d+)\s+failed", line)
            if p or s or f:
                passed = int(p.group(1)) if p else 0
                skipped = int(s.group(1)) if s else 0
                failed = int(f.group(1)) if f else 0
                break
    del match
    return {"passed": passed, "skipped": skipped, "failed": failed}


def _parse_vitest_counts(stdout: str) -> dict[str, int | None]:
    # Tests  N passed (N)
    passed = failed = None
    m_pass = re.search(r"Tests\s+(\d+)\s+passed", stdout)
    m_fail = re.search(r"(\d+)\s+failed", stdout)
    if m_pass:
        passed = int(m_pass.group(1))
    if m_fail:
        failed = int(m_fail.group(1))
    return {"passed": passed, "failed": failed}


def _parse_mypy_files(stdout: str, stderr: str) -> dict[str, Any]:
    text = stdout + "\n" + stderr
    # Success: no output, or "Success: no issues found in N source files"
    m = re.search(r"no issues found in (\d+) source files", text)
    if m:
        return {"files": int(m.group(1)), "ok_message": True}
    return {"files": None, "ok_message": False, "raw_tail": text.strip()[-500:]}


def run_repo_offline(run: DiagnosticRun, *, repo_root: Path) -> dict[str, Any]:
    repo_dir = run.phase_dir("01_repo")
    (repo_dir / "NOT_RUN.json").unlink(missing_ok=True)
    bridge_dir = run.phase_dir("06_bridge")
    (bridge_dir / "NOT_RUN.json").unlink(missing_ok=True)

    results: dict[str, Any] = {"commands": [], "ok": True, "counts": {}}
    failed = False

    steps: list[tuple[str, list[str], Path, Path]] = [
        ("git_diff_check", ["git", "diff", "--check"], repo_root, repo_dir / "git_diff_check.log"),
        ("ruff", [sys.executable, "-m", "ruff", "check", "."], repo_root, repo_dir / "ruff.log"),
        ("mypy", [sys.executable, "-m", "mypy", "src/rimplayer"], repo_root, repo_dir / "mypy.log"),
        ("pytest", [sys.executable, "-m", "pytest", "-q"], repo_root, repo_dir / "pytest.log"),
    ]

    dashboard = repo_root / "dashboard"
    if (dashboard / "package.json").is_file():
        test_cmd = npm_command(["test", "--", "--run"])
        build_cmd = npm_command(["run", "build"])
        if test_cmd:
            steps.append(("npm_test", test_cmd, dashboard, repo_dir / "npm_test.log"))
        else:
            results["commands"].append(
                {"name": "npm_test", "ok": False, "status": "SKIPPED", "reason": "npm not on PATH"}
            )
            failed = True
        if build_cmd:
            steps.append(("npm_build", build_cmd, dashboard, repo_dir / "npm_build.log"))
        else:
            results["commands"].append(
                {"name": "npm_build", "ok": False, "status": "SKIPPED", "reason": "npm not on PATH"}
            )
            failed = True

    for name, command, cwd, log_path in steps:
        if failed and name not in {"git_diff_check", "ruff", "mypy", "pytest"}:
            # Still run remaining npm steps only if earlier didn't fail? Brief: record all; stop live.
            # Continue collecting offline results for today's counts even after a failure,
            # but mark overall failed. User asked for today's counts — run all offline tools.
            pass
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
                "stdout": "",
                "stderr": str(exc),
            }
            log_path.write_text(f"TIMEOUT\n{exc}\n", encoding="utf-8")

        entry = {"name": name, **{k: v for k, v in outcome.items() if k not in {"stdout", "stderr"}}}
        stdout = str(outcome.get("stdout") or "")
        stderr = str(outcome.get("stderr") or "")

        if name == "pytest":
            results["counts"]["pytest"] = _parse_pytest_counts(stdout + "\n" + stderr)
        elif name == "mypy":
            results["counts"]["mypy"] = _parse_mypy_files(stdout, stderr)
        elif name == "npm_test":
            results["counts"]["vitest"] = _parse_vitest_counts(stdout + "\n" + stderr)
        elif name == "npm_build" and outcome.get("ok"):
            dist = dashboard / "dist"
            results["counts"]["dashboard_bundles"] = (
                sorted(p.name for p in dist.rglob("*") if p.is_file()) if dist.is_dir() else []
            )

        results["commands"].append(entry)
        if not outcome.get("ok"):
            failed = True
            run.add_failure(
                feature=f"offline.{name}",
                expected="exit 0",
                actual=f"exit {outcome.get('exit_code')}",
                classification="OFFLINE_SUITE",
                artifact=f"01_repo/{log_path.name}",
                subsystem="repo",
            )

    # Bridge compile (also owned by stage bridge; run now as part of offline gate).
    csproj = repo_root / "mods" / "RimPlayerBridge" / "Source" / "RimPlayerBridge.csproj"
    bridge_log = bridge_dir / "bridge_build.log"
    if not csproj.is_file():
        bridge = {"ok": False, "status": "SKIPPED", "reason": "csproj missing"}
        failed = True
        run.add_failure(
            feature="offline.bridge_build",
            expected="csproj present",
            actual="missing",
            classification="OFFLINE_SUITE",
            artifact="06_bridge/bridge_build.json",
            subsystem="bridge",
        )
    elif shutil.which("dotnet") is None:
        bridge = {"ok": False, "status": "SKIPPED", "reason": "dotnet not on PATH"}
        bridge_log.write_text("dotnet not on PATH\n", encoding="utf-8")
        failed = True
        run.add_failure(
            feature="offline.bridge_build",
            expected="dotnet on PATH",
            actual="missing",
            classification="OFFLINE_SUITE",
            artifact="06_bridge/bridge_build.log",
            subsystem="bridge",
        )
    else:
        bridge = _run_logged(
            ["dotnet", "build", str(csproj), "-c", "Release"],
            cwd=csproj.parent,
            log_path=bridge_log,
            timeout=600,
        )
        bridge = {k: v for k, v in bridge.items() if k not in {"stdout", "stderr"}}
        bridge["status"] = "OFFLINE_PASS" if bridge.get("ok") else "FAIL"
        dll_candidates = list(
            (repo_root / "mods" / "RimPlayerBridge").rglob("RimPlayerBridge.dll")
        )
        bridge["dll_paths"] = [str(p) for p in dll_candidates]
        bridge["dll_present"] = bool(dll_candidates)
        if not bridge.get("ok"):
            failed = True
            run.add_failure(
                feature="offline.bridge_build",
                expected="dotnet build exit 0",
                actual=f"exit {bridge.get('exit_code')}",
                classification="OFFLINE_SUITE",
                artifact="06_bridge/bridge_build.log",
                subsystem="bridge",
            )
    run.write_json("06_bridge/bridge_build.json", bridge)
    results["bridge"] = bridge
    results["commands"].append({"name": "bridge_build", **bridge})

    results["ok"] = not failed
    results["counts"]["offline_ok"] = not failed
    run.counts = dict(results["counts"])
    run.write_json("01_repo/summary.json", results)
    run.write_json("01_repo/counts.json", results["counts"])

    if failed:
        run.offline_ok = False
        run.live_blocked = True
        run.stopped = True
        run.stop_reason = "offline suite failed; live stages blocked"
        run.set_stage("repo", "FAIL")
        run.set_stage("bridge", str(bridge.get("status") or "FAIL"))
    else:
        run.offline_ok = True
        run.live_blocked = False
        run.stopped = False
        run.stop_reason = ""
        run.set_stage("repo", "OFFLINE_PASS")
        run.set_stage("bridge", "OFFLINE_PASS")
        # Remove bridge NOT_RUN only; leave other stage stubs for siblings.
    run.persist_state()
    return results
