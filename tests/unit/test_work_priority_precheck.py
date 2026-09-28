"""SS-FIX-01: set_work_priority writes that cannot change the game are not posted."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    ActionClass,
    ActionResult,
    ApiEnvelope,
    Priority,
    TransportCategory,
    TransportResult,
)
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.work_policy import (
    WorkPriorityMode,
    infer_work_priority_mode,
    pawn_work_priority_map,
    work_priority_already_effective,
    work_priority_readback,
)

OK = TransportResult(
    category=TransportCategory.TRANSPORT_SUCCESS,
    method="POST",
    route="/x",
    http_status=200,
    envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
    is_mutation=True,
)

SIMPLE = WorkPriorityMode.SIMPLE_EQUIVALENT
MANUAL = WorkPriorityMode.MANUAL_OBSERVED


def _pawn(pawn_id: int, rows: dict[str, int] | None, *, skills: bool = True) -> dict[str, Any]:
    pawn: dict[str, Any] = {"id": pawn_id, "name": f"p{pawn_id}"}
    if skills:
        pawn["skills"] = {"Shooting": 5}
    if rows is not None:
        pawn["work_info"] = {
            "work_priorities": [
                {"work_type": name, "priority": value, "is_totally_disabled": False}
                for name, value in rows.items()
            ]
        }
    return pawn


def _write(pawn_id: int, work: str, priority: int, tick: int = 10) -> ActionIntent:
    return intent(
        source="reflexes",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": pawn_id, "work": work, "priority": priority}},
        created_game_tick=tick,
        target_pawn_ids=[pawn_id],
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"wp:{pawn_id}:{work}:{priority}:{tick}",
        claim_ownership=False,
    )


class ScriptedTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.posts: list[dict[str, Any]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.posts.append({"method": method, "route": route, "body": kwargs.get("json_body")})
        return OK.model_copy(update={"method": method, "route": route})


def _executor(tmp_path: Path, state: ColonyState) -> tuple[ActionExecutor, ScriptedTransport]:
    transport = ScriptedTransport()

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(
        transport,
        Ledger(tmp_path / "precheck.sqlite3"),
        IntentArbiter(),
        Verifier(),
        observe,
        ExecutorContext(run_id="r1"),
    )
    return executor, transport


def _rows(tmp_path: Path) -> list[tuple[str, str, str | None]]:
    conn = sqlite3.connect(tmp_path / "precheck.sqlite3")
    try:
        return conn.execute(
            "SELECT result, outcome_class, category FROM actions WHERE run_id='r1'"
        ).fetchall()
    finally:
        conn.close()


def test_readback_absent_row_is_zero_and_missing_list_is_unknown() -> None:
    pawn = _pawn(1, {"Hunting": 3, "Cooking": 1})
    assert work_priority_readback(pawn, "Hunting") == 3
    assert work_priority_readback(pawn, "cooking") == 1
    assert work_priority_readback(pawn, "Growing") == 0
    assert work_priority_readback(_pawn(2, None), "Hunting") is None
    assert work_priority_readback(None, "Hunting") is None


def test_readback_accepts_v1_colonist_work_info_shape() -> None:
    pawn = {
        "id": 3,
        "colonist_work_info": {
            "skills": [{"name": "Shooting", "level": 4}],
            "work_priorities": [{"work_type": "Mining", "priority": 4}],
        },
    }
    assert pawn_work_priority_map(pawn) == {"mining": 4}
    assert infer_work_priority_mode([pawn]) == MANUAL


def test_mode_is_manual_only_when_a_colonist_row_reads_other_than_three() -> None:
    assert infer_work_priority_mode([_pawn(1, {"Hunting": 3, "Cooking": 3})]) == SIMPLE
    assert infer_work_priority_mode([_pawn(1, {"Hunting": 3}), _pawn(2, {"Mining": 4})]) == MANUAL
    # Colonist routes only list Pawn.IsColonist (humanlike) pawns; no skills readback needed.
    assert infer_work_priority_mode([_pawn(1, {"Hunting": 1}, skills=False)]) == MANUAL
    anonymous = _pawn(1, {"Hunting": 1})
    del anonymous["id"]
    assert infer_work_priority_mode([anonymous]) == SIMPLE
    assert infer_work_priority_mode([_pawn(1, None)]) == SIMPLE
    assert infer_work_priority_mode([]) == SIMPLE


@pytest.mark.parametrize(
    ("current", "requested", "mode", "inert"),
    [
        (None, 1, SIMPLE, False),
        (None, 0, MANUAL, False),
        (0, 0, SIMPLE, True),
        (0, 0, MANUAL, True),
        (3, 0, SIMPLE, False),
        (0, 1, SIMPLE, False),
        (0, 3, MANUAL, False),
        (3, 1, SIMPLE, True),
        (3, 4, SIMPLE, True),
        (3, 3, SIMPLE, True),
        (3, 1, MANUAL, False),
        (1, 2, MANUAL, False),
        (1, 1, MANUAL, True),
        (4, 4, MANUAL, True),
    ],
)
def test_inert_rule_table(
    current: int | None, requested: int, mode: WorkPriorityMode, inert: bool
) -> None:
    assert work_priority_already_effective(current, requested, mode) is inert


def test_verifier_reason_codes() -> None:
    verifier = Verifier()
    simple = ColonyState(pawns=[_pawn(1, {"Hunting": 3})])
    manual = ColonyState(pawns=[_pawn(1, {"Hunting": 3, "Cooking": 1})])
    assert verifier.precheck_reason(_write(1, "Hunting", 1), simple) == "WORK_PRIORITY_INERT_SIMPLE_MODE"
    assert verifier.precheck_reason(_write(1, "Hunting", 3), simple) == "WORK_PRIORITY_INERT_SAME_VALUE"
    assert verifier.precheck_reason(_write(1, "Growing", 0), simple) == "WORK_PRIORITY_INERT_SAME_VALUE"
    assert verifier.precheck_reason(_write(1, "Hunting", 1), manual) is None
    assert verifier.precheck_reason(_write(1, "Cooking", 1), manual) == "WORK_PRIORITY_INERT_SAME_VALUE"
    assert verifier.precheck_reason(_write(9, "Hunting", 1), simple) is None


@pytest.mark.asyncio
async def test_simple_mode_rank_onto_enabled_row_is_not_posted(tmp_path: Path) -> None:
    state = ColonyState(pawns=[_pawn(1, {"Hunting": 3, "Cooking": 3})])
    executor, transport = _executor(tmp_path, state)
    assert await executor.execute(_write(1, "Hunting", 1)) == ActionResult.ALREADY_SATISFIED
    assert transport.posts == []
    assert _rows(tmp_path) == [("ALREADY_SATISFIED", "UNCHANGED", "WORK_PRIORITY_INERT_SIMPLE_MODE")]
    assert executor.last_category == "WORK_PRIORITY_INERT_SIMPLE_MODE"


@pytest.mark.asyncio
async def test_simple_mode_enable_of_absent_row_is_posted(tmp_path: Path) -> None:
    state = ColonyState(pawns=[_pawn(1, {"Hunting": 3})])
    executor, transport = _executor(tmp_path, state)
    await executor.execute(_write(1, "Growing", 1))
    assert len(transport.posts) == 1
    assert transport.posts[0]["body"] == {"id": 1, "work": "Growing", "priority": 1}


@pytest.mark.asyncio
async def test_disable_of_enabled_row_is_posted_and_of_absent_row_skipped(tmp_path: Path) -> None:
    state = ColonyState(pawns=[_pawn(1, {"Hunting": 3})])
    executor, transport = _executor(tmp_path, state)
    await executor.execute(_write(1, "Hunting", 0, tick=10))
    assert len(transport.posts) == 1
    assert await executor.execute(_write(1, "Growing", 0, tick=11)) == ActionResult.ALREADY_SATISFIED
    assert len(transport.posts) == 1


@pytest.mark.asyncio
async def test_manual_mode_rank_change_is_posted_and_same_value_skipped(tmp_path: Path) -> None:
    state = ColonyState(pawns=[_pawn(1, {"Hunting": 3, "Cooking": 2}), _pawn(2, {"Mining": 4})])
    executor, transport = _executor(tmp_path, state)
    await executor.execute(_write(1, "Hunting", 1, tick=10))
    assert len(transport.posts) == 1
    assert await executor.execute(_write(1, "Cooking", 2, tick=11)) == ActionResult.ALREADY_SATISFIED
    assert len(transport.posts) == 1
    assert _rows(tmp_path)[-1] == ("ALREADY_SATISFIED", "UNCHANGED", "WORK_PRIORITY_INERT_SAME_VALUE")


@pytest.mark.asyncio
async def test_unknown_work_list_is_posted(tmp_path: Path) -> None:
    state = ColonyState(pawns=[_pawn(1, None)])
    executor, transport = _executor(tmp_path, state)
    await executor.execute(_write(1, "Hunting", 1))
    assert len(transport.posts) == 1
