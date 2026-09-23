"""Construction strategy analyzer (H001–H019).

Derives ConstructionMasterPlan / portfolio from WAVE 1 topology, resources,
economy, and ColonyState. Never places blueprints or invents coordinates.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    ProvenancedInt,
    ReserveBand,
    ResourceBand,
    SeverityBand,
)
from rimplayer.intelligence.models.construction import (
    ConstructionMasterPlan,
    ConstructionPortfolio,
    ConstructionProject,
    DistrictKind,
    DistrictPlan,
    ExpansionPhase,
    LaborBudgetSlice,
    MaterialBudgetSlice,
    PortfolioBucket,
    ProjectStatus,
)
from rimplayer.intelligence.models.economy import EconomyDossier
from rimplayer.intelligence.models.local_map import LocalMapDossier
from rimplayer.intelligence.models.resources import ResourceDossier
from rimplayer.state import ColonyState

# Frozen P50 deferred/later reason vocabulary (docs/P50_SHARED_CONTRACTS.md).
DEFERRED_REASON_CODES: frozenset[str] = frozenset(
    {
        "PREREQUISITE",
        "RESOURCE_RESERVE",
        "LABOR_PRESSURE",
        "WEALTH_PRESSURE",
        "PHASE_MISMATCH",
        "CAPABILITY_MISSING",
        "ALREADY_SATISFIED",
        "LOW_PRIORITY",
    }
)

# Heuristic relative cost weights for portfolio collective cost (advisory only).
_PROJECT_COST_WEIGHT: dict[str, float] = {
    "proj.shelter.beds": 2.0,
    "proj.finish.unfinished": 1.5,
    "proj.food.stockpile_access": 1.0,
    "proj.farm.growing_zone": 1.5,
    "proj.power.generation": 3.0,
    "proj.power.geothermal": 4.0,
    "proj.defense.chokepoint_prep": 2.5,
    "proj.research.bench": 2.0,
    "proj.storage.freezer": 3.0,
    "proj.production.fabrication": 4.0,
}
_LUXURY_COST = 2.0


def deferred_reason_code(project: ConstructionProject) -> str | None:
    """Map a DEFERRED/LATER project onto the frozen reason vocabulary."""
    if project.bucket not in {PortfolioBucket.DEFERRED, PortfolioBucket.LATER}:
        return None
    blockers = " ".join(project.blocker_reasons + project.impossible_reasons).upper()
    reasons = " ".join(project.reason_codes).upper()
    blob = f"{blockers} {reasons}"
    if not project.prerequisite_ok or "PREREQ" in blob or "NO_POWER" in blob or "NO_FERTILE" in blob:
        return "PREREQUISITE"
    if "RESEARCH_PREREQ" in blob or "IMPOSSIBLE_PREREQ" in blob:
        return "PREREQUISITE"
    if "MATERIAL" in blob or "COMPONENT" in blob or "RESOURCE" in blob:
        return "RESOURCE_RESERVE"
    if "LABOR" in blob or "NO_BUILDER" in blob or "MEDICAL_CRISIS" in blob:
        return "LABOR_PRESSURE"
    if "WEALTH" in blob:
        return "WEALTH_PRESSURE"
    if "PHASE" in blob or project.phase == ExpansionPhase.SPECIALIZATION and project.bucket == PortfolioBucket.DEFERRED:
        if "RESEARCH_PREREQ_RANKING" in blob or "PHASE" in blob:
            return "PHASE_MISMATCH"
    if "CAPABILITY" in blob or "NO_GEOTHERMAL" in blob:
        return "CAPABILITY_MISSING"
    if "ALREADY" in blob or "SATISFIED" in blob:
        return "ALREADY_SATISFIED"
    if "LOW_PRIORITY" in blob or "LUXURY" in blob or "NONESSENTIAL" in blob or "PORTFOLIO_CONCURRENCY" in blob:
        return "LOW_PRIORITY"
    if project.bucket == PortfolioBucket.LATER:
        return "LOW_PRIORITY"
    return "PHASE_MISMATCH"


def annotate_deferred_reasons(projects: list[ConstructionProject]) -> list[ConstructionProject]:
    """Ensure every DEFERRED/LATER project carries a frozen deferred reason code."""
    out: list[ConstructionProject] = []
    for proj in projects:
        code = deferred_reason_code(proj)
        if code is None:
            out.append(proj)
            continue
        codes = list(proj.reason_codes)
        tag = f"DEFERRED_{code}"
        if tag not in codes and code not in codes:
            codes.append(code)
            codes.append(tag)
        out.append(proj.model_copy(update={"reason_codes": codes}))
    return out


def project_relative_cost(project: ConstructionProject) -> float:
    """Advisory relative cost — never invents exact recipe quantities."""
    if project.project_id in _PROJECT_COST_WEIGHT:
        return _PROJECT_COST_WEIGHT[project.project_id]
    if "LUXURY" in project.reason_codes or "NONESSENTIAL" in project.reason_codes:
        return _LUXURY_COST
    return 1.0


def portfolio_collective_cost(plan: ConstructionMasterPlan) -> dict[str, object]:
    """Sum relative costs by portfolio bucket (P50-02)."""
    by_id = {p.project_id: p for p in plan.projects}
    buckets = {
        "must": plan.portfolio.must,
        "next": plan.portfolio.next,
        "later": plan.portfolio.later,
        "deferred": plan.portfolio.deferred,
    }
    costs: dict[str, float] = {}
    details: dict[str, list[dict[str, object]]] = {}
    for name, ids in buckets.items():
        total = 0.0
        rows: list[dict[str, object]] = []
        for pid in ids:
            proj = by_id.get(pid)
            if proj is None:
                continue
            cost = project_relative_cost(proj)
            total += cost
            rows.append(
                {
                    "project_id": pid,
                    "relative_cost": cost,
                    "deferred_reason": deferred_reason_code(proj),
                    "status": proj.status.value,
                }
            )
        costs[name] = round(total, 3)
        details[name] = rows
    return {
        "counts": {k: len(v) for k, v in buckets.items()},
        "relative_costs": costs,
        "collective_active_cost": round(costs["must"] + costs["next"] + costs["later"], 3),
        "collective_deferred_cost": costs["deferred"],
        "by_bucket": details,
        "constraints": {
            "material": plan.portfolio.material_constraint,
            "component": plan.portfolio.component_constraint,
            "labor": plan.portfolio.labor_constraint,
            "wealth": plan.portfolio.wealth_constraint,
        },
    }


def explain_portfolio(
    plan: ConstructionMasterPlan,
    *,
    observed_counts: tuple[int, int, int, int] | None = None,
) -> dict[str, object]:
    """Explain MUST/NEXT/LATER/DEFERRED shape (e.g. live 0/0/3/6 or fixture 9/0/0/3/6).

    ``observed_counts`` is (must, next, later, deferred) from a live capture when
    comparing analyzer output to an external observation.
    """
    counts = (
        len(plan.portfolio.must),
        len(plan.portfolio.next),
        len(plan.portfolio.later),
        len(plan.portfolio.deferred),
    )
    deferred_reasons: dict[str, int] = {}
    for proj in plan.projects:
        if proj.bucket not in {PortfolioBucket.DEFERRED, PortfolioBucket.LATER}:
            continue
        code = deferred_reason_code(proj) or "UNKNOWN"
        deferred_reasons[code] = deferred_reasons.get(code, 0) + 1
    narrative = [
        f"projects={len(plan.projects)} phase={plan.current_phase.value}",
        f"portfolio must/next/later/deferred={counts[0]}/{counts[1]}/{counts[2]}/{counts[3]}",
    ]
    if plan.labor_budget.labor_pressure.value in {"CRITICAL", "HIGH"}:
        narrative.append(
            f"labor_pressure={plan.labor_budget.labor_pressure.value} pushes non-MUST work to DEFERRED"
        )
    if plan.portfolio.material_constraint:
        narrative.append(f"material: {plan.portfolio.material_constraint}")
    if plan.portfolio.wealth_constraint:
        narrative.append(f"wealth: {plan.portfolio.wealth_constraint}")
    match = None
    if observed_counts is not None:
        match = counts == observed_counts
        narrative.append(
            f"observed_capture={observed_counts[0]}/{observed_counts[1]}/"
            f"{observed_counts[2]}/{observed_counts[3]} match={match}"
        )
    return {
        "counts": {
            "must": counts[0],
            "next": counts[1],
            "later": counts[2],
            "deferred": counts[3],
        },
        "deferred_reason_histogram": deferred_reasons,
        "collective_cost": portfolio_collective_cost(plan),
        "narrative": narrative,
        "observed_match": match,
    }


def _pi(
    value: int | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedInt:
    return ProvenancedInt(value=value, provenance=provenance, source_path=source_path)


def _as_int(raw: object) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        try:
            return int(float(raw))
        except ValueError:
            return None
    return None


def _building_def(building: dict[str, Any]) -> str:
    return str(building.get("def_name") or building.get("def") or "").strip()


def _resource_amount(resources: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in resources:
            value = _as_int(resources.get(key))
            if value is not None:
                return value
    critical = resources.get("critical_resources")
    if isinstance(critical, dict):
        for key in keys:
            if key in critical:
                value = _as_int(critical.get(key))
                if value is not None:
                    return value
    return None


def _band_from_amount(amount: int | None, *, scarce: int, adequate: int, abundant: int) -> ReserveBand:
    """Relative bands only — thresholds are local heuristics, not universal game truth."""
    if amount is None:
        return ReserveBand.UNKNOWN
    if amount <= 0:
        return ReserveBand.CRITICAL
    if amount < scarce:
        return ReserveBand.SCARCE
    if amount < adequate:
        return ReserveBand.ADEQUATE
    if amount >= abundant:
        return ReserveBand.ABUNDANT
    return ReserveBand.ADEQUATE


def _band_from_resource_dossier(dossier: ResourceDossier | None, category: str) -> ReserveBand:
    if dossier is None:
        return ReserveBand.UNKNOWN
    summary = dossier.categories.get(category)
    if summary is None:
        return ReserveBand.UNKNOWN
    mapping = {
        ResourceBand.CRITICAL: ReserveBand.CRITICAL,
        ResourceBand.SCARCE: ReserveBand.SCARCE,
        ResourceBand.ADEQUATE: ReserveBand.ADEQUATE,
        ResourceBand.ABUNDANT: ReserveBand.ABUNDANT,
        ResourceBand.UNKNOWN: ReserveBand.UNKNOWN,
    }
    return mapping.get(summary.band, ReserveBand.UNKNOWN)


def derive_expansion_phase(
    state: ColonyState,
    *,
    beds: int | None = None,
    shelter: int | None = None,
) -> tuple[ExpansionPhase, FieldProvenance, list[str]]:
    """Map coarse colony timing + shelter evidence → ExpansionPhase."""
    notes: list[str] = []
    day = int(state.day) if state.day is not None else None
    coarse = getattr(state.derived, "colony_phase", None) if state.derived else None
    living = int(state.derived.living_colonists) if state.derived else len(state.living())
    bed_n = beds if beds is not None else (int(state.derived.bed_capacity) if state.derived else None)
    shelter_n = (
        shelter
        if shelter is not None
        else (int(state.derived.shelter_capacity) if state.derived else None)
    )

    if day is None and not coarse:
        return ExpansionPhase.UNKNOWN, FieldProvenance.UNKNOWN, ["day and colony_phase unknown"]

    # Survival: day0 or no beds/shelter for living pawns.
    if day is not None and day <= 0:
        notes.append("day<=0 → SURVIVAL")
        return ExpansionPhase.SURVIVAL, FieldProvenance.DERIVED, notes
    if coarse == "day0":
        notes.append("derived.colony_phase=day0 → SURVIVAL")
        return ExpansionPhase.SURVIVAL, FieldProvenance.DERIVED, notes
    if living > 0 and bed_n is not None and bed_n < living:
        notes.append("beds < living → SURVIVAL")
        return ExpansionPhase.SURVIVAL, FieldProvenance.DERIVED, notes
    if living > 0 and shelter_n is not None and shelter_n <= 0:
        notes.append("no shelter → SURVIVAL")
        return ExpansionPhase.SURVIVAL, FieldProvenance.DERIVED, notes

    if day is not None and day < 5:
        notes.append("day<5 → STABILIZATION")
        return ExpansionPhase.STABILIZATION, FieldProvenance.DERIVED, notes
    if coarse == "early":
        notes.append("derived.colony_phase=early → STABILIZATION")
        return ExpansionPhase.STABILIZATION, FieldProvenance.DERIVED, notes

    if day is not None and day < 15:
        notes.append("day<15 → GROWTH")
        return ExpansionPhase.GROWTH, FieldProvenance.DERIVED, notes

    notes.append("day>=15 or established → SPECIALIZATION")
    return ExpansionPhase.SPECIALIZATION, FieldProvenance.DERIVED, notes


def _primary_candidate_id(local_map: LocalMapDossier | None) -> str | None:
    if local_map is None or not local_map.base_candidates:
        return None
    return local_map.base_candidates[0].candidate_id


def _build_districts(local_map: LocalMapDossier | None) -> list[DistrictPlan]:
    districts: list[DistrictPlan] = []
    if local_map is None or not local_map.base_candidates:
        districts.append(
            DistrictPlan(
                district_id="dist.general.unknown",
                kind=DistrictKind.UNKNOWN,
                label="Unbound general district",
                candidate_id=None,
                reasons=["No BaseSiteCandidate — districts unbound until map topology available"],
                risks=["COORDINATE_INVENTION_FORBIDDEN"],
                provenance=FieldProvenance.UNKNOWN,
            )
        )
        return districts

    primary = local_map.base_candidates[0]
    cid = primary.candidate_id
    districts.extend(
        [
            DistrictPlan(
                district_id="dist.housing.primary",
                kind=DistrictKind.HOUSING,
                label="Primary housing",
                candidate_id=cid,
                reasons=["Bound to top BaseSiteCandidate", *primary.reasons[:2]],
            ),
            DistrictPlan(
                district_id="dist.production.primary",
                kind=DistrictKind.PRODUCTION,
                label="Primary production",
                candidate_id=cid,
                reasons=["Co-locate crafting near housing candidate"],
            ),
            DistrictPlan(
                district_id="dist.storage.primary",
                kind=DistrictKind.STORAGE,
                label="Primary storage",
                candidate_id=cid,
                reasons=["Stockpile near production/housing"],
            ),
        ]
    )

    farm_cand = None
    for cand in local_map.base_candidates:
        if cand.fertility_score is not None and (
            farm_cand is None or (cand.fertility_score or 0) > (farm_cand.fertility_score or 0)
        ):
            farm_cand = cand
    if farm_cand is not None and farm_cand.fertility_score is not None and farm_cand.fertility_score > 0:
        districts.append(
            DistrictPlan(
                district_id="dist.farming.primary",
                kind=DistrictKind.FARMING,
                label="Farming district",
                candidate_id=farm_cand.candidate_id,
                reasons=[f"Highest fertility_score among candidates ({farm_cand.fertility_score})"],
            )
        )
    elif local_map.fertile_cell_count is not None and local_map.fertile_cell_count > 0:
        districts.append(
            DistrictPlan(
                district_id="dist.farming.primary",
                kind=DistrictKind.FARMING,
                label="Farming district",
                candidate_id=cid,
                reasons=["Fertile cells observed on map; bound to primary candidate"],
            )
        )

    defense_cand = None
    for cand in local_map.base_candidates:
        if cand.defense_score is not None and (
            defense_cand is None or (cand.defense_score or 0) > (defense_cand.defense_score or 0)
        ):
            defense_cand = cand
    choke_ids = [r.region_id for r in local_map.regions if r.kind.value == "CHOKE"]
    if defense_cand is not None or choke_ids:
        districts.append(
            DistrictPlan(
                district_id="dist.defense.primary",
                kind=DistrictKind.DEFENSE,
                label="Defense district",
                candidate_id=(defense_cand.candidate_id if defense_cand else cid),
                reasons=[
                    *(
                        [f"defense_score={defense_cand.defense_score}"]
                        if defense_cand and defense_cand.defense_score is not None
                        else []
                    ),
                    *( [f"chokepoint_regions={len(choke_ids)}"] if choke_ids else []),
                ],
                risks=["No forced killbox — geometry advisory only"],
            )
        )

    if local_map.base_candidates:
        power_cand = max(
            local_map.base_candidates,
            key=lambda c: c.power_score if c.power_score is not None else -1.0,
        )
        if power_cand.power_score is not None and power_cand.power_score >= 0:
            districts.append(
                DistrictPlan(
                    district_id="dist.power.primary",
                    kind=DistrictKind.POWER,
                    label="Power district",
                    candidate_id=power_cand.candidate_id,
                    reasons=[f"power_score={power_cand.power_score}"],
                )
            )

    return districts


def _material_budget(
    state: ColonyState,
    resources: ResourceDossier | None,
) -> MaterialBudgetSlice:
    wood = _resource_amount(state.resources, "wood", "Wood")
    steel = _resource_amount(state.resources, "steel", "Steel")
    components = _resource_amount(state.resources, "components", "Components", "component")

    wood_band = _band_from_resource_dossier(resources, "wood")
    if wood_band == ReserveBand.UNKNOWN:
        wood_band = _band_from_amount(wood, scarce=30, adequate=100, abundant=300)
    steel_band = _band_from_resource_dossier(resources, "steel")
    if steel_band == ReserveBand.UNKNOWN:
        steel_band = _band_from_amount(steel, scarce=20, adequate=80, abundant=200)
    component_band = _band_from_resource_dossier(resources, "components")
    if component_band == ReserveBand.UNKNOWN:
        component_band = _band_from_amount(components, scarce=2, adequate=8, abundant=20)

    wood_p = (
        FieldProvenance.OBSERVED if wood is not None else FieldProvenance.UNKNOWN
    )
    steel_p = FieldProvenance.OBSERVED if steel is not None else FieldProvenance.UNKNOWN
    comp_p = (
        FieldProvenance.OBSERVED if components is not None else FieldProvenance.UNKNOWN
    )
    return MaterialBudgetSlice(
        wood_band=wood_band,
        steel_band=steel_band,
        component_band=component_band,
        wood_amount=_pi(wood, wood_p, "resources.wood"),
        steel_amount=_pi(steel, steel_p, "resources.steel"),
        component_amount=_pi(components, comp_p, "resources.components"),
    )


def _labor_budget(state: ColonyState) -> LaborBudgetSlice:
    builders = int(state.derived.builder_candidates) if state.derived else None
    living = int(state.derived.living_colonists) if state.derived else len(state.living())
    if builders is None:
        pressure = SeverityBand.UNKNOWN
        notes = ["builder_candidates unknown"]
    elif builders <= 0:
        pressure = SeverityBand.CRITICAL
        notes = ["No builder-capable colonists (Construction skill threshold)"]
    elif builders == 1:
        pressure = SeverityBand.HIGH
        notes = ["Single builder — SPF labor risk"]
    elif living > 0 and builders / max(living, 1) < 0.34:
        pressure = SeverityBand.MEDIUM
        notes = ["Builder coverage thin vs population"]
    else:
        pressure = SeverityBand.LOW
        notes = ["Builder coverage adequate for advisory concurrency"]
    return LaborBudgetSlice(
        builder_candidates=_pi(
            builders,
            FieldProvenance.DERIVED if builders is not None else FieldProvenance.UNKNOWN,
            "derived.builder_candidates",
        ),
        living_colonists=_pi(living, FieldProvenance.DERIVED, "derived.living_colonists"),
        labor_pressure=pressure,
        notes=notes,
    )


def _count_unfinished(state: ColonyState) -> int:
    if state.derived is not None:
        return int(state.derived.unfinished_critical_construction or 0)
    return sum(1 for b in state.buildings if b.get("is_blueprint") or b.get("unfinished"))


def _has_growing_zone(state: ColonyState) -> bool:
    for zone in state.zones or []:
        if not isinstance(zone, dict):
            continue
        ztype = str(zone.get("type") or zone.get("zone_type") or "").lower()
        label = str(zone.get("label") or zone.get("name") or "").lower()
        if "growing" in ztype or "grow" in label:
            return True
    return False


def _has_bed_building(state: ColonyState) -> bool:
    return any("bed" in _building_def(b).lower() for b in state.buildings if isinstance(b, dict))


def _project(
    *,
    project_id: str,
    label: str,
    phase: ExpansionPhase,
    bucket: PortfolioBucket,
    status: ProjectStatus,
    depends_on: list[str] | None = None,
    district_id: str | None = None,
    candidate_id: str | None = None,
    prerequisite_ok: bool = True,
    impossible_reasons: list[str] | None = None,
    blocker_reasons: list[str] | None = None,
    material_notes: list[str] | None = None,
    labor_notes: list[str] | None = None,
    observed_unfinished_count: int = 0,
    reason_codes: list[str] | None = None,
) -> ConstructionProject:
    return ConstructionProject(
        project_id=project_id,
        label=label,
        phase=phase,
        bucket=bucket,
        status=status,
        depends_on=list(depends_on or []),
        district_id=district_id,
        candidate_id=candidate_id,
        prerequisite_ok=prerequisite_ok,
        impossible_reasons=list(impossible_reasons or []),
        blocker_reasons=list(blocker_reasons or []),
        material_notes=list(material_notes or []),
        labor_notes=list(labor_notes or []),
        observed_unfinished_count=observed_unfinished_count,
        reason_codes=list(reason_codes or []),
    )


def _apply_constraints(
    projects: list[ConstructionProject],
    *,
    material: MaterialBudgetSlice,
    labor: LaborBudgetSlice,
) -> tuple[list[ConstructionProject], ConstructionPortfolio]:
    """Push non-MUST work into DEFERRED when labor/materials are critical."""
    material_constraint = None
    component_constraint = None
    labor_constraint = None

    scarce_mats = [
        name
        for name, band in (
            ("wood", material.wood_band),
            ("steel", material.steel_band),
        )
        if band in {ReserveBand.CRITICAL, ReserveBand.SCARCE}
    ]
    if scarce_mats:
        material_constraint = f"Scarce materials: {', '.join(scarce_mats)}"
    if material.component_band in {ReserveBand.CRITICAL, ReserveBand.SCARCE}:
        component_constraint = f"Components {material.component_band.value}"
    if labor.labor_pressure in {SeverityBand.CRITICAL, SeverityBand.HIGH}:
        labor_constraint = f"Labor pressure {labor.labor_pressure.value}"

    adjusted: list[ConstructionProject] = []
    for proj in projects:
        bucket = proj.bucket
        status = proj.status
        blockers = list(proj.blocker_reasons)
        labor_notes = list(proj.labor_notes)
        material_notes = list(proj.material_notes)

        if not proj.prerequisite_ok or proj.status == ProjectStatus.IMPOSSIBLE:
            bucket = PortfolioBucket.DEFERRED
            status = ProjectStatus.IMPOSSIBLE if not proj.prerequisite_ok else status
        elif bucket != PortfolioBucket.MUST:
            if labor.labor_pressure == SeverityBand.CRITICAL:
                bucket = PortfolioBucket.DEFERRED
                status = ProjectStatus.DEFERRED
                blockers.append("NO_BUILDER_LABOR")
                labor_notes.append("Deferred — no builder candidates")
            elif (
                material.component_band == ReserveBand.CRITICAL
                and "component" in " ".join(proj.reason_codes).lower()
            ):
                bucket = PortfolioBucket.DEFERRED
                status = ProjectStatus.BLOCKED
                blockers.append("COMPONENTS_CRITICAL")
                material_notes.append("Deferred — components critical")
            elif scarce_mats and bucket == PortfolioBucket.LATER:
                bucket = PortfolioBucket.DEFERRED
                status = ProjectStatus.DEFERRED
                blockers.append("MATERIALS_SCARCE")
                material_notes.append(f"Deferred — scarce {', '.join(scarce_mats)}")

        adjusted.append(
            proj.model_copy(
                update={
                    "bucket": bucket,
                    "status": status,
                    "blocker_reasons": blockers,
                    "labor_notes": labor_notes,
                    "material_notes": material_notes,
                }
            )
        )

    portfolio = ConstructionPortfolio(
        must=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.MUST],
        next=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.NEXT],
        later=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.LATER],
        deferred=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.DEFERRED],
        material_constraint=material_constraint,
        component_constraint=component_constraint,
        labor_constraint=labor_constraint,
    )
    return adjusted, portfolio


_ESSENTIAL_PREFIXES = (
    "proj.shelter.",
    "proj.food.",
    "proj.finish.",
    "proj.power.generation",
    "proj.farm.",
    "proj.medical.",
)


def _is_essential_project(project_id: str) -> bool:
    return any(project_id.startswith(p) or project_id == p for p in _ESSENTIAL_PREFIXES)


def _fabrication_researched(state: ColonyState) -> bool:
    """True only when research payload explicitly lists Fabrication as done — never invent."""
    research = state.research if isinstance(state.research, dict) else {}
    finished = research.get("finished") or research.get("researched") or research.get("completed")
    if isinstance(finished, list):
        names = {str(x).lower() for x in finished}
        return "fabrication" in names or "machining" in names
    current = str(research.get("current") or research.get("project") or "").lower()
    # Current project is not completion.
    _ = current
    return False


def _rebuild_portfolio(
    projects: list[ConstructionProject],
    *,
    material_constraint: str | None = None,
    component_constraint: str | None = None,
    labor_constraint: str | None = None,
    wealth_constraint: str | None = None,
) -> ConstructionPortfolio:
    return ConstructionPortfolio(
        must=[p.project_id for p in projects if p.bucket == PortfolioBucket.MUST],
        next=[p.project_id for p in projects if p.bucket == PortfolioBucket.NEXT],
        later=[p.project_id for p in projects if p.bucket == PortfolioBucket.LATER],
        deferred=[p.project_id for p in projects if p.bucket == PortfolioBucket.DEFERRED],
        material_constraint=material_constraint,
        component_constraint=component_constraint,
        labor_constraint=labor_constraint,
        wealth_constraint=wealth_constraint,
    )


def _apply_concurrency_cap(
    projects: list[ConstructionProject],
    portfolio: ConstructionPortfolio,
    *,
    max_active_nonessential: int = 2,
) -> tuple[list[ConstructionProject], ConstructionPortfolio]:
    """Do not activate many expensive nonessential projects at once (M404)."""
    active_nonessential = [
        p
        for p in projects
        if p.bucket in {PortfolioBucket.MUST, PortfolioBucket.NEXT, PortfolioBucket.LATER}
        and not _is_essential_project(p.project_id)
        and "NONESSENTIAL" in p.reason_codes
    ]
    if len(active_nonessential) <= max_active_nonessential:
        return projects, portfolio

    keep_ids = {p.project_id for p in active_nonessential[:max_active_nonessential]}
    adjusted: list[ConstructionProject] = []
    for proj in projects:
        if proj.project_id in {p.project_id for p in active_nonessential} and proj.project_id not in keep_ids:
            adjusted.append(
                proj.model_copy(
                    update={
                        "bucket": PortfolioBucket.DEFERRED,
                        "status": ProjectStatus.DEFERRED,
                        "blocker_reasons": [*proj.blocker_reasons, "PORTFOLIO_CONCURRENCY"],
                    }
                )
            )
        else:
            adjusted.append(proj)
    return adjusted, _rebuild_portfolio(
        adjusted,
        material_constraint=portfolio.material_constraint,
        component_constraint=portfolio.component_constraint,
        labor_constraint=portfolio.labor_constraint,
        wealth_constraint=portfolio.wealth_constraint,
    )


def _apply_medical_crisis(
    projects: list[ConstructionProject],
    portfolio: ConstructionPortfolio,
    state: ColonyState,
) -> tuple[list[ConstructionProject], ConstructionPortfolio]:
    """Deprioritize nonessential construction during medical crisis (M405)."""
    derived = state.derived
    crisis = bool(derived and int(getattr(derived, "lethal_needs_pawns", 0) or 0) > 0)
    if not crisis:
        return projects, portfolio
    adjusted: list[ConstructionProject] = []
    for proj in projects:
        if proj.bucket == PortfolioBucket.MUST or _is_essential_project(proj.project_id):
            adjusted.append(proj)
            continue
        if proj.bucket in {PortfolioBucket.NEXT, PortfolioBucket.LATER} or "NONESSENTIAL" in proj.reason_codes:
            blockers = list(proj.blocker_reasons)
            if "MEDICAL_CRISIS" not in blockers:
                blockers.append("MEDICAL_CRISIS")
            adjusted.append(
                proj.model_copy(
                    update={
                        "bucket": PortfolioBucket.DEFERRED,
                        "status": ProjectStatus.DEFERRED,
                        "blocker_reasons": blockers,
                        "labor_notes": [*proj.labor_notes, "Deferred — medical crisis"],
                    }
                )
            )
        else:
            adjusted.append(proj)
    return adjusted, _rebuild_portfolio(
        adjusted,
        material_constraint=portfolio.material_constraint,
        component_constraint=portfolio.component_constraint,
        labor_constraint=portfolio.labor_constraint,
        wealth_constraint=portfolio.wealth_constraint,
    )


def analyze_construction(
    state: ColonyState,
    *,
    local_map: LocalMapDossier | None = None,
    resources: ResourceDossier | None = None,
    economy: EconomyDossier | None = None,
    observation_tick: int | None = None,
) -> ConstructionMasterPlan:
    """Build ConstructionMasterPlan + portfolio from observed/derived inputs only."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    notes: list[str] = []
    degraded = False

    phase, phase_prov, phase_notes = derive_expansion_phase(state)
    notes.extend(phase_notes)

    districts = _build_districts(local_map)
    primary_cid = _primary_candidate_id(local_map)
    if local_map is None:
        degraded = True
        notes.append("LOCAL_MAP missing — districts/candidate bindings degraded")

    material = _material_budget(state, resources)
    labor = _labor_budget(state)
    unfinished = _count_unfinished(state)
    living = int(state.derived.living_colonists) if state.derived else len(state.living())
    beds = int(state.derived.bed_capacity) if state.derived else None
    food_days = float(state.derived.food_days) if state.derived else None
    power_margin = state.derived.power_margin if state.derived else None

    housing = next((d for d in districts if d.kind == DistrictKind.HOUSING), None)
    farming = next((d for d in districts if d.kind == DistrictKind.FARMING), None)
    defense = next((d for d in districts if d.kind == DistrictKind.DEFENSE), None)
    power_dist = next((d for d in districts if d.kind == DistrictKind.POWER), None)
    storage = next((d for d in districts if d.kind == DistrictKind.STORAGE), None)

    projects: list[ConstructionProject] = []

    # --- SURVIVAL musts ---
    need_beds = beds is not None and living > 0 and beds < living
    if need_beds or phase == ExpansionPhase.SURVIVAL:
        projects.append(
            _project(
                project_id="proj.shelter.beds",
                label="Shelter beds for living colonists",
                phase=ExpansionPhase.SURVIVAL,
                bucket=PortfolioBucket.MUST if need_beds or not _has_bed_building(state) else PortfolioBucket.NEXT,
                status=ProjectStatus.PLANNED,
                district_id=housing.district_id if housing else None,
                candidate_id=housing.candidate_id if housing else primary_cid,
                reason_codes=["SHELTER", "BEDS"],
            )
        )

    if unfinished > 0:
        projects.append(
            _project(
                project_id="proj.finish.unfinished",
                label="Finish unfinished / blueprint construction",
                phase=ExpansionPhase.SURVIVAL,
                bucket=PortfolioBucket.MUST,
                status=ProjectStatus.ACTIVE_UNFINISHED,
                observed_unfinished_count=unfinished,
                candidate_id=primary_cid,
                reason_codes=["UNFINISHED_CRITICAL"],
            )
        )

    if food_days is not None and food_days < 2.0:
        projects.append(
            _project(
                project_id="proj.food.stockpile_access",
                label="Secure accessible food storage",
                phase=ExpansionPhase.SURVIVAL,
                bucket=PortfolioBucket.MUST,
                status=ProjectStatus.PLANNED,
                district_id=storage.district_id if storage else None,
                candidate_id=storage.candidate_id if storage else primary_cid,
                depends_on=[],
                reason_codes=["FOOD_BUFFER"],
            )
        )

    # Farming when fertility exists and no growing zone.
    fertile_ok = bool(
        (local_map and local_map.fertile_cell_count and local_map.fertile_cell_count > 0)
        or farming is not None
    )
    if fertile_ok and not _has_growing_zone(state):
        projects.append(
            _project(
                project_id="proj.farm.growing_zone",
                label="Establish growing zone on fertile candidate",
                phase=ExpansionPhase.STABILIZATION,
                bucket=PortfolioBucket.MUST if (food_days is not None and food_days < 3.0) else PortfolioBucket.NEXT,
                status=ProjectStatus.PLANNED,
                district_id=farming.district_id if farming else None,
                candidate_id=farming.candidate_id if farming else primary_cid,
                reason_codes=["GROWING", "FERTILITY"],
            )
        )
    elif not fertile_ok and phase in {ExpansionPhase.SURVIVAL, ExpansionPhase.STABILIZATION}:
        projects.append(
            _project(
                project_id="proj.farm.growing_zone",
                label="Growing zone (blocked — no fertility evidence)",
                phase=ExpansionPhase.STABILIZATION,
                bucket=PortfolioBucket.DEFERRED,
                status=ProjectStatus.IMPOSSIBLE,
                prerequisite_ok=False,
                impossible_reasons=["NO_FERTILE_EVIDENCE"],
                reason_codes=["GROWING", "IMPOSSIBLE_PREREQ"],
            )
        )

    # Power — margin unknown stays advisory; negative → MUST.
    if power_margin is not None and power_margin < 0:
        bucket = PortfolioBucket.MUST
        status = ProjectStatus.PLANNED
        impossible: list[str] = []
        prereq_ok = True
        # Geothermal only if vents observed; else generic power (no invented tech).
        geo = resources.geothermal_count if resources else None
        geo_status = resources.geothermal_status if resources else "UNKNOWN"
        if geo is not None and geo <= 0 and geo_status not in {"UNKNOWN", "NEEDS_PROBE"}:
            # Still allow non-geo power project.
            pass
        projects.append(
            _project(
                project_id="proj.power.generation",
                label="Restore positive power margin",
                phase=ExpansionPhase.STABILIZATION,
                bucket=bucket,
                status=status,
                district_id=power_dist.district_id if power_dist else None,
                candidate_id=power_dist.candidate_id if power_dist else primary_cid,
                prerequisite_ok=prereq_ok,
                impossible_reasons=impossible,
                reason_codes=["POWER", "component"],
                material_notes=["May need components — exact recipe UNKNOWN"],
            )
        )
    elif power_margin is None:
        notes.append("power_margin UNKNOWN — power project not forced")

    # Geothermal specialization — impossible when vents confirmed absent.
    if resources is not None:
        geo = resources.geothermal_count
        if geo is not None and geo <= 0 and resources.geothermal_provenance == FieldProvenance.OBSERVED:
            projects.append(
                _project(
                    project_id="proj.power.geothermal",
                    label="Geothermal power",
                    phase=ExpansionPhase.SPECIALIZATION,
                    bucket=PortfolioBucket.DEFERRED,
                    status=ProjectStatus.IMPOSSIBLE,
                    prerequisite_ok=False,
                    impossible_reasons=["NO_GEOTHERMAL_VENTS"],
                    reason_codes=["GEOTHERMAL", "IMPOSSIBLE_PREREQ"],
                )
            )
        elif geo is not None and geo > 0:
            projects.append(
                _project(
                    project_id="proj.power.geothermal",
                    label="Geothermal power on observed vents",
                    phase=ExpansionPhase.GROWTH,
                    bucket=PortfolioBucket.LATER,
                    status=ProjectStatus.PLANNED,
                    district_id=power_dist.district_id if power_dist else None,
                    candidate_id=power_dist.candidate_id if power_dist else primary_cid,
                    depends_on=(
                        ["proj.power.generation"]
                        if any(p.project_id == "proj.power.generation" for p in projects)
                        else []
                    ),
                    reason_codes=["GEOTHERMAL", "component"],
                )
            )

    # Defense geometry advisory (strategy only — combat frozen).
    defense_bucket = (
        PortfolioBucket.NEXT
        if phase in {ExpansionPhase.GROWTH, ExpansionPhase.SPECIALIZATION}
        else PortfolioBucket.LATER
    )
    projects.append(
        _project(
            project_id="proj.defense.chokepoint_prep",
            label="Prepare defensive geometry at chokepoint/candidate",
            phase=ExpansionPhase.GROWTH,
            bucket=defense_bucket,
            status=ProjectStatus.PLANNED,
            district_id=defense.district_id if defense else None,
            candidate_id=defense.candidate_id if defense else primary_cid,
            depends_on=["proj.shelter.beds"] if any(p.project_id == "proj.shelter.beds" for p in projects) else [],
            reason_codes=["DEFENSE_GEOMETRY"],
            material_notes=["No forced killbox; walls/barricades optional doctrine"],
        )
    )

    # Research bench — LATER / specialization; research prereqs UNKNOWN without tree ranking.
    projects.append(
        _project(
            project_id="proj.research.bench",
            label="Research infrastructure",
            phase=ExpansionPhase.SPECIALIZATION,
            bucket=PortfolioBucket.LATER if phase == ExpansionPhase.SPECIALIZATION else PortfolioBucket.DEFERRED,
            status=ProjectStatus.PLANNED if phase == ExpansionPhase.SPECIALIZATION else ProjectStatus.DEFERRED,
            candidate_id=primary_cid,
            reason_codes=["RESEARCH"],
            blocker_reasons=["RESEARCH_PREREQ_RANKING_DEFERRED"] if phase != ExpansionPhase.SPECIALIZATION else [],
        )
    )

    # Freezer / cold storage — blocked without positive power (M401).
    has_power = power_margin is not None and power_margin > 0
    projects.append(
        _project(
            project_id="proj.storage.freezer",
            label="Cold storage / freezer",
            phase=ExpansionPhase.GROWTH,
            bucket=PortfolioBucket.DEFERRED if not has_power else PortfolioBucket.LATER,
            status=ProjectStatus.IMPOSSIBLE if not has_power else ProjectStatus.PLANNED,
            district_id=storage.district_id if storage else None,
            candidate_id=storage.candidate_id if storage else primary_cid,
            prerequisite_ok=has_power,
            depends_on=["proj.power.generation"] if not has_power else [],
            impossible_reasons=[] if has_power else ["NO_POWER_FOR_FREEZER"],
            reason_codes=["FREEZER", "POWER_PREREQ"],
            blocker_reasons=[] if has_power else ["POWER_PREREQ"],
            material_notes=["Blocked until power margin positive — no invented recipe"],
        )
    )

    # Fabrication bench — deferred without observed research completion (M402).
    fab_researched = _fabrication_researched(state)
    projects.append(
        _project(
            project_id="proj.production.fabrication",
            label="Fabrication bench",
            phase=ExpansionPhase.SPECIALIZATION,
            bucket=PortfolioBucket.LATER if fab_researched else PortfolioBucket.DEFERRED,
            status=ProjectStatus.PLANNED if fab_researched else ProjectStatus.DEFERRED,
            candidate_id=primary_cid,
            prerequisite_ok=fab_researched,
            impossible_reasons=[] if fab_researched else ["RESEARCH_PREREQ_FABRICATION"],
            reason_codes=["FABRICATION", "RESEARCH", "component"],
            blocker_reasons=[] if fab_researched else ["RESEARCH_PREREQ_FABRICATION"],
            material_notes=["Exact component cost UNKNOWN until recipe exposed"],
        )
    )

    # Optional nonessential luxury projects (portfolio concurrency — M404).
    for lux_id, lux_label in (
        ("proj.luxury.sculpture_garden", "Sculpture garden"),
        ("proj.luxury.grand_dining", "Grand dining room"),
        ("proj.luxury.recreation_room", "Recreation room"),
        ("proj.luxury.throne_room", "Throne room"),
        ("proj.luxury.hospitality_suite", "Hospitality suite"),
    ):
        projects.append(
            _project(
                project_id=lux_id,
                label=lux_label,
                phase=ExpansionPhase.SPECIALIZATION,
                bucket=PortfolioBucket.LATER,
                status=ProjectStatus.PLANNED,
                candidate_id=primary_cid,
                reason_codes=["LUXURY", "NONESSENTIAL", "component"],
                material_notes=["Nonessential — defer under component/labor crisis"],
            )
        )

    # Wealth soft constraint from economy if present.
    wealth_constraint = None
    if economy is not None:
        posture = economy.wealth_defense.posture
        posture_s = str(getattr(posture, "value", posture))
        if posture_s in {"WEALTH_AHEAD", "DEFENSE_THIN"}:
            wealth_constraint = f"Wealth/defense posture {posture_s} — defer luxury builds"

    adjusted, portfolio = _apply_constraints(projects, material=material, labor=labor)
    adjusted, portfolio = _apply_concurrency_cap(adjusted, portfolio)
    adjusted, portfolio = _apply_medical_crisis(adjusted, portfolio, state)
    if wealth_constraint:
        portfolio = portfolio.model_copy(update={"wealth_constraint": wealth_constraint})
        # Soft-defer specialization research if wealth ahead of defense.
        new_adj: list[ConstructionProject] = []
        for proj in adjusted:
            if proj.project_id == "proj.research.bench" and proj.bucket != PortfolioBucket.MUST:
                new_adj.append(
                    proj.model_copy(
                        update={
                            "bucket": PortfolioBucket.DEFERRED,
                            "status": ProjectStatus.DEFERRED,
                            "blocker_reasons": [*proj.blocker_reasons, "WEALTH_DEFENSE_IMBALANCE"],
                        }
                    )
                )
            else:
                new_adj.append(proj)
        adjusted = new_adj
        portfolio = ConstructionPortfolio(
            must=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.MUST],
            next=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.NEXT],
            later=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.LATER],
            deferred=[p.project_id for p in adjusted if p.bucket == PortfolioBucket.DEFERRED],
            material_constraint=portfolio.material_constraint,
            component_constraint=portfolio.component_constraint,
            labor_constraint=portfolio.labor_constraint,
            wealth_constraint=wealth_constraint,
        )

    edges: list[tuple[str, str]] = []
    ids = {p.project_id for p in adjusted}
    for proj in adjusted:
        for dep in proj.depends_on:
            if dep in ids:
                edges.append((dep, proj.project_id))

    adjusted = annotate_deferred_reasons(adjusted)
    portfolio = _rebuild_portfolio(
        adjusted,
        material_constraint=portfolio.material_constraint,
        component_constraint=portfolio.component_constraint,
        labor_constraint=portfolio.labor_constraint,
        wealth_constraint=portfolio.wealth_constraint,
    )

    coarse = getattr(state.derived, "colony_phase", None) if state.derived else None
    return ConstructionMasterPlan(
        observation_tick=tick,
        current_phase=phase,
        phase_provenance=phase_prov,
        coarse_colony_phase=str(coarse) if coarse else None,
        districts=districts,
        projects=adjusted,
        portfolio=portfolio,
        material_budget=material,
        labor_budget=labor,
        unfinished_observed=_pi(
            unfinished,
            FieldProvenance.DERIVED,
            "derived.unfinished_critical_construction",
        ),
        dependency_edges=edges,
        degraded=degraded,
        notes=notes,
    )


