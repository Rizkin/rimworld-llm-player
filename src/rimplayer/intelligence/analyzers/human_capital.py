"""Human-capital analyzers (WAVE 2 / Agent F — F001–F024).

Read-only derivation from PawnDossier batches. Optimizes colony portfolio
(redundancy, conflicts, passion benefit, health/inability penalties) —
not highest-skill-only and not maximize-every-passion.
DLC roles stay UNKNOWN when pawn DLC fields are null (NOT_EXPOSED).
"""

from __future__ import annotations

from dataclasses import dataclass

from rimplayer.intelligence.models.common import FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.human_capital import (
    ColonyCapabilityMatrix,
    HumanCapitalDossier,
    PawnDevelopmentPlan,
    RecruitCandidateEvaluation,
    RecruitFitBand,
    RecruitmentNeed,
    RecruitmentNeeds,
    RoleCandidate,
    RoleConflict,
    RoleCoverage,
    RoleCoverageEntry,
    RoleFamily,
    RoleFitnessComponents,
)
from rimplayer.intelligence.models.pawns import PawnDossier, PawnDossierBatch, SkillEntry

# Core skilled roles — skill DefNames observed on colonists/detailed.
_ROLE_SKILL: dict[RoleFamily, str] = {
    RoleFamily.DOCTOR: "Medicine",
    RoleFamily.COOK: "Cooking",
    RoleFamily.BUILDER: "Construction",
    RoleFamily.GROWER: "Plants",
    RoleFamily.RESEARCHER: "Intellectual",
    RoleFamily.CRAFTER: "Crafting",
    RoleFamily.MINER: "Mining",
    RoleFamily.SOCIAL_WARDEN: "Social",
    RoleFamily.ANIMAL_HANDLER: "Animals",
    RoleFamily.HUNTER: "Animals",
    RoleFamily.RANGED: "Shooting",
    RoleFamily.MELEE: "Melee",
}

# Optional work_type names observed on work_priorities (incapability signal).
_ROLE_WORK_TYPES: dict[RoleFamily, frozenset[str]] = {
    RoleFamily.DOCTOR: frozenset({"Doctor"}),
    RoleFamily.COOK: frozenset({"Cooking"}),
    RoleFamily.BUILDER: frozenset({"Construction"}),
    RoleFamily.GROWER: frozenset({"Growing", "PlantCutting"}),
    RoleFamily.RESEARCHER: frozenset({"Research"}),
    RoleFamily.CRAFTER: frozenset({"Crafting", "Smithing", "Tailoring"}),
    RoleFamily.MINER: frozenset({"Mining"}),
    RoleFamily.SOCIAL_WARDEN: frozenset({"Warden"}),
    RoleFamily.ANIMAL_HANDLER: frozenset({"Handling"}),
    RoleFamily.HUNTER: frozenset({"Hunting"}),
    RoleFamily.HAULER: frozenset({"Hauling", "BasicWorker"}),
    RoleFamily.FIREFIGHTER: frozenset({"Firefighter"}),
}

# Unskilled labor roles — capability from work disable flags only.
_UNSKILLED_ROLES: frozenset[RoleFamily] = frozenset(
    {RoleFamily.HAULER, RoleFamily.FIREFIGHTER}
)

# DLC roles — require exposed pawn fields (matrix NOT_EXPOSED today).
_DLC_ROLES: frozenset[RoleFamily] = frozenset(
    {
        RoleFamily.LEADER,
        RoleFamily.MORAL_GUIDE,
        RoleFamily.IDEOLOGY_SPECIALIST,
        RoleFamily.MECHANITOR,
        RoleFamily.PSYCASTER,
    }
)

_CORE_ROLES: tuple[RoleFamily, ...] = (
    RoleFamily.DOCTOR,
    RoleFamily.COOK,
    RoleFamily.BUILDER,
    RoleFamily.GROWER,
    RoleFamily.RESEARCHER,
    RoleFamily.CRAFTER,
    RoleFamily.MINER,
    RoleFamily.SOCIAL_WARDEN,
    RoleFamily.ANIMAL_HANDLER,
    RoleFamily.HUNTER,
    RoleFamily.RANGED,
    RoleFamily.MELEE,
    RoleFamily.HAULER,
    RoleFamily.FIREFIGHTER,
)

# Assignment priority: fill survival/labor gaps before combat niches.
_ASSIGN_PRIORITY: tuple[RoleFamily, ...] = (
    RoleFamily.DOCTOR,
    RoleFamily.COOK,
    RoleFamily.GROWER,
    RoleFamily.BUILDER,
    RoleFamily.HAULER,
    RoleFamily.FIREFIGHTER,
    RoleFamily.MINER,
    RoleFamily.RESEARCHER,
    RoleFamily.CRAFTER,
    RoleFamily.ANIMAL_HANDLER,
    RoleFamily.SOCIAL_WARDEN,
    RoleFamily.HUNTER,
    RoleFamily.RANGED,
    RoleFamily.MELEE,
)

# Conflict pairs when the same pawn is sole capable coverage for both (F008).
_CONFLICT_PAIRS: tuple[tuple[RoleFamily, RoleFamily, str], ...] = (
    (RoleFamily.DOCTOR, RoleFamily.RANGED, "ONLY_DOCTOR_IS_FRONTLINE_RANGED"),
    (RoleFamily.DOCTOR, RoleFamily.MELEE, "ONLY_DOCTOR_IS_FRONTLINE_MELEE"),
    (RoleFamily.DOCTOR, RoleFamily.HUNTER, "ONLY_DOCTOR_IS_HUNTER"),
    (RoleFamily.COOK, RoleFamily.GROWER, "ONLY_COOK_IS_ONLY_GROWER"),
)

