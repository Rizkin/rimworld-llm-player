"""Ten deterministic Guardian Analysts. Zero OpenRouter calls. Catalog candidates only."""

from __future__ import annotations

from rimplayer.council.candidates import cap_guardian_candidates
from rimplayer.council.catalog import ObjectiveKind
from rimplayer.council.models import (
    BudgetQuantity,
    CouncilSnapshot,
    CoverageStatus,
    GuardianClaim,
    GuardianId,
    GuardianReport,
    ObjectiveCandidate,
    ResourceBudgets,
    Severity,
)
from rimplayer.council.snapshot import empty_unknown_budgets
from rimplayer.grand_strategy.cadence import COUNCIL_DAYS


def _demand(*pairs: tuple[str, float | None]) -> ResourceBudgets:
    quantities: list[BudgetQuantity] = []
    for key, amount in pairs:
        if amount is None:
            quantities.append(BudgetQuantity(key=key, unknown=True))
        else:
            quantities.append(BudgetQuantity(key=key, amount=float(amount), unknown=False))
    base = empty_unknown_budgets()
    merged = {item.key: item for item in base.quantities}
    for item in quantities:
        merged[item.key] = item
    return ResourceBudgets(quantities=[merged[key] for key in merged])


def _cand(
    kind: ObjectiveKind,
    *,
    guardian: GuardianId,
    severity: Severity,
    evidence: list[str],
    locked: bool = False,
    deadline_day: float | None = None,
    parameters: dict[str, float | str | bool | None] | None = None,
) -> ObjectiveCandidate:
    return ObjectiveCandidate(
        objective_id=kind.value,
        guardian_id=guardian,
        severity=severity,
        evidence=evidence,
        locked=locked,
        deadline_day=deadline_day,
        parameters=parameters or {},
    )


def _domain_unknown(snapshot: CouncilSnapshot, domain: str) -> bool:
    for item in snapshot.coverage:
        if item.domain == domain and item.coverage == CoverageStatus.UNKNOWN:
            return True
    return False


