"""ADR-V2_1-STEWARD-UNFORBID-01 §6 offline tests: predicate, activation, direction, bounds, lease, contest."""

from __future__ import annotations

from typing import Any

import pytest

from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.state import ColonyState, DerivedMetrics
from rimplayer.steward.core import STEWARD_SOURCE
from rimplayer.steward.runtime import Steward, day0_plan_active
from rimplayer.steward.unforbid import (
    UNFORBID_CONFIRM_TICKS,
    UNFORBID_EVAL_TICKS,
    UNFORBID_MAX_IDS,
    UNFORBID_RADIUS,
    UnforbidRule,
    unforbid_candidate,
)

DONE = {"storage_exists", "supplies_accessible"}
CENTER = {"x": 100, "y": 0, "z": 100}


def _thing(thing_id: Any, categories: Any, *, dx: int = 3, forbidden: Any = True, **extra: Any) -> dict[str, Any]:
    return {
        "thing_id": thing_id,
        "def_name": "Leather_Pig",
        "categories": categories,
        "position": {"x": CENTER["x"] + dx, "y": 0, "z": CENTER["z"]},
        "is_forbidden": forbidden,
        "stack_count": 20,
        **extra,
    }


def _state(things: list[dict[str, Any]] | None, *, tick: int = 100_000, day: int = 3, **derived: Any) -> ColonyState:
    return ColonyState(
        game_tick=tick,
        day=day,
        map_id=0,
        pawns=[{"id": 1, "position": dict(CENTER)}, {"id": 2, "position": dict(CENTER)}],
        things=things,
        derived=DerivedMetrics(living_colonists=2, **derived),
    )


def _propose(
    rule: UnforbidRule, state: ColonyState, stronger: list[ActionIntent] | None = None, **kw: Any
) -> list[ActionIntent]:
    return [p.intent for p in rule.propose(state, stronger or [], day0_active=kw.get("day0_active", False))]


# --- predicate -----------------------------------------------------------------------------


@pytest.mark.parametrize("category", ["ResourcesRaw", "Leathers", "Manufactured", "Medicine"])
def test_allowlisted_forbiddable_in_radius_is_included(category: str) -> None:
    found = unforbid_candidate(_thing(5, [category]), (100, 100))
    assert found is not None and found[0] == 5
    assert found[1]["distance"] == 3 and found[1]["is_forbidden"] is True


@pytest.mark.parametrize(
    "row",
    [
        _thing(5, ["FoodMeals"]),
        _thing(5, ["FoodRaw"]),
        _thing(5, ["WeaponsRanged"]),
        _thing(5, ["WeaponsMelee"]),
        _thing(5, ["ApparelArmor"]),
        _thing(5, ["ApparelMisc"]),
        _thing(5, ["ArmorHeadgear"]),
        _thing(5, ["Artifacts"]),
        _thing(5, ["Books"]),
        _thing(5, ["ItemsMisc"]),
        _thing(5, ["NeurotrainersSkill"]),
        _thing(5, ["Chunks"]),
        _thing(5, ["StoneChunks"]),
        _thing(5, ["CorpsesHumanlike"]),
        _thing(5, ["SomethingNeverSeenLive"]),
        _thing(5, ["Leathers", "Apparel"]),
        _thing(5, []),
        _thing(5, None),
        _thing(5, "Leathers"),
        _thing(5, [1]),
        _thing(5, ["Leathers"], forbidden=False),
        _thing(5, ["Leathers"], forbidden=None),
        _thing(5, ["Leathers"], forbidden="true"),
        _thing("5", ["Leathers"]),
        _thing(True, ["Leathers"]),
        _thing(0, ["Leathers"]),
        _thing(-3, ["Leathers"]),
        _thing(5, ["Leathers"], dx=UNFORBID_RADIUS + 1),
        {**_thing(5, ["Leathers"]), "position": None},
        {**_thing(5, ["Leathers"]), "position": {"x": True, "z": 100}},
    ],
)
def test_each_exclusion(row: dict[str, Any]) -> None:
    assert unforbid_candidate(row, (100, 100)) is None


def test_radius_boundary_is_inclusive() -> None:
    assert unforbid_candidate(_thing(5, ["Leathers"], dx=UNFORBID_RADIUS), (100, 100)) is not None


# --- activation ----------------------------------------------------------------------------


