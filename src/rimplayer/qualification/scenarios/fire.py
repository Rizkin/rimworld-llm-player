"""Fire scenario entrypoint for `qualify scenario fire`."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict


def run_fire_scenario(settings: Settings) -> dict[str, Any]:
    """Run one bounded live fire scenario (async wrapper)."""
    return asyncio.run(ScenarioDriver(settings).run_fire())


def format_scenario_banner(verdict: str) -> str:
    bar = "=" * 52
    return f"{bar}\n  QUALIFICATION SCENARIO — FIRE  [{verdict}]\n{bar}"


__all__ = ["ScenarioVerdict", "format_scenario_banner", "run_fire_scenario"]
