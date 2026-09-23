from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.ledger import Ledger
from rimplayer.planner.needle import HeuristicNeedleRuntime
from rimplayer.strategy.commander import conservative_continuity, validate_epoch_plan
from rimplayer.strategy.models import (
    ColonyEpochSignals,
    ConstraintCode,
    HardConstraint,
    OperationalProposal,
    PersonalityPreset,
    RegimeChangeKind,
)
from rimplayer.strategy.needle_policy import validate_proposal
from rimplayer.strategy.needle_runtime import classify_needle_runtime
from rimplayer.strategy.profiles import (
    config_change_requires_review,
    food_reserve_target_days,
    personality_review_kind,
    preset_profile,
    recruitment_allowed,
    save_custom_profile,
    vector_for,
)
from rimplayer.strategy.regime_change import detect_regime_changes


def test_unknown_plan_field_is_rejected() -> None:
    plan = conservative_continuity(start_day=0, epoch_length_days=1, epoch_id="e1")
    payload = plan.model_dump()
    payload["route"] = "/api/v1/colonist/draft"
    with pytest.raises(ValidationError):
        type(plan).model_validate(payload)


def test_plan_cannot_name_the_api() -> None:
    plan = conservative_continuity(start_day=0, epoch_length_days=1, epoch_id="e1")
    payload = plan.model_dump()
    payload["short_rationale"] = "call POST /api/v1/game/speed"
    with pytest.raises(ValidationError):
        type(plan).model_validate(payload)


def test_conservative_plan_is_a_marked_fallback() -> None:
    plan = conservative_continuity(start_day=10, epoch_length_days=20, epoch_id="e2")
    assert plan.fallback == "CONSERVATIVE_CONTINUITY"
    assert validate_epoch_plan(plan) == []
    assert len(plan.objectives) == 3


def test_survivalist_holds_a_larger_food_buffer_than_aggressive() -> None:
    survival = food_reserve_target_days(vector_for(PersonalityPreset.SURVIVALIST))
    aggressive = food_reserve_target_days(vector_for(PersonalityPreset.AGGRESSIVE))
    assert survival > aggressive
    assert survival >= 11


def test_recruitment_doctrine_differs_by_preset() -> None:
    food = 4.0
    survival = vector_for(PersonalityPreset.SURVIVALIST)
    expansion = vector_for(PersonalityPreset.EXPANSIONIST)
    assert recruitment_allowed(survival, population=3, food_days=food, support_ready=True) is False
    assert recruitment_allowed(expansion, population=3, food_days=food, support_ready=True) is True


def test_custom_profile_stays_in_the_runtime_directory(tmp_path: Path) -> None:
    profile = preset_profile(PersonalityPreset.SURVIVALIST)
    custom = profile.model_copy(update={"name": "Cautious Technologist", "custom": True})
    path = save_custom_profile(tmp_path, custom)
    assert path.parent == tmp_path
    assert path.exists()


def test_one_starving_colonist_is_not_a_regime_change() -> None:
    signals = ColonyEpochSignals(population=3, baseline_population=3, starving_colonists=1)
    assert detect_regime_changes(signals) == []


def test_population_death_respects_cooldown_unless_existential() -> None:
    cooled = ColonyEpochSignals(
        population=2,
        baseline_population=3,
        colonist_died=True,
        days_since_last_review=0.2,
    )
    assert detect_regime_changes(cooled) == []
    crisis = ColonyEpochSignals(
        population=1,
        baseline_population=3,
        colonist_died=True,
        days_since_last_review=0.2,
        emergency_reviews_enabled=False,
    )
    kinds = [item.kind for item in detect_regime_changes(crisis)]
    assert RegimeChangeKind.COLONY_EXISTENTIAL_CRISIS in kinds


def test_personality_change_reviews_immediately() -> None:
    signals = ColonyEpochSignals(
        population=3,
        baseline_population=3,
        personality_changed=True,
        days_since_last_review=0.0,
        emergency_reviews_enabled=False,
    )
    kinds = [item.kind for item in detect_regime_changes(signals)]
    assert kinds == [RegimeChangeKind.PERSONALITY_CHANGED]


