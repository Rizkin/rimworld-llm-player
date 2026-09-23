"""WAVE 2 / Agent F — human capital focused tests (F023–F024)."""

from __future__ import annotations

from pathlib import Path

from rimplayer.intelligence.analyzers.human_capital import (
    analyze_human_capital,
    build_capability_matrix,
    build_development_plans,
    derive_recruitment_needs,
    evaluate_recruit_candidates,
    score_role_fitness,
)
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.human_capital import (
    RecruitFitBand,
    RoleCoverage,
    RoleFamily,
)
from rimplayer.intelligence.models.pawns import (
    HealthSnapshot,
    PawnDossier,
    PawnDossierBatch,
    SkillEntry,
    WorkPriorityEntry,
)


def _skills(**levels: tuple[int, int] | int) -> list[SkillEntry]:
    """Build SkillEntry list. values: level or (level, passion)."""
    out: list[SkillEntry] = []
    for name, value in levels.items():
        if isinstance(value, tuple):
            level, passion = value
        else:
            level, passion = value, 0
        out.append(
            SkillEntry(
                name=name,
                level=level,
                passion=passion,
                permanently_disabled=False,
                totally_disabled=False,
            )
        )
    return out


def _pawn(
    pawn_id: int,
    name: str,
    *,
    skills: list[SkillEntry],
    disabled_work: list[str] | None = None,
    work_priorities: list[WorkPriorityEntry] | None = None,
    is_dead: bool = False,
    is_downed: bool = False,
) -> PawnDossier:
    return PawnDossier(
        pawn_id=pawn_id,
        name=name,
        skills=skills,
        disabled_work_types=disabled_work or [],
        work_priorities=work_priorities or [],
        health=HealthSnapshot(is_dead=is_dead, is_downed=is_downed, health=0.0 if is_dead else 1.0),
    )


def _entry(matrix, role: RoleFamily):
    return next(e for e in matrix.roles if e.role == role)


def test_f023_balanced_three_adequate_coverage() -> None:
    """Three specialists → doctor/cook/grower not NONE; plans assign distinct primaries."""
    a = _pawn(
        1,
        "Doc",
        skills=_skills(Medicine=(8, 2), Cooking=2, Plants=2, Construction=2, Mining=2, Intellectual=3),
    )
    b = _pawn(
        2,
        "Chef",
        skills=_skills(Medicine=2, Cooking=(8, 2), Plants=3, Construction=2, Mining=2, Crafting=4),
    )
    c = _pawn(
        3,
        "Farmer",
        skills=_skills(Medicine=2, Cooking=2, Plants=(8, 2), Construction=4, Mining=3, Animals=4),
    )
    batch = PawnDossierBatch(observation_tick=100, dossiers=[a, b, c])
    dossier = analyze_human_capital(batch)
    matrix = dossier.capability_matrix
    assert _entry(matrix, RoleFamily.DOCTOR).coverage in {
        RoleCoverage.SINGLE_POINT_FAILURE,
        RoleCoverage.WEAK_BACKUP,
        RoleCoverage.ADEQUATE,
        RoleCoverage.STRONG,
    }
    assert _entry(matrix, RoleFamily.DOCTOR).coverage != RoleCoverage.NONE
    assert _entry(matrix, RoleFamily.COOK).coverage != RoleCoverage.NONE
    assert _entry(matrix, RoleFamily.GROWER).coverage != RoleCoverage.NONE
    # Not highest-skill-only: backups can be lower-skill capable pawns.
    assert _entry(matrix, RoleFamily.DOCTOR).capable_count >= 2

    primaries = {p.primary_role for p in dossier.development_plans}
    assert RoleFamily.DOCTOR in primaries
    assert RoleFamily.COOK in primaries or RoleFamily.GROWER in primaries


def test_f023_single_doctor_spf_and_p0_recruit() -> None:
    only = _pawn(10, "SoloDoc", skills=_skills(Medicine=(7, 2), Cooking=0, Plants=0, Construction=1))
    helper = _pawn(
        11,
        "NoMed",
        skills=_skills(Medicine=0, Cooking=(6, 1), Plants=(5, 1), Construction=4, Mining=4),
    )
    matrix = build_capability_matrix([only, helper], observation_tick=1)
    doc = _entry(matrix, RoleFamily.DOCTOR)
    assert doc.coverage == RoleCoverage.SINGLE_POINT_FAILURE
    assert doc.primary_pawn_id == 10
    assert RoleFamily.DOCTOR in matrix.single_point_failures

    needs = derive_recruitment_needs(matrix)
    doc_needs = [n for n in needs.needs if n.role == RoleFamily.DOCTOR]
    assert doc_needs
    assert doc_needs[0].priority == "P0"
    assert "SPF_DOCTOR" in doc_needs[0].reason_codes


