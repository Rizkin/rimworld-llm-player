"""StrategicSynthesis analyzer (WAVE 3 / Agent K — J001–J008).

Derives evidence-backed SWOT / constraints from WAVE 1–2 dossiers only.
Never invents DLC/ideology precepts, travel costs, or raid-point math.
"""

from __future__ import annotations

from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    ReserveBand,
    ResourceBand,
    SeverityBand,
)
from rimplayer.intelligence.models.defense import DefenseProgression
from rimplayer.intelligence.models.dlc import ProgressionPosture
from rimplayer.intelligence.models.human_capital import RoleCoverage
from rimplayer.intelligence.models.synthesis import (
    StrategicItem,
    StrategicQuestion,
    StrategicSynthesis,
    SynthesisItemKind,
)
from rimplayer.intelligence.models.wildlife import HuntClass, PredatorRiskBand
from rimplayer.intelligence.models.world import FactionPosture, QuestOpportunityBand
from rimplayer.models import FoodBand

_CRITICAL_FOOD = frozenset({FoodBand.CRITICAL})
_SCARCE_FOOD = frozenset({FoodBand.LOW, FoodBand.CRITICAL})
_OK_FOOD = frozenset({FoodBand.BUILD_BUFFER, FoodBand.STABLE})


def synthesize(bundle: IntelligenceBundle) -> StrategicSynthesis:
    """Build StrategicSynthesis from an IntelligenceBundle (read-only)."""
    tick = int(bundle.observation_tick or 0)
    strengths: list[StrategicItem] = []
    weaknesses: list[StrategicItem] = []
    opportunities: list[StrategicItem] = []
    threats: list[StrategicItem] = []
    hard_constraints: list[StrategicItem] = []
    spfs: list[StrategicItem] = []
    dependencies: list[StrategicItem] = []
    bottlenecks: list[StrategicItem] = []
    questions: list[StrategicQuestion] = []
    degraded: list[str] = []
    notes: list[str] = [
        "Evidence-backed synthesis only; UNKNOWN/NOT_EXPOSED domains stay degraded.",
        "No ActionIntent / RIMAPI writes from intelligence.",
    ]

    _from_economy(
        bundle,
        tick,
        strengths,
        weaknesses,
        threats,
        bottlenecks,
        dependencies,
        degraded,
    )
    _from_human_capital(bundle, tick, strengths, weaknesses, spfs, opportunities, questions)
    _from_map_resources(bundle, tick, strengths, weaknesses, opportunities, questions, degraded)
    _from_defense_wildlife(bundle, tick, strengths, weaknesses, threats, opportunities, questions, degraded)
    _from_construction(bundle, tick, opportunities, dependencies, bottlenecks)
    _from_world(bundle, tick, opportunities, threats, hard_constraints, questions, degraded)
    _from_dlc(bundle, tick, hard_constraints, questions, degraded)
    _from_calendar(bundle, tick, threats, opportunities)

    if not any(
        (
            bundle.economy,
            bundle.human_capital,
            bundle.local_map,
            bundle.resources,
            bundle.world,
            bundle.construction,
            bundle.defense,
        )
    ):
        degraded.append("ALL")
        notes.append("Empty bundle — baseline Grand fallback expected.")
        questions.append(
            StrategicQuestion(
                question_id="q.empty_bundle",
                question="What colony facts are available for strategic planning?",
                evidence_gap="IntelligenceBundle had no domain dossiers.",
                rag_topics=["colony_startup", "survival"],
            )
        )

    return StrategicSynthesis(
        observation_tick=tick,
        strengths=strengths,
        weaknesses=weaknesses,
        opportunities=opportunities,
        threats=threats,
        hard_constraints=hard_constraints,
        single_point_failures=spfs,
        strategic_dependencies=dependencies,
        bottlenecks=bottlenecks,
        questions=questions,
        degraded_domains=sorted(set(degraded)),
        notes=notes,
    )


