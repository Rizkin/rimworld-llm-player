"""Build CouncilSnapshot from ColonyState. Dossier/map analysis are reusable derivations only."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from rimplayer.council.models import (
    ALL_BUDGET_KEYS,
    CAPACITY_BUDGET_KEYS,
    PHYSICAL_BUDGET_KEYS,
    BudgetQuantity,
    CouncilSnapshot,
    CoverageStatus,
    DomainCoverage,
    MapStrategicSummary,
    PawnStrategicProfile,
    ResourceBudgets,
)
from rimplayer.grand_strategy.dossier import GrandStrategyDossier, personality_version
from rimplayer.grand_strategy.map_analysis import StrategicMapAnalysis, analyze_map
from rimplayer.state import ColonyState


def make_snapshot_id(*, run_id: str, cycle_id: str) -> str:
    """Capture identity. Day 5 and Day 10 differ even when material state matches."""
    safe_run = run_id.strip().replace(" ", "-")
    safe_cycle = cycle_id.strip().replace(" ", "-")
    return f"council-{safe_run}-{safe_cycle}"


def _stable_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def compute_material_hash(
    *,
    timeline_id: str,
    map_id: int | None,
    population_ids: list[int],
    personality_version_value: str,
    material_state: dict[str, Any],
) -> str:
    payload = {
        "timeline_id": timeline_id,
        "map_id": map_id,
        "population_ids": list(population_ids),
        "personality_version": personality_version_value,
        "material": material_state,
    }
    return _stable_hash(payload)


def compute_observation_hash(normalized_payload: dict[str, Any]) -> str:
    return _stable_hash(normalized_payload)


def empty_unknown_budgets() -> ResourceBudgets:
    return ResourceBudgets(
        quantities=[BudgetQuantity(key=key, unknown=True) for key in ALL_BUDGET_KEYS]
    )


def _resource_from_state(state: ColonyState, *names: str) -> float | None:
    resources = state.resources or {}
    for name in names:
        if name in resources:
            try:
                return float(resources[name])
            except (TypeError, ValueError):
                continue
        for key, value in resources.items():
            if str(key).lower() == name.lower():
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
    return None


def _budgets_from_state(state: ColonyState) -> ResourceBudgets:
    derived = state.derived
    food: float | None = float(derived.food_days) if derived.food_days is not None else None
    if food is None:
        food = _resource_from_state(state, "food_reserve", "Food")
    medicine: float | None = float(derived.medicine) if derived.medicine is not None else None
    if medicine is None:
        medicine = _resource_from_state(state, "medicine", "Medicine")
    power = derived.power_margin
    if power is None and isinstance(state.power, dict) and "margin" in state.power:
        try:
            power = float(state.power["margin"])
        except (TypeError, ValueError):
            power = None
    physical: dict[str, float | None] = {
        "steel": _resource_from_state(state, "steel", "Steel", "metal"),
        "components": _resource_from_state(state, "ComponentIndustrial", "components", "Component"),
        "wood": _resource_from_state(state, "wood", "Wood", "timber"),
        "medicine": medicine,
        "food_reserve": food,
        "power_margin": power,
    }
    quantities: list[BudgetQuantity] = []
    for key in PHYSICAL_BUDGET_KEYS:
        value = physical.get(key)
        if value is None:
            quantities.append(BudgetQuantity(key=key, unknown=True))
        else:
            quantities.append(BudgetQuantity(key=key, amount=float(value), unknown=False))
    # Capacities: only combat_capable is observed as a count; others stay unknown.
    combat = float(derived.combat_capable_colonists) if derived.combat_capable_colonists else None
    for key in CAPACITY_BUDGET_KEYS:
        if key == "combat_capacity" and combat is not None:
            quantities.append(BudgetQuantity(key=key, amount=combat, unknown=False))
        else:
            quantities.append(BudgetQuantity(key=key, unknown=True))
    return ResourceBudgets(quantities=quantities)


def _population_ids(state: ColonyState) -> list[int]:
    ids: list[int] = []
    for pawn in state.pawns:
        if not isinstance(pawn, dict):
            continue
        raw = pawn.get("id", pawn.get("pawn_id"))
        if raw is None:
            continue
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    return sorted(ids)


def _work_flags(pawn: dict[str, Any]) -> list[str]:
    flags: list[str] = []
    work = pawn.get("work_types") or pawn.get("work") or pawn.get("work_capabilities") or []
    if isinstance(work, list):
        for item in work:
            if isinstance(item, str) and item.strip():
                flags.append(item.strip().lower())
    skills = pawn.get("skills") or []
    if isinstance(skills, list):
        for item in skills:
            if isinstance(item, dict):
                name = str(item.get("defName") or item.get("name") or "").lower()
                level = item.get("level")
                try:
                    if name and level is not None and float(level) >= 8:
                        flags.append(f"skilled:{name}")
                except (TypeError, ValueError):
                    continue
            elif isinstance(item, str):
                flags.append(item.lower())
    return flags


def build_pawn_profiles(state: ColonyState) -> list[PawnStrategicProfile]:
    """Python-calculated workforce capacities. No pawn-id job assignment."""
    doctor_count = 0
    combat_count = 0
    grower_count = 0
    cook_count = 0
    builder_count = 0
    for pawn in state.pawns:
        if not isinstance(pawn, dict):
            continue
        flags = _work_flags(pawn)
        joined = " ".join(flags)
        if "doctor" in joined or "medicine" in joined:
            doctor_count += 1
        if "shoot" in joined or "melee" in joined or "violent" in joined or "combat" in joined:
            combat_count += 1
        if "grow" in joined or "plant" in joined:
            grower_count += 1
        if "cook" in joined:
            cook_count += 1
        if "construct" in joined or "build" in joined:
            builder_count += 1
    # Prefer derived counters when present.
    derived = state.derived
    if derived.doctor_candidates:
        doctor_count = derived.doctor_candidates
    if derived.combat_capable_colonists:
        combat_count = derived.combat_capable_colonists
    if derived.grower_candidates:
        grower_count = derived.grower_candidates
    if derived.cook_candidates:
        cook_count = derived.cook_candidates
    if derived.builder_candidates:
        builder_count = derived.builder_candidates

    profiles = [
        PawnStrategicProfile(
            role_key="doctor",
            count=doctor_count,
            flags=["SOLE_CAPABLE_DOCTOR"] if doctor_count == 1 else [],
            capacity_domain="medical_capacity",
        ),
        PawnStrategicProfile(
            role_key="combat",
            count=combat_count,
            flags=["SOLE_COMBAT_CAPABLE"] if combat_count == 1 else [],
            capacity_domain="combat_capacity",
        ),
        PawnStrategicProfile(
            role_key="grower",
            count=grower_count,
            flags=[],
            capacity_domain="growing_capacity",
        ),
        PawnStrategicProfile(
            role_key="cook",
            count=cook_count,
            flags=[],
            capacity_domain="cooking_capacity",
        ),
        PawnStrategicProfile(
            role_key="builder",
            count=builder_count,
            flags=[],
            capacity_domain="construction_capacity",
        ),
    ]
    return profiles


def _map_summary_from_analysis(analysis: StrategicMapAnalysis | None) -> MapStrategicSummary:
    if analysis is None:
        return MapStrategicSummary(
            coverage=CoverageStatus.UNKNOWN,
            missing=["strategic_map_analysis", "reliable_chokepoint_detection"],
        )
    missing: list[str] = []
    if not analysis.weak_approaches:
        missing.append("reliable_chokepoint_detection")
    if not analysis.defensive_zones:
        missing.append("defensive_zones")
    coverage = CoverageStatus.PARTIAL if missing else CoverageStatus.COMPLETE
    if not any(
        [
            analysis.expansion_zones,
            analysis.agricultural_zones,
            analysis.defensive_zones,
            analysis.resource_clusters,
        ]
    ):
        coverage = CoverageStatus.UNKNOWN
        missing.append("map_zone_projection")
    return MapStrategicSummary(
        expansion_zones=list(analysis.expansion_zones),
        agricultural_zones=list(analysis.agricultural_zones),
        defensive_zones=list(analysis.defensive_zones),
        weak_approaches=list(analysis.weak_approaches),
        resource_clusters=list(analysis.resource_clusters),
        geothermal=list(analysis.geothermal),
        missing=missing,
        coverage=coverage,
    )


def _domain(
    name: str,
    *,
    coverage: CoverageStatus,
    sources: list[str],
    observed: list[str],
    expected: list[str],
) -> DomainCoverage:
    missing = [field for field in expected if field not in observed]
    if missing and coverage == CoverageStatus.COMPLETE:
        coverage = CoverageStatus.PARTIAL
    if not observed:
        coverage = CoverageStatus.UNKNOWN
    return DomainCoverage(
        domain=name,
        coverage=coverage,
        sources=sources,
        observed_fields=observed,
        expected_fields=expected,
        missing=missing,
    )


def validate_snapshot_gate(snapshot: CouncilSnapshot) -> tuple[bool, str | None]:
    """Critical gate before any provider call."""
    if not snapshot.timeline_id.strip():
        return False, "COUNCIL_SNAPSHOT_INVALID:missing_timeline"
    if snapshot.map_id is None:
        return False, "COUNCIL_SNAPSHOT_INVALID:missing_map_id"
    if snapshot.current_tick < 0:
        return False, "COUNCIL_SNAPSHOT_INVALID:bad_tick"
    if snapshot.population_count <= 0 or not snapshot.population_ids:
        return False, "COUNCIL_SNAPSHOT_INVALID:incoherent_population"
    # Basic survival resources: at least one of food/medicine/power observed or unknown-marked.
    survival_keys = ("food_reserve", "medicine", "power_margin")
    if all(snapshot.budgets.is_unknown(key) for key in survival_keys):
        return False, "COUNCIL_SNAPSHOT_INVALID:no_survival_resources"
    return True, None


def build_council_snapshot(
    *,
    state: ColonyState,
    run_id: str,
    cycle_id: str,
    timeline_id: str,
    personality_version_value: str,
    dossier: GrandStrategyDossier | None = None,
) -> CouncilSnapshot:
    """ColonyState is the only authoritative raw source.

    build_dossier / analyze_map are reusable derivations. On disagreement, keep
    canonical observation and mark derived field UNKNOWN/PARTIAL.
    """
    population_ids = _population_ids(state)
    map_id = state.map_id
    current_tick = int(state.game_tick)
    colony_day = float(state.day)
    derived = state.derived

    # Canonical observations from ColonyState.
    food_days = float(derived.food_days) if derived.food_days is not None else None
    medicine_reserve = float(derived.medicine) if derived.medicine is not None else None
    power_margin = derived.power_margin
    hostile_count = int(derived.hostile_count or len(state.hostiles))
    combat_capable = int(derived.combat_capable_colonists)
    bleeding = int(derived.bleeding_count)
    doctors = int(derived.doctor_candidates)
    beds = int(derived.bed_capacity)
    unfinished_critical = int(derived.unfinished_critical_construction)
    research_current = None
    if isinstance(state.research, dict):
        current = state.research.get("current") or state.research.get("project")
        if isinstance(current, str) and current.strip():
            research_current = current.strip()

    # Derivations — never override ColonyState on conflict.
    map_analysis = None
    try:
        map_dossier = analyze_map(state)
        map_analysis = map_dossier.analysis
        biome = map_dossier.biome
    except Exception:
        map_dossier = None
        biome = None

    map_summary = _map_summary_from_analysis(map_analysis)
    if biome:
        map_summary = map_summary.model_copy(update={"biome": biome})

    # If dossier disagrees with ColonyState on population/map/tick, keep state and mark PARTIAL.
    coverage: list[DomainCoverage] = []
    identity_observed = ["timeline_id", "map_id", "current_tick", "population_ids"]
    identity_missing: list[str] = []
    if dossier is not None:
        if dossier.map_id is not None and map_id is not None and dossier.map_id != map_id:
            identity_missing.append("dossier_map_id_disagreement")
        if list(dossier.timeline_id) and dossier.timeline_id != timeline_id:
            identity_missing.append("dossier_timeline_disagreement")
        dossier_pop = sorted(pawn.pawn_id for pawn in dossier.pawns)
        if dossier_pop and dossier_pop != population_ids:
            identity_missing.append("dossier_population_disagreement")
        # Prefer ColonyState food/medicine/power when both present.
        if dossier.food.food_days is not None and food_days is not None:
            if abs(float(dossier.food.food_days) - float(food_days)) > 1e-6:
                identity_missing.append("dossier_food_disagreement")
        if dossier.medicine.medicine is not None and medicine_reserve is not None:
            if abs(float(dossier.medicine.medicine) - float(medicine_reserve)) > 1e-6:
                identity_missing.append("dossier_medicine_disagreement")

    coverage.append(
        _domain(
            "identity",
            coverage=CoverageStatus.PARTIAL if identity_missing else CoverageStatus.COMPLETE,
            sources=["ColonyState"],
            observed=identity_observed,
            expected=["timeline_id", "map_id", "current_tick", "population_ids", "personality_version"],
        ).model_copy(update={"missing": identity_missing})
    )

    food_observed = ["food_days"] if food_days is not None else []
    coverage.append(
        _domain(
            "food",
            coverage=CoverageStatus.COMPLETE if food_days is not None else CoverageStatus.UNKNOWN,
            sources=["ColonyState.derived"],
            observed=food_observed,
            expected=["food_days", "edible_nutrition"],
        )
    )
    med_observed = ["medicine"] if medicine_reserve is not None else []
    if bleeding:
        med_observed.append("bleeding")
    if doctors:
        med_observed.append("doctors")
    coverage.append(
        _domain(
            "medical",
            coverage=CoverageStatus.PARTIAL if med_observed else CoverageStatus.UNKNOWN,
            sources=["ColonyState.derived"],
            observed=med_observed,
            expected=["medicine", "bleeding", "doctors"],
        )
    )
    power_observed = ["power_margin"] if power_margin is not None else []
    coverage.append(
        _domain(
            "power",
            coverage=CoverageStatus.COMPLETE if power_margin is not None else CoverageStatus.UNKNOWN,
            sources=["ColonyState.derived", "ColonyState.power"],
            observed=power_observed,
            expected=["power_margin"],
        )
    )
    map_cov = map_summary.coverage
    coverage.append(
        DomainCoverage(
            domain="map",
            coverage=map_cov,
            sources=["analyze_map"] if map_analysis is not None else [],
            observed_fields=[
                name
                for name, value in (
                    ("expansion_zones", map_summary.expansion_zones),
                    ("agricultural_zones", map_summary.agricultural_zones),
                    ("defensive_zones", map_summary.defensive_zones),
                )
                if value
            ],
            expected_fields=[
                "expansion_zones",
                "agricultural_zones",
                "defensive_zones",
                "reliable_chokepoint_detection",
            ],
            missing=list(map_summary.missing),
        )
    )
    coverage.append(
        _domain(
            "workforce",
            coverage=CoverageStatus.PARTIAL if population_ids else CoverageStatus.UNKNOWN,
            sources=["ColonyState.pawns", "ColonyState.derived"],
            observed=["population_ids", "pawn_profiles"],
            expected=["population_ids", "doctor_candidates", "combat_capable"],
        )
    )

    budgets = _budgets_from_state(state)
    pawn_profiles = build_pawn_profiles(state)

    # Optional dossier-only summaries (never override numeric ColonyState fields).
    defense_summary = ""
    food_summary = ""
    medical_summary = ""
    power_summary = ""
    environment_summary = ""
    research_summary = ""
    diplomacy_summary = ""
    economy_summary = ""
    infrastructure_summary = ""
    resources_summary = f"{len(state.resources)} resource keys"
    wealth = None
    silver = None
    factions: list[str] = []
    major_events: list[str] = []
    risks: list[str] = []
    if dossier is not None:
        defense_summary = dossier.defense.summary
        food_summary = dossier.food.summary
        medical_summary = dossier.medicine.summary
        power_summary = dossier.power.summary
        if dossier.environment is not None:
            env = dossier.environment
            environment_summary = f"{env.biome}; {env.temperature}; grow={env.growing_season}"
        research_summary = dossier.research.summary
        diplomacy_summary = dossier.diplomacy.summary
        economy_summary = dossier.economy.summary
        infrastructure_summary = dossier.infrastructure.summary
        resources_summary = f"{len(dossier.resources.lines)} resource lines"
        wealth = dossier.economy.wealth
        silver = dossier.economy.silver
        factions = list(dossier.diplomacy.factions)
        major_events = [item.summary for item in dossier.major_events[:12]]
        risks = [f"{item.severity}:{item.title}" for item in dossier.current_risks[:12]]
        if research_current is None:
            research_current = dossier.research.current
        # Beds / unfinished from derived if zero but dossier has values — only fill when state empty.
        if beds == 0 and dossier.infrastructure.beds:
            beds = int(dossier.infrastructure.beds)
            coverage.append(
                DomainCoverage(
                    domain="infrastructure_derived",
                    coverage=CoverageStatus.PARTIAL,
                    sources=["GrandStrategyDossier"],
                    observed_fields=["beds"],
                    expected_fields=["beds", "unfinished_critical"],
                    missing=["colony_state_beds"],
                )
            )
        if unfinished_critical == 0 and dossier.infrastructure.unfinished_critical:
            unfinished_critical = int(dossier.infrastructure.unfinished_critical)

    summaries = [
        defense_summary,
        food_summary,
        medical_summary,
        power_summary,
        environment_summary,
        infrastructure_summary,
        research_summary,
        diplomacy_summary,
        economy_summary,
    ]
    global_summary = "; ".join(part for part in summaries if part)[:800] or (
        f"colony tick={current_tick} pop={len(population_ids)} hostiles={hostile_count}"
    )

    material_state = {
        "food_days": food_days,
        "medicine_reserve": medicine_reserve,
        "power_margin": power_margin,
        "hostile_count": hostile_count,
        "combat_capable": combat_capable,
        "bleeding": bleeding,
        "doctors": doctors,
        "beds": beds,
        "unfinished_critical": unfinished_critical,
        "research_current": research_current,
        "budgets": [q.model_dump(mode="json") for q in budgets.quantities],
        "pawn_profiles": [p.model_dump(mode="json") for p in pawn_profiles],
    }
    material_hash = compute_material_hash(
        timeline_id=timeline_id,
        map_id=map_id,
        population_ids=population_ids,
        personality_version_value=personality_version_value,
        material_state=material_state,
    )
    snapshot_id = make_snapshot_id(run_id=run_id, cycle_id=cycle_id)

    observation_payload = {
        "snapshot_id": snapshot_id,
        "run_id": run_id,
        "cycle_id": cycle_id,
        "timeline_id": timeline_id,
        "map_id": map_id,
        "current_tick": current_tick,
        "colony_day": colony_day,
        "population_ids": population_ids,
        "personality_version": personality_version_value,
        "material": material_state,
        "global_summary": global_summary,
        "map_summary": map_summary.model_dump(mode="json"),
        "coverage": [c.model_dump(mode="json") for c in coverage],
        "major_events": major_events,
        "risks": risks,
    }
    observation_hash = compute_observation_hash(observation_payload)

    snapshot = CouncilSnapshot(
        snapshot_id=snapshot_id,
        run_id=run_id,
        cycle_id=cycle_id,
        material_hash=material_hash,
        observation_hash=observation_hash,
        timeline_id=timeline_id,
        map_id=map_id,
        current_tick=current_tick,
        colony_day=colony_day,
        population_ids=list(population_ids),
        personality_version=personality_version_value,
        population_count=len(population_ids),
        global_summary=global_summary,
        budgets=budgets,
        food_days=food_days,
        medicine_reserve=medicine_reserve,
        power_margin=power_margin,
        hostile_count=hostile_count,
        combat_capable=combat_capable,
        bleeding=bleeding,
        doctors=doctors,
        beds=beds,
        unfinished_critical=unfinished_critical,
        research_current=research_current,
        wealth=wealth,
        silver=silver,
        factions=factions,
        major_event_summaries=major_events,
        risk_summaries=risks,
        defense_summary=defense_summary,
        food_summary=food_summary,
        medical_summary=medical_summary,
        power_summary=power_summary,
        environment_summary=environment_summary,
        research_summary=research_summary,
        diplomacy_summary=diplomacy_summary,
        economy_summary=economy_summary,
        infrastructure_summary=infrastructure_summary,
        resources_summary=resources_summary,
        coverage=coverage,
        pawn_profiles=pawn_profiles,
        map_summary=map_summary,
    )
    ok, reason = validate_snapshot_gate(snapshot)
    return snapshot.model_copy(update={"snapshot_valid": ok, "invalid_reason": reason})


def project_council_snapshot(
    dossier: GrandStrategyDossier,
    *,
    state: ColonyState | None = None,
    run_id: str | None = None,
    cycle_id: str | None = None,
) -> CouncilSnapshot:
    """Compatibility wrapper. Prefer build_council_snapshot(state=...).

    When state is omitted, reconstruct a minimal ColonyState from the dossier so
    ColonyState remains the projection authority shape.
    """
    if state is None:
        state = ColonyState(
            game_tick=dossier.current_tick,
            day=int(dossier.colony_day),
            map_id=dossier.map_id,
            pawns=[
                {
                    "id": pawn.pawn_id,
                    "name": pawn.name,
                    "skills": pawn.skills,
                    "traits": pawn.traits,
                    "work_types": pawn.work_capabilities,
                }
                for pawn in dossier.pawns
            ],
            resources={line.name: line.amount for line in dossier.resources.lines},
        )
        state.derived.food_days = float(dossier.food.food_days) if dossier.food.food_days is not None else 0.0
        state.derived.medicine = float(dossier.medicine.medicine) if dossier.medicine.medicine is not None else 0.0
        state.derived.power_margin = dossier.power.margin
        state.derived.hostile_count = int(dossier.defense.hostile_count)
        state.derived.combat_capable_colonists = int(dossier.defense.combat_capable)
        state.derived.bleeding_count = int(dossier.medicine.bleeding)
        state.derived.doctor_candidates = int(dossier.medicine.doctors)
        state.derived.bed_capacity = int(dossier.infrastructure.beds)
        state.derived.unfinished_critical_construction = int(dossier.infrastructure.unfinished_critical)
        state.derived.living_colonists = len(dossier.pawns)
    version = personality_version(dossier.user_personality)
    return build_council_snapshot(
        state=state,
        run_id=run_id or dossier.run_id,
        cycle_id=cycle_id or f"tick-{dossier.current_tick}",
        timeline_id=dossier.timeline_id,
        personality_version_value=version,
        dossier=dossier,
    )


def assert_snapshot_identity_stable(original: CouncilSnapshot, other: CouncilSnapshot) -> None:
    if original.snapshot_id != other.snapshot_id:
        raise AssertionError("snapshot_id mutated")
    if original.material_hash != other.material_hash:
        raise AssertionError("material_hash mutated")
    if original.timeline_id != other.timeline_id:
        raise AssertionError("timeline_id mutated")
    if original.map_id != other.map_id:
        raise AssertionError("map_id mutated")
    if original.current_tick != other.current_tick:
        raise AssertionError("current_tick mutated")
    if list(original.population_ids) != list(other.population_ids):
        raise AssertionError("population_ids mutated")
    if original.personality_version != other.personality_version:
        raise AssertionError("personality_version mutated")
