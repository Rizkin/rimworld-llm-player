"""Offline tests for Azure-compatible Grand schemas and HTTP failure classes."""

from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.cloud.failures import classify_http_failure
from rimplayer.cloud.strict_schema import (
    ProviderSchemaError,
    dump_provider_schema_report,
    make_provider_strict_schema,
    validate_provider_schema,
)
from rimplayer.grand_strategy.models import GrandStrategyPlan, PawnDevelopmentDoctrine
from rimplayer.grand_strategy.wire import (
    GrandStrategyWirePlan,
    grand_wire_provider_schema,
    wire_to_grand_plan,
)


def test_grand_schema_every_property_required() -> None:
    schema = grand_wire_provider_schema()
    report = validate_provider_schema(schema)
    assert report["all_objects_complete_required"] is True


def test_grand_schema_optional_is_nullable_required() -> None:
    schema = GrandStrategyWirePlan.model_json_schema()
    strict = make_provider_strict_schema(schema)
    props = strict["properties"]
    assert "protect_roles" in props
    assert "protect_roles" in strict["required"]
    node = props["protect_roles"]
    assert "anyOf" in node or node.get("type") == ["array", "null"] or "null" in str(node)


def test_grand_schema_additional_properties_false_recursive() -> None:
    report = validate_provider_schema(grand_wire_provider_schema())
    assert report["additional_properties_false"] is True


def test_grand_schema_provider_limits() -> None:
    report = validate_provider_schema(grand_wire_provider_schema())
    assert report["nesting_within_limit"] is True
    assert report["property_count_within_limit"] is True
    assert report["unsupported_keywords"] == []


def test_grand_schema_protect_roles_required() -> None:
    assert "protect_roles" in PawnDevelopmentDoctrine.model_fields
    schema = grand_wire_provider_schema()
    assert "protect_roles" in schema["required"]


def test_grand_schema_dump_artifacts(tmp_path: Path) -> None:
    report = dump_provider_schema_report(
        internal_schema=GrandStrategyPlan.model_json_schema(),
        provider_schema=grand_wire_provider_schema(),
        out_dir=tmp_path,
    )
    assert report["ok"] is True
    assert (tmp_path / "provider_schema.json").is_file()


def test_http_400_schema_is_not_rate_limit() -> None:
    class BadRequestError(Exception):
        status_code = 400

    exc = BadRequestError(
        "Error code: 400 - {'error': {'message': \"Invalid schema for response_format "
        "'GrandStrategyPlan': In context=(), 'required' is required to be supplied and to be "
        "an array including every key in properties. Missing 'protect_roles'.\", "
        "'code': 400, 'metadata': {'raw': 'text.format.schema'}}}"
    )
    assert classify_http_failure(exc) == "SCHEMA_REJECTED"
    assert classify_http_failure(BadRequestError("plain bad request")) == "INVALID_REQUEST"


def test_wire_plan_converts_to_domain() -> None:
    wire = GrandStrategyWirePlan(
        strategic_thesis="Survive",
        colony_identity_summary="Crashlanded",
        colony_identity_stage="early",
        colony_population=3,
        personality="Moderate",
        survival=80,
        growth=40,
        research=50,
        defense=50,
        wealth=40,
        diplomacy=30,
        redundancy=60,
        goals=[
            {
                "objective_id": f"g{i}",
                "category": "SURVIVAL",
                "title": f"Goal {i}",
                "description": "Hold the line.",
                "metric_name": "food_days",
                "target_value": 8.0,
                "horizon_day": 10.0,
            }
            for i in range(1, 5)
        ],
        hard_constraints=[{"code": "NO_RECRUIT", "statement": "No recruits yet."}],
        strategic_preferences=["food first"],
        population_minimum=3,
        population_preferred=5,
        population_statement="Grow carefully.",
        pawn_development_statement="Protect doctors.",
        protect_roles=["doctor"],
        economy_statement="Stock food.",
        food_reserve_days=8.0,
        resource_statement="Watch steel.",
        resource_watch=["steel"],
        infrastructure_statement="Build beds.",
        base_layout_statement="Compact.",
        research_statement="Survival tech.",
        research_priorities=["ComplexFurniture"],
        defense_statement="Simple walls.",
        recruitment_statement="Later.",
        recruitment_allowed=False,
        diplomacy_statement="Neutral.",
        trade_statement="Opportunistic.",
        wealth_statement="Low profile.",
        wealth_tolerance=30,
        ideology_doctrine=None,
        royalty_doctrine=None,
        biotech_doctrine=None,
        anomaly_doctrine=None,
        risks=[{"risk_id": "r1", "title": "Hunger", "severity": "HIGH"}],
        assumptions=["No immediate raid."],
        invalidation_conditions=["population collapses"],
        phase_guidance=[
            {
                "phase_index": 1,
                "start_day_offset": 0,
                "end_day_offset": 2,
                "focus": "food",
            },
            {
                "phase_index": 2,
                "start_day_offset": 2,
                "end_day_offset": 4,
                "focus": "beds",
            },
            {
                "phase_index": 3,
                "start_day_offset": 4,
                "end_day_offset": 6,
                "focus": "power",
            },
            {
                "phase_index": 4,
                "start_day_offset": 6,
                "end_day_offset": 8,
                "focus": "defense",
            },
            {
                "phase_index": 5,
                "start_day_offset": 8,
                "end_day_offset": 10,
                "focus": "research",
            },
        ],
        commander_brief="Keep food rising.",
        analysis_evidence=["food low"],
        analysis_conclusions=["stabilize"],
        analysis_tradeoffs=["growth delayed"],
        analysis_assumptions=["three colonists"],
        analysis_selected_doctrine="survival",
        analysis_rejected_alternatives=["rush wealth"],
        analysis_risks=["starvation"],
    )
    plan = wire_to_grand_plan(wire, start_tick=1000, grand_days=10, epoch_days=2)
    assert plan.pawn_development_doctrine.protect_roles == ["doctor"]
    assert len(plan.primary_goals) == 4


def test_wire_accepts_lowercase_objective_category() -> None:
    from rimplayer.grand_strategy.wire import GrandGoalWire
    from rimplayer.strategy.models import ObjectiveCategory

    goal = GrandGoalWire(
        objective_id="g1",
        category="survival",
        title="Food",
        description="Hold food.",
        metric_name="food_days",
        target_value=8.0,
        horizon_day=10.0,
    )
    assert goal.category == ObjectiveCategory.SURVIVAL


def test_incomplete_object_is_rejected() -> None:
    bad = {
        "type": "object",
        "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
        "required": ["a"],
        "additionalProperties": False,
    }
    with pytest.raises(ProviderSchemaError):
        validate_provider_schema(bad)