def _item(
    *,
    item_id: str,
    kind: SynthesisItemKind,
    category: str,
    title: str,
    evidence: list[str],
    severity: SeverityBand,
    tick: int,
    systems: list[str] | None = None,
    refs: list[str] | None = None,
    provenance: FieldProvenance = FieldProvenance.DERIVED,
) -> StrategicItem:
    return StrategicItem(
        item_id=item_id,
        kind=kind,
        category=category,
        severity=severity,
        title=title,
        evidence=evidence,
        provenance=provenance,
        affected_systems=systems or [category],
        observation_tick=tick,
        source_refs=refs or [],
    )


def _from_economy(
    bundle: IntelligenceBundle,
    tick: int,
    strengths: list[StrategicItem],
    weaknesses: list[StrategicItem],
    threats: list[StrategicItem],
    bottlenecks: list[StrategicItem],
    dependencies: list[StrategicItem],
    degraded: list[str],
) -> None:
    eco = bundle.economy
    if eco is None:
        degraded.append("ECONOMY")
        return
    food = eco.food
    band = food.food_band
    days = food.food_days.value
    if band in _CRITICAL_FOOD or (days is not None and days < 1.0):
        threats.append(
            _item(
                item_id="threat.food_critical",
                kind=SynthesisItemKind.THREAT,
                category="food",
                title="Food reserve critical",
                evidence=[
                    f"food_band={band.value if band else 'UNKNOWN'}",
                    f"food_days={days}",
                ],
                severity=SeverityBand.CRITICAL,
                tick=tick,
                systems=["food", "economy"],
            )
        )
    elif band in _SCARCE_FOOD or (days is not None and days < 3.0):
        weaknesses.append(
            _item(
                item_id="weak.food_scarce",
                kind=SynthesisItemKind.WEAKNESS,
                category="food",
                title="Food reserve scarce",
                evidence=[
                    f"food_band={band.value if band else 'UNKNOWN'}",
                    f"food_days={days}",
                ],
                severity=SeverityBand.HIGH,
                tick=tick,
            )
        )
    elif band in _OK_FOOD or (
        days is not None
        and days >= 5.0
        and food.reserve_band in {ReserveBand.ADEQUATE, ReserveBand.ABUNDANT}
    ):
        strengths.append(
            _item(
                item_id="str.food_ok",
                kind=SynthesisItemKind.STRENGTH,
                category="food",
                title="Food reserve adequate",
                evidence=[
                    f"food_band={band.value if band else 'n/a'}",
                    f"food_days={days}",
                    f"reserve_band={food.reserve_band.value}",
                ],
                severity=SeverityBand.LOW,
                tick=tick,
            )
        )

    med = eco.medical
    if med.reserve_band == ReserveBand.CRITICAL:
        threats.append(
            _item(
                item_id="threat.medicine_critical",
                kind=SynthesisItemKind.THREAT,
                category="medical",
                title="Medicine reserve critical",
                evidence=[f"reserve_band={med.reserve_band.value}", f"medicine={med.medicine.value}"],
                severity=SeverityBand.CRITICAL,
                tick=tick,
            )
        )
    elif med.reserve_band == ReserveBand.SCARCE:
        weaknesses.append(
            _item(
                item_id="weak.medicine_scarce",
                kind=SynthesisItemKind.WEAKNESS,
                category="medical",
                title="Medicine reserve scarce",
                evidence=[f"reserve_band={med.reserve_band.value}"],
                severity=SeverityBand.HIGH,
                tick=tick,
            )
        )

    power = eco.power
    margin = power.margin.value
    if margin is not None and margin < 0:
        threats.append(
            _item(
                item_id="threat.power_deficit",
                kind=SynthesisItemKind.THREAT,
                category="power",
                title="Power margin negative",
                evidence=[f"margin={margin}", f"generation={power.generation.value}"],
                severity=SeverityBand.HIGH,
                tick=tick,
            )
        )
    elif margin is not None and margin > 0:
        strengths.append(
            _item(
                item_id="str.power_positive",
                kind=SynthesisItemKind.STRENGTH,
                category="power",
                title="Power margin positive",
                evidence=[f"margin={margin}"],
                severity=SeverityBand.LOW,
                tick=tick,
            )
        )

    for bn in eco.bottlenecks:
        bottlenecks.append(
            _item(
                item_id=f"bn.{bn.bottleneck_id}",
                kind=SynthesisItemKind.BOTTLENECK,
                category=bn.kind.value.lower(),
                title=bn.title,
                evidence=list(bn.evidence),
                severity=bn.severity,
                tick=tick or bn.observation_tick,
                systems=list(bn.affected_systems) or [bn.kind.value],
                refs=[bn.bottleneck_id, bn.anti_spam_key],
                provenance=bn.provenance,
            )
        )
        if bn.kind.value in {"RESOURCE", "POWER", "INFRASTRUCTURE"}:
            dependencies.append(
                _item(
                    item_id=f"dep.{bn.bottleneck_id}",
                    kind=SynthesisItemKind.STRATEGIC_DEPENDENCY,
                    category=bn.kind.value.lower(),
                    title=f"Depends on resolving: {bn.title}",
                    evidence=list(bn.evidence),
                    severity=bn.severity,
                    tick=tick,
                    refs=[bn.bottleneck_id],
                )
            )

    if eco.degraded:
        degraded.extend(f"ECONOMY:{d}" for d in eco.degraded)


