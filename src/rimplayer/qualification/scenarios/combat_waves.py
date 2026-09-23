"""Combat-waves scenario entrypoint for `qualify scenario combat-waves`."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict


def run_combat_waves_scenario(settings: Settings) -> dict[str, Any]:
    """Run one bounded live combat-waves scenario (async wrapper).

    Requires coordinator wiring: ScenarioDriver.run_combat_waves → combat_waves_flow.
    """
    driver = ScenarioDriver(settings)
    run = getattr(driver, "run_combat_waves", None)
    if run is None:
        return {
            "scenario": "combat-waves",
            "scenario_id": "SCENARIO-06",
            "verdict": ScenarioVerdict.BLOCKED.value,
            "runner_verdict": "BLOCKED",
            "reason": "driver_missing_run_combat_waves",
            "suite_continue": True,
            "shared_change_required": True,
        }
    return asyncio.run(run())


def format_scenario_banner(verdict: str) -> str:
    # ASCII-only banner (UX-001).
    return (
        "=== QUALIFICATION SCENARIO (not run / not benchmark / not Gate 9B) ===\n"
        f"SCENARIO-06 combat-waves - {verdict}"
    )


__all__ = ["ScenarioVerdict", "format_scenario_banner", "run_combat_waves_scenario"]