def test_no_intent_while_day0_plan_active() -> None:
    state = _state([_thing(5, ["Leathers"])])
    assert _propose(UnforbidRule(), state, day0_active=True) == []
    assert day0_plan_active(state, set()) is True
    assert day0_plan_active(state, {"storage_exists"}) is True
    assert day0_plan_active(_state([], day=0), DONE) is True
    assert day0_plan_active(state, DONE) is False


@pytest.mark.parametrize("derived", [{"hostile_presence": True}, {"under_attack": True}])
def test_no_intent_with_hostiles(derived: dict[str, bool]) -> None:
    assert _propose(UnforbidRule(), _state([_thing(5, ["Leathers"])], **derived)) == []


def test_no_intent_before_first_things_snapshot() -> None:
    assert _propose(UnforbidRule(), _state(None)) == []


def test_no_intent_without_colonist_positions() -> None:
    state = _state([_thing(5, ["Leathers"])])
    state.pawns = [{"id": 1}]
    assert _propose(UnforbidRule(), state) == []


# --- intent shape, direction, bounds -------------------------------------------------------


def test_intent_shape_and_direction() -> None:
    items = _propose(UnforbidRule(), _state([_thing(7, ["Leathers"]), _thing(5, ["Medicine"])]))
    assert len(items) == 1
    item = items[0]
    assert item.source == STEWARD_SOURCE and item.priority == 9
    assert item.kind == item.semantic == "set_forbidden"
    assert item.action_class == ActionClass.IMMEDIATE
    assert item.target_pawn_ids == []
    assert item.cooldown_game_ticks == 2500
    assert item.args["body"] == {"thing_ids": [5, 7], "map_id": 0, "forbidden": False}
    assert item.idempotency_key.startswith("steward:unforbid:") and item.idempotency_key.endswith(":n0")


def test_at_most_ten_ids_and_one_intent_per_evaluation() -> None:
    things = [_thing(i, ["ResourcesRaw"]) for i in range(1, 30)]
    items = _propose(UnforbidRule(), _state(things))
    assert len(items) == 1
    assert items[0].args["body"]["thing_ids"] == list(range(1, UNFORBID_MAX_IDS + 1))


def test_evaluation_at_most_once_per_2500_ticks() -> None:
    rule = UnforbidRule()
    things = [_thing(i, ["ResourcesRaw"]) for i in range(1, 30)]
    assert len(_propose(rule, _state(things, tick=100_000))) == 1
    assert _propose(rule, _state(things, tick=100_000 + UNFORBID_EVAL_TICKS - 1)) == []
    assert len(_propose(rule, _state(things, tick=100_000 + UNFORBID_EVAL_TICKS))) == 1


def _run(rule: UnforbidRule, item: ActionIntent, result: ActionResult, outcome: MutationOutcome | None) -> str:
    return rule.note(item, result, outcome)


def test_at_most_two_submissions_per_id_then_stuck() -> None:
    rule = UnforbidRule()
    tick = 100_000
    things = [_thing(5, ["Leathers"])]
    first = _propose(rule, _state(things, tick=tick))[0]
    assert _run(rule, first, ActionResult.SUCCESS, MutationOutcome.NO_EFFECT) == "no_effect"
    # In flight until the snapshot can refresh; no second write before the no-flip confirmation.
    tick += UNFORBID_EVAL_TICKS
    assert _propose(rule, _state(things, tick=tick)) == []
    tick = 100_000 + UNFORBID_CONFIRM_TICKS + UNFORBID_EVAL_TICKS
    second = _propose(rule, _state(things, tick=tick))
    assert len(second) == 1 and second[0].idempotency_key.endswith(":n1")
    _run(rule, second[0], ActionResult.SUCCESS, MutationOutcome.NO_EFFECT)
    tick += UNFORBID_CONFIRM_TICKS + UNFORBID_EVAL_TICKS
    assert _propose(rule, _state(things, tick=tick)) == []
    assert 5 in rule.stuck
    for later in range(10):
        assert _propose(rule, _state(things, tick=tick + (later + 1) * UNFORBID_EVAL_TICKS)) == []


def test_not_sent_results_do_not_count() -> None:
    rule = UnforbidRule()
    item = _propose(rule, _state([_thing(5, ["Leathers"])]))[0]
    for result in (ActionResult.DEFERRED, ActionResult.CIRCUIT_OPEN, ActionResult.DEFERRED_PAUSED_UNKNOWN):
        assert _run(rule, item, result, MutationOutcome.REJECTED_PRECONDITION) == "not_sent"
    assert rule.submissions == {}


# --- lease ---------------------------------------------------------------------------------


