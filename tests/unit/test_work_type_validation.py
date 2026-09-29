"""SS-FIX-03: set_work_priority accepts only WorkTypeDef defNames and priority 0..4."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    WORK_TYPE_DEF_NAMES,
    ActionClass,
    ActionResult,
    ApiEnvelope,
    Priority,
    TransportCategory,
    TransportResult,
    WorkPriorityRequest,
)
from rimplayer.planner.needle import _tool_schema
from rimplayer.planner.semantic_registry import get_tool, to_tool_definition
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.work_policy import DAY0_PRIORITIES, SAFE_FLOOR

ROUTE = "/api/v1/colonist/work-priority"


def test_static_set_is_the_22_verified_xml_defnames() -> None:
    assert len(WORK_TYPE_DEF_NAMES) == 22
    assert {"Hunting", "Cooking", "Growing", "Hauling", "Firefighter", "DarkStudy", "Childcare"} <= (
        WORK_TYPE_DEF_NAMES
    )


@pytest.mark.parametrize("work", sorted(WORK_TYPE_DEF_NAMES))
def test_every_defname_accepted(work: str) -> None:
    assert WorkPriorityRequest(id=1, work=work, priority=1).work == work


@pytest.mark.parametrize("priority", [0, 1, 2, 3, 4])
def test_priority_range_accepted(priority: int) -> None:
    assert WorkPriorityRequest(id=1, work="Hunting", priority=priority).priority == priority


@pytest.mark.parametrize(
    ("work", "priority"),
    [
        ("full_work", 1),
        ("low_value_work", 1),
        ("Hold medicine reserve", 1),
        ("food", 1),
        ("hunting", 1),
        ("Hunting", 5),
        ("Hunting", -1),
    ],
)
def test_invalid_rejected_by_authorize(work: str, priority: int) -> None:
    with pytest.raises(ValidationError):
        WorkPriorityRequest(id=1, work=work, priority=priority)
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            ROUTE,
            semantic="set_work_priority",
            body={"id": 1, "work": work, "priority": priority},
        )


def test_rejection_message_is_clear() -> None:
    with pytest.raises(AuthorizationError, match="is not a WorkTypeDef defName"):
        authorize(
            "POST", ROUTE, semantic="set_work_priority", body={"id": 1, "work": "full_work", "priority": 1}
        )


def test_deterministic_policy_names_are_valid() -> None:
    assert set(DAY0_PRIORITIES) <= WORK_TYPE_DEF_NAMES
    assert set(SAFE_FLOOR) <= WORK_TYPE_DEF_NAMES


@pytest.mark.parametrize(
    ("tool", "param"),
    [("rebalance_work", "emphasis"), ("assign_backup_role", "role"), ("set_labour_emphasis", "work")],
)
def test_needle_schema_enumerates_work_types(tool: str, param: str) -> None:
    spec = get_tool(tool)
    assert spec is not None
    schema = _tool_schema(to_tool_definition(spec))
    prop = schema["parameters"]["properties"][param]
    assert prop["type"] == "string"
    # ADR-V2_1-HIERARCHY-THAW-04: every WorkTypeDef except Firefighter (reserved for the fire reflex).
    assert set(prop["enum"]) == WORK_TYPE_DEF_NAMES - {"Firefighter"}
    assert "full_work" not in prop["enum"]


OK = TransportResult(
    category=TransportCategory.TRANSPORT_SUCCESS,
    method="POST",
    route=ROUTE,
    http_status=200,
    envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
    is_mutation=True,
)


class CountingTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.posts = 0

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.posts += 1
        return OK


def _write(work: str, priority: int) -> ActionIntent:
    return intent(
        source="needle",
        priority=Priority.P8_STRATEGIC,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": work, "priority": priority}},
        created_game_tick=10,
        target_pawn_ids=[1],
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"needle:{work}:{priority}",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("work", "priority"), [("full_work", 2), ("full_work", 0), ("Hunting", 7)])
async def test_executor_rejects_locally_without_breaker(tmp_path: Path, work: str, priority: int) -> None:
    state = ColonyState(
        pawns=[
            {
                "id": 1,
                "skills": {"Shooting": 2},
                "work_info": {"work_priorities": [{"work_type": "Hunting", "priority": 3}]},
            }
        ]
    )
    transport = CountingTransport()
    arbiter = IntentArbiter()

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(
        transport, Ledger(tmp_path / "v.sqlite3"), arbiter, Verifier(), observe, ExecutorContext(run_id="r1")
    )
    assert await executor.execute(_write(work, priority)) == ActionResult.REJECTED
    assert transport.posts == 0
    assert not any(arbiter._breakers.values())
    conn = sqlite3.connect(tmp_path / "v.sqlite3")
    try:
        row = conn.execute("SELECT result, outcome_class, category FROM actions WHERE run_id='r1'").fetchone()
    finally:
        conn.close()
    assert row == ("REJECTED", "REJECTED_PRECONDITION", "AUTHORIZATION_REJECTED")
