from __future__ import annotations

import json
from pathlib import Path

from rimplayer.dashboard.projection import DashboardProjection, diary
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.dashboard.sampler import record_live_sample
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState, DerivedMetrics


def _ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "dash.sqlite3")


def test_empty_database_has_no_run(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build_live()
    assert state.run.badge == "NO_RUN"
    assert state.colonists == []
    assert state.actions == []
    assert "No active strategy" in state.strategy.title
    assert state.doctrine.present is False
    assert state.epoch.present is False
    assert state.dialogs.instrumented is False
    assert state.dialogs.status == "NOT_INSTRUMENTED"


def test_projection_orders_concerns_and_timeline(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="backgammon", starting_tile="112216")
    ledger.record_action(
        intent_id="a1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=100,
        map_id=0,
        world_seed="backgammon",
        starting_tile="112216",
        source="reflex",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={"body": {"pawn_id": 7, "is_drafted": False}},
        result="SUCCESS",
    )
    ledger.record_action(
        intent_id="a2",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=300,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="medical",
        kind="medical_tend",
        semantic="medical_tend",
        priority=3,
        args={"body": {"pawn_id": 8}},
        result="DEFERRED",
        category="pawn_owned_by_combat",
    )
    ledger.open_alert(
        run_id=run_id,
        timeline_id=timeline,
        label="Starvation",
        priority="Critical",
        explanation=None,
        targets=[7],
        game_tick=50,
        day=0,
        kind="STARVATION",
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=200,
        route="hybrid",
        proposal={"goal": "raise_food_buffer"},
        confidence=0.64,
        result="accepted",
        trigger="food_low",
        strategy_title="Stabilize food",
        strategy_summary="Food buffer is short.",
        short_rationale="Food fell below the buffer target.",
        objectives=[{"objective_id": "food", "title": "Raise food buffer", "status": "active", "priority": 1}],
        strategy_card_ids=["early_food_buffer"],
        rejected=[{"kind": "research", "reason": "food first"}],
    )
    colony = ColonyState(
        game_tick=4000,
        day=1,
        speed=3,
        weather={"temperature": 18.0},
        pawns=[
            {
                "id": 7,
                "name": "Hale",
                "hunger": 0.1,
                "rest": 0.4,
                "skills": {"Construction": {"level": 9, "passion": "Major"}},
                "traits": ["Industrious"],
            }
        ],
        derived=DerivedMetrics(
            living_colonists=1,
            food_days=1.1,
            starving_colonists=1,
            hostile_presence=False,
        ),
        alerts=[{"label": "Starvation", "priority": "Critical"}],
    )
    record_live_sample(
        ledger,
        colony,
        run_id=run_id,
        timeline_id=timeline,
        extra={"strategy": "Stabilize food", "planner_route": "hybrid", "ai_health": "hybrid"},
        ownership=[{"pawn_id": 7, "owner": "combat", "priority": 2, "granted_tick": 1000, "age_ticks": 3000}],
        drafted={7: True},
    )
    ledger.close()

    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.badge == "RUNNING"
    assert state.strategy.title == "Stabilize food"
    assert state.strategy.rationale == "Food fell below the buffer target."
    assert state.concerns[0].severity == "critical"
    assert any(item.key == "ownership-7" for item in state.concerns)
    assert state.colonists[0].name == "Hale"
    assert state.colonists[0].drafted is True
    assert state.colonists[0].role.primary_roles == ["builder"]
    assert state.colonists[0].ownership is not None
    assert state.colonists[0].ownership.unusually_long is True
    assert state.actions[0].result == "DEFERRED"
    assert state.actions[0].target == "pawn_id=8"
    assert state.planner.trigger == "food_low"
    assert state.knowledge.cards[0].card_id == "early_food_buffer"
    assert state.objectives[0].source == "planner"
    assert state.timeline[0].game_tick >= state.timeline[-1].game_tick
    assert state.metrics.samples
    text = diary(state)
    assert "Stabilize food" in text
    assert "DEFERRED" in text


def test_missing_optional_fields_stay_unknown(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="none")
    colony = ColonyState(
        game_tick=10,
        pawns=[{"id": 3, "name": "Marta"}],
        derived=DerivedMetrics(living_colonists=1, food_days=4.0),
    )
    record_live_sample(ledger, colony, run_id=run_id, timeline_id=None, extra={})
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    colonist = state.colonists[0]
    assert colonist.mood is None
    assert colonist.drafted is None
    assert colonist.traits == []
    assert "skills not in the latest snapshot" in colonist.role.explanation
    assert state.game.outside_temperature is None


def test_stale_snapshot_is_not_running(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="none")
    record_live_sample(
        ledger,
        ColonyState(game_tick=10, derived=DerivedMetrics(living_colonists=1, food_days=2.0)),
        run_id=run_id,
        timeline_id=None,
        extra={},
    )
    ledger._conn.execute(
        "UPDATE dashboard_snapshots SET updated_at = ? WHERE run_id = ?",
        ("2020-01-01T00:00:00+00:00", run_id),
    )
    ledger._conn.commit()
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.badge == "GAME_DISCONNECTED"
    assert state.game.snapshot_stale is True
    assert state.colonists == [] or state.colonists[0].stale is True


def test_doctrine_and_epoch_summaries_omit_hidden_analysis(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="seed", starting_tile="1")
    secret = "HIDDEN_CHAIN_OF_THOUGHT_TOKEN"
    ledger.save_grand_cycle(
        grand_strategy_id="gs-deck",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        planned_end_tick=7_200_000,
        personality="Survivalist",
        model="test",
        provider="test",
        dossier_hash="abc",
        strategic_thesis="Hold the food buffer.",
        doctrine_json=json.dumps(
            {
                "commander_brief": "Cook before you expand.",
                "primary_goals": [{"title": "Food reserve"}],
                "hard_constraints": [{"statement": "Keep two days of food."}],
                "strategic_risks": [{"title": "Winter gap"}],
                "analysis_summary": {"conclusions": [secret]},
            }
        ),
        risk_register_json="[]",
        phase_guidance_json="[]",
        analysis_summary=secret,
        status="ACTIVE",
    )
    ledger.create_epoch(
        epoch_id="ep-deck",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        start_day=0,
        planned_end_day=20,
        personality_name="Survivalist",
        policy_vector_json="{}",
        commander_model="test",
        short_rationale="Stand up a kitchen.",
        plan_json=json.dumps(
            {
                "needle_operating_brief": "Cook meals before research.",
                "objectives": [{"title": "Kitchen online"}],
                "hard_constraints": [{"statement": "Keep a cook assigned."}],
                "risk_register": [{"title": "No cook"}],
                "lessons": [secret],
            }
        ),
    )
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    dumped = state.doctrine.model_dump_json() + state.epoch.model_dump_json()
    assert secret not in dumped
    assert state.doctrine.title == "Hold the food buffer."
    assert state.doctrine.summary == "Cook before you expand."
    assert "Food reserve" in state.doctrine.objectives
    assert "Keep two days of food." in state.doctrine.constraints
    assert state.epoch.needle_focus == "Cook meals before research."
    assert state.epoch.window == "day 0–20"
    assert state.dialogs.status == "NOT_INSTRUMENTED"


def test_planner_summary_is_plain_tool_line_without_rationale(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="seed", starting_tile="1")
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=50,
        route="needle",
        proposal={
            "accepted": [
                {
                    "tool": "increase_meal_production",
                    "args": {},
                    "rationale": "SECRET_CHAIN_OF_THOUGHT_SHOULD_NOT_LEAK",
                }
            ]
        },
        confidence=0.7,
        result="accepted",
        trigger="scheduled_review",
        rejected=[{"tool": "expand_base", "reason": "food first"}],
    )
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.planner.accepted_summary is not None
    assert "increase_meal_production" in state.planner.accepted_summary
    assert "SECRET_CHAIN_OF_THOUGHT_SHOULD_NOT_LEAK" not in (state.planner.accepted_summary or "")
    assert state.planner.rejected_summary is not None
    assert "expand_base" in state.planner.rejected_summary or "food first" in state.planner.rejected_summary
