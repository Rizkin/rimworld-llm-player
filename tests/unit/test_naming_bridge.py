"""Naming dialog classification and ActionIntent emission."""

from __future__ import annotations

from typing import Any

import pytest

from rimplayer.authorization import mutation_for_semantic
from rimplayer.blocking_dialog.classify import classify_window
from rimplayer.blocking_dialog.manager import BlockingDialogManager
from rimplayer.blocking_dialog.naming import allocate_pair, name_kind
from rimplayer.intents import ActionIntent
from rimplayer.models import ActionResult
from rimplayer.state import ColonyState


class _FakeTransport:
    def __init__(self) -> None:
        self.posts: list[tuple[str, Any]] = []
        self.faction_name = "New Arrivals"
        self.settlement_name = "New Arrivals"

    async def request(self, method: str, route: str, **kwargs: Any) -> Any:
        from types import SimpleNamespace

        if method == "GET" and route.endswith("/faction/player"):
            return SimpleNamespace(envelope=SimpleNamespace(data={"name": self.faction_name, "is_player": True}))
        if method == "GET" and route.endswith("/player/settlements"):
            return SimpleNamespace(
                envelope=SimpleNamespace(data={"settlements": [{"name": self.settlement_name, "tile_id": 100781}]})
            )
        return SimpleNamespace(envelope=SimpleNamespace(data={}))


class _FakeExecutor:
    def __init__(self) -> None:
        self.transport = _FakeTransport()
        self.last_api_error: str | None = None
        self.calls: list[ActionIntent] = []

    async def execute(self, item: ActionIntent) -> ActionResult:
        self.calls.append(item)
        if item.semantic.startswith("name_"):
            body = (item.args or {}).get("body") or {}
            if "faction_name" in body:
                self.transport.faction_name = str(body["faction_name"])
            if "settlement_name" in body:
                self.transport.settlement_name = str(body["settlement_name"])
            if "name" in body and item.semantic == "name_faction":
                self.transport.faction_name = str(body["name"])
            if "name" in body and item.semantic == "name_settlement":
                self.transport.settlement_name = str(body["name"])
            return ActionResult.SUCCESS
        if item.semantic == "close_window":
            return ActionResult.SUCCESS
        return ActionResult.REJECTED


@pytest.mark.parametrize(
    ("window_type", "expected"),
    [
        ("Dialog_NamePlayerFaction", "faction"),
        ("Dialog_NamePlayerSettlement", "colony"),
        ("Dialog_NamePlayerFactionAndSettlement", "faction_and_settlement"),
    ],
)
def test_naming_classification(window_type: str, expected: str) -> None:
    classified = classify_window({"window_type": window_type, "force_pause": True, "title": "Name"})
    assert classified.category.value == "NAMING"
    assert classified.safe_to_resolve is True
    assert name_kind(window_type, "Name", "") == expected


def test_naming_mutations_are_allowlisted() -> None:
    assert mutation_for_semantic("name_faction") is not None
    assert mutation_for_semantic("name_settlement") is not None
    assert mutation_for_semantic("name_faction_and_settlement") is not None
    assert mutation_for_semantic("name_faction").route.startswith("/api/extensions/rimplayer-bridge/")


@pytest.mark.asyncio
async def test_manager_emits_naming_intent_and_close() -> None:
    manager = BlockingDialogManager(None, run_id="run", timeline_id="tl")
    executor = _FakeExecutor()
    state = ColonyState(
        windows=[{"window_type": "Dialog_NamePlayerFaction", "force_pause": True, "title": "Name"}],
        starting_tile="100781",
        game_tick=100,
        day=0.0,
    )

    async def refresh() -> ColonyState:
        return ColonyState(windows=[], starting_tile="100781", game_tick=101, day=0.0)

    cycle = await manager.handle(state, executor, refresh=refresh)
    assert cycle.resolved == 1
    semantics = [item.semantic for item in executor.calls]
    assert semantics[0] == "name_faction"
    assert semantics[1] == "close_window"
    assert all(item.source == "blocking_dialog" for item in executor.calls)


def test_allocate_pair_is_stable() -> None:
    memory: dict[str, str] = {}
    first = allocate_pair(None, run_id=None, timeline_id=None, fingerprint="fp", memory=memory)
    second = allocate_pair(None, run_id=None, timeline_id=None, fingerprint="fp", memory=memory)
    assert first == second
    assert first[0].startswith("Faction-")
    assert first[1].startswith("Colony-")