def _from_human_capital(
    bundle: IntelligenceBundle,
    tick: int,
    strengths: list[StrategicItem],
    weaknesses: list[StrategicItem],
    spfs: list[StrategicItem],
    opportunities: list[StrategicItem],
    questions: list[StrategicQuestion],
) -> None:
    hc = bundle.human_capital
    if hc is None:
        return
    matrix = hc.capability_matrix
    for role in matrix.single_point_failures:
        spfs.append(
            _item(
                item_id=f"spf.{role.value}",
                kind=SynthesisItemKind.SINGLE_POINT_FAILURE,
                category="capability",
                title=f"Single-point failure: {role.value}",
                evidence=[f"role={role.value}", "coverage=SINGLE_POINT_FAILURE"],
                severity=SeverityBand.HIGH,
                tick=tick,
                systems=["human_capital", role.value],
                refs=[role.value],
            )
        )
        weaknesses.append(
            _item(
                item_id=f"weak.spf.{role.value}",
                kind=SynthesisItemKind.WEAKNESS,
                category="capability",
                title=f"Fragile coverage for {role.value}",
                evidence=[f"role={role.value}"],
                severity=SeverityBand.HIGH,
                tick=tick,
                refs=[role.value],
            )
        )
    for role in matrix.missing_roles:
        weaknesses.append(
            _item(
                item_id=f"weak.missing.{role.value}",
                kind=SynthesisItemKind.WEAKNESS,
                category="capability",
                title=f"Missing role coverage: {role.value}",
                evidence=[f"role={role.value}", "coverage=NONE"],
                severity=SeverityBand.HIGH,
                tick=tick,
                refs=[role.value],
            )
        )
    adequate = [
        e
        for e in matrix.roles
        if e.coverage in {RoleCoverage.ADEQUATE, RoleCoverage.STRONG}
        and e.role.value
        not in {"leader", "moral_guide", "ideology_specialist", "mechanitor", "psycaster"}
    ]
    if len(adequate) >= 3:
        strengths.append(
            _item(
                item_id="str.roles_coverage",
                kind=SynthesisItemKind.STRENGTH,
                category="capability",
                title="Multiple roles adequately covered",
                evidence=[f"adequate_or_strong={len(adequate)}"],
                severity=SeverityBand.LOW,
                tick=tick,
            )
        )
    for need in hc.recruitment_needs.needs:
        opportunities.append(
            _item(
                item_id=f"opp.recruit.{need.role.value}",
                kind=SynthesisItemKind.OPPORTUNITY,
                category="recruitment",
                title=f"Recruitment need: {need.role.value} ({need.priority})",
                evidence=list(need.reason_codes) or [f"coverage={need.coverage.value}"],
                severity=SeverityBand.MEDIUM if need.priority != "P0" else SeverityBand.HIGH,
                tick=tick,
                refs=[need.role.value, need.priority],
            )
        )
    for conflict in matrix.conflicts:
        weaknesses.append(
            _item(
                item_id=f"weak.conflict.{conflict.pawn_id}.{conflict.conflict_code}",
                kind=SynthesisItemKind.WEAKNESS,
                category="capability",
                title=f"Role conflict on pawn {conflict.name or conflict.pawn_id}",
                evidence=[conflict.conflict_code, *[r.value for r in conflict.roles]],
                severity=SeverityBand.HIGH if conflict.severity == "HIGH" else SeverityBand.MEDIUM,
                tick=tick,
                refs=[str(conflict.pawn_id)],
            )
        )
    # DLC roles UNKNOWN → question, never invent coverage.
    for entry in matrix.roles:
        if entry.coverage == RoleCoverage.UNKNOWN and entry.role.value in {
            "leader",
            "moral_guide",
            "ideology_specialist",
            "mechanitor",
            "psycaster",
        }:
            questions.append(
                StrategicQuestion(
                    question_id=f"q.dlc_role.{entry.role.value}",
                    question=f"Is {entry.role.value} exposed for this colony?",
                    evidence_gap=f"RoleCoverage.UNKNOWN for {entry.role.value} (NOT_EXPOSED or missing DLC fields).",
                    related_item_ids=[],
                    rag_topics=["ideology", "royalty", "biotech"] if entry.role.value != "psycaster" else ["royalty"],
                )
            )


