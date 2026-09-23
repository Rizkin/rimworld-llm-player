"""Optional multi-domain input bundle for synthesis / briefs (WAVE 3 / Agent K).

All fields optional — missing domains become UNKNOWN / degraded, never invented.
"""

from __future__ import annotations

from pydantic import Field

from rimplayer.intelligence.models.calendar import StrategicCalendar
from rimplayer.intelligence.models.common import IntelModel
from rimplayer.intelligence.models.construction import ConstructionMasterPlan
from rimplayer.intelligence.models.defense import DefenseDossier
from rimplayer.intelligence.models.dlc import DlcSurfaces
from rimplayer.intelligence.models.economy import EconomyDossier
from rimplayer.intelligence.models.human_capital import HumanCapitalDossier
from rimplayer.intelligence.models.local_map import LocalMapDossier
from rimplayer.intelligence.models.resources import ResourceDossier
from rimplayer.intelligence.models.wildlife import WildlifeDossier
from rimplayer.intelligence.models.world import WorldDossier


class IntelligenceBundle(IntelModel):
    """Read-only snapshot inputs for StrategicSynthesis + planner briefs."""

    observation_tick: int = 0
    world: WorldDossier | None = None
    local_map: LocalMapDossier | None = None
    resources: ResourceDossier | None = None
    wildlife: WildlifeDossier | None = None
    human_capital: HumanCapitalDossier | None = None
    economy: EconomyDossier | None = None
    construction: ConstructionMasterPlan | None = None
    defense: DefenseDossier | None = None
    calendar: StrategicCalendar | None = None
    dlc: DlcSurfaces | None = None
    # Compact delta / outcome labels for Needle (never raw HTTP).
    recent_delta_labels: list[str] = Field(default_factory=list)
    recent_outcome_labels: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