def test_reforbidden_after_verified_effect_is_leased_forever() -> None:
    rule = UnforbidRule()
    tick = 100_000
    item = _propose(rule, _state([_thing(5, ["Leathers"])], tick=tick))[0]
    assert _run(rule, item, ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT) == "verified"
    tick += UNFORBID_EVAL_TICKS
    assert _propose(rule, _state([_thing(5, ["Leathers"], forbidden=False)], tick=tick)) == []
    tick += UNFORBID_EVAL_TICKS
    assert _propose(rule, _state([_thing(5, ["Leathers"])], tick=tick)) == []
    events = rule.drain_events()
    assert [e.event for e in events] == ["STEWARD_MANUAL_TOUCH"]
    assert events[0].target == {"thing_ids": [5]} and events[0].owning_commitment_id is None
    assert 5 in rule.leased
    for later in range(10):
        assert _propose(rule, _state([_thing(5, ["Leathers"])], tick=tick + (later + 1) * UNFORBID_EVAL_TICKS)) == []
    assert rule.guard.telemetry.manual_touch == 1


def test_other_ids_still_served_after_a_lease() -> None:
    rule = UnforbidRule()
    item = _propose(rule, _state([_thing(5, ["Leathers"])]))[0]
    _run(rule, item, ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT)
    state = _state([_thing(5, ["Leathers"]), _thing(6, ["Leathers"])], tick=100_000 + UNFORBID_EVAL_TICKS)
    items = _propose(rule, state)
    assert [i.args["body"]["thing_ids"] for i in items] == [[6]]


# --- contest -------------------------------------------------------------------------------


def _day0_unforbid(ids: list[int]) -> ActionIntent:
    return intent(
        source="day0",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_forbidden",
        semantic="set_forbidden",
        args={"body": {"thing_ids": ids, "map_id": 0, "forbidden": False}},
        created_game_tick=1,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="day0:unforbid:x:n0",
    )


def test_contested_ids_are_dropped() -> None:
    state = _state([_thing(5, ["Leathers"]), _thing(6, ["Leathers"])])
    items = _propose(UnforbidRule(), state, [_day0_unforbid([5])])
    assert [i.args["body"]["thing_ids"] for i in items] == [[6]]
    assert _propose(UnforbidRule(), state, [_day0_unforbid([5, 6])]) == []


def test_steward_plan_passes_only_stronger_intents_and_records_decisions() -> None:
    rows: list[dict[str, Any]] = []
    updates: list[tuple[str, str, str | None]] = []

    class Store:
        def record_steward_decision(self, row: dict[str, Any]) -> None:
            rows.append(row)

        def update_steward_decision(self, decision_id: str, *, result: str, outcome_class: str | None) -> None:
            updates.append((decision_id, result, outcome_class))

    steward = Steward([UnforbidRule()], Store())
    steward.run_id = "run-1"
    items = steward.plan(_state([_thing(5, ["Leathers"])]), [_day0_unforbid([6])], day0_completed=DONE)
    assert len(items) == 1
    assert [r["event"] for r in rows] == ["RULE_ACTIVE", "PROPOSED"]
    proposed = rows[1]
    assert proposed["rule_id"] == "STEWARD-UNFORBID-01" and proposed["run_id"] == "run-1"
    assert proposed["intent_id"] == items[0].intent_id and proposed["owning_commitment_id"] is None
    steward.note_result(items[0], ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT)
    assert updates == [(proposed["decision_id"], "SUCCESS", "VERIFIED_EFFECT")]
    assert steward.summary()["STEWARD-UNFORBID-01"]["verified"] == 1
    assert steward.plan(_state([_thing(5, ["Leathers"])], tick=1), [], day0_completed=set()) == []


def test_stand_down_reason_logged_once_per_change(caplog: pytest.LogCaptureFixture) -> None:
    steward = Steward([UnforbidRule()])
    things = [_thing(5, ["Leathers"])]
    with caplog.at_level("INFO", logger="rimplayer.steward"):
        for tick in (1, 2, 3):
            steward.plan(_state(things, tick=tick), [], day0_completed=set())
        steward.plan(_state(things, tick=4, hostile_presence=True), [], day0_completed=DONE)
        steward.plan(_state(things, tick=5, hostile_presence=True), [], day0_completed=DONE)
    lines = [r.getMessage() for r in caplog.records if "standing down" in r.getMessage()]
    assert lines == [
        "steward STEWARD-UNFORBID-01 standing down: day0_active at tick 1",
        "steward STEWARD-UNFORBID-01 standing down: hostiles at tick 4",
    ]
