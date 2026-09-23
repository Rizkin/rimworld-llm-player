"""Agent G: eval corpus schema + backend-neutral metrics math (fake ranked lists)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag.eval import (
    BudgetLimits,
    EvalCase,
    MetamorphicCase,
    MetamorphicKind,
    NeedleDecisionCase,
    aggregate_case_scores,
    count_budget_violations,
    duplicate_rate,
    evaluate_metamorphic_pair,
    irrelevant_top1,
    jaccard_at_k,
    load_eval_cases,
    load_metamorphic_cases,
    load_needle_decision_cases,
    mean_reciprocal_rank,
    recall_at_k,
    score_ranked_ids,
    score_scored_documents,
    topic_hit_rate,
    validate_eval_corpus,
    wrong_dlc_leakage,
    wrong_layer_leakage,
    wrong_version_leakage,
)
from tests.rag.factories import make_rag_document, make_rag_query, make_scored_document

CASES_DIR = Path(__file__).resolve().parent


def test_eval_corpus_loads_and_meets_coverage() -> None:
    report = validate_eval_corpus(
        eval_path=CASES_DIR / "eval_cases.json",
        needle_path=CASES_DIR / "needle_decision_cases.json",
        metamorphic_path=CASES_DIR / "metamorphic_cases.json",
        min_eval_cases=60,
        min_needle_cases=30,
        min_semantic_hard=8,
    )
    assert report["ok"] is True, report["errors"]
    assert report["eval_case_count"] >= 60
    assert report["needle_case_count"] >= 30
    assert report["metamorphic_case_count"] >= 6
    assert report["semantic_hard_count"] >= 8


def test_eval_case_schema_forbids_extra_and_requires_relevance() -> None:
    with pytest.raises(ValidationError):
        EvalCase.model_validate(
            {
                "case_id": "X",
                "category": "FOOD",
                "query": make_rag_query().model_dump(mode="json"),
                "relevant_document_ids": [],
                "relevant_topics": [],
            }
        )
    with pytest.raises(ValidationError):
        EvalCase.model_validate(
            {
                "case_id": "X",
                "category": "FOOD",
                "query": make_rag_query().model_dump(mode="json"),
                "relevant_document_ids": ["A"],
                "unexpected": True,
            }
        )


def test_needle_and_metamorphic_schema_roundtrip() -> None:
    needle = load_needle_decision_cases(CASES_DIR / "needle_decision_cases.json")
    assert all(isinstance(c, NeedleDecisionCase) for c in needle)
    assert all(c.candidates for c in needle)
    assert any(KnowledgeClass.STRATEGY in c.expected_preferred_classes for c in needle)
    assert any(c.acceptable_hold for c in needle)
    assert any(c.forbidden for c in needle)

    meta = load_metamorphic_cases(CASES_DIR / "metamorphic_cases.json")
    kinds = {c.kind for c in meta}
    assert MetamorphicKind.EXACT_REPEAT in kinds
    assert MetamorphicKind.BIOME_CHANGE_SENSITIVE in kinds
    assert MetamorphicKind.DLC_CHANGE_SENSITIVE in kinds
    assert MetamorphicKind.OBJECTIVE_CHANGE_SENSITIVE in kinds
    assert MetamorphicKind.IRRELEVANT_STATE_STABLE in kinds
    assert MetamorphicKind.NUMERIC_NOISE_STABLE in kinds


def test_recall_at_k_and_mrr_with_fake_ranks() -> None:
    ranked = ["a", "x", "b", "y"]
    relevant = ["b", "a", "c"]
    assert recall_at_k(ranked, relevant, k=3) == pytest.approx(2 / 3)
    assert mean_reciprocal_rank(ranked, relevant) == pytest.approx(1.0)
    assert mean_reciprocal_rank(["x", "y", "b"], ["b"]) == pytest.approx(1 / 3)
    assert mean_reciprocal_rank(["x"], ["b"]) == 0.0
    assert recall_at_k([], ["a"], k=5) == 0.0


def test_topic_hit_irrelevant_duplicate_budget_math() -> None:
    assert topic_hit_rate([["food"], ["wealth"], ["food", "cook"]], ["food"], k=3) == pytest.approx(
        2 / 3
    )
    assert irrelevant_top1(["bad"], ["good"], ["bad"]) is True
    assert irrelevant_top1(["good"], ["good"], ["bad"]) is False
    assert irrelevant_top1(["other"], ["good"], None) is True
    assert duplicate_rate(["a", "b", "a"]) == pytest.approx(1 / 3)
    assert duplicate_rate(["a", "b"]) == 0.0
    assert (
        count_budget_violations(
            ["a", "b", "c"],
            BudgetLimits(max_documents=2, max_chars=10, max_latency_ms=100),
            latency_ms=150,
            packed_chars=20,
        )
        == 3
    )


def test_leakage_metrics_with_fake_documents() -> None:
    ok = make_rag_document(
        document_id="ok",
        versions=["1.5"],
        dlc_required=[],
        layers=[KnowledgeLayer.COMMANDER],
    )
    bad_ver = make_rag_document(
        document_id="bad_ver",
        versions=["1.0"],
        dlc_required=[],
        layers=[KnowledgeLayer.COMMANDER],
    )
    bad_dlc = make_rag_document(
        document_id="bad_dlc",
        versions=["1.5"],
        dlc_required=["Royalty"],
        layers=[KnowledgeLayer.COMMANDER],
    )
    bad_layer = make_rag_document(
        document_id="bad_layer",
        versions=["1.5"],
        dlc_required=[],
        layers=[KnowledgeLayer.REFLEX],
    )
    docs = [ok, bad_ver, bad_dlc, bad_layer]
    assert wrong_version_leakage(docs, "1.5", k=4) == pytest.approx(0.25)
    assert wrong_dlc_leakage(docs, ["Ideology"], k=4) == pytest.approx(0.25)
    assert wrong_layer_leakage(docs, KnowledgeLayer.COMMANDER, k=4) == pytest.approx(0.25)


def test_score_ranked_ids_and_aggregate_identical_for_id_lists() -> None:
    case = EvalCase(
        case_id="FOOD-FAKE",
        category="FOOD",
        semantic_hard=False,
        query=make_rag_query(topics=["food"]),
        relevant_document_ids=["CARD-A", "CARD-B"],
        relevant_topics=["food"],
        irrelevant_document_ids=["CARD-Z"],
        k=3,
    )
    ranked_ids = ["CARD-A", "CARD-Z", "CARD-B"]
    docs = [
        make_rag_document(document_id="CARD-A", topics=["food"], versions=["1.5"]),
        make_rag_document(document_id="CARD-Z", topics=["wealth"], versions=["1.5"]),
        make_rag_document(document_id="CARD-B", topics=["food"], versions=["1.5"]),
    ]
    score = score_ranked_ids(
        case,
        ranked_ids,
        ranked_docs=docs,
        budget_limits=BudgetLimits(max_documents=3),
    )
    assert score.recall_at_k == pytest.approx(1.0)
    assert score.mrr == pytest.approx(1.0)
    assert score.topic_hit == pytest.approx(2 / 3)
    assert score.irrelevant_top1 is False
    assert score.duplicate_rate == 0.0
    assert score.budget_violations == 0

    scored_docs = [
        make_scored_document(document=docs[0], rank=1),
        make_scored_document(document=docs[1], rank=2),
        make_scored_document(document=docs[2], rank=3),
    ]
    via_scored = score_scored_documents(case, scored_docs)
    assert via_scored.recall_at_k == score.recall_at_k
    assert via_scored.mrr == score.mrr

    report = aggregate_case_scores([score, via_scored])
    assert report.case_count == 2
    assert report.mean_recall_at_k == pytest.approx(1.0)
    assert "FOOD" in report.by_category


def test_metamorphic_pair_checks_with_fake_ranks() -> None:
    cases = load_metamorphic_cases(CASES_DIR / "metamorphic_cases.json")
    by_id = {c.case_id: c for c in cases}

    repeat = by_id["META-REPEAT-01"]
    assert isinstance(repeat, MetamorphicCase)
    ok = evaluate_metamorphic_pair(
        repeat,
        ["CARD-FIRE-FOAM-01", "CARD-FIRE-FIREBREAK-01"],
        ["CARD-FIRE-FOAM-01", "CARD-FIRE-FIREBREAK-01"],
    )
    assert ok["passed"] is True
    bad = evaluate_metamorphic_pair(
        repeat,
        ["CARD-FIRE-FOAM-01", "CARD-FIRE-FIREBREAK-01"],
        ["CARD-FIRE-FIREBREAK-01", "CARD-FIRE-FOAM-01"],
    )
    assert bad["passed"] is False

    biome = by_id["META-BIOME-01"]
    sens = evaluate_metamorphic_pair(
        biome,
        ["CARD-BIOME-DESERT-01", "CARD-TEMP-COOLER-01"],
        ["CARD-BIOME-ICE-01", "CARD-WINTER-HEAT-01"],
    )
    assert sens["passed"] is True
    sens_fail = evaluate_metamorphic_pair(
        biome,
        ["CARD-BIOME-DESERT-01", "X"],
        ["CARD-BIOME-DESERT-01", "X"],
    )
    assert sens_fail["passed"] is False

    assert jaccard_at_k(["a", "b"], ["a", "c"], k=2) == pytest.approx(1 / 3)


def test_first_eval_cases_validate_against_rag_query() -> None:
    cases = load_eval_cases(CASES_DIR / "eval_cases.json")
    assert cases[0].query.layer in {
        KnowledgeLayer.COMMANDER,
        KnowledgeLayer.NEEDLE,
        KnowledgeLayer.GRAND,
    }
    cats = {c.category for c in cases}
    for required in (
        "FOOD",
        "MEDICAL",
        "COMBAT",
        "POST_COMBAT",
        "FIRE",
        "TEMPERATURE",
        "POWER",
        "MOOD",
        "RESEARCH",
        "WEALTH",
        "CONSTRUCTION",
        "RECRUITMENT",
        "WINTER",
        "CARAVAN",
        "BIOMES",
        "ROYALTY",
        "IDEOLOGY",
        "BIOTECH",
        "ANOMALY",
    ):
        assert required in cats
    assert any(c.semantic_hard for c in cases)
