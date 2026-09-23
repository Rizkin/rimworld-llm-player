"""CONSTRUCTION intelligence models (H001–H019).

Strategy dossiers only — ActionExecutor still places blueprints.
Planners receive project/district IDs and map candidate_ids, never cell dumps.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelModel,
    ProvenancedInt,
    ReserveBand,
    SeverityBand,
)


class ExpansionPhase(StrEnum):
    """H001 / matrix #101 — SURVIVAL → … → SPECIALIZATION."""

    SURVIVAL = "SURVIVAL"
    STABILIZATION = "STABILIZATION"
    GROWTH = "GROWTH"
    SPECIALIZATION = "SPECIALIZATION"
    UNKNOWN = "UNKNOWN"


class PortfolioBucket(StrEnum):
    """H001 ConstructionPortfolio priority bands (matrix #100 / #149)."""

    MUST = "MUST"
    NEXT = "NEXT"
    LATER = "LATER"
    DEFERRED = "DEFERRED"


class DistrictKind(StrEnum):
    HOUSING = "HOUSING"
    PRODUCTION = "PRODUCTION"
    STORAGE = "STORAGE"
    FARMING = "FARMING"
    DEFENSE = "DEFENSE"
    POWER = "POWER"
    RESEARCH = "RESEARCH"
    MEDICAL = "MEDICAL"
    RECREATION = "RECREATION"
    GENERAL = "GENERAL"
    UNKNOWN = "UNKNOWN"


class ProjectStatus(StrEnum):
    PLANNED = "PLANNED"
    ACTIVE_UNFINISHED = "ACTIVE_UNFINISHED"
    BLOCKED = "BLOCKED"
    IMPOSSIBLE = "IMPOSSIBLE"
    DEFERRED = "DEFERRED"
    UNKNOWN = "UNKNOWN"


class DistrictPlan(IntelModel):
    """Named district bound to a map BaseSiteCandidate.candidate_id (H001)."""

    district_id: str
    kind: DistrictKind
    label: str
    candidate_id: str | None = None
    reasons: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class ConstructionProject(IntelModel):
    """Strategic construction project — no coordinates, no blueprint mutation."""

    project_id: str
    label: str
    phase: ExpansionPhase = ExpansionPhase.UNKNOWN
    bucket: PortfolioBucket = PortfolioBucket.DEFERRED
    status: ProjectStatus = ProjectStatus.UNKNOWN
    depends_on: list[str] = Field(default_factory=list)
    district_id: str | None = None
    candidate_id: str | None = None
    prerequisite_ok: bool = True
    impossible_reasons: list[str] = Field(default_factory=list)
    blocker_reasons: list[str] = Field(default_factory=list)
    material_notes: list[str] = Field(default_factory=list)
    labor_notes: list[str] = Field(default_factory=list)
    observed_unfinished_count: int = 0
    reason_codes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class MaterialBudgetSlice(IntelModel):
    """Matrix #102 — stock levels observed; recipe costs UNKNOWN without KB."""

    wood_band: ReserveBand = ReserveBand.UNKNOWN
    steel_band: ReserveBand = ReserveBand.UNKNOWN
    component_band: ReserveBand = ReserveBand.UNKNOWN
    wood_amount: ProvenancedInt = Field(default_factory=ProvenancedInt)
    steel_amount: ProvenancedInt = Field(default_factory=ProvenancedInt)
    component_amount: ProvenancedInt = Field(default_factory=ProvenancedInt)
    recipe_costs_status: str = "UNKNOWN"
    notes: list[str] = Field(
        default_factory=lambda: [
            "Recipe/build costs not invented — KB/item recipes probe required for exact budgets."
        ]
    )


class LaborBudgetSlice(IntelModel):
    """Matrix #103 — builder coverage from derived skills."""

    builder_candidates: ProvenancedInt = Field(default_factory=ProvenancedInt)
    living_colonists: ProvenancedInt = Field(default_factory=ProvenancedInt)
    labor_pressure: SeverityBand = SeverityBand.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class ConstructionPortfolio(IntelModel):
    """MUST / NEXT / LATER / DEFERRED project_id lists with soft constraints."""

    must: list[str] = Field(default_factory=list)
    next: list[str] = Field(default_factory=list)
    later: list[str] = Field(default_factory=list)
    deferred: list[str] = Field(default_factory=list)
    concurrency_note: str = (
        "Concurrency is advisory only — ActionExecutor owns blueprint placement rate."
    )
    material_constraint: str | None = None
    component_constraint: str | None = None
    labor_constraint: str | None = None
    wealth_constraint: str | None = None
    provenance: FieldProvenance = FieldProvenance.DERIVED


class ConstructionMasterPlan(IntelModel):
    """Colony construction strategy (Grand doctrine / Commander active projects)."""

    observation_tick: int = 0
    current_phase: ExpansionPhase = ExpansionPhase.UNKNOWN
    phase_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    coarse_colony_phase: str | None = None
    districts: list[DistrictPlan] = Field(default_factory=list)
    projects: list[ConstructionProject] = Field(default_factory=list)
    portfolio: ConstructionPortfolio = Field(default_factory=ConstructionPortfolio)
    material_budget: MaterialBudgetSlice = Field(default_factory=MaterialBudgetSlice)
    labor_budget: LaborBudgetSlice = Field(default_factory=LaborBudgetSlice)
    unfinished_observed: ProvenancedInt = Field(default_factory=ProvenancedInt)
    dependency_edges: list[tuple[str, str]] = Field(
        default_factory=list,
        description="(from_project_id, to_project_id) edges — DAG for Commander, not execution.",
    )
    planner_view_note: str = (
        "Planners receive project_id / district_id / candidate_id only — never invent cells."
    )
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
