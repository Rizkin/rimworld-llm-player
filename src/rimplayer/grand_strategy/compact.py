"""Deterministic section compaction. Never slices a JSON string in half."""

from __future__ import annotations

from rimplayer.grand_strategy.cadence import GRAND_INPUT_CEILING_TOKENS, GRAND_INPUT_TARGET_TOKENS
from rimplayer.grand_strategy.dossier import (
    DefenseDossier,
    DiplomacyDossier,
    GrandStrategyDossier,
    InfrastructureDossier,
    ResearchDossier,
    ResourceDossier,
    StrategicHistoryDossier,
)
from rimplayer.grand_strategy.map_analysis import (
    MapRegion,
    StrategicMapAnalysis,
    StrategicMapDossier,
)


class GrandContextError(ValueError):
    """The dossier is still over the hard ceiling after whole-section compaction."""


def estimate_tokens(dossier: GrandStrategyDossier) -> int:
    return max(1, len(dossier.model_dump_json()) // 4)


def compact_dossier(
    dossier: GrandStrategyDossier,
    *,
    target_tokens: int = GRAND_INPUT_TARGET_TOKENS,
    ceiling_tokens: int = GRAND_INPUT_CEILING_TOKENS,
) -> GrandStrategyDossier:
    """Drop whole low-priority sections until the estimate fits.

    Personality and colonist records stay. If the hard ceiling still fails,
    this raises instead of returning a truncated JSON string.
    """
    if estimate_tokens(dossier) <= target_tokens:
        return dossier
    current = dossier
    for drop in (
        _drop_detailed_history,
        _drop_diplomacy,
        _drop_dlc,
        _drop_research,
        _drop_defense,
        _drop_infrastructure,
        _drop_map,
        _drop_resources,
        _drop_grand_history,
    ):
        current = drop(current)
        if estimate_tokens(current) <= target_tokens:
            return current
    if estimate_tokens(current) <= ceiling_tokens:
        return current
    raise GrandContextError(
        f"grand dossier is {estimate_tokens(current)} tokens after compaction; ceiling is {ceiling_tokens}"
    )


def _drop_detailed_history(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"major_events": []})


def _drop_diplomacy(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"diplomacy": DiplomacyDossier(summary="compacted")})


def _drop_dlc(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"ideology": None, "royalty": None, "biotech": None, "anomaly": None})


def _drop_research(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"research": ResearchDossier(summary="compacted", current=None)})


def _drop_defense(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"defense": DefenseDossier(summary="compacted")})


def _drop_infrastructure(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    return dossier.model_copy(update={"infrastructure": InfrastructureDossier(summary="compacted")})


def _drop_map(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    analysis = StrategicMapAnalysis(
        expansion_zones=["compacted"],
        agricultural_zones=["compacted"],
        defensive_zones=["compacted"],
        weak_approaches=["compacted"],
        fallback_position="compacted",
        resource_clusters=["compacted"],
        geothermal=["compacted"],
        defense_opportunities=["compacted"],
        congestion=["compacted"],
        travel=["compacted"],
        hospital_candidates=["compacted"],
        industry_candidates=["compacted"],
    )
    game_map = StrategicMapDossier(
        biome=dossier.map.biome,
        temperature=dossier.map.temperature,
        growing_season="compacted",
        regions=[MapRegion(name="colony", kind="summary", summary="compacted")],
        clusters=["compacted"],
        bounding_boxes=[],
        points_of_interest=["compacted"],
        deposits=["compacted"],
        fertility_zones=["compacted"],
        defensive_lanes=["compacted"],
        distance_summaries=["compacted"],
        analysis=analysis,
    )
    return dossier.model_copy(update={"map": game_map})


def _drop_resources(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    kept = [line for line in dossier.resources.lines if line.name in {"food", "medicine", "steel"}]
    return dossier.model_copy(update={"resources": ResourceDossier(lines=kept)})


def _drop_grand_history(dossier: GrandStrategyDossier) -> GrandStrategyDossier:
    history = StrategicHistoryDossier(
        summary="compacted",
        population_trajectory=dossier.strategic_history.population_trajectory,
    )
    return dossier.model_copy(
        update={
            "strategic_history": history,
            "commander_history": dossier.commander_history.model_copy(update={"summary": "compacted"}),
            "needle_history": dossier.needle_history.model_copy(update={"summary": "compacted"}),
        }
    )
