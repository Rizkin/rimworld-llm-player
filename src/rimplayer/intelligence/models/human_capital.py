"""Human-capital derived models (WAVE 2 / Agent F — F001–F024).

All fields are DERIVED from WAVE 1 PawnDossier inputs. DLC roles stay
UNKNOWN/NOT_EXPOSED when ideology/mechanitor/psylink fields are null.
Never invent NOT_EXPOSED prisoner fields; recruit evaluation is optional input.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelModel,
    ProvenanceMap,
)


class RoleFamily(StrEnum):
    """Role families F002–F003. DLC roles may be UNKNOWN until exposed."""

    DOCTOR = "doctor"
    COOK = "cook"
    BUILDER = "builder"
    GROWER = "grower"
    RESEARCHER = "researcher"
    CRAFTER = "crafter"
    MINER = "miner"
    SOCIAL_WARDEN = "social_warden"
    ANIMAL_HANDLER = "animal_handler"
    HUNTER = "hunter"
    RANGED = "ranged"
    MELEE = "melee"
    HAULER = "hauler"
    FIREFIGHTER = "firefighter"
    # DLC — null coverage when pawn DLC fields NOT_EXPOSED.
    LEADER = "leader"
    MORAL_GUIDE = "moral_guide"
    IDEOLOGY_SPECIALIST = "ideology_specialist"
    MECHANITOR = "mechanitor"
    PSYCASTER = "psycaster"


class RoleCoverage(StrEnum):
    """Coverage bands (F005). Not highest-skill-only."""

    NONE = "NONE"
    SINGLE_POINT_FAILURE = "SINGLE_POINT_FAILURE"
    WEAK_BACKUP = "WEAK_BACKUP"
    ADEQUATE = "ADEQUATE"
    STRONG = "STRONG"
    UNKNOWN = "UNKNOWN"


class RecruitFitBand(StrEnum):
    """Qualitative recruit fit vs gaps (F020–F022). No auto-recruit command."""

    ATTRACTIVE = "ATTRACTIVE"
    CONDITIONAL = "CONDITIONAL"
    LOW_PRIORITY = "LOW_PRIORITY"
    NOT_USEFUL = "NOT_USEFUL"
    UNKNOWN = "UNKNOWN"


class RoleFitnessComponents(IntelModel):
    """Exposed scoring components (F017–F018) — not one opaque score."""

    skill_score: float = 0.0
    passion_bonus: float = 0.0
    incapability_penalty: float = 0.0
    health_penalty: float = 0.0
    redundancy_gain: float = 0.0
    role_conflict_penalty: float = 0.0
    total: float = 0.0
    capable: bool = False
    reason_codes: list[str] = Field(default_factory=list)


class RoleCandidate(IntelModel):
    """One pawn's fitness for a role family."""

    pawn_id: int
    name: str | None = None
    skill_level: int | None = None
    passion: int | None = None
    components: RoleFitnessComponents = Field(default_factory=RoleFitnessComponents)


class RoleCoverageEntry(IntelModel):
    """Per-role primary/backup/coverage/fragility (F004–F005)."""

    role: RoleFamily
    primary_pawn_id: int | None = None
    primary_name: str | None = None
    backup_pawn_ids: list[int] = Field(default_factory=list)
    coverage: RoleCoverage = RoleCoverage.UNKNOWN
    fragility: float | None = None
    capable_count: int = 0
    candidates: list[RoleCandidate] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class RoleConflict(IntelModel):
    """Irreplaceable role overlap on one pawn (F008)."""

    pawn_id: int
    name: str | None = None
    roles: list[RoleFamily] = Field(default_factory=list)
    conflict_code: str
    severity: str = "HIGH"
    reason_codes: list[str] = Field(default_factory=list)


class ColonyCapabilityMatrix(IntelModel):
    """Colony-wide role coverage (F001)."""

    observation_tick: int | None = None
    pawn_count: int = 0
    roles: list[RoleCoverageEntry] = Field(default_factory=list)
    conflicts: list[RoleConflict] = Field(default_factory=list)
    single_point_failures: list[RoleFamily] = Field(default_factory=list)
    missing_roles: list[RoleFamily] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class PawnDevelopmentPlan(IntelModel):
    """Per-pawn portfolio roles + development targets (F009–F016)."""

    pawn_id: int
    name: str | None = None
    primary_role: RoleFamily | None = None
    secondary_role: RoleFamily | None = None
    backup_roles: list[RoleFamily] = Field(default_factory=list)
    development_targets: list[str] = Field(default_factory=list)
    avoid_roles: list[RoleFamily] = Field(default_factory=list)
    equipment_risk_posture: str | None = None
    reason_codes: list[str] = Field(default_factory=list)
    component_notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class RecruitmentNeed(IntelModel):
    """One recruitment gap (F019)."""

    role: RoleFamily
    priority: str  # P0 / P1 / P2
    coverage: RoleCoverage
    reason_codes: list[str] = Field(default_factory=list)


class RecruitmentNeeds(IntelModel):
    """Aggregated recruitment gaps — no recruit mutation (F019)."""

    observation_tick: int | None = None
    needs: list[RecruitmentNeed] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class RecruitCandidateEvaluation(IntelModel):
    """Score a candidate vs colony gaps (F020–F022). No recruit commands."""

    candidate_id: int
    name: str | None = None
    fills_gaps: list[RoleFamily] = Field(default_factory=list)
    best_gap_role: RoleFamily | None = None
    fit_band: RecruitFitBand = RecruitFitBand.UNKNOWN
    fitness_components_by_role: dict[str, RoleFitnessComponents] = Field(default_factory=dict)
    reason_codes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class HumanCapitalDossier(IntelModel):
    """Bundle of human-capital derived artifacts for one observation."""

    observation_tick: int | None = None
    capability_matrix: ColonyCapabilityMatrix = Field(default_factory=ColonyCapabilityMatrix)
    development_plans: list[PawnDevelopmentPlan] = Field(default_factory=list)
    recruitment_needs: RecruitmentNeeds = Field(default_factory=RecruitmentNeeds)
    recruit_evaluations: list[RecruitCandidateEvaluation] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
