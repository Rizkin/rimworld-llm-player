"""TIME / calendar + schedules / policies models (H201–H211, H301–H307).

No storyteller prediction. Ritual calendar NOT_EXPOSED. Schedules NEEDS_PROBE
until GET /api/v1/time-assignments is live-probed. Policy mutation plan-only.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    IntelModel,
    ProvenancedInt,
    ProvenancedStr,
    SeverityBand,
)


class DeadlineKind(StrEnum):
    WINTER = "WINTER"
    HEAT = "HEAT"
    GROWING_END = "GROWING_END"
    QUEST_EXPIRY = "QUEST_EXPIRY"
    RESEARCH = "RESEARCH"
    CONSTRUCTION = "CONSTRUCTION"
    RITUAL = "RITUAL"
    CARAVAN = "CARAVAN"
    OTHER = "OTHER"


class HorizonBand(StrEnum):
    """Qualitative timing — never invent exact storyteller days."""

    IMMEDIATE = "IMMEDIATE"
    NEAR_TERM = "NEAR_TERM"
    MID_TERM = "MID_TERM"
    LONG_TERM = "LONG_TERM"
    UNKNOWN = "UNKNOWN"


class UpcomingDeadline(IntelModel):
    """H301 UpcomingDeadline — Commander full list; Needle near-term only."""

    deadline_id: str
    kind: DeadlineKind
    label: str
    severity: SeverityBand = SeverityBand.UNKNOWN
    horizon: HorizonBand = HorizonBand.UNKNOWN
    days_estimate: float | None = None
    days_estimate_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    evidence: list[str] = Field(default_factory=list)
    needle_near_term: bool = False
    provenance: FieldProvenance = FieldProvenance.DERIVED
    status: AvailabilityStatus = AvailabilityStatus.PARTIAL


class GrowingCalendarSlice(IntelModel):
    """Matrix #131 PARTIAL — climate/season when observed; full calendar UNKNOWN."""

    season: ProvenancedStr = Field(default_factory=ProvenancedStr)
    current_day: ProvenancedInt = Field(default_factory=ProvenancedInt)
    growing_season_text: ProvenancedStr = Field(default_factory=ProvenancedStr)
    outdoor_temperature: float | None = None
    outdoor_temperature_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    full_calendar_status: str = "PARTIAL"
    notes: list[str] = Field(default_factory=list)


class StrategicCalendar(IntelModel):
    """H301–H307 strategic calendar (no storyteller raid/event prediction)."""

    observation_tick: int = 0
    growing: GrowingCalendarSlice = Field(default_factory=GrowingCalendarSlice)
    deadlines: list[UpcomingDeadline] = Field(default_factory=list)
    storyteller_prediction: str = "FORBIDDEN"
    ritual_calendar_status: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    quest_expiry_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    caravan_window_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)


class ScheduleProposal(IntelModel):
    """Plan-only schedule suggestion — no continuous churn, no mutation."""

    proposal_id: str
    label: str
    target_pawn_ids: list[int] = Field(default_factory=list)
    rationale: list[str] = Field(default_factory=list)
    churn_guard: str = "Do not reassign every cycle — only on role/health/phase change."
    mutation_allowed: bool = False
    provenance: FieldProvenance = FieldProvenance.DERIVED


class SchedulePlan(IntelModel):
    """H201–H211 schedules — observe if exposed; else NEEDS_PROBE plan-only."""

    observation_tick: int = 0
    status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    provenance: FieldProvenance = FieldProvenance.NEEDS_PROBE
    observed_assignment_count: int | None = None
    proposals: list[ScheduleProposal] = Field(default_factory=list)
    mutation_allowed: bool = False
    notes: list[str] = Field(
        default_factory=lambda: [
            "GET /api/v1/time-assignments unprobed (matrix #94). POST time-assignment not allowlisted — plan-only."
        ]
    )


class PolicyDossier(IntelModel):
    """H201 policies — IDs observed; contents PARTIAL; ideology constraints often NOT_EXPOSED."""

    observation_tick: int = 0
    food_policy_ids: list[int] = Field(default_factory=list)
    medical_policy_ids: list[int] = Field(default_factory=list)
    hostility_responses: list[str] = Field(default_factory=list)
    policy_contents_status: AvailabilityStatus = AvailabilityStatus.PARTIAL
    ideology_constraints: list[str] = Field(default_factory=list)
    ideology_constraints_status: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    mutation_allowed: bool = False
    plan_only: bool = True
    provenance: FieldProvenance = FieldProvenance.PARTIAL
    notes: list[str] = Field(
        default_factory=lambda: [
            "Policy IDs from colonists; full policy bodies not exposed. No policy mutation unless allowlisted."
        ]
    )
