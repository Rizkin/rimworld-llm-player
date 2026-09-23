"""Major invalidation only. Ordinary raids, recruits, and research stay with the Commander."""

from __future__ import annotations

from enum import StrEnum


class EmergencyReason(StrEnum):
    NEAR_DESTRUCTION = "NEAR_DESTRUCTION"
    MAP_RELOCATION = "MAP_RELOCATION"
    POPULATION_REGIME_SHIFT = "POPULATION_REGIME_SHIFT"
    DLC_TRANSFORMATION = "DLC_TRANSFORMATION"
    FALSE_HARD_ASSUMPTION = "FALSE_HARD_ASSUMPTION"
    PERSONALITY_CHANGE = "PERSONALITY_CHANGE"


def classify_emergency(
    *,
    baseline_population: int,
    population: int,
    map_changed: bool = False,
    dlc_changed: bool = False,
    hostile: bool = False,
    research_changed: bool = False,
) -> EmergencyReason | None:
    """Very high threshold. A raid, one recruit, or a research change returns None."""
    if map_changed:
        return EmergencyReason.MAP_RELOCATION
    if dlc_changed:
        return EmergencyReason.DLC_TRANSFORMATION
    if baseline_population >= 3 and population <= 1 and baseline_population - population >= 2:
        return EmergencyReason.NEAR_DESTRUCTION
    delta = abs(population - baseline_population)
    if baseline_population >= 4 and delta >= 3 and delta / baseline_population >= 0.5:
        return EmergencyReason.POPULATION_REGIME_SHIFT
    if hostile or research_changed:
        return None
    return None
