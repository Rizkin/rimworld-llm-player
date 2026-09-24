"""Diagnostic stage order and artifact folder mapping.

Folder layout follows the master brief. Stage names match
`python -m rimplayer diagnose <stage>`. Preflight is Phase 0 (always first).
"""

from __future__ import annotations

# (stage_name, artifact_subdir). readiness writes at run root.
STAGE_SPECS: tuple[tuple[str, str | None], ...] = (
    ("repo", "01_repo"),
    ("config", "02_config"),
    ("environment", "02_config"),
    ("processes", "03_processes"),
    ("database", "04_database"),
    ("ui", "05_ui"),
    ("bridge", "06_bridge"),
    ("cloud", "07_cloud"),
    ("needle", "08_needle"),
    ("tools", "09_tools"),
    ("actions", "10_actions"),
    ("lifecycle", "11_lifecycle"),
    ("dialogs", "12_dialogs"),
    ("alerts", "13_alerts"),
    ("survival", "14_survival"),
    ("medical", "15_medical"),
    ("combat", "16_combat"),
    ("scheduler", "17_scheduler"),
    ("hierarchy", "18_hierarchy"),
    ("dashboard", "05_ui"),
    ("personality", "19_personality"),
    ("dlc", "20_dlc"),
    ("faults", "21_faults"),
    ("integrated", "22_integrated"),
    ("benchmark-audit", "23_benchmark"),
    ("docs", "24_docs"),
    ("bundle", "25_bundle"),
    ("readiness", None),
)

STAGE_NAMES: tuple[str, ...] = tuple(name for name, _ in STAGE_SPECS)

# Directories created for every new diagnostic run (immutable qualification stays untouched).
PHASE_DIRS: tuple[str, ...] = (
    "00_preflight",
    "01_repo",
    "02_config",
    "03_processes",
    "04_database",
    "05_ui",
    "06_bridge",
    "07_cloud",
    "08_needle",
    "09_tools",
    "10_actions",
    "11_lifecycle",
    "12_dialogs",
    "13_alerts",
    "14_survival",
    "15_medical",
    "16_combat",
    "17_scheduler",
    "18_hierarchy",
    "19_personality",
    "20_dlc",
    "21_faults",
    "22_integrated",
    "23_benchmark",
    "24_docs",
    "25_bundle",
)

# Stages this package implements today. Others remain NOT_RUN stubs for sibling agents.
# `bundle` is ACTIVE_DIAGNOSTIC: offline-safe SQLite + connectivity snapshot.
IMPLEMENTED_STAGES: frozenset[str] = frozenset({"repo", "bundle"})

# Live stages blocked when offline/repo fails.
LIVE_STAGES: frozenset[str] = frozenset(
    {
        "environment",
        "processes",
        "database",
        "ui",
        "bridge",
        "cloud",
        "needle",
        "tools",
        "actions",
        "lifecycle",
        "dialogs",
        "alerts",
        "survival",
        "medical",
        "combat",
        "scheduler",
        "hierarchy",
        "dashboard",
        "personality",
        "dlc",
        "faults",
        "integrated",
        "benchmark-audit",
    }
)

TruthClass = str  # documented set below

TRUTH_CLASSES: tuple[str, ...] = (
    "CURRENT_PASS",
    "CURRENT_FAIL",
    "CURRENT_UNKNOWN",
    "HISTORICAL_FAIL_FIXED",
    "HISTORICAL_PASS_REGRESSION_REOPENED",
    "NOT_TESTABLE",
    "NOT_IMPLEMENTED",
)
