"""Temperature scenario entrypoint for `qualify scenario temperature` / survival-pack."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict


def run_temperature_scenario(
    settings: Settings,
    *,
    safe_fixture: bool = False,
) -> dict[str, Any]:
    """Run one bounded live temperature scenario (async wrapper).

    Default preserves blocked classification (P003 / C028).
    safe_fixture=True enables qualification shelter then Goto effect (P004 / C029).
    """
    driver = ScenarioDriver(settings)
    driver.temperature_safe_fixture = safe_fixture
    return asyncio.run(driver.run_temperature())


def format_scenario_banner(verdict: str) -> str:
    bar = "=" * 52
    return f"{bar}\n  QUALIFICATION SCENARIO — TEMPERATURE  [{verdict}]\n{bar}"


__all__ = ["ScenarioVerdict", "format_scenario_banner", "run_temperature_scenario"]
