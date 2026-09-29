"""ADR-V2_1-STEWARD-BILLS-02 offline tests: ownership, target, yields, bounds, lease, verification path.

Bill rows use the live BillDto shape captured on v21_base_worktable (FueledStove 35200):
artifacts/worktable_bill_probe/20260929_171829/EVIDENCE/LIVE_SHAPES.json.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import authorize
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    ActionClass,
    ActionResult,
    ApiEnvelope,
    FoodBand,
    Priority,
    TransportCategory,
    TransportResult,
)
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.state import BILLS_READ_ROUTE, ColonyState, DerivedMetrics
from rimplayer.steward.bills import (
    BILL_MAX_WRITES_PER_RUN,
    BILL_MIN_WRITE_INTERVAL_TICKS,
    BILLS_EVAL_TICKS,
    BillTargetRule,
    desired_target,
)
from rimplayer.steward.core import STEWARD_SOURCE
from rimplayer.transport import Transport
from rimplayer.verification import Verifier

STOVE = 35200
ROW: dict[str, Any] = {
    "load_id": 0,
    "recipe_def_name": "CookMealSimple",
    "recipe_label": "cook simple meal",
    "suspended": False,
    "paused": False,
    "repeat_mode": "Forever",
    "repeat_count": 1,
    "target_count": 10,
    "store_mode": "BestStockpile",
    "pause_when_satisfied": False,
    "unpause_when_you_have": 5,
}
TABLE = {"id": STOVE, "thing_def": "FueledStove", "label": "fueled stove", "bills_count": 1}


def _state(
    rows: list[dict[str, Any]] | None = None,
    *,
    tick: int = 100_000,
    living: int = 3,
    tables: list[dict[str, Any]] | None = None,
    **derived: Any,
) -> ColonyState:
    rows = [dict(ROW)] if rows is None else rows
    tagged = [{**row, "building_id": STOVE} for row in rows]
    values = {"living_colonists": living, "food_days": 6.0, "food_band": FoodBand.STABLE, "accessible_food_stacks": 5}
    values.update(derived)
    return ColonyState(
        game_tick=tick,
        day=3,
        bills=tagged,
        raw_strategic={
            "/api/v1/map/work-tables": [dict(TABLE)] if tables is None else tables,
            BILLS_READ_ROUTE: {STOVE: tagged},
        },
        derived=DerivedMetrics(**values),
    )


def _propose(
    rule: BillTargetRule, state: ColonyState, stronger: list[ActionIntent] | None = None
) -> list[ActionIntent]:
    return [p.intent for p in rule.propose(state, stronger or [], day0_active=False)]


def test_desired_target_is_clamped() -> None:
    assert [desired_target(n) for n in (0, 1, 2, 3, 10, 11, 50)] == [4, 4, 8, 12, 40, 40, 40]


def test_controller_forever_bill_becomes_target_count() -> None:
    items = _propose(BillTargetRule(), _state())
    assert len(items) == 1
    item = items[0]
    assert item.source == STEWARD_SOURCE and item.priority == 9
    assert item.kind == item.semantic == "bill_update"
    assert item.action_class == ActionClass.IMMEDIATE and item.target_pawn_ids == []
    assert item.args == {
        "body": {"repeat_mode": "TargetCount", "target_count": 12},
        "query": {"building_id": STOVE, "bill_id": 0},
    }
    assert item.idempotency_key == f"steward:bill-target:{STOVE}:0:12:n0"


def test_body_passes_the_allowlist_and_verifier_compares_both_fields() -> None:
    item = _propose(BillTargetRule(), _state())[0]
    authorize(
        "PUT", "/api/v1/buildings/bill/update", semantic="bill_update", body=item.args["body"], query=item.args["query"]
    )
    verifier = Verifier()
    assert verifier.effect_observed(item, _state()) is False
    done = _state([{**ROW, "repeat_mode": "TargetCount", "target_count": 12}])
    assert verifier.effect_observed(item, done) is True
    half = _state([{**ROW, "repeat_mode": "TargetCount", "target_count": 10}])
    assert verifier.effect_observed(item, half) is False


@pytest.mark.parametrize(
    "row",
    [
        {**ROW, "repeat_mode": "RepeatCount"},
        {**ROW, "repeat_mode": "TargetCount", "target_count": 30},
        {**ROW, "recipe_def_name": "CookMealFine"},
    ],
)
def test_bills_the_controller_did_not_write_are_never_touched(row: dict[str, Any]) -> None:
    assert _propose(BillTargetRule(), _state([row])) == []


def test_suspended_bill_is_skipped() -> None:
    assert _propose(BillTargetRule(), _state([{**ROW, "suspended": True}])) == []


@pytest.mark.parametrize(
    "tables",
    [[], [{"id": STOVE, "thing_def": "TableButcher"}], [{"id": 999, "thing_def": "FueledStove"}]],
)
def test_bill_outside_a_meal_table_read_is_skipped(tables: list[dict[str, Any]]) -> None:
    assert _propose(BillTargetRule(), _state(tables=tables)) == []


@pytest.mark.parametrize(
    "derived",
    [
        {"food_band": FoodBand.LOW},
        {"food_band": FoodBand.CRITICAL},
        {"starving_colonists": 1},
        {"hostile_presence": True},
        {"under_attack": True},
    ],
)
def test_yields_under_food_pressure_and_hostiles(derived: dict[str, Any]) -> None:
    assert _propose(BillTargetRule(), _state(**derived)) == []


def test_no_bill_read_or_no_colonists_is_skipped() -> None:
    state = _state()
    state.raw_strategic = {"/api/v1/map/work-tables": [dict(TABLE)]}
    assert _propose(BillTargetRule(), state) == []
    empty = _state()
    empty.pawns = []
    empty.derived = DerivedMetrics(living_colonists=0, food_band=FoodBand.STABLE, accessible_food_stacks=5, food_days=6)
    assert _propose(BillTargetRule(), empty) == []


def test_contested_by_stronger_bill_intent_on_the_same_table() -> None:
    other = intent(
        source="planner:needle",
        priority=Priority.P8_STRATEGIC,
        kind="bill_add",
        semantic="bill_add",
        args={"body": {"recipe_def_name": "CookMealSimple"}, "query": {"building_id": STOVE}},
        created_game_tick=1,
    )
    assert _propose(BillTargetRule(), _state(), [other]) == []


def _verified(rule: BillTargetRule, item: ActionIntent) -> None:
    assert rule.note(item, ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT) == "verified"


def test_ours_is_retargeted_only_after_population_settles_and_interval() -> None:
    rule = BillTargetRule()
    tick = 100_000
    _verified(rule, _propose(rule, _state(tick=tick))[0])
    mine = [{**ROW, "repeat_mode": "TargetCount", "target_count": 12}]
    tick += BILLS_EVAL_TICKS
    assert _propose(rule, _state(mine, tick=tick)) == []
    tick += BILLS_EVAL_TICKS
    assert _propose(rule, _state(mine, tick=tick, living=4)) == []  # population changed this evaluation
    tick += BILLS_EVAL_TICKS
    assert tick - 100_000 >= BILL_MIN_WRITE_INTERVAL_TICKS
    items = _propose(rule, _state(mine, tick=tick, living=4))
    assert [i.args["body"] for i in items] == [{"repeat_mode": "TargetCount", "target_count": 16}]


def test_manual_change_after_our_write_leases_the_bill() -> None:
    rule = BillTargetRule()
    tick = 100_000
    _verified(rule, _propose(rule, _state(tick=tick))[0])
    for touched in ({**ROW, "repeat_mode": "TargetCount", "target_count": 30}, {**ROW, "repeat_mode": "Forever"}):
        again = BillTargetRule()
        _verified(again, _propose(again, _state(tick=tick))[0])
        later = tick
        for _ in range(8):
            later += BILLS_EVAL_TICKS * 4
            assert _propose(again, _state([touched], tick=later)) == []
        assert [e.event for e in again.drain_events()] == ["STEWARD_MANUAL_TOUCH"]
        assert again.guard.telemetry.manual_touch == 1


def test_two_unverified_attempts_make_the_bill_stuck() -> None:
    rule = BillTargetRule()
    tick = 100_000
    first = _propose(rule, _state(tick=tick))[0]
    assert rule.note(first, ActionResult.SUCCESS, MutationOutcome.NO_EFFECT) == "no_effect"
    tick += BILL_MIN_WRITE_INTERVAL_TICKS
    second = _propose(rule, _state(tick=tick))
    assert len(second) == 1 and second[0].idempotency_key.endswith(":n1")
    rule.note(second[0], ActionResult.SUCCESS, MutationOutcome.SUBMITTED_UNVERIFIED)
    for _ in range(10):
        tick += BILL_MIN_WRITE_INTERVAL_TICKS
        assert _propose(rule, _state(tick=tick)) == []
    assert [e.event for e in rule.drain_events()] == ["STEWARD_STUCK"]


def test_write_budget_and_oscillation_bound_retargets() -> None:
    rule = BillTargetRule()
    tick = 100_000
    living = 3
    writes = 0
    for step in range(40):
        tick += BILL_MIN_WRITE_INTERVAL_TICKS
        living = 3 + (step // 2) % 2 * 2  # alternates 3,3,5,5,3,3,...
        current = rule.written.get((STOVE, 0))
        row = {**ROW, "repeat_mode": "TargetCount", "target_count": current} if current else dict(ROW)
        for item in _propose(rule, _state([row], tick=tick, living=living)):
            _verified(rule, item)
            writes += 1
    assert writes <= BILL_MAX_WRITES_PER_RUN
    assert rule.guard.telemetry.skips["oscillation_suppressed"] > 0


def test_rule_breaker_trips_after_three_failures() -> None:
    rule = BillTargetRule()
    item = _propose(rule, _state())[0]
    for _ in range(3):
        rule.guard.record(ActionResult.REJECTED, MutationOutcome.GAME_REJECTED)
    assert rule.guard.tripped
    assert _propose(rule, _state(tick=10**7)) == []
    assert item.kind == "bill_update"


# --- executor path with the live row shapes -------------------------------------------------


class PostTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.sent: list[tuple[str, str, object, object]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.sent.append((method, route, kwargs.get("query"), kwargs.get("json_body")))
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=None, errors=[], warnings=[]),
            is_mutation=True,
        )


@pytest.mark.asyncio
async def test_steward_bill_update_is_verified_through_the_executor(tmp_path: Path) -> None:
    before = _state()
    after = _state([{**ROW, "repeat_mode": "TargetCount", "target_count": 12}])
    reads = [before, after]

    async def readback(_item: ActionIntent) -> ColonyState | None:
        return reads.pop(0) if reads else after

    async def observe() -> ColonyState:
        return before

    transport = PostTransport()
    executor = ActionExecutor(
        transport,
        Ledger(tmp_path / "s.sqlite3"),
        IntentArbiter(),
        Verifier(),
        observe,
        ExecutorContext(run_id="r"),
        readback=readback,
    )
    executor.readback_retry_delay_s = 0
    rule = BillTargetRule()
    item = _propose(rule, before)[0]
    result = await executor.execute(item)
    assert result == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.VERIFIED_EFFECT
    assert transport.sent == [
        (
            "PUT",
            "/api/v1/buildings/bill/update",
            {"building_id": STOVE, "bill_id": 0},
            {"repeat_mode": "TargetCount", "target_count": 12},
        ),
    ]
    assert rule.note(item, result, executor.last_outcome) == "verified"
    assert rule.written == {(STOVE, 0): 12}