def _from_map_resources(
    bundle: IntelligenceBundle,
    tick: int,
    strengths: list[StrategicItem],
    weaknesses: list[StrategicItem],
    opportunities: list[StrategicItem],
    questions: list[StrategicQuestion],
    degraded: list[str],
) -> None:
    local = bundle.local_map
    if local is None:
        degraded.append("LOCAL_MAP")
    elif local.base_candidates:
        best = local.base_candidates[0]
        strengths.append(
            _item(
                item_id="str.map_candidate",
                kind=SynthesisItemKind.STRENGTH,
                category="map",
                title="Base site candidate available",
                evidence=[
                    f"candidate_id={best.candidate_id}",
                    f"candidates={len(local.base_candidates)}",
                ],
                severity=SeverityBand.LOW,
                tick=tick,
                refs=[best.candidate_id],
            )
        )
        opportunities.append(
            _item(
                item_id="opp.map_expand",
                kind=SynthesisItemKind.OPPORTUNITY,
                category="map",
                title="Expand using named base candidates",
                evidence=[c.candidate_id for c in local.base_candidates[:5]],
                severity=SeverityBand.MEDIUM,
                tick=tick,
                refs=[c.candidate_id for c in local.base_candidates[:5]],
            )
        )
    elif local is not None:
        weaknesses.append(
            _item(
                item_id="weak.map_no_candidates",
                kind=SynthesisItemKind.WEAKNESS,
                category="map",
                title="No base site candidates derived",
                evidence=["base_candidates empty"],
                severity=SeverityBand.MEDIUM,
                tick=tick,
            )
        )

    res = bundle.resources
    if res is None:
        degraded.append("RESOURCES")
        return
    if res.degraded:
        degraded.append("RESOURCES")
    for cat_name, summary in res.categories.items():
        if summary.band == ResourceBand.CRITICAL:
            weaknesses.append(
                _item(
                    item_id=f"weak.res.{cat_name}",
                    kind=SynthesisItemKind.WEAKNESS,
                    category="resources",
                    title=f"Resource critical: {cat_name}",
                    evidence=[f"band={summary.band.value}", f"accessible={summary.accessible_amount}"],
                    severity=SeverityBand.CRITICAL,
                    tick=tick,
                    refs=[cat_name],
                )
            )
        elif summary.band == ResourceBand.SCARCE:
            weaknesses.append(
                _item(
                    item_id=f"weak.res.{cat_name}",
                    kind=SynthesisItemKind.WEAKNESS,
                    category="resources",
                    title=f"Resource scarce: {cat_name}",
                    evidence=[f"band={summary.band.value}"],
                    severity=SeverityBand.HIGH,
                    tick=tick,
                    refs=[cat_name],
                )
            )
        elif summary.band in {ResourceBand.ABUNDANT, ResourceBand.ADEQUATE}:
            strengths.append(
                _item(
                    item_id=f"str.res.{cat_name}",
                    kind=SynthesisItemKind.STRENGTH,
                    category="resources",
                    title=f"Resource {summary.band.value.lower()}: {cat_name}",
                    evidence=[f"band={summary.band.value}"],
                    severity=SeverityBand.LOW,
                    tick=tick,
                    refs=[cat_name],
                )
            )
    if res.ore_status == "NEEDS_PROBE":
        questions.append(
            StrategicQuestion(
                question_id="q.ore_probe",
                question="What mineable ores are present on this map?",
                evidence_gap="ResourceDossier.ore_status=NEEDS_PROBE; no invented DefNames.",
                rag_topics=["mining", "steel", "components"],
            )
        )
    if res.geothermal_provenance == FieldProvenance.UNKNOWN and res.geothermal_status == "UNKNOWN":
        questions.append(
            StrategicQuestion(
                question_id="q.geothermal",
                question="Are geothermal vents observable on this map?",
                evidence_gap="geothermal_status UNKNOWN — do not invent vent locations.",
                rag_topics=["power", "geothermal"],
            )
        )
    elif (
        res.geothermal_count is not None
        and res.geothermal_count > 0
        and res.geothermal_provenance == FieldProvenance.OBSERVED
    ):
        opportunities.append(
            _item(
                item_id="opp.geothermal",
                kind=SynthesisItemKind.OPPORTUNITY,
                category="power",
                title="Geothermal vents observed",
                evidence=[
                    f"geothermal_count={res.geothermal_count}",
                    f"status={res.geothermal_status}",
                ],
                severity=SeverityBand.MEDIUM,
                tick=tick,
                systems=["power", "construction"],
                refs=["geothermal"],
            )
        )


