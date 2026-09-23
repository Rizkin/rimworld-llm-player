"""Qualification evidence levels. Never rewrite historical FAIL to PASS."""

from __future__ import annotations

from enum import StrEnum


class EvidenceLevel(StrEnum):
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    NOT_RUN = "NOT_RUN"
    NOT_TESTABLE = "NOT_TESTABLE"
    OFFLINE_PASS = "OFFLINE_PASS"
    LIVE_OBSERVED = "LIVE_OBSERVED"
    LIVE_EXERCISED = "LIVE_EXERCISED"
    E2E_PASS = "E2E_PASS"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


GATE_ORDER = (
    "offline",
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
)

# Subcommands that require offline PASS before they may run live work.
REQUIRES_OFFLINE = frozenset(GATE_ORDER[1:])

PHASE_DIRS = (
    "00_environment",
    "01_offline",
    "02_cloud",
    "03_lifecycle",
    "04_observer",
    "05_actions",
    "06_alerts",
    "07_dialogs",
    "08_reflexes",
    "09_combat",
    "10_medical",
    "11_survival",
    "12_needle",
    "13_commander",
    "14_grand_strategy",
    "15_scheduler",
    "16_personality",
    "17_dlc",
    "18_dashboard",
    "19_fault_injection",
    "20_integrated",
    "21_qualification",
)
