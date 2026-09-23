"""Pawn raw dossier models (WAVE 1 / Agent E — E001–E034).

Fields follow INFORMATION_CAPABILITY_MATRIX PAWNS rows. Unsupported /
NOT_EXPOSED concepts stay null with FieldProvenance.UNKNOWN.
"""

from __future__ import annotations

from pydantic import Field

from rimplayer.intelligence.models.common import (
    IntelModel,
    ProvenanceKind,
    ProvenanceMap,
)


class SkillEntry(IntelModel):
    name: str
    level: int | None = None
    passion: int | None = None
    permanently_disabled: bool | None = None
    totally_disabled: bool | None = None
    disabled_work_tags: int | None = None
    aptitude: int | None = None
    level_descriptor: str | None = None
    xp_progress_percent: float | None = None


class TraitEntry(IntelModel):
    name: str
    label: str | None = None
    disabled_work_tags: int | None = None
    suppressed: bool | None = None


class WorkPriorityEntry(IntelModel):
    work_type: str
    priority: int | None = None
    is_totally_disabled: bool | None = None


class HediffEntry(IntelModel):
    def_name: str | None = None
    label: str | None = None
    severity: float | None = None
    part_label: str | None = None
    part_def_name: str | None = None
    is_permanent: bool | None = None
    bleeding: bool | None = None
    bleed_rate: float | None = None
    is_tended: bool | None = None
    tendable_now: bool | None = None
    is_lethal: bool | None = None
    is_currently_life_threatening: bool | None = None
    age_ticks: int | None = None
    load_id: int | None = None


class BodyPartMention(IntelModel):
    """Parts appearing via hediffs only — not a full efficiency map (matrix #54)."""

    part_label: str | None = None
    part_def_name: str | None = None
    hediff_def_names: list[str] = Field(default_factory=list)


class NeedsSnapshot(IntelModel):
    hunger: float | None = None
    sleep: float | None = None
    comfort: float | None = None
    joy: float | None = None
    beauty: float | None = None
    energy: float | None = None
    drugs_desire: float | None = None
    surrounding_beauty: float | None = None
    fresh_air: float | None = None


class HealthSnapshot(IntelModel):
    health: float | None = None
    is_downed: bool | None = None
    is_dead: bool | None = None
    # Observed floats may be 0.0 while pawn is active — do not coerce to healthy.
    consciousness: float | None = None
    moving: float | None = None
    # Not in v2 detailed probe.
    manipulation: float | None = None
    sight: float | None = None
    hediffs: list[HediffEntry] = Field(default_factory=list)
    body_parts: list[BodyPartMention] = Field(default_factory=list)
    permanent_hediffs: list[HediffEntry] = Field(default_factory=list)
    medical_policy_id: int | None = None
    is_self_tend_allowed: bool | None = None


class DirectRelationEntry(IntelModel):
    relation_def_name: str
    other_pawn_id: str | None = None
    other_pawn_numeric_id: int | None = None
    other_pawn_name: str | None = None


class SocialSnapshot(IntelModel):
    social_id: str | None = None
    display_name: str | None = None
    direct_relations: list[DirectRelationEntry] = Field(default_factory=list)
    children_count: int | None = None


class CombatCapabilitySnapshot(IntelModel):
    """Partial derived combat posture. Combat Director stays FROZEN (matrix #62)."""

    shooting_level: int | None = None
    melee_level: int | None = None
    health: float | None = None
    is_downed: bool | None = None
    equipment_known: bool = False
    note: str = "skills/health only; equipment UNKNOWN until inventory probe"


class PoliciesSnapshot(IntelModel):
    food_policy_id: int | None = None
    hostility_response: int | None = None


class PawnDossier(IntelModel):
    """Normalized colonist dossier from verified RIMAPI fields only."""

    pawn_id: int
    name: str | None = None
    gender: str | None = None
    age: float | None = None
    position_x: float | None = None
    position_z: float | None = None
    body_size: float | None = None

    mood: float | None = None
    needs: NeedsSnapshot = Field(default_factory=NeedsSnapshot)
    skills: list[SkillEntry] = Field(default_factory=list)
    traits: list[TraitEntry] = Field(default_factory=list)
    work_priorities: list[WorkPriorityEntry] = Field(default_factory=list)
    current_job: str | None = None
    # Derived from is_totally_disabled work rows + skill disabled flags.
    # Explicit incapable_of array stays null when absent from payload.
    disabled_work_types: list[str] = Field(default_factory=list)
    explicit_incapabilities: list[str] | None = None
    health: HealthSnapshot = Field(default_factory=HealthSnapshot)
    social: SocialSnapshot = Field(default_factory=SocialSnapshot)
    policies: PoliciesSnapshot = Field(default_factory=PoliciesSnapshot)
    combat: CombatCapabilitySnapshot = Field(default_factory=CombatCapabilitySnapshot)

    # NOT_EXPOSED / NEEDS_PROBE — always null until matrix upgrades.
    backstories: list[str] | None = None
    equipment: list[str] | None = None
    apparel: list[str] | None = None
    species: str | None = None
    xenotype: str | None = None
    genes: list[str] | None = None
    ideology_membership: str | None = None
    ideology_role: str | None = None
    royal_title: str | None = None
    royal_honor: float | None = None
    psylink_level: int | None = None
    psycasts: list[str] | None = None
    mechanitor: bool | None = None
    pregnancy: bool | None = None
    growth_stage: str | None = None

    observation_tick: int | None = None
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)

    def provenance_of(self, field: str) -> ProvenanceKind:
        return self.provenance.get(field)


class PawnDossierBatch(IntelModel):
    """Colony pawn set at one observation tick."""

    observation_tick: int | None = None
    dossiers: list[PawnDossier] = Field(default_factory=list)
    source: str = "ColonyState.pawns | colonists/detailed"
