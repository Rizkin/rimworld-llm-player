"""Soak result classification (plan §§20–28)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from rimplayer.qualification.soak.constants import (
    RESULT_CLEAN_PASS,
    RESULT_COLONY_WIPE,
    RESULT_COMPLETED_WITH_RECOVERY,
    RESULT_ENGINEERING_FAIL,
    RESULT_HARNESS_ONLY,
    RESULT_REFUSED,
    TARGET_ELAPSED_TICKS,
)
from rimplayer.qualification.soak.elapsed import target_reached


class SoakResultClass(StrEnum):
    CLEAN_50D_PASS = RESULT_CLEAN_PASS
    COLONY_WIPE = RESULT_COLONY_WIPE
    ENGINEERING_FAIL = RESULT_ENGINEERING_FAIL
    COMPLETED_WITH_RECOVERY = RESULT_COMPLETED_WITH_RECOVERY
    REFUSED = RESULT_REFUSED
    HARNESS_OFFLINE_READY = RESULT_HARNESS_ONLY


def classify_soak_result(
    *,
    elapsed_ticks_value: int,
    target_ticks: int = TARGET_ELAPSED_TICKS,
    population_end: int,
    engineering_failure: bool,
    controller_stayed_up: bool,
    dashboard_truthful_or_one_restart: bool,
    manual_intervention: bool,
    rollback_used: bool,
    process_recovery_used: bool,
    save_recovery_used: bool,
    unresolved_engineering: bool,
    normal_profile_untouched: bool = True,
    refused: bool = False,
    harness_only: bool = False,
) -> SoakResultClass:
    """Classify end-of-run outcome. Rollback voids CLEAN_50D_PASS (I023)."""
    if harness_only:
        return SoakResultClass.HARNESS_OFFLINE_READY
    if refused:
        return SoakResultClass.REFUSED
    if rollback_used:
        return SoakResultClass.ENGINEERING_FAIL
    if not normal_profile_untouched:
        return SoakResultClass.ENGINEERING_FAIL
    if engineering_failure or unresolved_engineering or not controller_stayed_up:
        return SoakResultClass.ENGINEERING_FAIL
    if not dashboard_truthful_or_one_restart:
        return SoakResultClass.ENGINEERING_FAIL
    if manual_intervention:
        return SoakResultClass.ENGINEERING_FAIL
    if population_end <= 0:
        return SoakResultClass.COLONY_WIPE
    reached = target_reached(
        current_tick=elapsed_ticks_value,
        start_tick=0,
        target_ticks=target_ticks,
    )
    # elapsed_ticks_value is already a delta; target_reached(start=0) compares delta.
    if not reached:
        return SoakResultClass.ENGINEERING_FAIL
    if process_recovery_used or save_recovery_used:
        return SoakResultClass.COMPLETED_WITH_RECOVERY
    return SoakResultClass.CLEAN_50D_PASS


def classify_from_summary(summary: dict[str, Any]) -> SoakResultClass:
    return classify_soak_result(
        elapsed_ticks_value=int(summary.get("elapsed_ticks") or 0),
        target_ticks=int(summary.get("target_ticks") or TARGET_ELAPSED_TICKS),
        population_end=int(summary.get("population_end") or 0),
        engineering_failure=bool(summary.get("engineering_failure")),
        controller_stayed_up=bool(summary.get("controller_stayed_up", True)),
        dashboard_truthful_or_one_restart=bool(
            summary.get("dashboard_truthful_or_one_restart", True)
        ),
        manual_intervention=bool(summary.get("manual_intervention")),
        rollback_used=bool(summary.get("rollback_used")),
        process_recovery_used=bool(summary.get("process_recovery_used")),
        save_recovery_used=bool(summary.get("save_recovery_used")),
        unresolved_engineering=bool(summary.get("unresolved_engineering")),
        normal_profile_untouched=bool(summary.get("normal_profile_untouched", True)),
        refused=bool(summary.get("refused")),
        harness_only=bool(summary.get("harness_only")),
    )