def _from_defense_wildlife(
    bundle: IntelligenceBundle,
    tick: int,
    strengths: list[StrategicItem],
    weaknesses: list[StrategicItem],
    threats: list[StrategicItem],
    opportunities: list[StrategicItem],
    questions: list[StrategicQuestion],
    degraded: list[str],
) -> None:
    defense = bundle.defense
    if defense is None:
        degraded.append("DEFENSE")
    else:
        if defense.degraded:
            degraded.append("DEFENSE")
        hostiles = defense.hostile_count.value
        if hostiles is not None and hostiles > 0:
            threats.append(
                _item(
                    item_id="threat.hostiles_present",
                    kind=SynthesisItemKind.THREAT,
                    category="defense",
                    title="Hostiles observed on map",
                    evidence=[f"hostile_count={hostiles}"],
                    severity=SeverityBand.HIGH,
                    tick=tick,
                )
            )
        choke_val = None
        if defense.geometry is not None:
            choke_val = defense.geometry.chokepoint_count.value
        if choke_val is None and bundle.local_map is not None:
            choke_val = bundle.local_map.chokepoint_count
        if choke_val is not None and choke_val > 0:
            opportunities.append(
                _item(
                    item_id="opp.natural_defense",
                    kind=SynthesisItemKind.OPPORTUNITY,
                    category="defense",
                    title="Natural defense / chokepoint opportunity",
                    evidence=[f"chokepoint_count={choke_val}"],
                    severity=SeverityBand.MEDIUM,
                    tick=tick,
                    systems=["defense", "map"],
                    refs=["chokepoint"],
                )
            )
        if defense.progression == DefenseProgression.MINIMAL:
            weaknesses.append(
                _item(
                    item_id="weak.defense_minimal",
                    kind=SynthesisItemKind.WEAKNESS,
                    category="defense",
                    title="Defense progression minimal",
                    evidence=[f"progression={defense.progression.value}"],
                    severity=SeverityBand.MEDIUM,
                    tick=tick,
                )
            )
        elif defense.progression in {DefenseProgression.INTERMEDIATE, DefenseProgression.ADVANCED}:
            strengths.append(
                _item(
                    item_id="str.defense_progress",
                    kind=SynthesisItemKind.STRENGTH,
                    category="defense",
                    title=f"Defense progression {defense.progression.value.lower()}",
                    evidence=[f"progression={defense.progression.value}"],
                    severity=SeverityBand.LOW,
                    tick=tick,
                )
            )
        capable = defense.combat_capable_count.value
        if capable is not None and capable == 0:
            weaknesses.append(
                _item(
                    item_id="weak.no_fighters",
                    kind=SynthesisItemKind.WEAKNESS,
                    category="defense",
                    title="No combat-capable colonists observed",
                    evidence=["combat_capable_count=0"],
                    severity=SeverityBand.HIGH,
                    tick=tick,
                )
            )
        if defense.fire_safety.fire_emergency:
            threats.append(
                _item(
                    item_id="threat.fire",
                    kind=SynthesisItemKind.THREAT,
                    category="fire",
                    title="Fire emergency observed",
                    evidence=["fire_emergency=True"],
                    severity=SeverityBand.CRITICAL,
                    tick=tick,
                )
            )
        questions.append(
            StrategicQuestion(
                question_id="q.raid_path",
                question="What defensive approaches are preferred without claiming raid paths?",
                evidence_gap="raid_path_claim=NOT_CLAIMED by design; use topology candidates only.",
                rag_topics=["defense", "chokepoint", "perimeter"],
            )
        )

    wildlife = bundle.wildlife
    if wildlife is None:
        return
    predator_band = wildlife.predator_risk.band
    if predator_band in {PredatorRiskBand.NEAR, PredatorRiskBand.PRESENT}:
        threats.append(
            _item(
                item_id="threat.predators",
                kind=SynthesisItemKind.THREAT,
                category="wildlife",
                title=f"Predator risk {predator_band.value}",
                evidence=[
                    f"predator_risk={predator_band.value}",
                    f"count={wildlife.predator_risk.predator_or_manhunter_count}",
                ],
                severity=(
                    SeverityBand.HIGH
                    if predator_band == PredatorRiskBand.NEAR
                    else SeverityBand.MEDIUM
                ),
                tick=tick,
            )
        )
    if wildlife.dangerous_hunt_ids:
        threats.append(
            _item(
                item_id="threat.dangerous_hunt",
                kind=SynthesisItemKind.THREAT,
                category="wildlife",
                title="Dangerous hunt-class wildlife present",
                evidence=[f"dangerous_hunt_ids={wildlife.dangerous_hunt_ids[:8]}"],
                severity=SeverityBand.HIGH,
                tick=tick,
            )
        )
    else:
        for creature in wildlife.animals[:20]:
            if creature.hunt_class == HuntClass.DANGEROUS:
                threats.append(
                    _item(
                        item_id=f"threat.hunt.{creature.animal_id or 'x'}",
                        kind=SynthesisItemKind.THREAT,
                        category="wildlife",
                        title="Dangerous hunt-class wildlife present",
                        evidence=[f"species={creature.species}", "hunt_class=DANGEROUS"],
                        severity=SeverityBand.HIGH,
                        tick=tick,
                    )
                )
                break