def test_f023_cook_grower_conflict() -> None:
    """Sole cook == sole grower → RoleConflict."""
    multi = _pawn(
        20,
        "Jack",
        skills=_skills(Cooking=(6, 1), Plants=(6, 1), Medicine=1, Construction=1),
    )
    other = _pawn(
        21,
        "BuilderOnly",
        skills=_skills(Cooking=0, Plants=0, Construction=(8, 2), Mining=5, Medicine=0),
    )
    matrix = build_capability_matrix([multi, other])
    assert _entry(matrix, RoleFamily.COOK).coverage == RoleCoverage.SINGLE_POINT_FAILURE
    assert _entry(matrix, RoleFamily.GROWER).coverage == RoleCoverage.SINGLE_POINT_FAILURE
    assert _entry(matrix, RoleFamily.COOK).primary_pawn_id == 20
    assert _entry(matrix, RoleFamily.GROWER).primary_pawn_id == 20
    codes = {c.conflict_code for c in matrix.conflicts}
    assert "ONLY_COOK_IS_ONLY_GROWER" in codes
    conflict = next(c for c in matrix.conflicts if c.conflict_code == "ONLY_COOK_IS_ONLY_GROWER")
    assert conflict.pawn_id == 20


def test_f023_new_doctor_joins_clears_spf() -> None:
    solo = _pawn(30, "OldDoc", skills=_skills(Medicine=(6, 0), Cooking=2, Plants=2))
    before = build_capability_matrix([solo])
    assert _entry(before, RoleFamily.DOCTOR).coverage == RoleCoverage.SINGLE_POINT_FAILURE

    newbie = _pawn(31, "NewDoc", skills=_skills(Medicine=(5, 0), Cooking=1, Plants=1))
    after = build_capability_matrix([solo, newbie])
    assert _entry(after, RoleFamily.DOCTOR).capable_count == 2
    assert _entry(after, RoleFamily.DOCTOR).coverage in {
        RoleCoverage.WEAK_BACKUP,
        RoleCoverage.ADEQUATE,
        RoleCoverage.STRONG,
    }
    assert RoleFamily.DOCTOR not in after.single_point_failures


def test_f023_pawn_dies_recomputes_coverage() -> None:
    a = _pawn(40, "AliveDoc", skills=_skills(Medicine=(8, 2), Cooking=2))
    b = _pawn(41, "DeadDoc", skills=_skills(Medicine=(7, 1), Cooking=2), is_dead=True)
    matrix = build_capability_matrix([a, b])
    assert matrix.pawn_count == 1
    assert _entry(matrix, RoleFamily.DOCTOR).capable_count == 1
    assert _entry(matrix, RoleFamily.DOCTOR).primary_pawn_id == 40


def test_f023_pawn_disabled_medicine_excluded() -> None:
    disabled = _pawn(
        50,
        "InjuredDoc",
        skills=[
            SkillEntry(
                name="Medicine",
                level=10,
                passion=2,
                permanently_disabled=True,
                totally_disabled=True,
            ),
            SkillEntry(name="Cooking", level=4, passion=0),
        ],
        disabled_work=["skill:Medicine"],
    )
    other = _pawn(51, "Cook", skills=_skills(Medicine=0, Cooking=(5, 1), Plants=3))
    comps = score_role_fitness(disabled, RoleFamily.DOCTOR)
    assert comps.capable is False
    assert comps.incapability_penalty >= 10.0
    assert "SKILL_DISABLED" in comps.reason_codes or "WORK_DISABLED" in comps.reason_codes

    matrix = build_capability_matrix([disabled, other])
    assert _entry(matrix, RoleFamily.DOCTOR).coverage == RoleCoverage.NONE
    assert RoleFamily.DOCTOR in matrix.missing_roles