# Comparative skill floors (relative colony heuristics — not universal wiki thresholds).
_CAPABLE_MIN_LEVEL = 1
_STRONG_LEVEL = 5
_WEAK_BACKUP_LEVEL = 3


@dataclass(frozen=True)
class _Scored:
    dossier: PawnDossier
    components: RoleFitnessComponents
    skill_level: int | None
    passion: int | None


def analyze_human_capital(
    batch: PawnDossierBatch,
    *,
    recruit_candidates: list[PawnDossier] | None = None,
) -> HumanCapitalDossier:
    """Full F001–F022 pipeline for one observation."""
    living = [d for d in batch.dossiers if not _is_dead(d)]
    matrix = build_capability_matrix(living, observation_tick=batch.observation_tick)
    plans = build_development_plans(living, matrix)
    needs = derive_recruitment_needs(matrix, observation_tick=batch.observation_tick)
    evaluations: list[RecruitCandidateEvaluation] = []
    notes: list[str] = []
    if recruit_candidates is None:
        notes.append(
            "recruit_candidates omitted; prisoner/recruit evaluation NEEDS_PROBE "
            "(matrix #78) — pass PawnDossier candidates to evaluate_recruit_candidates"
        )
    else:
        evaluations = evaluate_recruit_candidates(matrix, recruit_candidates)
        if not recruit_candidates:
            notes.append("recruit_candidates empty; no evaluations")

    return HumanCapitalDossier(
        observation_tick=batch.observation_tick,
        capability_matrix=matrix,
        development_plans=plans,
        recruitment_needs=needs,
        recruit_evaluations=evaluations,
        notes=notes,
    )


def build_capability_matrix(
    dossiers: list[PawnDossier],
    *,
    observation_tick: int | None = None,
) -> ColonyCapabilityMatrix:
    """F001–F008: role coverage, fragility, conflicts."""
    living = [d for d in dossiers if not _is_dead(d)]
    roles: list[RoleCoverageEntry] = []
    for role in list(_CORE_ROLES) + list(_DLC_ROLES):
        roles.append(_coverage_for_role(role, living))

    conflicts = _detect_conflicts(roles, living)
    spf = [
        e.role
        for e in roles
        if e.coverage == RoleCoverage.SINGLE_POINT_FAILURE
    ]
    missing = [e.role for e in roles if e.coverage == RoleCoverage.NONE]

    prov = ProvenanceMap()
    prov.set("roles", FieldProvenance.DERIVED)
    prov.set("conflicts", FieldProvenance.DERIVED)
    for role in _DLC_ROLES:
        entry = next(e for e in roles if e.role == role)
        if entry.coverage == RoleCoverage.UNKNOWN:
            prov.set(f"role.{role.value}", FieldProvenance.NOT_EXPOSED)

    notes = [
        "Coverage uses skill/passion/incap/health — not highest-skill-only (F006).",
        "DLC roles UNKNOWN when ideology/mechanitor/psylink fields null.",
    ]
    return ColonyCapabilityMatrix(
        observation_tick=observation_tick,
        pawn_count=len(living),
        roles=roles,
        conflicts=conflicts,
        single_point_failures=spf,
        missing_roles=missing,
        notes=notes,
        provenance=prov,
    )


