"""Read-only intelligence collectors (WAVE 1 multi-agent merge surface).

Prefer leaf imports (`collectors.world`, etc.) when this file is mid-merge.
"""

from __future__ import annotations

from rimplayer.intelligence.collectors.colony_systems import collect_colony_systems
from rimplayer.intelligence.collectors.dlc import collect_dlc_from_state, collect_dlc_surfaces
from rimplayer.intelligence.collectors.economy import collect_economy
from rimplayer.intelligence.collectors.local_map import collect_local_map
from rimplayer.intelligence.collectors.pawns import (
    collect_pawn_dossier,
    collect_pawn_dossiers,
    collect_pawn_dossiers_from_state,
)
from rimplayer.intelligence.collectors.resources import collect_map_resources
from rimplayer.intelligence.collectors.social import (
    assess_social_risk,
    build_relationship_graph,
    dossiers_by_id,
    grand_social_resilience_summary,
)
from rimplayer.intelligence.collectors.wildlife import collect_wildlife_dossier
from rimplayer.intelligence.collectors.world import (
    WorldRawInputs,
    collect_factions,
    collect_game_context,
    collect_geography,
    collect_quests,
    collect_settlements,
    collect_world_dossier,
)
from rimplayer.intelligence.models.colony_systems import ColonySystemsDossier
from rimplayer.intelligence.models.economy import EconomyDossier
from rimplayer.state import ColonyState


def collect_colony_economy_bundle(
    state: ColonyState,
    *,
    previous_wealth: float | None = None,
) -> tuple[ColonySystemsDossier, EconomyDossier]:
    """Collect COLONY_SYSTEMS + ECONOMY dossiers from one ColonyState snapshot."""
    return (
        collect_colony_systems(state),
        collect_economy(state, previous_wealth=previous_wealth),
    )


__all__ = [
    "WorldRawInputs",
    "assess_social_risk",
    "build_relationship_graph",
    "collect_colony_economy_bundle",
    "collect_colony_systems",
    "collect_dlc_from_state",
    "collect_dlc_surfaces",
    "collect_economy",
    "collect_factions",
    "collect_game_context",
    "collect_geography",
    "collect_local_map",
    "collect_map_resources",
    "collect_pawn_dossier",
    "collect_pawn_dossiers",
    "collect_pawn_dossiers_from_state",
    "collect_quests",
    "collect_settlements",
    "collect_wildlife_dossier",
    "collect_world_dossier",
    "dossiers_by_id",
    "grand_social_resilience_summary",
]
