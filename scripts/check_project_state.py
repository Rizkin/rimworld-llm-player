#!/usr/bin/env python3
"""Cheap objective checks for PROJECT_STATE.md drift prevention.

Does not prove every prose claim. Exit 0 on pass, 1 on failure.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT_STATE = ROOT / "PROJECT_STATE.md"
CONFIG = ROOT / "src" / "rimplayer" / "config.py"
CLI = ROOT / "src" / "rimplayer" / "cli.py"

FORBIDDEN_ROOT_NAMES = frozenset(
    {
        "STATUS.md",
        "CHECKLIST.md",
        "ERROR_LOG.md",
        "ROADMAP_CURRENT.md",
        "STATE_OF_PLAY.md",
        "IMPLEMENTATION_STATUS.md",
        "QUALIFICATION_MATRIX.md",
        "PLAN.md",
    }
)
FORBIDDEN_ROOT_PATTERNS = (
    re.compile(r"^STATUS", re.I),
    re.compile(r"^CHECKLIST", re.I),
    re.compile(r"^ERROR_LOG", re.I),
    re.compile(r"^ROADMAP_CURRENT", re.I),
    re.compile(r"^STATE_OF_PLAY", re.I),
    re.compile(r"^IMPLEMENTATION_STATUS", re.I),
)

ARCHIVED_TRACKERS = (
    "archive/pre_pod/2026-09-24/docs/tracking/PLAN.md",
    "archive/pre_pod/2026-09-24/docs/tracking/CHECKLIST.md",
    "archive/pre_pod/2026-09-24/docs/tracking/IMPLEMENTATION_STATUS.md",
    "archive/pre_pod/2026-09-24/docs/tracking/ERROR_LOG.md",
    "archive/pre_pod/2026-09-24/docs/tracking/QUALIFICATION_MATRIX.md",
    "archive/pre_pod/2026-09-24/docs/tracking/CAPABILITY_MATRIX.md",
    "archive/pre_pod/2026-09-24/docs/tracking/NEEDLE_TOOL_MATRIX.md",
    "archive/pre_pod/2026-09-24/docs/tracking/RimWorld_AFk_LLM_Player_PLAN.md",
    "archive/pre_pod/2026-09-24/docs/tracking/LAY_OF_THE_LAND.md",
)

# CLI names expected to appear in PROJECT_STATE §10 / README.
ACTIVE_CLI_NAMES = (
    "doctor",
    "probe",
    "observe",
    "smoke",
    "planner-eval",
    "run",
    "benchmark",
    "report",
    "dashboard",
    "dashboard-check",
    "qualify",
    "diagnose",
    "latency",
    "capabilities",
    "kb",
    "rag",
)


def _config_rimworld_version() -> str | None:
    tree = ast.parse(CONFIG.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "rimworld_version" and isinstance(node.value, ast.Constant):
                return str(node.value.value)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "rimworld_version":
                    if isinstance(node.value, ast.Constant):
                        return str(node.value.value)
    return None


def _cli_top_level_names() -> set[str]:
    tree = ast.parse(CLI.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            # Only count calls whose receiver is likely the top-level subparsers
            # (attribute name "sub" in build_parser). Nested parsers also use
            # add_parser; filter by first-arg membership in known top-level set later.
            names.add(node.args[0].value)
    return names


def _git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return out.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def check() -> list[str]:
    errors: list[str] = []

    if not PROJECT_STATE.is_file():
        errors.append("PROJECT_STATE.md missing at repository root")
        return errors

    state = PROJECT_STATE.read_text(encoding="utf-8")

    version = _config_rimworld_version()
    if version is None:
        errors.append("could not read rimworld_version from config.py")
    elif version not in state:
        errors.append(f"PROJECT_STATE.md missing config rimworld_version {version!r}")

    if "1.10.0" not in state:
        errors.append("PROJECT_STATE.md missing recorded RIMAPI version 1.10.0")

    cli_names = _cli_top_level_names()
    for name in ACTIVE_CLI_NAMES:
        if name not in cli_names:
            errors.append(f"CLI parser missing expected top-level command {name!r}")
        if name not in state and f"`{name}`" not in state:
            # Allow presence as bare word in §10 list
            if not re.search(rf"\b{re.escape(name)}\b", state):
                errors.append(f"PROJECT_STATE.md does not list active CLI {name!r}")

    for rel in ARCHIVED_TRACKERS:
        path = ROOT / rel
        if not path.is_file():
            errors.append(f"archived tracker missing: {rel}")
            continue
        first = path.read_text(encoding="utf-8").splitlines()[0] if path.stat().st_size else ""
        if "ARCHIVED TRACKER" not in first or "PROJECT_STATE.md" not in first:
            errors.append(f"archived tracker missing banner: {rel}")

    for path in ROOT.glob("*.md"):
        name = path.name
        if name in FORBIDDEN_ROOT_NAMES:
            errors.append(f"forbidden living tracker at root: {name}")
            continue
        if name in {"README.md", "PROJECT_STATE.md"}:
            continue
        for pat in FORBIDDEN_ROOT_PATTERNS:
            if pat.search(name):
                errors.append(f"forbidden root tracker pattern: {name}")
                break

    # Report commit for operators (not a hard failure).
    print(f"git_commit={_git_commit()}")
    print(f"rimworld_version={version}")
    print(f"project_state={PROJECT_STATE.relative_to(ROOT)}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    errors = check()
    if errors:
        print("check_project_state FAIL:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("check_project_state PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