def _from_construction(
    bundle: IntelligenceBundle,
    tick: int,
    opportunities: list[StrategicItem],
    dependencies: list[StrategicItem],
    bottlenecks: list[StrategicItem],
) -> None:
    plan = bundle.construction
    if plan is None:
        return
    must = list(plan.portfolio.must)
    if must:
        opportunities.append(
            _item(
                item_id="opp.construction_must",
                kind=SynthesisItemKind.OPPORTUNITY,
                category="construction",
                title="MUST construction projects pending",
                evidence=[f"must_count={len(must)}", *must[:5]],
                severity=SeverityBand.HIGH,
                tick=tick,
                refs=must[:8],
            )
        )
        dependencies.append(
            _item(
                item_id="dep.construction_must",
                kind=SynthesisItemKind.STRATEGIC_DEPENDENCY,
                category="construction",
                title="Colony phase depends on MUST projects",
                evidence=[f"phase={plan.current_phase.value}", *must[:5]],
                severity=SeverityBand.MEDIUM,
                tick=tick,
                refs=must[:8],
            )
        )
    if plan.portfolio.material_constraint:
        bottlenecks.append(
            _item(
                item_id="bn.construction_material",
                kind=SynthesisItemKind.BOTTLENECK,
                category="construction",
                title="Construction material constraint",
                evidence=[str(plan.portfolio.material_constraint)],
                severity=SeverityBand.MEDIUM,
                tick=tick,
            )
        )
    for proj in plan.projects:
        if proj.status.value == "IMPOSSIBLE":
            bottlenecks.append(
                _item(
                    item_id=f"bn.impossible.{proj.project_id}",
                    kind=SynthesisItemKind.BOTTLENECK,
                    category="construction",
                    title=f"Impossible project: {proj.label}",
                    evidence=list(proj.impossible_reasons) or [proj.project_id],
                    severity=SeverityBand.HIGH,
                    tick=tick,
                    refs=[proj.project_id],
                )
                )
    # Portfolio buckets consumed via plan.portfolio.must / next already.


