"""ADR-V2_1-DIALOGS-THAW-01: scoped close of Dialog_NodeTreeWithFactionInfo only."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import (
    FACTION_INFO_DIALOG_CLOSE_SOURCES,
    AuthorizationError,
    authorize,
    mutation_for_semantic,
)
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    FACTION_INFO_DIALOG_TYPE,
    ActionClass,
    ActionResult,
    ApiEnvelope,
    FactionInfoDialogCloseRequest,
    Priority,
    TransportCategory,
    TransportResult,
)
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier

ROUTE = "/api/v1/ui/window/close"
SEMANTIC = "close_faction_info_dialog"
BODY = {"window_types": [FACTION_INFO_DIALOG_TYPE], "force_pause_only": True}
SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"


def _auth(body: object, *, source: str | None = "dialog_qualification", semantic: str = SEMANTIC) -> object:
    return authorize("POST", ROUTE, semantic=semantic, body=body, source=source)  # type: ignore[arg-type]


def test_exact_type_accepted_for_permitted_sources() -> None:
    for source in sorted(FACTION_INFO_DIALOG_CLOSE_SOURCES):
        allowed, body, query = authorize("POST", ROUTE, semantic=SEMANTIC, body=BODY, source=source)
        assert allowed.route == ROUTE
        assert body == BODY
        assert query is None
    assert FACTION_INFO_DIALOG_CLOSE_SOURCES == frozenset({"lifecycle", "dialog_qualification"})
    mutation = mutation_for_semantic(SEMANTIC)
    assert mutation is not None and mutation.route == ROUTE and mutation.method == "POST"


@pytest.mark.parametrize(
    "window_types",
    [
        ["Dialog_NodeTree"],
        ["Dialog_MessageBox"],
        ["Dialog_NamePlayerFactionAndSettlement"],
        ["EditWindow_Log"],
        ["dialog_nodetreewithfactioninfo"],
        ["NodeTreeWithFactionInfo"],
        ["Dialog"],
        [FACTION_INFO_DIALOG_TYPE, "Dialog_MessageBox"],
        [FACTION_INFO_DIALOG_TYPE, FACTION_INFO_DIALOG_TYPE],
        [],
    ],
)
def test_other_window_types_rejected(window_types: list[str]) -> None:
    with pytest.raises(AuthorizationError):
        _auth({"window_types": window_types, "force_pause_only": True})


def test_missing_types_and_non_force_pause_rejected() -> None:
    with pytest.raises(AuthorizationError):
        _auth({"force_pause_only": True})
    with pytest.raises(AuthorizationError):
        _auth({})
    with pytest.raises(AuthorizationError):
        _auth({"window_types": [FACTION_INFO_DIALOG_TYPE], "force_pause_only": False})


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        FactionInfoDialogCloseRequest.model_validate({**BODY, "option": "Accept"})
    for extra in ({"option": "Accept"}, {"choice_index": 0}, {"window_id": 3}, {"name": "x"}):
        with pytest.raises(AuthorizationError):
            _auth({**BODY, **extra})
    with pytest.raises(AuthorizationError):
        authorize("POST", ROUTE, semantic=SEMANTIC, body=BODY, query={"x": 1}, source="lifecycle")


@pytest.mark.parametrize(
    "source",
    [
        None,
        "",
        "needle",
        "cloud",
        "council",
        "commander",
        "grand_strategy",
        "reflex",
        "blocking_dialog",
        "dialogs",
        "planner",
        "qualification",
        "LIFECYCLE",
    ],
)
def test_non_lifecycle_sources_rejected(source: str | None) -> None:
    with pytest.raises(AuthorizationError, match="may not emit"):
        _auth(BODY, source=source)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"force_pause_only": True},
        {"window_types": [], "force_pause_only": True},
        {"window_types": [FACTION_INFO_DIALOG_TYPE], "force_pause_only": True},
        {"window_types": ["NodeTree"], "force_pause_only": False},
        {"window_types": ["Dialog_MessageBox", "dialog"], "force_pause_only": True},
    ],
)
def test_generic_close_window_cannot_reach_faction_dialog(body: dict[str, object]) -> None:
    with pytest.raises(AuthorizationError):
        authorize("POST", ROUTE, semantic="close_window", body=body, source="lifecycle")


@pytest.mark.parametrize(
    "types",
    [
        ["Dialog_NamePlayerFactionAndSettlement"],
        ["Dialog_NamePlayerSettlement"],
        ["EditWindow_Log"],
        ["Dialog_MessageBox"],
    ],
)
def test_generic_close_window_naming_and_log_bodies_still_allowed(types: list[str]) -> None:
    for source in ("lifecycle", "blocking_dialog", "dialogs", None):
        _allowed, body, _query = authorize(
            "POST",
            ROUTE,
            semantic="close_window",
            body={"window_types": types, "force_pause_only": True},
            source=source,
        )
        assert body == {"window_types": types, "force_pause_only": True}


def test_not_exposed_to_needle_or_cloud_tool_surface() -> None:
    from rimplayer.planner.semantic_registry import all_tool_names, presented_eligible_names
    from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS, SEMANTIC_TOOLS

    surfaces = [
        all_tool_names(),
        presented_eligible_names(),
        [tool.name for tool in SEMANTIC_TOOLS],
        [tool.name for tool in NEEDLE_CATALOGUE_TOOLS],
    ]
    for names in surfaces:
        assert SEMANTIC not in names
        assert not any("faction_info" in name or "nodetree" in name.lower() for name in names)


def test_semantic_only_referenced_by_executor_contract_modules() -> None:
    allowed = {"authorization.py", "mutation_outcome.py", "verification.py"}
    hits = {
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if SEMANTIC in path.read_text(encoding="utf-8", errors="replace")
    }
    assert hits == allowed, f"unexpected emitters/readers of {SEMANTIC}: {sorted(hits - allowed)}"


class _ScriptedTransport(Transport):
    def __init__(self, on_post: object = None) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.on_post = on_post
        self.posts: list[tuple[str, object]] = []

    async def request(self, method: str, route: str, **kwargs: object) -> TransportResult:  # type: ignore[override]
        self.posts.append((route, kwargs.get("json_body")))
        if callable(self.on_post):
            self.on_post()
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(
                success=True,
                data={"closed_count": 1, "closed_windows": [FACTION_INFO_DIALOG_TYPE]},
                errors=[],
                warnings=[],
            ),
            is_mutation=True,
        )


def _state(*, dialog_open: bool) -> ColonyState:
    windows = [{"window_type": "EditWindow_Log", "force_pause": False}]
    if dialog_open:
        windows.append({"window_type": FACTION_INFO_DIALOG_TYPE, "force_pause": True})
    return ColonyState(
        game_tick=406999,
        paused=True,
        speed=0,
        windows=windows,
        raw_fast={"/api/v1/ui/windows": list(windows)},
    )


def _close_intent(source: str = "dialog_qualification") -> ActionIntent:
    return intent(
        source=source,
        priority=Priority.P0_LIFECYCLE,
        kind=SEMANTIC,
        semantic=SEMANTIC,
        args={"body": dict(BODY)},
        created_game_tick=406999,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="dialog-thaw-probe:1",
    )


def _run(
    tmp_path: Path,
    state_box: dict[str, ColonyState],
    transport: Transport,
    source: str = "dialog_qualification",
) -> tuple[ActionResult, str]:
    ledger = Ledger(tmp_path / "thaw.sqlite3")

    async def observe() -> ColonyState:
        return state_box["state"]

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe, ExecutorContext(run_id="r1"))
    result = asyncio.run(executor.execute(_close_intent(source)))
    conn = sqlite3.connect(tmp_path / "thaw.sqlite3")
    try:
        row = conn.execute("SELECT outcome_class FROM actions WHERE run_id='r1'").fetchone()
    finally:
        conn.close()
    return result, str(row[0])


def test_executor_does_not_post_when_windows_lack_dialog(tmp_path: Path) -> None:
    box = {"state": _state(dialog_open=False)}
    transport = _ScriptedTransport()
    result, outcome = _run(tmp_path, box, transport)
    assert transport.posts == []
    assert result == ActionResult.ALREADY_SATISFIED
    assert outcome == "UNCHANGED"


def test_executor_does_not_post_when_windows_read_failed(tmp_path: Path) -> None:
    state = _state(dialog_open=True).model_copy(update={"raw_fast": {"/api/v1/ui/windows": None}})
    transport = _ScriptedTransport()
    _run(tmp_path, {"state": state}, transport)
    assert transport.posts == []


def test_executor_verified_effect_when_dialog_disappears(tmp_path: Path) -> None:
    box = {"state": _state(dialog_open=True)}

    def close() -> None:
        box["state"] = _state(dialog_open=False)

    transport = _ScriptedTransport(on_post=close)
    result, outcome = _run(tmp_path, box, transport)
    assert transport.posts == [(ROUTE, BODY)]
    assert result == ActionResult.SUCCESS
    assert outcome == "VERIFIED_EFFECT"


def test_executor_no_effect_when_dialog_stays(tmp_path: Path) -> None:
    box = {"state": _state(dialog_open=True)}
    transport = _ScriptedTransport()
    _result, outcome = _run(tmp_path, box, transport)
    assert transport.posts == [(ROUTE, BODY)]
    assert outcome == "NO_EFFECT"


def test_executor_rejects_non_permitted_source_without_post(tmp_path: Path) -> None:
    box = {"state": _state(dialog_open=True)}
    transport = _ScriptedTransport()
    result, outcome = _run(tmp_path, box, transport, source="needle")
    assert transport.posts == []
    assert result == ActionResult.REJECTED
    assert outcome == "REJECTED_PRECONDITION"
