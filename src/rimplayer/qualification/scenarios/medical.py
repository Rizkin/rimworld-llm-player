"""Medical scenario entrypoint for `qualify scenario medical`."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict


def run_medical_scenario(settings: Settings) -> dict[str, Any]:
    """Run one bounded live medical scenario (async wrapper)."""
    return asyncio.run(ScenarioDriver(settings).run_medical())


def format_scenario_banner(verdict: str) -> str:
    bar = "=" * 52
    return f"{bar}\n  QUALIFICATION SCENARIO — MEDICAL  [{verdict}]\n{bar}"


__all__ = ["ScenarioVerdict", "format_scenario_banner", "run_medical_scenario"]