def _hostile(snapshot: CouncilSnapshot) -> GuardianReport:
    if _domain_unknown(snapshot, "defense") and snapshot.hostile_count == 0 and snapshot.combat_capable == 0:
        # Still emit LOW with no fabricated CRITICAL claim when unknowns dominate.
        pass
    hostiles = snapshot.hostile_count
    capable = snapshot.combat_capable
    if hostiles > 0 and capable <= hostiles:
        severity = Severity.CRITICAL
    elif hostiles > 0:
        severity = Severity.HIGH
    elif capable < max(1, snapshot.population_count // 2):
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    steel = snapshot.budgets.known_amount("steel")
    demand = _demand(("steel", steel if steel is not None and severity in {Severity.CRITICAL, Severity.HIGH} else None))
    if steel is None:
        demand = _demand(("steel", None))
    deadline = snapshot.colony_day + (1 if severity == Severity.CRITICAL else COUNCIL_DAYS)
    candidates = [
        _cand(
            ObjectiveKind.DEF_PERIMETER_HOLD,
            guardian=GuardianId.HOSTILE_DEFENSE,
            severity=severity,
            evidence=[f"hostile_count={hostiles}"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.DEF_DRAFT_READY,
            guardian=GuardianId.HOSTILE_DEFENSE,
            severity=severity,
            evidence=[f"combat_capable={capable}"],
            locked=False,
            deadline_day=deadline,
        ),
    ]
    if snapshot.budgets.get("combat_capacity") is not None:
        candidates.append(
            _cand(
                ObjectiveKind.COMBAT_CAPACITY_HOLD,
                guardian=GuardianId.HOSTILE_DEFENSE,
                severity=Severity.MEDIUM if severity == Severity.LOW else severity,
                evidence=["combat_capacity budget"],
                deadline_day=deadline,
            )
        )
    return GuardianReport(
        guardian_id=GuardianId.HOSTILE_DEFENSE,
        severity=severity,
        risks=[f"hostile_count={hostiles}", f"combat_capable={capable}"],
        objectives=["Hold perimeter", "Keep draft-capable colonists ready"][
            : 2 if severity != Severity.OPPORTUNISTIC else 1
        ],
        evidence=[snapshot.defense_summary or "defense unknown"],
        claims=[
            GuardianClaim(
                claim_id="hostile-pressure",
                statement=f"Hostiles present: {hostiles > 0}",
            )
        ],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        constraints=["P0/P1 combat reflexes preempt council"],
        deadline_day=deadline,
    )


def _medical(snapshot: CouncilSnapshot) -> GuardianReport:
    bleeding = snapshot.bleeding
    medicine = snapshot.medicine_reserve
    doctors = snapshot.doctors
    if bleeding > 0:
        severity = Severity.CRITICAL
    elif medicine is not None and medicine < 2:
        severity = Severity.HIGH
    elif doctors < 1 and snapshot.population_count > 0:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    med_amount = medicine if medicine is not None else None
    demand = _demand(
        ("medicine", max(2.0, float(med_amount)) if med_amount is not None else None),
        ("medical_capacity", None),
    )
    deadline = snapshot.colony_day + (0.5 if bleeding else COUNCIL_DAYS)
    candidates = [
        _cand(
            ObjectiveKind.MED_TEND_WOUNDED,
            guardian=GuardianId.MEDICAL_HEALTH,
            severity=severity,
            evidence=[f"bleeding={bleeding}"],
            locked=bleeding > 0,
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.MED_RESERVE_HOLD,
            guardian=GuardianId.MEDICAL_HEALTH,
            severity=severity,
            evidence=[f"medicine={medicine}"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
            parameters={"target": 2.0},
        ),
    ]
    sole = any("SOLE_CAPABLE_DOCTOR" in p.flags for p in snapshot.pawn_profiles)
    if sole:
        candidates[0] = candidates[0].model_copy(update={"locked": True, "severity": Severity.HIGH})
    return GuardianReport(
        guardian_id=GuardianId.MEDICAL_HEALTH,
        severity=severity,
        risks=[f"bleeding={bleeding}", f"medicine={medicine}", f"doctors={doctors}"],
        objectives=["Tend wounded", "Hold medicine reserve"],
        evidence=[snapshot.medical_summary or "medical unknown"],
        claims=[GuardianClaim(claim_id="med-buffer", statement="Medicine buffer is a survival constraint")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        constraints=["Do not invent medicine quantities when unknown"],
        deadline_day=deadline,
    )


def _food(snapshot: CouncilSnapshot) -> GuardianReport:
    food = snapshot.food_days
    if food is not None and food < 2:
        severity = Severity.CRITICAL
    elif food is not None and food < 5:
        severity = Severity.HIGH
    elif food is None:
        severity = Severity.MEDIUM
    elif food < 10:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    demand = _demand(
        ("food_reserve", food if food is not None else None),
        ("cooking_capacity", None),
        ("growing_capacity", None),
        ("construction_capacity", None if severity in {Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM} else None),
    )
    deadline = snapshot.colony_day + (1 if severity == Severity.CRITICAL else COUNCIL_DAYS)
    candidates = [
        _cand(
            ObjectiveKind.FOOD_RESERVE_RAISE,
            guardian=GuardianId.FOOD_AGRICULTURE,
            severity=severity,
            evidence=[f"food_days={food}"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
            parameters={"target": 5.0},
        ),
        _cand(
            ObjectiveKind.FOOD_MEALS_SECURE,
            guardian=GuardianId.FOOD_AGRICULTURE,
            severity=severity,
            evidence=[snapshot.food_summary or "food unknown"],
            deadline_day=deadline,
        ),
    ]
    return GuardianReport(
        guardian_id=GuardianId.FOOD_AGRICULTURE,
        severity=severity,
        risks=[f"food_days={food}"],
        objectives=["Secure food buffer", "Keep meals producing"],
        evidence=[snapshot.food_summary or "food unknown"],
        claims=[GuardianClaim(claim_id="food-buffer", statement="Food days drive survival priority")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        deadline_day=deadline,
    )


def _environment(snapshot: CouncilSnapshot) -> GuardianReport:
    beds = snapshot.beds
    unfinished = snapshot.unfinished_critical
    pop = snapshot.population_count
    if unfinished > 0 and beds < pop:
        severity = Severity.HIGH
    elif beds < pop:
        severity = Severity.MEDIUM
    elif unfinished > 0:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    wood = snapshot.budgets.known_amount("wood")
    demand = _demand(
        ("wood", wood),
        ("steel", snapshot.budgets.known_amount("steel")),
        ("construction_capacity", None),
    )
    deadline = snapshot.colony_day + COUNCIL_DAYS
    candidates = [
        _cand(
            ObjectiveKind.SHELTER_BEDS_COVER,
            guardian=GuardianId.ENVIRONMENT_SHELTER,
            severity=severity,
            evidence=[f"beds={beds}", f"population={pop}"],
            locked=severity == Severity.HIGH,
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.SHELTER_CRITICAL_FINISH,
            guardian=GuardianId.ENVIRONMENT_SHELTER,
            severity=severity,
            evidence=[f"unfinished_critical={unfinished}"],
            deadline_day=deadline,
        ),
    ]
    return GuardianReport(
        guardian_id=GuardianId.ENVIRONMENT_SHELTER,
        severity=severity,
        risks=[f"beds={beds}", f"population={pop}", f"unfinished_critical={unfinished}"],
        objectives=["Maintain roofed beds", "Finish critical builds"],
        evidence=[snapshot.environment_summary or snapshot.infrastructure_summary or "shelter unknown"],
        claims=[GuardianClaim(claim_id="shelter", statement="Beds must cover living colonists")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        deadline_day=deadline,
    )


def _population(snapshot: CouncilSnapshot) -> GuardianReport:
    pop = snapshot.population_count
    if pop <= 0:
        severity = Severity.CRITICAL
    elif pop < 3:
        severity = Severity.HIGH
    elif pop < 5:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    deadline = snapshot.colony_day + COUNCIL_DAYS
    candidates = [
        _cand(
            ObjectiveKind.POP_WORKFORCE_PRESERVE,
            guardian=GuardianId.POPULATION_WORKFORCE,
            severity=severity,
            evidence=[f"population_count={pop}"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.POP_RECRUIT_FREEZE,
            guardian=GuardianId.POPULATION_WORKFORCE,
            severity=severity if severity in {Severity.CRITICAL, Severity.HIGH} else Severity.LOW,
            evidence=["recruitment freeze under pressure"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
        ),
    ]
    return GuardianReport(
        guardian_id=GuardianId.POPULATION_WORKFORCE,
        severity=severity,
        risks=[f"population_count={pop}"],
        objectives=["Preserve workforce", "Avoid unsustainable recruitment"],
        evidence=[f"{pop} living colonists"],
        claims=[GuardianClaim(claim_id="pop", statement="Council does not allocate pawn ids")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=_demand(("hauling_capacity", None), ("construction_capacity", None)),
        constraints=["Needle chooses pawns; council allocates capacity domains only"],
        deadline_day=deadline,
    )


def _power(snapshot: CouncilSnapshot) -> GuardianReport:
    margin = snapshot.power_margin
    if margin is not None and margin < 0:
        severity = Severity.CRITICAL
    elif margin is not None and margin < 200:
        severity = Severity.HIGH
    elif margin is None:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    demand = _demand(("power_margin", margin), ("components", snapshot.budgets.known_amount("components")))
    deadline = snapshot.colony_day + (1 if severity == Severity.CRITICAL else COUNCIL_DAYS)
    candidates = [
        _cand(
            ObjectiveKind.POWER_MARGIN_RESTORE,
            guardian=GuardianId.POWER_INFRASTRUCTURE,
            severity=severity,
            evidence=[f"power_margin={margin}"],
            locked=severity in {Severity.CRITICAL, Severity.HIGH},
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.POWER_BATTERY_PROTECT,
            guardian=GuardianId.POWER_INFRASTRUCTURE,
            severity=severity,
            evidence=[snapshot.power_summary or "power unknown"],
            deadline_day=deadline,
        ),
    ]
    return GuardianReport(
        guardian_id=GuardianId.POWER_INFRASTRUCTURE,
        severity=severity,
        risks=[f"power_margin={margin}"],
        objectives=["Keep power margin non-negative", "Protect batteries"],
        evidence=[snapshot.power_summary or "power unknown"],
        claims=[GuardianClaim(claim_id="power", statement="Negative margin is critical")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        deadline_day=deadline,
    )


def _resources(snapshot: CouncilSnapshot) -> GuardianReport:
    steel = snapshot.budgets.known_amount("steel")
    components = snapshot.budgets.known_amount("components")
    unknown_physical = sum(
        1 for key in ("steel", "components", "wood") if snapshot.budgets.is_unknown(key)
    )
    if unknown_physical >= 2:
        severity = Severity.MEDIUM
    elif (steel is not None and steel < 50) or (components is not None and components < 5):
        severity = Severity.HIGH
    else:
        severity = Severity.LOW
    demand = _demand(("steel", steel), ("components", components), ("wood", snapshot.budgets.known_amount("wood")))
    deadline = snapshot.colony_day + COUNCIL_DAYS
    candidates = [
        _cand(
            ObjectiveKind.RES_STEEL_TRACK,
            guardian=GuardianId.RESOURCES_LOGISTICS,
            severity=severity,
            evidence=[f"steel={steel}"],
            deadline_day=deadline,
        ),
        _cand(
            ObjectiveKind.RES_COMPONENTS_TRACK,
            guardian=GuardianId.RESOURCES_LOGISTICS,
            severity=severity,
            evidence=[f"components={components}"],
            deadline_day=deadline,
        ),
    ]
    return GuardianReport(
        guardian_id=GuardianId.RESOURCES_LOGISTICS,
        severity=severity,
        risks=[f"steel={steel}", f"components={components}", f"unknown_physical={unknown_physical}"],
        objectives=["Track scarce materials", "Do not invent unknown stock"],
        evidence=[snapshot.resources_summary],
        claims=[
            GuardianClaim(
                claim_id="unknown-steel",
                statement="Unknown steel produces no fictional numeric allocation",
            )
        ],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=demand,
        deadline_day=deadline,
    )


def _technology(snapshot: CouncilSnapshot) -> GuardianReport:
    current = snapshot.research_current
    if current:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    deadline = snapshot.colony_day + COUNCIL_DAYS
    if current:
        candidates = [
            _cand(
                ObjectiveKind.TECH_CONTINUE,
                guardian=GuardianId.TECHNOLOGY_RESEARCH,
                severity=severity,
                evidence=[f"research_current={current}"],
                deadline_day=deadline,
            )
        ]
        objectives = ["Continue active research"]
    else:
        candidates = [
            _cand(
                ObjectiveKind.TECH_DEFER,
                guardian=GuardianId.TECHNOLOGY_RESEARCH,
                severity=severity,
                evidence=["no active research"],
                deadline_day=deadline,
            )
        ]
        objectives = ["Defer new research until survival stable"]
    return GuardianReport(
        guardian_id=GuardianId.TECHNOLOGY_RESEARCH,
        severity=severity,
        risks=[f"research_current={current}"],
        objectives=objectives,
        evidence=[snapshot.research_summary or "research unknown"],
        claims=[GuardianClaim(claim_id="tech", statement="Research yields to survival severity")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=_demand(("research_capacity", None), ("construction_capacity", None)),
        deadline_day=deadline,
    )


def _world(snapshot: CouncilSnapshot) -> GuardianReport:
    factions = len(snapshot.factions)
    if factions == 0:
        severity = Severity.LOW
    else:
        severity = Severity.OPPORTUNISTIC
    deadline = snapshot.colony_day + COUNCIL_DAYS
    candidates = [
        _cand(
            ObjectiveKind.WORLD_DIPLOMACY_HOLD,
            guardian=GuardianId.WORLD_DIPLOMACY,
            severity=severity,
            evidence=[f"factions={factions}"],
            deadline_day=deadline,
        )
    ]
    return GuardianReport(
        guardian_id=GuardianId.WORLD_DIPLOMACY,
        severity=severity,
        risks=[f"factions={factions}"],
        objectives=["Avoid hostile diplomacy gambles", "Note trade only when buffers allow"],
        evidence=[snapshot.diplomacy_summary or "diplomacy unknown"],
        claims=[GuardianClaim(claim_id="world", statement="Diplomacy is opportunistic under survival pressure")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=empty_unknown_budgets(),
        deadline_day=deadline,
    )


def _prosperity(snapshot: CouncilSnapshot) -> GuardianReport:
    wealth = snapshot.wealth
    food = snapshot.food_days
    if food is not None and food < 5:
        severity = Severity.OPPORTUNISTIC
    elif wealth is not None and wealth > 10000:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    deadline = snapshot.colony_day + COUNCIL_DAYS
    candidates = [
        _cand(
            ObjectiveKind.PROSPERITY_DEFER,
            guardian=GuardianId.PROSPERITY_DEVELOPMENT,
            severity=severity,
            evidence=[f"wealth={wealth}"],
            deadline_day=deadline,
        )
    ]
    return GuardianReport(
        guardian_id=GuardianId.PROSPERITY_DEVELOPMENT,
        severity=severity,
        risks=[f"wealth={wealth}", f"silver={snapshot.silver}"],
        objectives=["Defer wealth projects under survival pressure"],
        evidence=[snapshot.economy_summary or "economy unknown"],
        claims=[GuardianClaim(claim_id="prosperity", statement="Prosperity yields to higher-severity guardians")],
        candidates=cap_guardian_candidates(candidates),
        budget_demand=_demand(("construction_capacity", None), ("steel", snapshot.budgets.known_amount("steel"))),
        deadline_day=deadline,
    )


_ANALYSTS = (
    _hostile,
    _medical,
    _food,
    _environment,
    _population,
    _power,
    _resources,
    _technology,
    _world,
    _prosperity,
)


def run_guardian_analysts(snapshot: CouncilSnapshot) -> list[GuardianReport]:
    """Inspect one frozen snapshot. Must not mutate snapshot identity fields.

    UNKNOWN domains emit no fabricated CRITICAL claims beyond observed counters.
    """
    reports = [analyst(snapshot) for analyst in _ANALYSTS]
    if len(reports) != 10:
        raise RuntimeError("guardian council requires exactly ten analysts")
    ids = {item.guardian_id for item in reports}
    if len(ids) != 10:
        raise RuntimeError("guardian ids must be unique")
    for report in reports:
        if len(report.candidates) > 3:
            raise RuntimeError(f"{report.guardian_id.value} exceeded candidate cap")
    return reports