def build_development_plans(
    dossiers: list[PawnDossier],
    matrix: ColonyCapabilityMatrix,
) -> list[PawnDevelopmentPlan]:
    """F009–F016, F024: portfolio primary/secondary/backup + targets.

    Ordering doctrine (P50-02): coverage → redundancy → specialization → individual.
    Critical-pawn conflicts (sole doctor on frontline etc.) stay surfaced via
    matrix.conflicts and PROTECT_FROM_FRONTLINE posture.
    """
    living = [d for d in dossiers if not _is_dead(d)]
    if not living:
        return []

    fitness: dict[tuple[int, RoleFamily], RoleFitnessComponents] = {}
    for dossier in living:
        for role in _CORE_ROLES:
            fitness[(dossier.pawn_id, role)] = score_role_fitness(dossier, role)

    gap_urgency = _gap_urgency(matrix)
    # pawn_id -> ordered roles assigned
    assigned: dict[int, list[RoleFamily]] = {d.pawn_id: [] for d in living}
    primary_holders: dict[RoleFamily, int] = {}

    # Pass 0 (coverage): force primaries onto NONE / SPF *survival/labor* roles first.
    # Specialization SPF (researcher/crafter/…) waits for Pass 1 so doctor/cook/grower
    # keep primary slots under the coverage → redundancy → specialization doctrine.
    _COVERAGE_PASS_ROLES = frozenset(
        {
            RoleFamily.DOCTOR,
            RoleFamily.COOK,
            RoleFamily.GROWER,
            RoleFamily.BUILDER,
            RoleFamily.HAULER,
            RoleFamily.FIREFIGHTER,
            RoleFamily.MINER,
        }
    )
    coverage_roles = [
        role
        for role in _ASSIGN_PRIORITY
        if gap_urgency.get(role, 0) >= 2 and role in _COVERAGE_PASS_ROLES
    ]
    for role in coverage_roles:
        ranked = sorted(
            living,
            key=lambda d: (
                fitness[(d.pawn_id, role)].total,
                fitness[(d.pawn_id, role)].passion_bonus,
                -len(assigned[d.pawn_id]),
            ),
            reverse=True,
        )
        for dossier in ranked:
            comps = fitness[(dossier.pawn_id, role)]
            if not comps.capable or role in assigned[dossier.pawn_id]:
                continue
            if assigned[dossier.pawn_id] and gap_urgency.get(role, 0) < 3:
                # Prefer empty primary unless hard NONE gap.
                if any(
                    len(assigned[x.pawn_id]) == 0 and fitness[(x.pawn_id, role)].capable
                    for x in living
                ):
                    continue
            assigned[dossier.pawn_id].append(role)
            primary_holders.setdefault(role, dossier.pawn_id)
            break

    # Pass 1: fill remaining priority roles (redundancy after coverage).
    for role in _ASSIGN_PRIORITY:
        ranked = sorted(
            living,
            key=lambda d: (
                fitness[(d.pawn_id, role)].total,
                fitness[(d.pawn_id, role)].passion_bonus,
                -len(assigned[d.pawn_id]),
            ),
            reverse=True,
        )
        for dossier in ranked:
            comps = fitness[(dossier.pawn_id, role)]
            if not comps.capable:
                continue
            if len(assigned[dossier.pawn_id]) >= 1 and gap_urgency.get(role, 0) < 2:
                # Prefer empty primary slots unless role is a hard gap.
                if any(len(assigned[x.pawn_id]) == 0 for x in living if fitness[(x.pawn_id, role)].capable):
                    continue
            if role in assigned[dossier.pawn_id]:
                continue
            if _conflicts_with_assigned(role, assigned[dossier.pawn_id]) and gap_urgency.get(role, 0) < 2:
                continue
            assigned[dossier.pawn_id].append(role)
            if role not in primary_holders:
                primary_holders[role] = dossier.pawn_id
            break

    # Pass 2: secondary/backup — redundancy gain for SPF/NONE roles.
    for role in _ASSIGN_PRIORITY:
        urgency = gap_urgency.get(role, 0)
        if urgency <= 0 and role in primary_holders:
            # Still add one backup when only one capable.
            entry = _role_entry(matrix, role)
            if entry and entry.capable_count >= 2:
                continue
        ranked = sorted(
            living,
            key=lambda d: (
                fitness[(d.pawn_id, role)].total + (1.5 if urgency >= 2 else 0.0),
                -len(assigned[d.pawn_id]),
            ),
            reverse=True,
        )
        for dossier in ranked:
            comps = fitness[(dossier.pawn_id, role)]
            if not comps.capable:
                continue
            if role in assigned[dossier.pawn_id]:
                continue
            if len(assigned[dossier.pawn_id]) >= 3:
                continue
            if _conflicts_with_assigned(role, assigned[dossier.pawn_id][:1]):
                # Allow as backup of conflicting primary only when SPF urgency.
                if urgency < 2:
                    continue
            assigned[dossier.pawn_id].append(role)

    # Pass 3: passion secondary only if portfolio gap, not every passion (F011).
    for dossier in living:
        slots = assigned[dossier.pawn_id]
        if len(slots) >= 3:
            continue
        passionate = _passionate_roles(dossier)
        for role in passionate:
            if role in slots:
                continue
            if not fitness[(dossier.pawn_id, role)].capable:
                continue
            if gap_urgency.get(role, 0) == 0 and len(slots) >= 2:
                continue
            if _conflicts_with_assigned(role, slots[:1]) and gap_urgency.get(role, 0) < 2:
                continue
            slots.append(role)
            if len(slots) >= 3:
                break

    plans: list[PawnDevelopmentPlan] = []
    for dossier in living:
        slots = assigned[dossier.pawn_id]
        primary = slots[0] if slots else None
        secondary = slots[1] if len(slots) > 1 else None
        backups = slots[2:]
        avoid = _avoid_roles(dossier, primary)
        targets = _development_targets(dossier, matrix, fitness, primary, secondary)
        posture = _equipment_risk_posture(primary, secondary, backups)
        reasons = _plan_reason_codes(dossier, primary, secondary, targets, matrix)
        component_notes = [
            f"{role.value}:total={fitness[(dossier.pawn_id, role)].total:.2f}"
            f":capable={fitness[(dossier.pawn_id, role)].capable}"
            for role in (primary, secondary, *backups)
            if role is not None
        ]
        plans.append(
            PawnDevelopmentPlan(
                pawn_id=dossier.pawn_id,
                name=dossier.name,
                primary_role=primary,
                secondary_role=secondary,
                backup_roles=backups,
                development_targets=targets,
                avoid_roles=avoid,
                equipment_risk_posture=posture,
                reason_codes=reasons,
                component_notes=component_notes,
                provenance=FieldProvenance.DERIVED,
            )
        )
    return plans


