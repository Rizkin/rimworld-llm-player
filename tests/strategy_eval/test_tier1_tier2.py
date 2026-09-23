"""P50-02 Tier-1 FakeGrand/FakeCommander + Tier-2 harness + KB layer leakage."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.eval import wrong_layer_leakage
from rimplayer.strategy.models import ObjectiveCategory, ObjectiveStatus, StrategicObjective, SuccessMetric
from tests.rag.factories import make_rag_document
from tests.strategy_eval.fake_providers import (
    NEEDLE_OBJECTIVE_FIELDS,
    OBJECTIVE_CONTRACT_FIELDS,
    FakeCommanderProvider,
    FakeGrandProvider,
    StrategyPairCase,
    compile_prompt,
    needle_objective_view,
    prompt_fingerprint,
)
from tests.strategy_eval.harness import (
    ABORT_USD,
    BUDGET_USD,
    SpendLedger,
    cloud_credentials_present,
    run_tier1,
    run_tier2,
    write_tier1_artifacts,
)

ARTIFACT = Path("artifacts/pre50/strategic_quality")


def test_tier1_fake_grand_commander_pairs() -> None:
    report = run_tier1(grand_count=25, commander_count=30)
    path = write_tier1_artifacts(report)
    assert path.exists()
    assert report["grand"]["count"] == 25
    assert report["commander"]["count"] == 30
    assert report["grand"]["passed"] == 25
    assert report["commander"]["passed"] == 30
    assert report["ok"] is True


def test_metamorphic_prompt_fingerprint_stable() -> None:
    state = {"day": 2.0, "population": 4, "food_days": 5.0}
    a = prompt_fingerprint(compile_prompt("GRAND", state))
    b = prompt_fingerprint(compile_prompt("GRAND", state))
    assert a == b
    grand = FakeGrandProvider()
    case = StrategyPairCase(
        case_id="meta-g",
        layer="GRAND",
        state=state,
        required_goal_categories=["SURVIVAL"],
    )
    r1 = grand.decide(case)
    r2 = grand.decide(case)
    assert r1.prompt_fingerprint == r2.prompt_fingerprint


def test_commander_objective_contract_fields() -> None:
    commander = FakeCommanderProvider()
    case = StrategyPairCase(
        case_id="CMD-CONTRACT",
        layer="COMMANDER",
        state={"day": 1.0, "food_days": 4.0, "population": 3, "medicine": 2},
        required_goal_categories=["SURVIVAL"],
    )
    result = commander.decide(case)
    assert result.assertions_ok, result.assertion_notes
    for obj in result.output["objectives"]:
        assert OBJECTIVE_CONTRACT_FIELDS <= set(obj)
        needle = needle_objective_view(obj)
        assert set(needle) <= NEEDLE_OBJECTIVE_FIELDS
        assert "availability" in needle


def test_structured_assertions_goal_categories() -> None:
    grand = FakeGrandProvider()
    case = StrategyPairCase(
        case_id="GRAND-STRUCT",
        layer="GRAND",
        state={"day": 1.0, "food_days": 1.5, "population": 3},
        required_goal_categories=["SURVIVAL", "INFRASTRUCTURE"],
        expected_stable_fields=["doctrine_status"],
    )
    result = grand.decide(case)
    assert result.assertions_ok, result.assertion_notes
    assert "SURVIVAL" in result.output["goal_categories"]


def test_kb_layer_leakage_is_zero() -> None:
    """Lexical layer leakage for Needle-filtered docs must be 0."""
    needle_docs = [
        make_rag_document(document_id=f"n{i}", layers=[KnowledgeLayer.NEEDLE])
        for i in range(6)
    ]
    leak = wrong_layer_leakage(needle_docs, KnowledgeLayer.NEEDLE, k=4)
    assert leak == 0.0
    # Grand-only docs against Needle query → full leakage (control).
    grand_docs = [
        make_rag_document(document_id=f"g{i}", layers=[KnowledgeLayer.GRAND])
        for i in range(4)
    ]
    control = wrong_layer_leakage(grand_docs, KnowledgeLayer.NEEDLE, k=4)
    assert control == 1.0


def test_tier2_harness_not_run_without_credentials() -> None:
    report = run_tier2()
    assert report["harness_ready"] is True
    if cloud_credentials_present():
        assert report["status"] in {"COMPLETED", "ABORTED_BUDGET", "PROVIDER_FAILURE", "BUDGET_EXCEEDED"}
    else:
        assert report["status"] == "NOT_RUN"
        assert report["reason"] in {
            "credentials_missing",
            "settings_cloud_disabled_or_credentials_missing",
        }
    live = ARTIFACT / "live_model_eval" / "TIER2_REPORT.json"
    assert live.exists()
    ledger = SpendLedger()
    assert BUDGET_USD == 5.0
    assert ABORT_USD == 4.50
    # Budget guard unit check.
    assert ledger.record(case_id="a", model="m", cost_usd=4.0, usage={}) is True
    assert ledger.record(case_id="b", model="m", cost_usd=0.6, usage={}) is False
    assert ledger.aborted is True


def test_needle_objective_view_from_model() -> None:
    obj = StrategicObjective(
        objective_id="o1",
        category=ObjectiveCategory.SURVIVAL,
        title="Food",
        description="Hold food buffer",
        priority=1,
        status=ObjectiveStatus.BLOCKED,
        success_metric=SuccessMetric(name="food_days", target_value=4.0, unit="days"),
        target_day=3.0,
        hard_dependencies=[],
        blocked_reason="NO_COOK",
        created_day=1.0,
        completed_day=None,
    )
    view = needle_objective_view(obj)
    assert view["availability"] == "BLOCKED"
    assert set(view) == NEEDLE_OBJECTIVE_FIELDS
