"""Attach path reads map seed + settlement tile so zone footprints persist under ``rimplayer run``.

Pre-night live checks 2026-09-29 (ADR-V2_1-FOOD-THAW-02 §14.12 item 7): ``cmd_run`` →
``ensure_playing_colony`` attached to a playing colony without ``Observer.poll_config``, so
``food_thaw.save_identity`` stayed None and ``zone_footprints`` stayed empty.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rimplayer import demo_start, food_thaw
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.food_thaw import ZONE_FOOTPRINTS, save_identity, set_food_thaw_02_enabled, zone_occupancy
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionClass, ActionResult, ApiEnvelope, Priority, TransportCategory, TransportResult
from rimplayer.observer import Observer
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache

MAPS = [{"id": 0, "is_player_home": True, "seed": 16622162}]
SETTLEMENTS = [{"tile_id": 1234, "name": "Base", "faction": {"is_player": True}}]
IDENTITY = "map_seed=16622162;tile=1234"
FARM_RECT = (10, 10, 17, 17)


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr("rimplayer.observer.rimworld_pid", lambda: None)
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    food_thaw.clear_check_zone_evidence()
    yield
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    food_thaw.clear_check_zone_evidence()


class RouteTransport(Transport):
    def __init__(self, routes: dict[str, object]) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append((method, route))
        return TransportResult(category=TransportCategory.TRANSPORT_SUCCESS, method=method, route=route,
                               http_status=200,
                               envelope=ApiEnvelope(success=True, data=self.routes.get(route), errors=[], warnings=[]),
                               is_mutation=method != "GET")


class AttachedObserver(Observer):
    """Real ``poll_config``; playable map with living colonists already loaded (attach case)."""

    def __init__(self, transport: Transport, *, config_error: Exception | None = None) -> None:
        super().__init__(transport, WorldCache(transport))
        self.config_error = config_error
        self.config_calls = 0

    async def wait_until_playable(self, **_: Any) -> bool:
        self.state.map_id = 0
        return True

    async def poll_fast(self, **_: Any) -> ColonyState:
        self.state.game_tick = 5000
        self.state.derived = self.state.derived.model_copy(update={"living_colonists": 3})
        return self.state

    async def poll_config(self, *, lifecycle: bool = False) -> ColonyState:
        self.config_calls += 1
        if self.config_error is not None:
            raise self.config_error
        return await super().poll_config(lifecycle=lifecycle)


class FakeLifecycle:
    async def attach_or_cold_start(self) -> None:
        return None

    async def wait_for_api(self) -> None:
        return None


class RecordingExecutor:
    def __init__(self) -> None:
        self.intents: list[ActionIntent] = []

    async def execute(self, item: ActionIntent) -> ActionResult:
        self.intents.append(item)
        return ActionResult.SUCCESS


def _prepare(observer: Observer) -> tuple[dict[str, Any], RecordingExecutor]:
    executor = RecordingExecutor()
    report = asyncio.run(ensure_playing_colony(observer, FakeLifecycle(), None, executor))  # type: ignore[arg-type]
    return report, executor


def _gz() -> ActionIntent:
    body = {"map_id": 0, "point_a": {"x": FARM_RECT[0], "y": 0, "z": FARM_RECT[1]},
            "point_b": {"x": FARM_RECT[2], "y": 0, "z": FARM_RECT[3]}, "plant_def": "Plant_Rice"}
    return intent(source="planner:needle", priority=Priority.P8_STRATEGIC, kind="growing_zone_create",
                  semantic="growing_zone_create", args={"body": body}, created_game_tick=5000,
                  action_class=ActionClass.DESIGNATION, idempotency_key="test:grow:farm_A")


def _created_response() -> dict[str, Any]:
    return {"zone": {"id": 7, "cells_count": 64, "label": "Growing zone 7", "base_label": "Growing zone"},
            "plant_def_name": "Plant_Rice"}


def _created_row() -> dict[str, Any]:
    return {"id": 7, "cells_count": 64, "label": "Growing zone 7", "base_label": "Growing zone",
            "type": "Zone_Growing"}


def test_attach_reads_config_so_save_identity_is_known() -> None:
    transport = RouteTransport({"/api/v1/maps": MAPS, "/api/v1/world/player/settlements": SETTLEMENTS})
    observer = AttachedObserver(transport)
    report, executor = _prepare(observer)

    assert report["ok"] is True and report["mode"] == "attached"
    assert report["tile_id"] == "1234"
    assert observer.config_calls == 1
    assert save_identity(observer.state) == IDENTITY
    assert observer.state.map_id == 0
    assert transport.calls == [("GET", "/api/v1/maps"), ("GET", "/api/v1/world/player/settlements")]
    assert [(i.kind, i.idempotency_key) for i in executor.intents] == [("set_speed", "demo:speed:attached:3")]


def test_attach_config_failure_keeps_the_attach_and_memory_only_footprints() -> None:
    observer = AttachedObserver(RouteTransport({}), config_error=RuntimeError("boom"))
    report, executor = _prepare(observer)

    assert report["ok"] is True and report["mode"] == "attached"
    assert report["tile_id"] is None
    assert save_identity(observer.state) is None
    assert [i.kind for i in executor.intents] == ["set_speed"]


def test_attach_with_missing_settlement_rows_leaves_identity_unknown() -> None:
    observer = AttachedObserver(RouteTransport({"/api/v1/maps": MAPS, "/api/v1/world/player/settlements": []}))
    report, _ = _prepare(observer)

    assert report["ok"] is True
    assert observer.state.map_seed == 16622162
    assert save_identity(observer.state) is None


def test_footprint_created_after_attach_is_persisted_and_reloaded(tmp_path: Path) -> None:
    set_food_thaw_02_enabled(True)
    ledger = Ledger(tmp_path / "attach.sqlite3")
    ZONE_FOOTPRINTS.attach_store(ledger)
    observer = AttachedObserver(RouteTransport({"/api/v1/maps": MAPS,
                                                "/api/v1/world/player/settlements": SETTLEMENTS}))
    _prepare(observer)

    Verifier().note_response(_gz(), _created_response(), observer.state.model_copy(deep=True))
    rows = ledger.load_zone_footprints(IDENTITY)
    assert [(r["zone_id"], r["x0"], r["z0"], r["x1"], r["z1"]) for r in rows] == [(7, *FARM_RECT)]

    ZONE_FOOTPRINTS.clear()
    ZONE_FOOTPRINTS.attach_store(ledger)
    restarted = AttachedObserver(RouteTransport({"/api/v1/maps": MAPS,
                                                 "/api/v1/world/player/settlements": SETTLEMENTS}))
    _prepare(restarted)
    after = restarted.state.model_copy(update={"zones": [_created_row()], "game_tick": 6000}, deep=True)
    assert zone_occupancy(after) == ([FARM_RECT], 0)
    assert ZONE_FOOTPRINTS.last_reload_count == 1


def test_attach_config_helper_returns_prior_state_on_error() -> None:
    observer = AttachedObserver(RouteTransport({}), config_error=ValueError("bad seed"))
    prior = ColonyState(game_tick=42)
    assert asyncio.run(demo_start._attach_config(observer, prior)) is prior