def derive_recruitment_needs(
    matrix: ColonyCapabilityMatrix,
    *,
    observation_tick: int | None = None,
) -> RecruitmentNeeds:
    """F019: P0 backup doctor etc. — plan-only, no recruit mutation."""
    needs: list[RecruitmentNeed] = []
    for entry in matrix.roles:
        if entry.role in _DLC_ROLES and entry.coverage == RoleCoverage.UNKNOWN:
            continue
        if entry.coverage == RoleCoverage.NONE:
            needs.append(
                RecruitmentNeed(
                    role=entry.role,
                    priority="P0",
                    coverage=entry.coverage,
                    reason_codes=[f"MISSING_{entry.role.value.upper()}"],
                )
            )
        elif entry.coverage == RoleCoverage.SINGLE_POINT_FAILURE:
            priority = "P0" if entry.role in {
                RoleFamily.DOCTOR,
                RoleFamily.COOK,
                RoleFamily.GROWER,
                RoleFamily.HAULER,
            } else "P1"
            needs.append(
                RecruitmentNeed(
                    role=entry.role,
                    priority=priority,
                    coverage=entry.coverage,
                    reason_codes=[f"SPF_{entry.role.value.upper()}"],
                )
            )
        elif entry.coverage == RoleCoverage.WEAK_BACKUP:
            needs.append(
                RecruitmentNeed(
                    role=entry.role,
                    priority="P2",
                    coverage=entry.coverage,
                    reason_codes=[f"WEAK_BACKUP_{entry.role.value.upper()}"],
                )
            )

    # Stable order: P0 then P1 then P2, then role name.
    priority_rank = {"P0": 0, "P1": 1, "P2": 2}
    needs.sort(key=lambda n: (priority_rank.get(n.priority, 9), n.role.value))

    prov = ProvenanceMap()
    prov.set("needs", FieldProvenance.DERIVED)
    return RecruitmentNeeds(
        observation_tick=observation_tick,
        needs=needs,
        notes=["No recruit mutation from intelligence (F019–F022)."],
        provenance=prov,
    )


def evaluate_recruit_candidates(
    matrix: ColonyCapabilityMatrix,
    candidates: list[PawnDossier],
) -> list[RecruitCandidateEvaluation]:
    """F020–F022: score candidates vs gaps. Never emits recruit commands."""
    gap_roles = {
        e.role
        for e in matrix.roles
        if e.coverage in {
            RoleCoverage.NONE,
            RoleCoverage.SINGLE_POINT_FAILURE,
            RoleCoverage.WEAK_BACKUP,
        }
        and e.role not in _DLC_ROLES
    }
    urgency = _gap_urgency(matrix)
    out: list[RecruitCandidateEvaluation] = []
    for cand in candidates:
        if _is_dead(cand):
            out.append(
                RecruitCandidateEvaluation(
                    candidate_id=cand.pawn_id,
                    name=cand.name,
                    fit_band=RecruitFitBand.NOT_USEFUL,
                    reason_codes=["CANDIDATE_DEAD"],
                    provenance=FieldProvenance.DERIVED,
                )
            )
            continue
        by_role: dict[str, RoleFitnessComponents] = {}
        fills: list[RoleFamily] = []
        best_role: RoleFamily | None = None
        best_score = -1.0
        for role in _CORE_ROLES:
            comps = score_role_fitness(cand, role)
            by_role[role.value] = comps
            if comps.capable and role in gap_roles:
                fills.append(role)
                weighted = comps.total + urgency.get(role, 0) * 2.0
                if weighted > best_score:
                    best_score = weighted
                    best_role = role
        fit = _fit_band(fills, urgency, best_role)
        reasons = (
            [f"FILLS_{r.value.upper()}" for r in fills] if fills else ["NO_GAP_FILL"]
        )
        if best_role is not None:
            reasons.append(f"BEST_GAP_{best_role.value.upper()}")
        out.append(
            RecruitCandidateEvaluation(
                candidate_id=cand.pawn_id,
                name=cand.name,
                fills_gaps=fills,
                best_gap_role=best_role,
                fit_band=fit,
                fitness_components_by_role=by_role,
                reason_codes=reasons,
                provenance=FieldProvenance.DERIVED,
            )
        )
    return out


def explain_role_fitness(
    dossier: PawnDossier,
    role: RoleFamily,
) -> dict[str, object]:
    """RoleFitnessComponents debug dump for explainability (P50-02).

    Returns a JSON-serializable dict with every scoring component plus
    human-readable notes — not an opaque total.
    """
    comps = score_role_fitness(dossier, role)
    skill_name = _ROLE_SKILL.get(role)
    skill = _find_skill(dossier, skill_name) if skill_name else None
    return {
        "pawn_id": dossier.pawn_id,
        "name": dossier.name,
        "role": role.value,
        "skill_name": skill_name,
        "skill_level": skill.level if skill is not None else None,
        "passion": skill.passion if skill is not None else None,
        "components": comps.model_dump(mode="json"),
        "capable": comps.capable,
        "reason_codes": list(comps.reason_codes),
        "explain": (
            f"total={comps.total:.2f} "
            f"(skill={comps.skill_score:.2f} + passion={comps.passion_bonus:.2f} "
            f"- incap={comps.incapability_penalty:.2f} - health={comps.health_penalty:.2f} "
            f"+ redundancy={comps.redundancy_gain:.2f} - conflict={comps.role_conflict_penalty:.2f})"
        ),
    }


def explain_colony_role_fitness(
    dossiers: list[PawnDossier],
    *,
    roles: tuple[RoleFamily, ...] | None = None,
) -> list[dict[str, object]]:
    """Debug dump of RoleFitnessComponents for every living pawn × role."""
    living = [d for d in dossiers if not _is_dead(d)]
    role_list = roles if roles is not None else _CORE_ROLES
    rows: list[dict[str, object]] = []
    for dossier in living:
        for role in role_list:
            rows.append(explain_role_fitness(dossier, role))
    return rows


