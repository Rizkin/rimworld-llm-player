#!/usr/bin/env python3
"""Cheap objective checks for PROJECT_STATE.md drift prevention.

Does not prove every prose claim. Exit 0 on pass, 1 on failure.
STATUS-CONTRACT-01: canonical product-status enum + blocker protocol.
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

ACTIVE_CLI_NAMES = (
    "doctor",
    "probe",
    "observe",
    "run",
    "benchmark",
    "report",
    "dashboard",
    "dashboard-check",
    "qualify",
    "diagnose",
    "capabilities",
)

PRODUCT_STATUSES = frozenset(
    {
        "PROVEN",
        "DEPLOYED_UNPROVEN",
        "KNOWN_GAP",
        "BLOCKED_ENGINEERING",
        "USER_ACTION_REQUIRED",
        "NOT_PRODUCT",
    }
)
RUNTIME_VALUES = frozenset({"ENABLED", "DISABLED", "N/A"})
TEST_EVIDENCE_VALUES = frozenset({"NONE", "OFFLINE", "LIVE", "BOTH"})
CHANGE_POLICY_VALUES = frozenset({"LOCKED", "NORMAL"})
FORBIDDEN_STATUS_CELLS = frozenset(
    {
        "FROZEN_PASS",
        "FROZEN_OFF",
        "ACTIVE",
        "DEGRADED",
        "ARCHIVE_CANDIDATE",
        "FROZEN",
    }
)
OPENROUTER_AXES = (
    "OPENROUTER_CONNECTIVITY",
    "OPENROUTER_SCHEMA_INTEGRATION",
    "REAL_MODEL_STRATEGIC_QUALITY_SAMPLE",
    "OPENROUTER_LATENCY_BENCHMARK",
)
BLOCKER_HEADER_COLS = (
    "ID",
    "STATUS",
    "COMPONENT",
    "IMPACT",
    "USER_ACTION",
    "ENGINEERING_ACTION",
    "WORKAROUND",
    "EVIDENCE",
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


def _parse_tables(state: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in state.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if cells and all(re.fullmatch(r":?-{3,}:?", c or "") for c in cells):
                continue
            current.append(cells)
        else:
            if current:
                tables.append(current)
                current = []
    if current:
        tables.append(current)
    return tables


def _check_status_contract(state: str) -> list[str]:
    """Cheap canonical PRODUCT_STATUS / blocker / OpenRouter checks."""
    errors: list[str] = []

    if not re.search(r"Status schema version:\s*1\.0", state):
        errors.append("PROJECT_STATE.md missing Status schema version: 1.0")

    if "USER_ACTION_REQUIRED protocol" not in state:
        errors.append("PROJECT_STATE.md missing USER_ACTION_REQUIRED protocol section")
    for token in ("WHAT IS REQUIRED", "WHAT WILL HAPPEN AFTER", "CURRENT EVIDENCE"):
        if token not in state:
            errors.append(f"PROJECT_STATE.md missing USER_ACTION_REQUIRED protocol token {token!r}")

    if "CHANGE_POLICY" not in state:
        errors.append("PROJECT_STATE.md missing CHANGE_POLICY (frozen is change-control)")

    for axis in OPENROUTER_AXES:
        if axis not in state:
            errors.append(f"PROJECT_STATE.md missing OpenRouter axis {axis!r}")

    if "| Feature | PRODUCT_STATUS | RUNTIME | TEST_EVIDENCE |" not in state:
        errors.append(
            "PROJECT_STATE.md feature table missing canonical "
            "PRODUCT_STATUS/RUNTIME/TEST_EVIDENCE header"
        )

    blocker_hdr = "| " + " | ".join(BLOCKER_HEADER_COLS) + " |"
    if blocker_hdr not in state:
        errors.append(
            "PROJECT_STATE.md blocker table missing required columns: "
            + ", ".join(BLOCKER_HEADER_COLS)
        )

    tables = _parse_tables(state)
    feature_rows = 0
    for table in tables:
        if not table:
            continue
        header = [h.upper() for h in table[0]]
        if "PRODUCT_STATUS" not in header or "RUNTIME" not in header:
            continue
        status_i = header.index("PRODUCT_STATUS")
        runtime_i = header.index("RUNTIME")
        evidence_i = header.index("TEST_EVIDENCE") if "TEST_EVIDENCE" in header else None
        policy_i = header.index("CHANGE_POLICY") if "CHANGE_POLICY" in header else None
        name_key = header[0]
        for row in table[1:]:
            if len(row) <= max(status_i, runtime_i):
                errors.append(f"status table row too short: {row!r}")
                continue
            name = row[0]
            status = row[status_i].strip().strip("`")
            runtime = row[runtime_i].strip().strip("`")
            if status in FORBIDDEN_STATUS_CELLS:
                errors.append(f"forbidden legacy PRODUCT_STATUS {status!r} for {name!r}")
            elif status not in PRODUCT_STATUSES:
                errors.append(
                    f"non-canonical PRODUCT_STATUS {status!r} for {name!r}; "
                    f"allowed={sorted(PRODUCT_STATUSES)}"
                )
            else:
                if name_key == "FEATURE":
                    feature_rows += 1
            if runtime not in RUNTIME_VALUES:
                errors.append(f"invalid RUNTIME {runtime!r} for {name!r}")
            if evidence_i is not None and len(row) > evidence_i:
                evidence = row[evidence_i].strip().strip("`")
                if evidence not in TEST_EVIDENCE_VALUES:
                    errors.append(f"invalid TEST_EVIDENCE {evidence!r} for {name!r}")
            if policy_i is not None and len(row) > policy_i:
                policy = row[policy_i].strip().strip("`")
                if policy not in CHANGE_POLICY_VALUES:
                    errors.append(f"invalid CHANGE_POLICY {policy!r} for {name!r}")

    if feature_rows < 10:
        errors.append(
            f"expected ≥10 feature rows with canonical PRODUCT_STATUS, found {feature_rows}"
        )

    # Blocker protocol: USER_ACTION_REQUIRED rows need a real USER_ACTION.
    for table in tables:
        if not table:
            continue
        header = [h.upper() for h in table[0]]
        if not (
            "STATUS" in header
            and "USER_ACTION" in header
            and "ENGINEERING_ACTION" in header
            and "COMPONENT" in header
            and "ID" in header
        ):
            continue
        status_i = header.index("STATUS")
        user_i = header.index("USER_ACTION")
        eng_i = header.index("ENGINEERING_ACTION")
        for row in table[1:]:
            if len(row) <= max(status_i, user_i, eng_i):
                errors.append(f"blocker row too short: {row!r}")
                continue
            status = row[status_i].strip().strip("`")
            user_action = row[user_i].strip()
            eng_action = row[eng_i].strip()
            if status not in PRODUCT_STATUSES:
                errors.append(f"blocker {row[0]!r} has non-canonical STATUS {status!r}")
            if status == "USER_ACTION_REQUIRED":
                if not user_action or user_action in {"—", "-", "n/a", "N/A"}:
                    errors.append(
                        f"blocker {row[0]!r} is USER_ACTION_REQUIRED but USER_ACTION is empty"
                    )
            if status == "BLOCKED_ENGINEERING":
                if not eng_action or eng_action in {"—", "-", "n/a", "N/A"}:
                    errors.append(
                        f"blocker {row[0]!r} is BLOCKED_ENGINEERING but ENGINEERING_ACTION is empty"
                    )

    features_section = re.search(
        r"## 4\. ACTIVE FEATURES\n(.*?)(?=\n## 5\.|\Z)",
        state,
        re.S,
    )
    if features_section:
        body = features_section.group(1)
        if re.search(r"\bFROZEN_PASS\b", body):
            errors.append("ACTIVE FEATURES section still contains FROZEN_PASS as status language")
        if re.search(r"ACTIVE\s*/\s*DEGRADED", body):
            errors.append("ACTIVE FEATURES section still contains ACTIVE/DEGRADED compound status")

    return errors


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

    errors.extend(_check_status_contract(state))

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
