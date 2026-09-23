"""WAVE 3 / Agent K — StrategicSynthesis, RAG queries, planner briefs (focused)."""

from __future__ import annotations

import ast
from pathlib import Path

from rimplayer.intelligence.analyzers.synthesis import synthesize
from rimplayer.intelligence.context import (
    build_all_briefs,
    build_commander_brief,
    build_grand_startup_brief,
)
from rimplayer.intelligence.models.briefs import DEFAULT_GRAND_BRIEF_CHARS, BriefSectionId
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    BottleneckKind,
    FieldProvenance,
    ProvenancedFloat,
    ProvenancedInt,
    ReserveBand,
    ResourceBand,
    SeverityBand,
)
from rimplayer.intelligence.models.construction import (
    ConstructionMasterPlan,
    ConstructionPortfolio,
    ConstructionProject,
    ExpansionPhase,
    PortfolioBucket,
    ProjectStatus,
)
from rimplayer.intelligence.models.defense import DefenseDossier, DefenseProgression
from rimplayer.intelligence.models.dlc import DlcSurfaces, IdeologyDossier, ProgressionPosture
from rimplayer.intelligence.models.economy import Bottleneck, EconomyDossier, FoodSystemSlice
from rimplayer.intelligence.models.human_capital import (
    ColonyCapabilityMatrix,
    HumanCapitalDossier,
    RecruitmentNeed,
    RecruitmentNeeds,
    RoleCoverage,
    RoleCoverageEntry,
    RoleFamily,
)
from rimplayer.intelligence.models.local_map import (
    BaseSiteCandidate,
    LocalMapDossier,
    RegionBounds,
)
from rimplayer.intelligence.models.resources import ResourceCategorySummary, ResourceDossier
from rimplayer.intelligence.models.synthesis import SynthesisItemKind
from rimplayer.intelligence.models.world import (
    FactionDossier,
    FactionPosture,
    GameContext,
    QuestEvaluation,
    QuestOpportunityBand,
    WorldDossier,
)
from rimplayer.intelligence.rag_queries import (
    commander_rag_query,
    grand_rag_query,
    needle_rag_enabled,
    needle_rag_query,
    topics_from_synthesis,
)
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.models import FoodBand

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"
K_MODULES = (
    ROOT / "analyzers" / "synthesis.py",
    ROOT / "context.py",
    ROOT / "rag_queries.py",
    ROOT / "models" / "synthesis.py",
    ROOT / "models" / "briefs.py",
    ROOT / "models" / "bundle.py",
)