def marginal_recruit_value(
    matrix: ColonyCapabilityMatrix,
    candidate: PawnDossier,
    *,
    colony_dossiers: list[PawnDossier] | None = None,
) -> dict[str, object]:
    """Before/after capability delta for one recruit (P50-02).

    Compares current matrix to the matrix after adding the candidate.
    Same candidate vs two colonies: call twice with different matrices.
    """
    before = {
        e.role.value: {
            "coverage": e.coverage.value,
            "capable_count": e.capable_count,
            "fragility": e.fragility,
        }
        for e in matrix.roles
        if e.role not in _DLC_ROLES or e.coverage != RoleCoverage.UNKNOWN
    }
    living = list(colony_dossiers) if colony_dossiers is not None else []
    if not living:
        # Reconstruct minimal living set from matrix candidates when dossiers omitted.
        living = []
    after_dossiers = [*living, candidate] if living else [candidate]
    after_matrix = build_capability_matrix(
        after_dossiers,
        observation_tick=matrix.observation_tick,
    )
    after = {
        e.role.value: {
            "coverage": e.coverage.value,
            "capable_count": e.capable_count,
            "fragility": e.fragility,
        }
        for e in after_matrix.roles
        if e.role not in _DLC_ROLES or e.coverage != RoleCoverage.UNKNOWN
    }
    improved: list[str] = []
    worsened: list[str] = []
    rank = {
        RoleCoverage.NONE.value: 0,
        RoleCoverage.SINGLE_POINT_FAILURE.value: 1,
        RoleCoverage.WEAK_BACKUP.value: 2,
        RoleCoverage.ADEQUATE.value: 3,
        RoleCoverage.STRONG.value: 4,
        RoleCoverage.UNKNOWN.value: -1,
    }
    for role, after_row in after.items():
        before_row = before.get(role)
        if before_row is None:
            improved.append(role)
            continue
        if rank.get(str(after_row.get("coverage")), -1) > rank.get(str(before_row.get("coverage")), -1):
            improved.append(role)
        elif rank.get(str(after_row.get("coverage")), -1) < rank.get(str(before_row.get("coverage")), -1):
            worsened.append(role)
        elif int(after_row.get("capable_count") or 0) > int(before_row.get("capable_count") or 0):
            improved.append(role)

    evaluation = evaluate_recruit_candidates(matrix, [candidate])
    fit = evaluation[0] if evaluation else None
    return {
        "candidate_id": candidate.pawn_id,
        "name": candidate.name,
        "before": before,
        "after": after,
        "roles_improved": improved,
        "roles_worsened": worsened,
        "marginal_score": float(len(improved)) - 0.5 * float(len(worsened)),
        "fit_band": fit.fit_band.value if fit else RecruitFitBand.UNKNOWN.value,
        "fills_gaps": [r.value for r in fit.fills_gaps] if fit else [],
        "reason_codes": list(fit.reason_codes) if fit else ["NO_EVALUATION"],
    }


def score_role_fitness(dossier: PawnDossier, role: RoleFamily) -> RoleFitnessComponents:
    """Componentized fitness (F007, F013–F018)."""
    reasons: list[str] = []
    if role in _DLC_ROLES:
        return _dlc_fitness(dossier, role)

    if _is_dead(dossier):
        return RoleFitnessComponents(
            incapability_penalty=10.0,
            health_penalty=10.0,
            total=0.0,
            capable=False,
            reason_codes=["DEAD"],
        )

    skill_score = 0.0
    passion_bonus = 0.0
    incap_pen = 0.0
    health_pen = 0.0
    capable = True

    if _work_incapable(dossier, role):
        incap_pen = 10.0
        capable = False
        reasons.append("WORK_DISABLED")

    if role in _UNSKILLED_ROLES:
        skill_score = 3.0 if capable else 0.0
        if capable:
            reasons.append("UNSKILLED_LABOR_OK")
    else:
        skill_name = _ROLE_SKILL[role]
        skill = _find_skill(dossier, skill_name)
        if skill is None:
            capable = False
            incap_pen = max(incap_pen, 5.0)
            reasons.append("SKILL_MISSING")
        else:
            if skill.totally_disabled or skill.permanently_disabled:
                incap_pen = 10.0
                capable = False
                reasons.append("SKILL_DISABLED")
            elif skill.level is None:
                capable = False
                reasons.append("SKILL_LEVEL_UNKNOWN")
            elif skill.level < _CAPABLE_MIN_LEVEL:
                capable = False
                reasons.append("SKILL_BELOW_CAPABLE")
            else:
                skill_score = float(skill.level)
                if skill.passion and skill.passion > 0:
                    # Passion learning benefit (F015) — modest, not maximize-all.
                    passion_bonus = 0.5 * float(skill.passion)
                    reasons.append(f"PASSION_{skill.passion}")
                # Hunter also benefits from Shooting when present.
                if role == RoleFamily.HUNTER:
                    shoot = _find_skill(dossier, "Shooting")
                    if (
                        shoot is not None
                        and shoot.level is not None
                        and not shoot.totally_disabled
                        and not shoot.permanently_disabled
                    ):
                        skill_score += 0.25 * float(shoot.level)
                        reasons.append("HUNTER_SHOOTING_SUPPORT")

    if dossier.health.is_downed is True:
        health_pen = 8.0
        capable = False
        reasons.append("DOWNED")
    # Do not treat observed moving==0.0 alone as immobile (Agent E probe quirk).

    total = max(0.0, skill_score + passion_bonus - incap_pen - health_pen)
    if not capable:
        total = 0.0
    return RoleFitnessComponents(
        skill_score=skill_score,
        passion_bonus=passion_bonus,
        incapability_penalty=incap_pen,
        health_penalty=health_pen,
        redundancy_gain=0.0,
        role_conflict_penalty=0.0,
        total=total,
        capable=capable,
        reason_codes=reasons,
    )


