"""Raid scenario entrypoint for `qualify scenario raid`."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict


def run_raid_scenario(settings: Settings) -> dict[str, Any]:
    """Run one bounded live raid scenario (async wrapper)."""
    driver = ScenarioDriver(settings)
    return asyncio.run(driver.run_raid())


def format_scenario_banner(verdict: str) -> str:
    # ASCII-only banner (UX-001): avoid mojibake on Windows consoles.
    return (
        "=== QUALIFICATION SCENARIO (not run / not benchmark / not Gate 9B) ===\n"
        f"SCENARIO-02 - {verdict}"
    )


__all__ = ["ScenarioVerdict", "format_scenario_banner", "run_raid_scenario"]