def planner_construction_view(plan: ConstructionMasterPlan) -> dict[str, Any]:
    """Compact planner view: IDs + buckets only (no cells)."""
    by_id = {p.project_id: p for p in plan.projects}
    def _rows(ids: list[str]) -> list[dict[str, Any]]:
        rows = []
        for pid in ids:
            proj = by_id.get(pid)
            if proj is None:
                continue
            rows.append(
                {
                    "project_id": proj.project_id,
                    "label": proj.label,
                    "status": proj.status.value,
                    "district_id": proj.district_id,
                    "candidate_id": proj.candidate_id,
                    "depends_on": list(proj.depends_on),
                    "impossible_reasons": list(proj.impossible_reasons),
                }
            )
        return rows

    return {
        "current_phase": plan.current_phase.value,
        "must": _rows(plan.portfolio.must),
        "next": _rows(plan.portfolio.next),
        "later": _rows(plan.portfolio.later),
        "deferred": _rows(plan.portfolio.deferred),
        "districts": [
            {
                "district_id": d.district_id,
                "kind": d.kind.value,
                "candidate_id": d.candidate_id,
                "label": d.label,
            }
            for d in plan.districts
        ],
        "constraints": {
            "material": plan.portfolio.material_constraint,
            "component": plan.portfolio.component_constraint,
            "labor": plan.portfolio.labor_constraint,
            "wealth": plan.portfolio.wealth_constraint,
        },
    }