def _dlc_fitness(dossier: PawnDossier, role: RoleFamily) -> RoleFitnessComponents:
    """DLC roles: only OBSERVED when pawn fields present; else NOT_EXPOSED."""
    if role == RoleFamily.MECHANITOR:
        if dossier.mechanitor is True:
            return RoleFitnessComponents(
                skill_score=5.0,
                total=5.0,
                capable=True,
                reason_codes=["MECHANITOR_OBSERVED"],
            )
        if dossier.mechanitor is False:
            return RoleFitnessComponents(
                capable=False,
                reason_codes=["NOT_MECHANITOR"],
            )
        return RoleFitnessComponents(
            capable=False,
            reason_codes=["MECHANITOR_NOT_EXPOSED"],
        )
    if role == RoleFamily.PSYCASTER:
        if dossier.psylink_level is not None and dossier.psylink_level > 0:
            return RoleFitnessComponents(
                skill_score=float(dossier.psylink_level),
                total=float(dossier.psylink_level),
                capable=True,
                reason_codes=["PSYLINK_OBSERVED"],
            )
        if dossier.psylink_level == 0:
            return RoleFitnessComponents(capable=False, reason_codes=["NO_PSYLINK"])
        return RoleFitnessComponents(
            capable=False,
            reason_codes=["PSYCASTER_NOT_EXPOSED"],
        )
    if role in {
        RoleFamily.LEADER,
        RoleFamily.MORAL_GUIDE,
        RoleFamily.IDEOLOGY_SPECIALIST,
    }:
        if dossier.ideology_role:
            label = dossier.ideology_role.lower()
            match = (
                (role == RoleFamily.LEADER and "leader" in label)
                or (role == RoleFamily.MORAL_GUIDE and ("moral" in label or "guide" in label))
                or (role == RoleFamily.IDEOLOGY_SPECIALIST and "specialist" in label)
            )
            if match:
                return RoleFitnessComponents(
                    skill_score=5.0,
                    total=5.0,
                    capable=True,
                    reason_codes=["IDEOLOGY_ROLE_OBSERVED"],
                )
            return RoleFitnessComponents(
                capable=False,
                reason_codes=["IDEOLOGY_ROLE_MISMATCH"],
            )
        return RoleFitnessComponents(
            capable=False,
            reason_codes=["IDEOLOGY_ROLE_NOT_EXPOSED"],
        )
    return RoleFitnessComponents(capable=False, reason_codes=["DLC_UNKNOWN"])


def _coverage_for_role(role: RoleFamily, living: list[PawnDossier]) -> RoleCoverageEntry:
    if role in _DLC_ROLES:
        scored = [_score_pair(d, role) for d in living]
        capable = [s for s in scored if s.components.capable]
        if not capable and all(
            "NOT_EXPOSED" in c for s in scored for c in s.components.reason_codes
        ):
            return RoleCoverageEntry(
                role=role,
                coverage=RoleCoverage.UNKNOWN,
                capable_count=0,
                candidates=[
                    RoleCandidate(
                        pawn_id=s.dossier.pawn_id,
                        name=s.dossier.name,
                        skill_level=s.skill_level,
                        passion=s.passion,
                        components=s.components,
                    )
                    for s in scored
                ],
                notes=["DLC field NOT_EXPOSED on all pawns"],
                provenance=FieldProvenance.NOT_EXPOSED,
            )
        return _entry_from_scored(role, scored, capable)

    scored = [_score_pair(d, role) for d in living]
    capable = [s for s in scored if s.components.capable]
    return _entry_from_scored(role, scored, capable)


def _score_pair(dossier: PawnDossier, role: RoleFamily) -> _Scored:
    comps = score_role_fitness(dossier, role)
    skill_level = None
    passion = None
    if role in _ROLE_SKILL:
        skill = _find_skill(dossier, _ROLE_SKILL[role])
        if skill is not None:
            skill_level = skill.level
            passion = skill.passion
    return _Scored(dossier, comps, skill_level, passion)


def _entry_from_scored(
    role: RoleFamily,
    scored: list[_Scored],
    capable: list[_Scored],
) -> RoleCoverageEntry:
    capable_sorted = sorted(capable, key=lambda s: s.components.total, reverse=True)
    candidates = [
        RoleCandidate(
            pawn_id=s.dossier.pawn_id,
            name=s.dossier.name,
            skill_level=s.skill_level,
            passion=s.passion,
            components=s.components,
        )
        for s in sorted(scored, key=lambda s: s.components.total, reverse=True)
    ]
    if not capable_sorted:
        return RoleCoverageEntry(
            role=role,
            coverage=RoleCoverage.NONE,
            capable_count=0,
            candidates=candidates,
            fragility=1.0,
            provenance=FieldProvenance.DERIVED,
        )

    primary = capable_sorted[0]
    backups = capable_sorted[1:]
    coverage = _band_for(capable_sorted)
    fragility = _fragility(capable_sorted)
    return RoleCoverageEntry(
        role=role,
        primary_pawn_id=primary.dossier.pawn_id,
        primary_name=primary.dossier.name,
        backup_pawn_ids=[s.dossier.pawn_id for s in backups],
        coverage=coverage,
        fragility=fragility,
        capable_count=len(capable_sorted),
        candidates=candidates,
        provenance=FieldProvenance.DERIVED,
    )