def _from_world(
    bundle: IntelligenceBundle,
    tick: int,
    opportunities: list[StrategicItem],
    threats: list[StrategicItem],
    hard_constraints: list[StrategicItem],
    questions: list[StrategicQuestion],
    degraded: list[str],
) -> None:
    world = bundle.world
    if world is None:
        degraded.append("WORLD")
        questions.append(
            StrategicQuestion(
                question_id="q.world_missing",
                question="What faction and quest posture is known?",
                evidence_gap="WorldDossier missing — WORLD_FACTION_DATA=UNKNOWN.",
                rag_topics=["factions", "quests", "trade"],
            )
        )
        return
    degraded.extend(world.degraded_flags)
    for gap in world.data_gaps:
        questions.append(
            StrategicQuestion(
                question_id=f"q.gap.{gap[:40]}",
                question=f"Resolve world data gap: {gap}",
                evidence_gap=gap,
                rag_topics=["world", "factions"],
            )
        )
    if world.factions_status in {AvailabilityStatus.NEEDS_PROBE, AvailabilityStatus.UNKNOWN}:
        hard_constraints.append(
            _item(
                item_id="hc.factions_unknown",
                kind=SynthesisItemKind.HARD_CONSTRAINT,
                category="world",
                title="Faction data UNKNOWN — no diplomacy doctrine from intel",
                evidence=[f"factions_status={world.factions_status.value}"],
                severity=SeverityBand.MEDIUM,
                tick=tick,
                provenance=FieldProvenance.UNKNOWN,
            )
        )
        questions.append(
            StrategicQuestion(
                question_id="q.factions_probe",
                question="Which factions and goodwill values are exposed?",
                evidence_gap="factions_status NEEDS_PROBE/UNKNOWN — never invent goodwill.",
                rag_topics=["factions", "diplomacy"],
            )
        )
    for faction in world.factions:
        if faction.posture == FactionPosture.HOSTILE:
            threats.append(
                _item(
                    item_id=f"threat.faction.{faction.faction_id or faction.name or 'x'}",
                    kind=SynthesisItemKind.THREAT,
                    category="factions",
                    title=f"Hostile faction: {faction.name or faction.faction_id}",
                    evidence=[f"posture={faction.posture.value}"],
                    severity=SeverityBand.HIGH,
                    tick=tick,
                )
            )
    for ev in world.quest_evaluations:
        if ev.band == QuestOpportunityBand.ATTRACTIVE:
            opportunities.append(
                _item(
                    item_id=f"opp.quest.{ev.quest_id}",
                    kind=SynthesisItemKind.OPPORTUNITY,
                    category="quests",
                    title=f"Quest opportunity ATTRACTIVE: {ev.quest_id}",
                    evidence=list(ev.reasons) or [f"band={ev.band.value}"],
                    severity=SeverityBand.MEDIUM,
                    tick=tick,
                    refs=[str(ev.quest_id)],
                )
            )
        elif ev.band == QuestOpportunityBand.NOT_FEASIBLE:
            hard_constraints.append(
                _item(
                    item_id=f"hc.quest.{ev.quest_id}",
                    kind=SynthesisItemKind.HARD_CONSTRAINT,
                    category="quests",
                    title=f"Quest not feasible: {ev.quest_id}",
                    evidence=list(ev.reasons) or [f"band={ev.band.value}"],
                    severity=SeverityBand.MEDIUM,
                    tick=tick,
                    refs=[str(ev.quest_id)],
                )
            )
    if world.quest_posture_for_grand and world.quest_posture_for_grand != "UNKNOWN":
        opportunities.append(
            _item(
                item_id="opp.quest_posture",
                kind=SynthesisItemKind.OPPORTUNITY,
                category="quests",
                title=f"Grand quest posture: {world.quest_posture_for_grand}",
                evidence=[world.quest_posture_for_grand, *world.active_opportunity_labels[:5]],
                severity=SeverityBand.LOW,
                tick=tick,
            )
        )


