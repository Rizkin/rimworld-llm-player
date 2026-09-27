"""RP2-020 / ADR-007: HTTP 2xx is never a verified effect without a state readback delta."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import _MUTATIONS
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
from rimplayer.mutation_outcome import (
    READBACK_SPECS,
    MutationOutcome,
    classify_outcome,
    readback_spec,
)
from rimplayer.state import ColonyState
from rimplayer.transport import Transport, classify_response
from rimplayer.verification import Verifier

OK = TransportResult(
    category=TransportCategory.TRANSPORT_SUCCESS,
    method="POST",
    route="/x",
    http_status=200,
    envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
    is_mutation=True,
)


def _transport(category: TransportCategory, **extra: object) -> TransportResult:
    return TransportResult(category=category, method="POST", route="/x", is_mutation=True, **extra)  # type: ignore[arg-type]


class ScriptedTransport(Transport):
    def __init__(self, response: TransportResult, on_post: object = None) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.response = response
        self.on_post = on_post
        self.posts: list[str] = []

    async def request(self, method: str, route: str, **kwargs: object) -> TransportResult:  # type: ignore[override]
        self.posts.append(route)
        if callable(self.on_post):
            self.on_post()
        return self.response.model_copy(update={"method": method, "route": route})


def _draft(drafted: bool = True, tick: int = 10) -> ActionIntent:
    return intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 7, "is_drafted": drafted}},
        created_game_tick=tick,
        target_pawn_ids=[7],
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"draft:{tick}:{drafted}",
    )


def _research(tick: int = 10) -> ActionIntent:
    return intent(
        source="production",
        priority=Priority.P7_MAINTENANCE,
        kind="set_research",
        semantic="set_research",
        args={"query": {"name": "RecurveBow"}},
        created_game_tick=tick,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"research:{tick}",
    )


def _executor(
    tmp_path: Path, transport: Transport, state: ColonyState
) -> tuple[ActionExecutor, Ledger]:
    ledger = Ledger(tmp_path / "outcome.sqlite3")

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(
        transport, ledger, IntentArbiter(), Verifier(), observe, ExecutorContext(run_id="r1")
    )
    return executor, ledger


def _outcome_rows(tmp_path: Path) -> list[tuple[str, str]]:
    conn = sqlite3.connect(tmp_path / "outcome.sqlite3")
    try:
        return conn.execute("SELECT result, outcome_class FROM actions WHERE run_id='r1'").fetchall()
    finally:
        conn.close()


def test_every_allowlisted_semantic_declares_readback_and_timeout() -> None:
    semantics = {s for mutation in _MUTATIONS.values() for s in mutation.semantics}
    missing = semantics - set(READBACK_SPECS)
    assert not missing, f"mutation semantics without ReadbackSpec: {sorted(missing)}"
    for semantic in semantics:
        spec = readback_spec(semantic)
        assert spec.timeout_ticks > 0
        assert spec.source


def test_http_2xx_without_readback_is_never_verified() -> None:
    for category in (TransportCategory.TRANSPORT_SUCCESS, TransportCategory.PARTIAL_ACCEPTANCE):
        for result in (ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING):
            for immediate in (True, False):
                outcome = classify_outcome(
                    result=result,
                    transport=_transport(category, http_status=200),
                    effect_before=None,
                    effect_after=None,
                    immediate=immediate,
                )
                assert outcome == MutationOutcome.SUBMITTED_UNVERIFIED


def test_readback_delta_is_verified_effect() -> None:
    assert (
        classify_outcome(result=ActionResult.SUCCESS, transport=OK, effect_before=False, effect_after=True)
        == MutationOutcome.VERIFIED_EFFECT
    )


def test_immediate_2xx_with_absent_readback_is_no_effect() -> None:
    assert (
        classify_outcome(
            result=ActionResult.SUCCESS,
            transport=OK,
            effect_before=False,
            effect_after=False,
            immediate=True,
        )
        == MutationOutcome.NO_EFFECT
    )
    assert (
        classify_outcome(
            result=ActionResult.ACCEPTED_PENDING,
            transport=OK,
            effect_before=False,
            effect_after=False,
            immediate=False,
        )
        == MutationOutcome.SUBMITTED_UNVERIFIED
    )


def test_effect_present_before_submit_is_unchanged() -> None:
    assert (
        classify_outcome(result=ActionResult.SUCCESS, transport=OK, effect_before=True, effect_after=True)
        == MutationOutcome.UNCHANGED
    )
    assert (
        classify_outcome(result=ActionResult.ALREADY_SATISFIED, transport=None)
        == MutationOutcome.UNCHANGED
    )


@pytest.mark.parametrize(
    "result",
    [
        ActionResult.CAPABILITY_MISSING,
        ActionResult.DEFERRED_PAUSED_UNKNOWN,
        ActionResult.REJECTED,
        ActionResult.DEFERRED,
        ActionResult.CIRCUIT_OPEN,
    ],
)
def test_not_sent_is_rejected_precondition(result: ActionResult) -> None:
    assert classify_outcome(result=result, transport=None) == MutationOutcome.REJECTED_PRECONDITION


def test_api_failure_is_game_rejected() -> None:
    api_fail = _transport(TransportCategory.API_FAILURE, http_status=200, error_message="bad target")
    assert classify_outcome(result=ActionResult.REJECTED, transport=api_fail) == MutationOutcome.GAME_REJECTED
    local = _transport(TransportCategory.API_FAILURE, request_delivered=False)
    assert classify_outcome(result=ActionResult.REJECTED, transport=local) == MutationOutcome.REJECTED_PRECONDITION


def test_network_failure_split_by_delivery() -> None:
    undelivered = _transport(TransportCategory.NETWORK_FAILURE, request_delivered=False)
    unknown = _transport(TransportCategory.NETWORK_FAILURE, error_message="timed out")
    assert (
        classify_outcome(result=ActionResult.UNKNOWN_RESULT, transport=undelivered)
        == MutationOutcome.TRANSPORT_FAILURE
    )
    assert (
        classify_outcome(result=ActionResult.UNKNOWN_RESULT, transport=unknown)
        == MutationOutcome.AMBIGUOUS_TIMEOUT
    )
    assert (
        classify_outcome(
            result=ActionResult.SUCCESS, transport=unknown, effect_before=False, effect_after=True
        )
        == MutationOutcome.VERIFIED_EFFECT
    )


def test_unparseable_response_is_submitted_unverified() -> None:
    for category in (TransportCategory.UNPARSEABLE_RESPONSE, TransportCategory.UNKNOWN_RESULT):
        outcome = classify_outcome(
            result=ActionResult.UNKNOWN_RESULT, transport=_transport(category, http_status=500)
        )
        assert outcome == MutationOutcome.SUBMITTED_UNVERIFIED


@pytest.mark.asyncio
async def test_connect_error_marks_request_undelivered() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def read_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    for handler, delivered in ((refuse, False), (read_timeout, None)):
        client = httpx.AsyncClient(
            base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(handler)
        )
        transport = Transport("http://127.0.0.1:8765", client=client)
        result = await transport.request("POST", "/api/v1/game/speed", query={"speed": 1})
        assert result.category == TransportCategory.NETWORK_FAILURE
        assert result.request_delivered is delivered
        await client.aclose()


def test_classify_response_default_delivery_unknown() -> None:
    result = classify_response(
        method="POST", route="/x", http_status=None, raw_text=None, network_error="boom", is_mutation=True
    )
    assert result.request_delivered is None


def test_draft_flag_missing_is_no_readback() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(_draft(), ColonyState(pawns=[{"id": 7}])) is None
    assert verifier.effect_observed(_draft(), ColonyState(pawns=[{"id": 7, "is_drafted": True}])) is True


def test_speed_readback_uses_is_paused_only() -> None:
    verifier = Verifier()
    pause = intent(
        source="lifecycle",
        priority=Priority.P0_LIFECYCLE,
        kind="set_speed",
        semantic="set_speed",
        args={"query": {"speed": 0}},
        created_game_tick=1,
        action_class=ActionClass.IMMEDIATE,
    )
    resume = pause.model_copy(update={"args": {"query": {"speed": 3}}})
    assert verifier.effect_observed(pause, ColonyState(paused=True)) is True
    assert verifier.effect_observed(resume, ColonyState(paused=True)) is False
    assert verifier.effect_observed(resume, ColonyState(paused=False)) is True
    assert verifier.effect_observed(_research(), ColonyState()) is None


@pytest.mark.asyncio
async def test_executor_2xx_success_without_readback_persists_submitted_unverified(
    tmp_path: Path,
) -> None:
    transport = ScriptedTransport(OK)
    executor, ledger = _executor(tmp_path, transport, ColonyState(game_tick=10))
    result = await executor.execute(_research())
    assert result == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.SUBMITTED_UNVERIFIED
    ledger.close()
    assert _outcome_rows(tmp_path) == [("SUCCESS", "SUBMITTED_UNVERIFIED")]
    await transport.aclose()


@pytest.mark.asyncio
async def test_executor_2xx_with_draft_delta_persists_verified(tmp_path: Path) -> None:
    state = ColonyState(game_tick=10, pawns=[{"id": 7, "is_drafted": False}])

    def apply() -> None:
        state.pawns[0]["is_drafted"] = True

    transport = ScriptedTransport(OK, on_post=apply)
    executor, ledger = _executor(tmp_path, transport, state)
    assert await executor.execute(_draft()) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.VERIFIED_EFFECT
    ledger.close()
    assert _outcome_rows(tmp_path) == [("SUCCESS", "VERIFIED_EFFECT")]
    await transport.aclose()


@pytest.mark.asyncio
async def test_executor_2xx_immediate_no_change_is_no_effect_but_flow_unchanged(
    tmp_path: Path,
) -> None:
    state = ColonyState(game_tick=10, pawns=[{"id": 7, "is_drafted": False}])
    transport = ScriptedTransport(OK)
    executor, ledger = _executor(tmp_path, transport, state)
    assert await executor.execute(_draft()) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.NO_EFFECT
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_executor_api_failure_and_timeout_labels(tmp_path: Path) -> None:
    api_fail = _transport(TransportCategory.API_FAILURE, http_status=200, error_message="bad target")
    transport = ScriptedTransport(api_fail)
    executor, ledger = _executor(tmp_path, transport, ColonyState(game_tick=10))
    assert await executor.execute(_research(10)) == ActionResult.REJECTED
    assert executor.last_outcome == MutationOutcome.GAME_REJECTED
    # Control flow still reports the kind-list shortcut as SUCCESS; the truth label does not.
    transport.response = _transport(TransportCategory.NETWORK_FAILURE, error_message="timed out")
    assert await executor.execute(_research(11)) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.AMBIGUOUS_TIMEOUT
    transport.response = _transport(TransportCategory.NETWORK_FAILURE, request_delivered=False)
    assert await executor.execute(_research(12)) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.TRANSPORT_FAILURE
    ledger.close()
    assert sorted(outcome for _result, outcome in _outcome_rows(tmp_path)) == [
        "AMBIGUOUS_TIMEOUT",
        "GAME_REJECTED",
        "TRANSPORT_FAILURE",
    ]
    await transport.aclose()


@pytest.mark.asyncio
async def test_executor_capability_missing_is_rejected_precondition(tmp_path: Path) -> None:
    transport = ScriptedTransport(OK)
    executor, ledger = _executor(tmp_path, transport, ColonyState(game_tick=10))
    executor.context.missing_capabilities.add("set_research")
    assert await executor.execute(_research()) == ActionResult.CAPABILITY_MISSING
    assert executor.last_outcome == MutationOutcome.REJECTED_PRECONDITION
    assert transport.posts == []
    ledger.close()
    await transport.aclose()


def test_ledger_migrates_legacy_actions_table(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE actions (
            intent_id TEXT PRIMARY KEY, run_id TEXT, timeline_id TEXT, game_tick INTEGER,
            map_id INTEGER, world_seed TEXT, starting_tile TEXT, source TEXT, kind TEXT,
            semantic TEXT, priority INTEGER, args_json TEXT, result TEXT, category TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO actions(intent_id, run_id, result, created_at) VALUES ('old', 'r0', 'SUCCESS', 'x')"
    )
    conn.commit()
    conn.close()

    ledger = Ledger(path)
    ledger.record_action(
        intent_id="new",
        run_id="r0",
        timeline_id=None,
        game_tick=1,
        map_id=None,
        world_seed=None,
        starting_tile=None,
        source="t",
        kind="set_research",
        semantic="set_research",
        priority=7,
        args={},
        result="SUCCESS",
        outcome_class="SUBMITTED_UNVERIFIED",
    )
    ledger.close()
    rows = dict(
        sqlite3.connect(path).execute("SELECT intent_id, outcome_class FROM actions").fetchall()
    )
    assert rows == {"old": None, "new": "SUBMITTED_UNVERIFIED"}