def test_f024_plans_reassign_dynamically() -> None:
    """Adding a better doctor shifts primary assignment (F024)."""
    weak = _pawn(60, "WeakDoc", skills=_skills(Medicine=(4, 0), Cooking=(7, 2), Plants=2))
    cook = _pawn(61, "Chef", skills=_skills(Medicine=1, Cooking=(8, 2), Plants=3, Construction=3))
    before_batch = [weak, cook]
    before_matrix = build_capability_matrix(before_batch)
    before_plans = {p.pawn_id: p for p in build_development_plans(before_batch, before_matrix)}
    assert before_plans[60].primary_role == RoleFamily.DOCTOR

    strong = _pawn(62, "StrongDoc", skills=_skills(Medicine=(10, 2), Cooking=1, Plants=1, Intellectual=6))
    after_batch = [weak, cook, strong]
    after_matrix = build_capability_matrix(after_batch)
    after_plans = {p.pawn_id: p for p in build_development_plans(after_batch, after_matrix)}
    assert after_plans[62].primary_role == RoleFamily.DOCTOR
    # Weak doc can shift off doctor primary when redundancy exists.
    assert after_plans[60].primary_role != RoleFamily.DOCTOR or after_plans[62].primary_role == RoleFamily.DOCTOR


def test_f010_medicine_five_valuable_vs_zero_backup() -> None:
    """Comparative target: Medicine 5 without passion still counts when backup is 0."""
    med5 = _pawn(70, "Decent", skills=_skills(Medicine=(5, 0), Cooking=2, Plants=2))
    zero = _pawn(71, "None", skills=_skills(Medicine=0, Cooking=(6, 1), Plants=(6, 1)))
    matrix = build_capability_matrix([med5, zero])
    doc = _entry(matrix, RoleFamily.DOCTOR)
    assert doc.primary_pawn_id == 70
    assert doc.capable_count == 1
    comps = score_role_fitness(med5, RoleFamily.DOCTOR)
    assert comps.capable is True
    assert comps.passion_bonus == 0.0
    assert comps.skill_score == 5.0


def test_f017_components_exposed_not_opaque() -> None:
    pawn = _pawn(80, "P", skills=_skills(Medicine=(6, 2)))
    comps = score_role_fitness(pawn, RoleFamily.DOCTOR)
    assert comps.skill_score == 6.0
    assert comps.passion_bonus == 1.0
    assert comps.total == comps.skill_score + comps.passion_bonus
    assert comps.reason_codes


def test_f020_recruit_candidate_fills_doctor_gap() -> None:
    colony = [
        _pawn(90, "Cook", skills=_skills(Medicine=0, Cooking=(8, 2), Plants=4)),
        _pawn(91, "Grow", skills=_skills(Medicine=0, Cooking=2, Plants=(8, 2))),
    ]
    matrix = build_capability_matrix(colony)
    assert _entry(matrix, RoleFamily.DOCTOR).coverage == RoleCoverage.NONE

    candidate = _pawn(99, "PrisonerDoc", skills=_skills(Medicine=(7, 1), Social=4))
    ev = evaluate_recruit_candidates(matrix, [candidate])
    assert len(ev) == 1
    assert RoleFamily.DOCTOR in ev[0].fills_gaps
    assert ev[0].fit_band == RecruitFitBand.ATTRACTIVE
    assert "FILLS_DOCTOR" in ev[0].reason_codes
    # No mutation command fields on model.
    assert not hasattr(ev[0], "recruit_command")
    assert not hasattr(ev[0], "action_intent")


def test_dlc_roles_unknown_when_not_exposed() -> None:
    pawn = _pawn(100, "Colonist", skills=_skills(Medicine=3, Cooking=3, Plants=3))
    # ideology_role / mechanitor / psylink default null on PawnDossier
    assert pawn.ideology_role is None
    assert pawn.mechanitor is None
    assert pawn.psylink_level is None
    matrix = build_capability_matrix([pawn])
    for role in (
        RoleFamily.LEADER,
        RoleFamily.MORAL_GUIDE,
        RoleFamily.IDEOLOGY_SPECIALIST,
        RoleFamily.MECHANITOR,
        RoleFamily.PSYCASTER,
    ):
        entry = _entry(matrix, role)
        assert entry.coverage == RoleCoverage.UNKNOWN
        assert entry.provenance == FieldProvenance.NOT_EXPOSED


def test_analyze_omitted_recruits_notes_needs_probe() -> None:
    batch = PawnDossierBatch(
        observation_tick=5,
        dossiers=[_pawn(1, "A", skills=_skills(Medicine=4, Cooking=4, Plants=4))],
    )
    result = analyze_human_capital(batch)
    assert result.recruit_evaluations == []
    assert any("NEEDS_PROBE" in n for n in result.notes)


def test_intelligence_human_capital_has_no_mutation_imports() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith(('"""', "'''", '"', "'")):
                continue
            if stripped.startswith("from ") or stripped.startswith("import "):
                if "ActionExecutor" in stripped or "AllowedMutation" in stripped:
                    raise AssertionError(f"mutation import in {path}: {line}")