def _from_dlc(
    bundle: IntelligenceBundle,
    tick: int,
    hard_constraints: list[StrategicItem],
    questions: list[StrategicQuestion],
    degraded: list[str],
) -> None:
    dlc = bundle.dlc
    if dlc is None:
        degraded.append("DLC")
        return
    for name, dossier in (
        ("ideology", dlc.ideology),
        ("royalty", dlc.royalty),
        ("biotech", dlc.biotech),
        ("anomaly", dlc.anomaly),
    ):
        availability = getattr(dossier, "availability", None)
        if availability == AvailabilityStatus.NOT_EXPOSED:
            hard_constraints.append(
                _item(
                    item_id=f"hc.dlc.{name}_not_exposed",
                    kind=SynthesisItemKind.HARD_CONSTRAINT,
                    category="dlc",
                    title=f"{name} detail NOT_EXPOSED — defer progression",
                    evidence=[
                        "availability=NOT_EXPOSED",
                        f"posture={getattr(dossier, 'progression_posture', ProgressionPosture.DEFER)}",
                    ],
                    severity=SeverityBand.LOW,
                    tick=tick,
                    provenance=FieldProvenance.NOT_EXPOSED,
                )
            )
            questions.append(
                StrategicQuestion(
                    question_id=f"q.dlc.{name}",
                    question=f"What {name} surfaces are read-only exposed?",
                    evidence_gap=f"{name} availability NOT_EXPOSED — never invent memes/titles/genes.",
                    rag_topics=[name],
                )
            )
        posture = getattr(dossier, "progression_posture", ProgressionPosture.DEFER)
        if posture != ProgressionPosture.DEFER and availability != AvailabilityStatus.NOT_EXPOSED:
            # Only note when not NOT_EXPOSED
            pass
        if name == "ideology":
            constraints = getattr(dossier, "constraints", None) or []
            for constraint in constraints:
                cat = (getattr(constraint, "category", None) or "").lower()
                desc = getattr(constraint, "description", None) or getattr(constraint, "constraint_id", "")
                prov = getattr(constraint, "provenance", FieldProvenance.NOT_EXPOSED)
                if cat in {"food", "diet", "meat"} or "food" in str(desc).lower():
                    hard_constraints.append(
                        _item(
                            item_id=f"hc.ideology.food.{getattr(constraint, 'constraint_id', 'unknown')}",
                            kind=SynthesisItemKind.HARD_CONSTRAINT,
                            category="ideology",
                            title=f"Ideology food constraint: {desc}",
                            evidence=[f"category={cat or 'food'}", f"provenance={prov}"],
                            severity=SeverityBand.HIGH,
                            tick=tick,
                            systems=["food", "ideology"],
                            provenance=prov if isinstance(prov, FieldProvenance) else FieldProvenance.OBSERVED,
                        )
                    )


def _from_calendar(
    bundle: IntelligenceBundle,
    tick: int,
    threats: list[StrategicItem],
    opportunities: list[StrategicItem],
) -> None:
    cal = bundle.calendar
    if cal is None:
        return
    for deadline in cal.deadlines:
        if deadline.severity in {SeverityBand.CRITICAL, SeverityBand.HIGH}:
            threats.append(
                _item(
                    item_id=f"threat.deadline.{deadline.deadline_id}",
                    kind=SynthesisItemKind.THREAT,
                    category="calendar",
                    title=deadline.label,
                    evidence=list(deadline.evidence)
                    or [
                        f"kind={deadline.kind.value}",
                        f"horizon={deadline.horizon.value}",
                    ],
                    severity=deadline.severity,
                    tick=tick,
                    refs=[deadline.deadline_id],
                )
            )
        elif deadline.horizon.value in {"NEAR_TERM", "MID_TERM"}:
            opportunities.append(
                _item(
                    item_id=f"opp.deadline.{deadline.deadline_id}",
                    kind=SynthesisItemKind.OPPORTUNITY,
                    category="calendar",
                    title=f"Prepare for: {deadline.label}",
                    evidence=list(deadline.evidence) or [deadline.kind.value],
                    severity=SeverityBand.MEDIUM,
                    tick=tick,
                    refs=[deadline.deadline_id],
                )
            )


__all__ = ["synthesize"]
