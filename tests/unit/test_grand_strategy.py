"""Grand Strategy scheduling and safety. No live RimWorld and no real model calls."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.cli import _apply_run_flags, build_parser
from rimplayer.config import Settings
from rimplayer.grand_strategy.baseline import BASELINE_GRAND_DOCTRINE, baseline_grand_doctrine
from rimplayer.grand_strategy.cadence import (
    GRAND_STRATEGY_TICKS,
    TICKS_PER_DAY,
    grand_strategy_ticks,
    phase_count,
    scheduled_boundaries,
)
from rimplayer.grand_strategy.cards import select_grand_cards
from rimplayer.grand_strategy.client import (
    GRAND_STRATEGY_MODEL,
    GRAND_SYSTEM_PREFIX,
    grand_request_body,
    parse_grand_plan,
    request_grand_plan,
)
from rimplayer.grand_strategy.compact import GrandContextError, compact_dossier
from rimplayer.grand_strategy.doctrine_view import grand_dossier_leaked
from rimplayer.grand_strategy.dossier import MajorEvent, build_dossier
from rimplayer.grand_strategy.invalidation import EmergencyReason, classify_emergency
from rimplayer.grand_strategy.manager import GrandDoctrineRequired, GrandStrategyManager
from rimplayer.grand_strategy.models import GrandDoctrineStatus, GrandObjectiveOutcome, GrandPhase, GrandStrategyPlan
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.grand_strategy.review import run_nested_review
from rimplayer.grand_strategy.scorecard import score_grand_plan
from rimplayer.grand_strategy.store import LedgerGrandStore, MemoryGrandStore, StoredCycle
from rimplayer.grand_strategy.wire import plan_to_wire
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import COMMANDER_MODEL, conservative_continuity
from rimplayer.strategy.epoch_manager import StrategicEpochManager
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "grand_strategy"


def _profile(preset: PersonalityPreset = PersonalityPreset.SURVIVALIST, days: int = 20):
    return preset_profile(preset, epoch_length_days=days)


def _dossier(tick: int = 0, *, timeline: str = "timeline-1"):
    state = ColonyState(
        game_tick=tick,
        day=tick // TICKS_PER_DAY,
        map_id=7,
        pawns=[
            {
                "id": 11,
                "name": "Mara UniqueToken",
                "skills": [{"name": "Medicine", "level": 12, "passion": 1}],
                "traits": ["Abrasive"],
            }
        ],
        resources={"silver": 40, "wealth": 1000},
    )
    return build_dossier(run_id="run-1", timeline_id=timeline, state=state, profile=_profile())


def _model_plan(dossier, *_args):
    plan = baseline_grand_doctrine(
        profile=dossier.user_personality,
        start_tick=dossier.current_tick,
        colony_day=dossier.colony_day,
        population=max(1, len(dossier.pawns)),
        food_days=dossier.food.food_days,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id=f"grand-m-{dossier.current_tick}",
    )
    return plan.model_copy(update={"strategic_thesis": "Model thesis for this cycle.", "fallback": None})


class _Clock:
    def __init__(self) -> None:
        self.pauses = 0
        self.resumes = 0

    async def pause(self) -> bool:
        self.pauses += 1
        return True

    async def resume(self, speed: int) -> bool:
        del speed
        self.resumes += 1
        return True


def _manager(**kwargs) -> GrandStrategyManager:
    values = {
        "model": GRAND_STRATEGY_MODEL,
        "origin_tick": 0,
        "allow_emergency": True,
    }
    values.update(kwargs)
    return GrandStrategyManager(120, 20, **values)  # type: ignore[arg-type]


async def _review(manager: GrandStrategyManager, tick: int, clock: _Clock, produce, *, commander_due: bool = False):
    seen: list[str] = []

    async def commander(compact_json: str) -> object:
        seen.append(compact_json)
        plan = conservative_continuity(start_day=tick / TICKS_PER_DAY, epoch_length_days=20, epoch_id=f"epoch-{tick}")
        return plan

    async def needle(brief: object) -> None:
        seen.append(json.dumps(brief.model_dump() if hasattr(brief, "model_dump") else brief))

    before = len(manager.events)
    result = await manager.review(
        tick=tick,
        dossier=_dossier(tick),
        pause=clock.pause,
        resume=clock.resume,
        produce=produce,
        commander=commander,  # type: ignore[arg-type]
        needle=needle,
        commander_due=commander_due,
        run_id="run-1",
        timeline_id="timeline-1",
    )
    return result, manager.events[before:], seen


def test_120_day_tick_math() -> None:
    """Historical 120-day cadence still computes; production default is 10 days."""
    assert TICKS_PER_DAY == 60_000
    assert grand_strategy_ticks(120) == 7_200_000
    assert grand_strategy_ticks(10) == 600_000
    assert GRAND_STRATEGY_TICKS == 600_000
    assert phase_count(120, 20) == 6
    assert phase_count(10, 2) == 5
    assert scheduled_boundaries(tick=0, origin_tick=0, grand_days=120, epoch_days=20) == (True, True)
    assert scheduled_boundaries(tick=1_200_000, origin_tick=0, grand_days=120, epoch_days=20) == (False, True)
    assert scheduled_boundaries(tick=7_200_000, origin_tick=0, grand_days=120, epoch_days=20) == (True, True)


def test_compressed_cadence_days() -> None:
    assert scheduled_boundaries(tick=0, origin_tick=0, grand_days=2, epoch_days=1) == (True, True)
    assert scheduled_boundaries(tick=TICKS_PER_DAY, origin_tick=0, grand_days=2, epoch_days=1) == (False, True)
    assert scheduled_boundaries(tick=2 * TICKS_PER_DAY, origin_tick=0, grand_days=2, epoch_days=1) == (True, True)
    parser = build_parser()
    names = parser.parse_args(["run", "--grand-strategy-days", "2", "--strategic-epoch-days", "1"])
    settings = _apply_run_flags(names, Settings(grand_strategy_days=None, strategic_epoch_days=None))
    assert settings.grand_strategy_days == 2
    assert settings.strategic_epoch_days == 1
    bare = parser.parse_args(["run", "--grand-strategy-days"])
    assert bare.grand_strategy_days == 10


def test_model_defaults_are_not_downgraded() -> None:
    assert Settings.model_fields["grand_strategy_model"].default == "openai/gpt-5.6-sol-pro"
    assert Settings.model_fields["commander_model"].default == COMMANDER_MODEL
    assert Settings.model_fields["allow_emergency_grand_strategy_reviews"].default is True


def test_grand_package_does_not_import_rimapi_or_intents() -> None:
    banned = {"rimplayer.intents", "rimplayer.executor", "rimplayer.transport", "rimplayer.loop"}
    for path in ROOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in banned:
                raise AssertionError(f"{path.name} imports {node.module}")


@pytest.mark.asyncio
async def test_day0_grand_review_before_commander() -> None:
    clock = _Clock()
    manager = _manager()
    with pytest.raises(GrandDoctrineRequired):
        manager.assert_commander_allowed()

    async def produce(dossier, validation_error):
        assert validation_error is None
        return _model_plan(dossier)

    result, events, seen = await _review(manager, 0, clock, produce)
    assert isinstance(result, GrandStrategyPlan)
    assert not isinstance(result, ActionIntent)
    assert events.index("grand") < events.index("commander")
    assert events == ["pause", "grand", "commander", "needle", "resume"]
    assert clock.pauses == 1 and clock.resumes == 1
    assert manager.pause_owner == PauseOwner.NONE
    manager.assert_commander_allowed()


@pytest.mark.asyncio
async def test_hard_constraints_propagate_and_needle_misses_the_dossier() -> None:
    clock = _Clock()
    manager = _manager()

    async def produce(dossier, validation_error):
        del validation_error
        return _model_plan(dossier)

    _result, _events, seen = await _review(manager, 0, clock, produce)
    compact = json.loads(seen[0])
    statements = [item["statement"] for item in compact["hard_constraints"]]
    assert any("doctor" in statement.lower() for statement in statements)
    assert manager.last_commander_plan is not None
    assert any("doctor" in text.lower() for text in manager.last_commander_plan.grand_hard_constraints)
    assert manager.last_needle is not None
    needle_json = manager.last_needle.model_dump_json()
    assert "Mara UniqueToken" not in needle_json
    assert grand_dossier_leaked(needle_json) is False
    assert grand_dossier_leaked(_dossier().model_dump()) is True
    assert "user_personality" not in seen[1]


@pytest.mark.asyncio
async def test_shared_boundary_is_one_pause() -> None:
    clock = _Clock()
    epochs = StrategicEpochManager(20)
    grand = _manager()
    captured: list[str] = []

    async def produce(dossier, validation_error):
        del validation_error
        return _model_plan(dossier)

    async def commander_model(epoch_dossier):
        captured.append(epoch_dossier.grand_doctrine_json)
        plan = conservative_continuity(
            start_day=epoch_dossier.end_day,
            epoch_length_days=20,
            epoch_id=f"epoch-{epoch_dossier.end_day}",
        )
        return plan, False

    async def run_at(tick: int) -> list[str]:
        before = len(grand.events)
        pauses_before = clock.pauses
        await run_nested_review(
            grand,
            epochs,
            tick=tick,
            dossier=_dossier(tick),
            pause=clock.pause,
            resume=clock.resume,
            produce=produce,
            commander_model=commander_model,
            commander_due=True,
            run_id="run-1",
            timeline_id="timeline-1",
        )
        assert clock.pauses == pauses_before + 1
        return grand.events[before:]

    first = await run_at(0)
    assert first == ["pause", "grand", "commander", "needle", "resume"]
    assert epochs.stats.commander_calls == 1
    second = await run_at(7_200_000)
    assert second == ["pause", "grand", "commander", "needle", "resume"]
    assert grand.stats.pause_calls == 2
    assert grand.stats.resume_calls == 2
    assert grand.stats.grand_calls == 2
    assert grand.stats.commander_calls == 2
    assert grand.stats.needle_briefs == 2
    assert epochs.stats.commander_calls == 2
    assert captured[-1]
    assert "hard_constraints" in captured[-1]
    assert epochs.policy is not None
    assert epochs.policy.plan.grand_strategy_id.startswith("grand-m-")


@pytest.mark.asyncio
async def test_grand_failure_keeps_previous_doctrine_and_resumes() -> None:
    clock = _Clock()
    manager = _manager()

    async def ok(dossier, validation_error):
        del validation_error
        return _model_plan(dossier)

    await _review(manager, 0, clock, ok)
    original = manager.plan
    assert original is not None
    thesis = original.strategic_thesis

    async def fail(dossier, validation_error):
        del dossier, validation_error
        raise ValueError("schema rejected the doctrine")

    result, events, _seen = await _review(manager, 7_200_000, clock, fail)
    assert result is not None
    assert result.grand_strategy_id == original.grand_strategy_id
    assert result.strategic_thesis == thesis
    assert result.status == GrandDoctrineStatus.DEGRADED
    assert manager.stats.status_label == "GRAND_STRATEGY_DEGRADED"
    assert manager.phase.value == "DEGRADED"
    assert events[-1] == "resume"
    assert "commander" in events
    assert clock.resumes == 2


@pytest.mark.asyncio
async def test_day0_failure_uses_baseline_and_resumes() -> None:
    clock = _Clock()
    manager = _manager()

    async def fail(dossier, validation_error):
        del dossier, validation_error
        raise ValueError("provider down")

    result, events, _seen = await _review(manager, 0, clock, fail)
    assert result is not None
    assert result.fallback == BASELINE_GRAND_DOCTRINE
    assert manager.phase.value == "DEGRADED"
    assert events[-1] == "resume"
    assert clock.pauses == 1 and clock.resumes == 1
    manager.assert_commander_allowed()


def test_timeline_rollback_does_not_keep_a_future_cycle(tmp_path: Path) -> None:
    store = MemoryGrandStore()
    early = baseline_grand_doctrine(
        profile=_profile(),
        start_tick=0,
        colony_day=0,
        population=3,
        food_days=4,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id="grand-early",
    )
    future = early.model_copy(
        update={
            "grand_strategy_id": "grand-future",
            "start_tick": 7_200_000,
            "target_end_tick": 14_400_000,
            "strategic_thesis": "Future cycle that must not govern day 100.",
        }
    )
    store.save_cycle(
        StoredCycle(
            grand_strategy_id=early.grand_strategy_id,
            run_id="run-1",
            timeline_id="timeline-1",
            start_tick=0,
            planned_end_tick=7_200_000,
            doctrine_json=early.model_dump_json(),
            status="SUPERSEDED",
            strategic_thesis=early.strategic_thesis,
        )
    )
    store.save_cycle(
        StoredCycle(
            grand_strategy_id=future.grand_strategy_id,
            run_id="run-1",
            timeline_id="timeline-1",
            start_tick=7_200_000,
            planned_end_tick=14_400_000,
            doctrine_json=future.model_dump_json(),
            status="ACTIVE",
            strategic_thesis=future.strategic_thesis,
        )
    )
    assert len(store.cycles_for_timeline("timeline-1")) == 2
    manager = _manager(store=store)
    assert manager.reload("timeline-1", 6_000_000) is True
    assert manager.plan is not None
    assert manager.plan.grand_strategy_id == "grand-early"
    assert manager.reload("timeline-1", 8_000_000) is True
    assert manager.plan is not None
    assert manager.plan.grand_strategy_id == "grand-future"

    ledger = Ledger(tmp_path / "grand.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    sql = LedgerGrandStore(ledger)
    for cycle in store.cycles:
        saved = cycle.model_copy(update={"run_id": run_id, "timeline_id": timeline})
        sql.save_cycle(saved)
    restored = sql.governing(timeline, 6_000_000)
    assert restored is not None
    assert restored.grand_strategy_id == "grand-early"
    assert len(sql.cycles_for_timeline(timeline)) == 2


def test_personality_change_invalidates_doctrine() -> None:
    manager = _manager()
    manager.plan = baseline_grand_doctrine(
        profile=_profile(PersonalityPreset.AGGRESSIVE),
        start_tick=0,
        colony_day=0,
        population=3,
        food_days=4,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id="grand-aggro",
    )
    manager.phase = GrandPhase.ACTIVE
    thesis = manager.plan.strategic_thesis
    assert manager.note_personality(_profile(PersonalityPreset.AGGRESSIVE)) is False
    assert manager.note_personality(_profile(PersonalityPreset.SURVIVALIST)) is True
    assert manager.plan.status == GrandDoctrineStatus.INVALIDATED
    assert manager.plan.strategic_thesis == thesis
    assert manager.needs_grand(50_000) is True
    with pytest.raises(GrandDoctrineRequired):
        manager.assert_commander_allowed()


def test_ordinary_raid_recruit_and_research_do_not_summon_grand() -> None:
    assert classify_emergency(baseline_population=4, population=4, hostile=True) is None
    assert classify_emergency(baseline_population=4, population=5) is None
    assert classify_emergency(baseline_population=4, population=4, research_changed=True) is None
    assert classify_emergency(baseline_population=4, population=1) is EmergencyReason.NEAR_DESTRUCTION
    manager = _manager(allow_emergency=False)
    manager.plan = baseline_grand_doctrine(
        profile=_profile(),
        start_tick=0,
        colony_day=0,
        population=4,
        food_days=4,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id="grand-hold",
    )
    manager.phase = GrandPhase.ACTIVE
    manager._population = 4
    manager._map_id = 1
    assert manager.consider_emergency(baseline_population=4, population=1, map_id=1) is None


def test_disagreement_does_not_rewrite_the_thesis() -> None:
    manager = _manager()
    manager.run_id = "run-1"
    manager.timeline_id = "timeline-1"
    manager.plan = baseline_grand_doctrine(
        profile=_profile(),
        start_tick=0,
        colony_day=0,
        population=3,
        food_days=4,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id="grand-hold",
    )
    thesis = manager.plan.strategic_thesis
    request = manager.note_commander_disagreement(tick=10, evidence="food assumption is false", invalidate=True)
    assert manager.plan.strategic_thesis == thesis
    assert manager.plan.status == GrandDoctrineStatus.INVALIDATED
    assert request.evidence == "food assumption is false"
    assert manager.needs_grand(10) is True


def test_previous_objectives_are_scored_before_the_model() -> None:
    plan = baseline_grand_doctrine(
        profile=_profile(),
        start_tick=0,
        colony_day=0,
        population=3,
        food_days=2,
        grand_days=120,
        epoch_days=20,
        grand_strategy_id="grand-score",
    )
    card = score_grand_plan(plan, population=3, food_days=20, medicine=8)
    food = next(item for item in card.scorecard if item.objective_id == "g-food")
    assert food.outcome == GrandObjectiveOutcome.SUCCESS
    assert food.expected
    assert food.actual
    assert food.evidence


def test_schema_request_has_no_tools_and_rejects_a_bad_plan() -> None:
    dossier = _dossier()
    body = grand_request_body(model=GRAND_STRATEGY_MODEL, dossier=dossier, grand_days=120, epoch_days=20)
    assert "tools" not in body
    assert body["response_format"]["type"] == "json_schema"
    assert body["messages"][0]["content"] == GRAND_SYSTEM_PREFIX
    assert "Mara UniqueToken" not in GRAND_SYSTEM_PREFIX
    assert "Mara UniqueToken" in body["messages"][1]["content"]
    plan = _model_plan(dossier)
    wire_json = plan_to_wire(plan).model_dump_json()
    parsed = parse_grand_plan(wire_json, dossier=dossier, grand_days=120, epoch_days=20)
    assert parsed.strategic_thesis == plan.strategic_thesis
    with pytest.raises(json.JSONDecodeError):
        parse_grand_plan("prose before the object " + wire_json, dossier=dossier, grand_days=120, epoch_days=20)
    payload = plan.model_dump(mode="json")
    payload["unknown_field"] = True
    with pytest.raises(ValidationError):
        GrandStrategyPlan.model_validate(payload)
    wire_payload = json.loads(wire_json)
    wire_payload["strategic_thesis"] = "POST /api/v1/game/speed"
    with pytest.raises(ValidationError):
        parse_grand_plan(json.dumps(wire_payload), dossier=dossier, grand_days=120, epoch_days=20)


@pytest.mark.asyncio
async def test_provider_records_cache_and_one_validation_retry() -> None:
    dossier = _dossier()
    good = plan_to_wire(_model_plan(dossier)).model_dump_json()
    calls = {"n": 0}

    class _Done:
        def __init__(self, content: str) -> None:
            self.content = content
            self.input_tokens = 12
            self.cached_tokens = 9
            self.output_tokens = 4
            self.ttft_ms = 8.0
            self.latency_ms = 30.0
            self.cost_usd = 0.02

    async def completer(request: dict) -> _Done:
        assert "tools" not in request
        calls["n"] += 1
        if calls["n"] == 1:
            return _Done("not-json")
        return _Done(good)

    settings = Settings(cloud_enabled=False, openrouter_api_key="")
    failed, first = await request_grand_plan(
        settings,
        dossier,
        grand_days=120,
        epoch_days=20,
        completer=completer,
    )
    assert failed is None and first.schema_valid is False
    plan, second = await request_grand_plan(
        settings,
        dossier,
        grand_days=120,
        epoch_days=20,
        validation_error=first.outcome,
        completer=completer,
    )
    assert plan is not None and second.schema_valid is True
    assert second.cached_tokens == 9
    assert second.ttft_ms == 8.0

    clock = _Clock()
    manager = _manager()
    attempts = {"n": 0}

    async def produce(current, validation_error):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ValueError("bad ranges")
        assert validation_error and "bad ranges" in validation_error
        return _model_plan(current)

    result, _events, _seen = await _review(manager, 0, clock, produce)
    assert result is not None and result.fallback is None
    assert manager.stats.retries == 1
    assert manager.stats.grand_calls == 2


def test_compaction_drops_sections_without_slicing_json() -> None:
    dossier = _dossier()
    huge = dossier.model_copy(
        update={"major_events": [MajorEvent(tick=1, kind="raid", summary="x" * 400) for _ in range(300)]}
    )
    compacted = compact_dossier(huge, target_tokens=50, ceiling_tokens=20_000)
    assert compacted.major_events == []
    assert compacted.pawns[0].name == "Mara UniqueToken"
    reparsed = type(compacted).model_validate_json(compacted.model_dump_json())
    assert reparsed.user_personality.preset == dossier.user_personality.preset
    with pytest.raises(GrandContextError):
        compact_dossier(huge, target_tokens=1, ceiling_tokens=1)


def test_strategy_cards_stay_between_10_and_30() -> None:
    cards = select_grand_cards(limit=30)
    assert 10 <= len(cards) <= 30
    assert all("principle" in card for card in cards)


@pytest.mark.asyncio
async def test_stale_dossier_is_discarded_and_rebuilt_once() -> None:
    from rimplayer.grand_strategy.dossier import stamp_from_dossier

    clock = _Clock()
    manager = _manager()
    dossier = _dossier()
    stamps = {"n": 0}

    async def produce(current, validation_error):
        del current, validation_error
        return _model_plan(dossier)

    async def fresh_stamp():
        stamps["n"] += 1
        current = stamp_from_dossier(dossier)
        if stamps["n"] == 1:
            return current.model_copy(update={"timeline_id": "other-timeline"})
        return current

    async def rebuild():
        return dossier

    async def commander(compact_json: str):
        del compact_json
        return conservative_continuity(start_day=0, epoch_length_days=20, epoch_id="epoch-stale")

    async def needle(brief: object) -> None:
        del brief

    result = await manager.review(
        tick=0,
        dossier=dossier,
        pause=clock.pause,
        resume=clock.resume,
        produce=produce,
        commander=commander,  # type: ignore[arg-type]
        needle=needle,
        run_id="run-1",
        timeline_id="timeline-1",
        fresh_stamp=fresh_stamp,
        rebuild=rebuild,
    )
    assert stamps["n"] == 2
    assert manager.stats.grand_calls == 2
    assert result is not None
    assert result.fallback is None
    assert clock.resumes == 1


def test_effective_grand_model_is_sol_pro() -> None:
    """GRAND-STAMP-CLOSE-01 Stage 0: production Grand default/effective is Sol Pro."""
    assert GRAND_STRATEGY_MODEL == "openai/gpt-5.6-sol-pro"
    assert Settings.model_fields["grand_strategy_model"].default == "openai/gpt-5.6-sol-pro"
    assert (Settings().grand_strategy_model or "").strip() == "openai/gpt-5.6-sol-pro"


def test_same_material_predicates_and_day0_map_id_bug() -> None:
    """Confirm-01 zero-delta rejection: unset manager._map_id vs colony map_id.

    BEFORE_FIX: stamp_from_dossier(..., map_id=None) vs colony map_id=0 fails map_match.
    AFTER_FIX: dossier carries state.map_id; same_stamp ignores manager._map_id.
    """
    from rimplayer.grand_strategy.dossier import personality_version, stamp_from_dossier
    from rimplayer.grand_strategy.manager import same_stamp
    from rimplayer.grand_strategy.models import same_material
    from rimplayer.state import compute_derived

    timeline = "9bda6825-b683-4092-9c76-0485cda0b8c6"
    profile = _profile(PersonalityPreset.SURVIVALIST)
    pawns = [
        {"id": 101, "name": "A", "skills": [], "traits": []},
        {"id": 102, "name": "B", "skills": [], "traits": []},
        {"id": 103, "name": "C", "skills": [], "traits": []},
    ]
    state = ColonyState(
        game_tick=3465,
        day=0,
        map_id=0,
        pawns=pawns,
        resources={"silver": 10},
    )
    state.derived = compute_derived(state)
    dossier = build_dossier(run_id="c1ba2d73", timeline_id=timeline, state=state, profile=profile)
    assert dossier.map_id == 0

    # Captured zero-delta fresh stamp (colony map present).
    fresh = stamp_from_dossier(dossier)
    assert fresh.map_id == 0
    assert fresh.current_tick == 3465

    # BEFORE_FIX representation: left stamp used manager._map_id (None on Day-0).
    buggy_left = stamp_from_dossier(dossier, map_id=None).model_copy(update={"map_id": None})
    assert buggy_left.map_id is None
    assert same_material(buggy_left, fresh) is False
    assert buggy_left.timeline_id == fresh.timeline_id
    assert set(buggy_left.population_ids) == set(fresh.population_ids)
    assert buggy_left.personality_version == fresh.personality_version
    assert abs(buggy_left.current_tick - fresh.current_tick) <= 2500

    # AFTER_FIX: same_stamp uses dossier.map_id even when manager._map_id is None.
    manager_map_id = None
    assert same_stamp(dossier, fresh, map_id=manager_map_id) is True

    # Negatives — real identity differences must still reject.
    assert same_material(fresh, fresh.model_copy(update={"map_id": 1})) is False
    assert same_material(fresh, fresh.model_copy(update={"timeline_id": "other"})) is False
    assert (
        same_material(fresh, fresh.model_copy(update={"population_ids": [101, 102]})) is False
    )
    assert (
        same_material(
            fresh,
            fresh.model_copy(
                update={"personality_version": personality_version(_profile(PersonalityPreset.AGGRESSIVE))}
            ),
        )
        is False
    )
    assert same_material(fresh, fresh.model_copy(update={"current_tick": fresh.current_tick + 2501})) is False
    # Tick within threshold still matches when other fields equal.
    assert same_material(fresh, fresh.model_copy(update={"current_tick": fresh.current_tick + 570})) is True


@pytest.mark.asyncio
async def test_day0_unset_manager_map_id_installs_when_colony_map_matches() -> None:
    """End-to-end: Day-0 review with manager._map_id unset must install on same colony."""
    from rimplayer.grand_strategy.dossier import stamp_from_dossier

    clock = _Clock()
    manager = _manager()
    assert manager._map_id is None
    dossier = _dossier(tick=3465)
    assert dossier.map_id == 7

    async def produce(current, validation_error):
        del validation_error
        return _model_plan(current)

    async def fresh_stamp():
        return stamp_from_dossier(dossier)

    async def rebuild():
        return dossier

    async def commander(compact_json: str):
        del compact_json
        return conservative_continuity(start_day=0, epoch_length_days=20, epoch_id="epoch-map")

    async def needle(brief: object) -> None:
        del brief

    result = await manager.review(
        tick=3465,
        dossier=dossier,
        pause=clock.pause,
        resume=clock.resume,
        produce=produce,
        commander=commander,  # type: ignore[arg-type]
        needle=needle,
        run_id="run-map",
        timeline_id="timeline-1",
        fresh_stamp=fresh_stamp,
        rebuild=rebuild,
    )
    assert result is not None
    assert result.fallback is None
    assert manager.stats.status_label == "ACTIVE"
    assert manager.stats.retries == 0
    assert manager._map_id is None  # still unset; stamp no longer depends on it