def _imports_forbidden(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = {
        "rimplayer.executor",
        "rimplayer.transport",
        "rimplayer.authorization",
        "rimplayer.ledger",
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in banned or any(alias.name.startswith(f"{b}.") for b in banned):
                    found.append(alias.name)
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module in banned or any(node.module.startswith(f"{b}.") for b in banned):
                found.append(node.module)
    return found


def test_k_modules_have_no_mutation_imports() -> None:
    for path in K_MODULES:
        assert path.is_file(), path
        assert _imports_forbidden(path) == [], path


def _bundle_critical_food_spf() -> IntelligenceBundle:
    eco = EconomyDossier(
        observation_tick=100,
        food=FoodSystemSlice(
            food_days=ProvenancedFloat(value=0.4, provenance=FieldProvenance.OBSERVED),
            food_band=FoodBand.CRITICAL,
            food_band_provenance=FieldProvenance.OBSERVED,
            reserve_band=ReserveBand.CRITICAL,
        ),
        bottlenecks=[
            Bottleneck(
                bottleneck_id="bn.food",
                kind=BottleneckKind.RESOURCE,
                severity=SeverityBand.CRITICAL,
                title="Food bottleneck",
                evidence=["food_days=0.4"],
                anti_spam_key="food",
            )
        ],
    )
    matrix = ColonyCapabilityMatrix(
        observation_tick=100,
        pawn_count=2,
        roles=[
            RoleCoverageEntry(
                role=RoleFamily.DOCTOR,
                primary_pawn_id=1,
                primary_name="Doc",
                coverage=RoleCoverage.SINGLE_POINT_FAILURE,
                capable_count=1,
            ),
            RoleCoverageEntry(
                role=RoleFamily.COOK,
                primary_pawn_id=2,
                primary_name="Chef",
                coverage=RoleCoverage.ADEQUATE,
                capable_count=2,
            ),
        ],
        single_point_failures=[RoleFamily.DOCTOR],
        missing_roles=[],
    )
    hc = HumanCapitalDossier(
        observation_tick=100,
        capability_matrix=matrix,
        recruitment_needs=RecruitmentNeeds(
            needs=[
                RecruitmentNeed(
                    role=RoleFamily.DOCTOR,
                    priority="P0",
                    coverage=RoleCoverage.SINGLE_POINT_FAILURE,
                    reason_codes=["spf"],
                )
            ]
        ),
    )
    local = LocalMapDossier(
        fingerprint="fp-test",
        base_candidates=[
            BaseSiteCandidate(
                candidate_id="cand.alpha",
                bounds=RegionBounds(min_x=0, min_z=0, max_x=10, max_z=10, cell_count=100),
                reasons=["fertile"],
            )
        ],
    )
    resources = ResourceDossier(
        categories={
            "steel": ResourceCategorySummary(
                category="steel",
                band=ResourceBand.SCARCE,
                provenance=FieldProvenance.DERIVED,
            ),
            "wood": ResourceCategorySummary(
                category="wood",
                band=ResourceBand.ABUNDANT,
                provenance=FieldProvenance.DERIVED,
            ),
        }
    )
    defense = DefenseDossier(
        progression=DefenseProgression.MINIMAL,
        hostile_count=ProvenancedInt(value=0, provenance=FieldProvenance.OBSERVED),
        combat_capable_count=ProvenancedInt(value=2, provenance=FieldProvenance.DERIVED),
    )
    construction = ConstructionMasterPlan(
        current_phase=ExpansionPhase.SURVIVAL,
        projects=[
            ConstructionProject(
                project_id="proj.shelter",
                label="Emergency shelter",
                status=ProjectStatus.PLANNED,
                bucket=PortfolioBucket.MUST,
                candidate_id="cand.alpha",
            )
        ],
        portfolio=ConstructionPortfolio(must=["proj.shelter"]),
    )
    world = WorldDossier(
        game=GameContext(
            current_day=5,
            season="Fall",
            storyteller="Cassandra",
            difficulty="Rough",
            rimworld_version="1.5",
            dlc_package_ids=["ludeon.rimworld.ideology"],
        ),
        factions_status=AvailabilityStatus.NEEDS_PROBE,
        factions=[
            FactionDossier(faction_id="f1", name="Pirates", posture=FactionPosture.HOSTILE)
        ],
        quest_evaluations=[
            QuestEvaluation(
                quest_id="q1",
                band=QuestOpportunityBand.ATTRACTIVE,
                reasons=["nearby"],
            )
        ],
        quest_posture_for_grand="CONDITIONAL",
        active_opportunity_labels=["q1:nearby"],
    )
    dlc = DlcSurfaces(ideology=IdeologyDossier(progression_posture=ProgressionPosture.DEFER))
    return IntelligenceBundle(
        observation_tick=100,
        economy=eco,
        human_capital=hc,
        local_map=local,
        resources=resources,
        defense=defense,
        construction=construction,
        world=world,
        dlc=dlc,
        recent_delta_labels=["food_days_drop"],
        recent_outcome_labels=["shelter_blueprint_ok"],
    )


def test_synthesize_evidence_backed_swot() -> None:
    synth = synthesize(_bundle_critical_food_spf())
    kinds = {i.kind for i in synth.all_items()}
    assert SynthesisItemKind.THREAT in kinds
    assert SynthesisItemKind.SINGLE_POINT_FAILURE in kinds
    assert SynthesisItemKind.BOTTLENECK in kinds
    assert any(i.item_id == "threat.food_critical" for i in synth.threats)
    assert any(i.item_id == "spf.doctor" for i in synth.single_point_failures)
    assert any(i.item_id == "hc.factions_unknown" for i in synth.hard_constraints)
    # Ideology NOT_EXPOSED → constraint, never invented memes.
    assert any("ideology" in i.item_id for i in synth.hard_constraints)
    assert all(q.evidence_gap for q in synth.questions)


def test_grand_brief_sections_and_budget() -> None:
    bundle = _bundle_critical_food_spf()
    brief = build_grand_startup_brief(bundle, char_budget=DEFAULT_GRAND_BRIEF_CHARS)
    assert not brief.baseline_fallback
    ids = {s.section_id for s in brief.sections}
    assert BriefSectionId.GAME in ids
    assert BriefSectionId.CAPABILITIES in ids
    assert BriefSectionId.CONSTRAINTS in ids
    assert brief.char_used <= brief.char_budget
    assert "ActionIntent" in " ".join(brief.notes) or "doctrine" in brief.text.casefold()
    # Named roles, not hediff dumps.
    assert "hediff" not in brief.text.casefold()
    # Candidate IDs allowed; no raw cell lists.
    assert "cand.alpha" in brief.text
    assert "cells=[" not in brief.text


def test_grand_baseline_fallback_on_empty() -> None:
    brief = build_grand_startup_brief(None)
    assert brief.baseline_fallback
    assert brief.degraded
    assert "BASELINE_FALLBACK" in brief.text


def test_grand_budget_truncates_low_priority_sections() -> None:
    bundle = _bundle_critical_food_spf()
    brief = build_grand_startup_brief(bundle, char_budget=400)
    assert brief.char_used <= 400
    assert brief.truncated_section_ids or "…[truncated]" in brief.text


def test_commander_objectives_semantic_only() -> None:
    bundle = _bundle_critical_food_spf()
    brief = build_commander_brief(bundle)
    assert brief.objectives
    assert any(o.priority == "P0" for o in brief.objectives)
    assert any(o.project_ids == ["proj.shelter"] for o in brief.objectives)
    assert any("cand.alpha" in o.candidate_ids for o in brief.objectives)
    assert "ActionIntent" not in brief.text
    assert "/api/v1" not in brief.text


def test_needle_compact_no_full_dossier() -> None:
    bundle = _bundle_critical_food_spf()
    _, _, commander, needle = build_all_briefs(bundle)
    assert needle.objective
    assert "food_days_drop" in needle.deltas
    assert needle.char_used <= needle.char_budget
    assert "PawnDossier" not in needle.text
    assert "hediff" not in needle.text.casefold()
    assert commander.objectives


def test_rag_grand_commander_needle_off() -> None:
    bundle = _bundle_critical_food_spf()
    synth = synthesize(bundle)
    topics = topics_from_synthesis(synth)
    assert topics
    grand_q = grand_rag_query(synth, bundle=bundle)
    assert grand_q is not None
    assert grand_q.layer == KnowledgeLayer.GRAND
    assert grand_q.topics
    cmd_q = commander_rag_query(synth, bundle=bundle)
    assert cmd_q is not None
    assert cmd_q.layer == KnowledgeLayer.COMMANDER
    assert needle_rag_enabled() is False
    assert needle_rag_query(synth, bundle=bundle) is None


def test_models_package_exports_wave3() -> None:
    from rimplayer.intelligence import models as m

    assert m.StrategicSynthesis is not None
    assert m.GrandStartupBrief is not None
    assert m.CommanderBrief is not None
    assert m.NeedleCompactBrief is not None
    assert m.IntelligenceBundle is not None