def test_blocked_objective_requests_review_when_enabled() -> None:
    signals = ColonyEpochSignals(population=3, baseline_population=3, objective_blocked=True)
    kinds = [item.kind for item in detect_regime_changes(signals)]
    assert RegimeChangeKind.OBJECTIVES_INFEASIBLE in kinds


def test_recruit_over_the_food_cap_is_rejected() -> None:
    verdict = validate_proposal(
        OperationalProposal(tool="recruit_prisoner", rationale="a prisoner is available"),
        [
            HardConstraint(
                code=ConstraintCode.MAX_POPULATION_UNTIL_FOOD,
                statement="Do not exceed population 6 until food buffer >= 8 days.",
                max_population=6,
                min_food_days=8,
            )
        ],
        population=6,
        food_days=5.4,
    )
    assert verdict.accepted is False
    assert verdict.code == "REJECTED_POLICY_CONSTRAINT"


def test_epoch_length_change_requires_review() -> None:
    current = preset_profile(PersonalityPreset.MODERATE)
    updated = current.model_copy(update={"epoch_length_days": 1})
    assert config_change_requires_review(current, updated) is True
    toggled = current.model_copy(update={"emergency_reviews": False})
    assert config_change_requires_review(current, toggled) is False
    assert personality_review_kind(current.model_dump_json(), toggled.model_dump_json()) is None
    survivalist = preset_profile(PersonalityPreset.SURVIVALIST)
    assert (
        personality_review_kind(current.model_dump_json(), survivalist.model_dump_json())
        == "PERSONALITY_CHANGED"
    )


def test_heuristic_runtime_is_not_reported_as_real() -> None:
    assert classify_needle_runtime(HeuristicNeedleRuntime()) == "HEURISTIC"
    assert classify_needle_runtime(None) == "UNAVAILABLE"


def test_epoch_history_rollback_and_comparison(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "strategy.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    plan = conservative_continuity(start_day=0, epoch_length_days=1, epoch_id="epoch-1")
    ledger.create_epoch(
        epoch_id=plan.epoch_id,
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        start_day=0,
        planned_end_day=1,
        personality_name=plan.personality_name,
        policy_vector_json=plan.policy_vector.model_dump_json(),
        commander_model=plan.commander_model,
        short_rationale=plan.short_rationale,
        plan_json=plan.model_dump_json(),
    )
    ledger.upsert_objective(
        objective_id="surv-food",
        epoch_id=plan.epoch_id,
        run_id=run_id,
        timeline_id=timeline,
        parent_objective_id=None,
        layer="strategic",
        payload_json=plan.objectives[0].model_dump_json(),
        status="ACTIVE",
    )
    ledger.close_epoch(plan.epoch_id, end_tick=60000, end_day=1, plan_json=plan.model_dump_json())
    second = conservative_continuity(start_day=1, epoch_length_days=1, epoch_id="epoch-2", previous=plan)
    ledger.create_epoch(
        epoch_id=second.epoch_id,
        run_id=run_id,
        timeline_id=timeline,
        start_tick=60000,
        start_day=1,
        planned_end_day=2,
        personality_name=second.personality_name,
        policy_vector_json=second.policy_vector.model_dump_json(),
        commander_model=second.commander_model,
        short_rationale=second.short_rationale,
        plan_json=second.model_dump_json(),
    )
    rows = ledger.list_epochs(run_id)
    assert [row["epoch_id"] for row in rows] == ["epoch-1", "epoch-2"]
    assert rows[0]["status"] == "CLOSED"
    assert ledger.list_objectives("epoch-1")[0]["status"] == "ACTIVE"
    assert ledger.invalidate_epochs(timeline) == 2
    assert ledger.list_epochs(run_id) == []
    ledger.close()


def test_strategy_package_does_not_call_rimapi() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "strategy"
    forbidden = ("rimplayer.executor", "rimplayer.transport", "ActionExecutor", "httpx")
    offenders: list[str] = []
    for path in root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.name}: {token}")
    assert offenders == []