def _band_for(capable_sorted: list[_Scored]) -> RoleCoverage:
    n = len(capable_sorted)
    if n == 0:
        return RoleCoverage.NONE
    if n == 1:
        return RoleCoverage.SINGLE_POINT_FAILURE
    primary = capable_sorted[0]
    second = capable_sorted[1]
    second_level = second.skill_level if second.skill_level is not None else 0
    strong_count = sum(
        1
        for s in capable_sorted
        if (s.skill_level is not None and s.skill_level >= _STRONG_LEVEL)
        or s.components.total >= float(_STRONG_LEVEL)
    )
    if n >= 3 and strong_count >= 2:
        return RoleCoverage.STRONG
    if n >= 2 and strong_count >= 2:
        return RoleCoverage.STRONG
    if second_level < _WEAK_BACKUP_LEVEL and second.components.total < primary.components.total * 0.5:
        return RoleCoverage.WEAK_BACKUP
    if n >= 2:
        return RoleCoverage.ADEQUATE
    return RoleCoverage.SINGLE_POINT_FAILURE


def _fragility(capable_sorted: list[_Scored]) -> float:
    """1.0 = total fragility (none/SPF); approaches 0 with redundancy."""
    n = len(capable_sorted)
    if n <= 0:
        return 1.0
    if n == 1:
        return 1.0
    if n == 2:
        return 0.55
    return max(0.1, 1.0 / float(n))


def _detect_conflicts(
    roles: list[RoleCoverageEntry],
    living: list[PawnDossier],
) -> list[RoleConflict]:
    by_role = {e.role: e for e in roles}
    names = {d.pawn_id: d.name for d in living}
    conflicts: list[RoleConflict] = []
    for a, b, code in _CONFLICT_PAIRS:
        ea, eb = by_role.get(a), by_role.get(b)
        if ea is None or eb is None:
            continue
        if ea.coverage not in {
            RoleCoverage.NONE,
            RoleCoverage.SINGLE_POINT_FAILURE,
        }:
            continue
        if eb.coverage not in {
            RoleCoverage.NONE,
            RoleCoverage.SINGLE_POINT_FAILURE,
        }:
            continue
        if ea.primary_pawn_id is None or eb.primary_pawn_id is None:
            continue
        if ea.primary_pawn_id != eb.primary_pawn_id:
            continue
        # Sole capable for both roles on same pawn.
        if ea.capable_count == 1 and eb.capable_count == 1:
            conflicts.append(
                RoleConflict(
                    pawn_id=ea.primary_pawn_id,
                    name=names.get(ea.primary_pawn_id),
                    roles=[a, b],
                    conflict_code=code,
                    severity="HIGH",
                    reason_codes=[code, "SINGLE_POINT_BOTH_ROLES"],
                )
            )
    return conflicts


def _gap_urgency(matrix: ColonyCapabilityMatrix) -> dict[RoleFamily, int]:
    urgency: dict[RoleFamily, int] = {}
    for entry in matrix.roles:
        if entry.coverage == RoleCoverage.NONE:
            urgency[entry.role] = 3
        elif entry.coverage == RoleCoverage.SINGLE_POINT_FAILURE:
            urgency[entry.role] = 2
        elif entry.coverage == RoleCoverage.WEAK_BACKUP:
            urgency[entry.role] = 1
        else:
            urgency[entry.role] = 0
    return urgency


def _role_entry(matrix: ColonyCapabilityMatrix, role: RoleFamily) -> RoleCoverageEntry | None:
    for entry in matrix.roles:
        if entry.role == role:
            return entry
    return None


def _conflicts_with_assigned(role: RoleFamily, assigned: list[RoleFamily]) -> bool:
    for a, b, _code in _CONFLICT_PAIRS:
        if role == a and b in assigned:
            return True
        if role == b and a in assigned:
            return True
    return False


def _passionate_roles(dossier: PawnDossier) -> list[RoleFamily]:
    scored: list[tuple[int, RoleFamily]] = []
    seen: set[RoleFamily] = set()
    for role, skill_name in _ROLE_SKILL.items():
        skill = _find_skill(dossier, skill_name)
        if skill is None or not skill.passion or skill.passion <= 0:
            continue
        if role in seen:
            continue
        seen.add(role)
        scored.append((skill.passion, role))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [role for _passion, role in scored]


def _avoid_roles(dossier: PawnDossier, primary: RoleFamily | None) -> list[RoleFamily]:
    avoid: list[RoleFamily] = []
    for role in _CORE_ROLES:
        comps = score_role_fitness(dossier, role)
        if not comps.capable:
            avoid.append(role)
    if primary == RoleFamily.DOCTOR:
        # Prefer not also frontline when sole doctor — advisory avoid if combat not needed.
        for combat in (RoleFamily.RANGED, RoleFamily.MELEE, RoleFamily.HUNTER):
            if combat not in avoid:
                # Soft avoid only when doctor is primary — still list for planners.
                pass
    return avoid


def _development_targets(
    dossier: PawnDossier,
    matrix: ColonyCapabilityMatrix,
    fitness: dict[tuple[int, RoleFamily], RoleFitnessComponents],
    primary: RoleFamily | None,
    secondary: RoleFamily | None,
) -> list[str]:
    """Comparative targets (F010): raise backup skill when colony SPF/NONE."""
    targets: list[str] = []
    urgency = _gap_urgency(matrix)
    for role in _ASSIGN_PRIORITY:
        if role in _UNSKILLED_ROLES or role not in _ROLE_SKILL:
            continue
        if urgency.get(role, 0) < 2:
            continue
        comps = fitness[(dossier.pawn_id, role)]
        skill_name = _ROLE_SKILL[role]
        skill = _find_skill(dossier, skill_name)
        if skill is None or skill.level is None:
            continue
        if comps.capable is False and "SKILL_DISABLED" in comps.reason_codes:
            continue
        # Medicine 5 without passion still valuable if backup is 0 (F010).
        entry = _role_entry(matrix, role)
        backup_max = 0
        if entry is not None:
            for cand in entry.candidates:
                if cand.pawn_id == dossier.pawn_id:
                    continue
                if cand.skill_level is not None:
                    backup_max = max(backup_max, cand.skill_level)
        if skill.level < _STRONG_LEVEL and (backup_max < _CAPABLE_MIN_LEVEL or urgency[role] >= 2):
            targets.append(f"{skill_name}>={_STRONG_LEVEL}")
    # Primary skill polish.
    for maybe_role in (primary, secondary):
        if maybe_role is None or maybe_role not in _ROLE_SKILL:
            continue
        skill_name = _ROLE_SKILL[maybe_role]
        skill = _find_skill(dossier, skill_name)
        if skill is not None and skill.level is not None and skill.level < _STRONG_LEVEL:
            tag = f"{skill_name}>={_STRONG_LEVEL}"
            if tag not in targets:
                targets.append(tag)
    return targets[:4]


def _equipment_risk_posture(
    primary: RoleFamily | None,
    secondary: RoleFamily | None,
    backups: list[RoleFamily],
) -> str | None:
    roles = [r for r in (primary, secondary, *backups) if r is not None]
    if RoleFamily.DOCTOR in roles and (
        RoleFamily.RANGED in roles or RoleFamily.MELEE in roles or RoleFamily.HUNTER in roles
    ):
        return "PROTECT_FROM_FRONTLINE"
    if primary in {RoleFamily.RANGED, RoleFamily.MELEE, RoleFamily.HUNTER}:
        return "COMBAT_OK"
    if primary in {RoleFamily.DOCTOR, RoleFamily.RESEARCHER}:
        return "KEEP_SAFE"
    return "STANDARD"


def _plan_reason_codes(
    dossier: PawnDossier,
    primary: RoleFamily | None,
    secondary: RoleFamily | None,
    targets: list[str],
    matrix: ColonyCapabilityMatrix,
) -> list[str]:
    codes: list[str] = []
    if primary is not None:
        codes.append(f"PRIMARY_{primary.value.upper()}")
        entry = _role_entry(matrix, primary)
        if entry and entry.coverage == RoleCoverage.SINGLE_POINT_FAILURE:
            codes.append("FILLS_SPF")
        if entry and entry.coverage == RoleCoverage.NONE:
            codes.append("FILLS_NONE")
    if secondary is not None:
        codes.append(f"SECONDARY_{secondary.value.upper()}")
    if targets:
        codes.append("HAS_DEVELOPMENT_TARGETS")
    if dossier.health.is_downed:
        codes.append("DOWNED")
    return codes


def _fit_band(
    fills: list[RoleFamily],
    urgency: dict[RoleFamily, int],
    best: RoleFamily | None,
) -> RecruitFitBand:
    if not fills or best is None:
        return RecruitFitBand.NOT_USEFUL
    u = urgency.get(best, 0)
    if u >= 3:
        return RecruitFitBand.ATTRACTIVE
    if u >= 2:
        return RecruitFitBand.ATTRACTIVE if best in {
            RoleFamily.DOCTOR,
            RoleFamily.COOK,
            RoleFamily.GROWER,
        } else RecruitFitBand.CONDITIONAL
    if u >= 1:
        return RecruitFitBand.CONDITIONAL
    return RecruitFitBand.LOW_PRIORITY


def _find_skill(dossier: PawnDossier, name: str) -> SkillEntry | None:
    for skill in dossier.skills:
        if skill.name == name:
            return skill
    return None


def _work_incapable(dossier: PawnDossier, role: RoleFamily) -> bool:
    work_types = _ROLE_WORK_TYPES.get(role)
    if not work_types:
        return False
    disabled = {w.lower() for w in dossier.disabled_work_types}
    for wt in work_types:
        if wt.lower() in disabled:
            return True
    for wp in dossier.work_priorities:
        if wp.work_type in work_types and wp.is_totally_disabled is True:
            return True
    # skill:Name form from Agent E derivation
    if role in _ROLE_SKILL:
        skill_key = f"skill:{_ROLE_SKILL[role]}".lower()
        if skill_key in disabled:
            return True
    return False


def _is_dead(dossier: PawnDossier) -> bool:
    return dossier.health.is_dead is True
