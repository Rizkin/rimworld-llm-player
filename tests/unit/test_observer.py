from __future__ import annotations

import asyncio

import pytest

from rimplayer.models import ApiEnvelope, TransportCategory, TransportResult
from rimplayer.observer import Observer
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache


def test_apply_zones_extracts_player_zones_not_areas() -> None:
    transport = Transport("http://127.0.0.1:8765")
    observer = Observer(transport, WorldCache(transport))
    observer._apply_zones(
        {
            "zones": [{"id": 6, "label": "gate3_replay", "type": "Zone_Stockpile"}],
            "areas": [{"id": 0, "label": "Home", "type": "Area_Home"}],
        }
    )
    assert observer.state.zones == [
        {"id": 6, "label": "gate3_replay", "type": "Zone_Stockpile"}
    ]


def test_apply_zones_empty_list() -> None:
    transport = Transport("http://127.0.0.1:8765")
    observer = Observer(transport, WorldCache(transport))
    observer._apply_zones({"zones": [], "areas": [{"id": 0, "label": "Home"}]})
    assert observer.state.zones == []


def test_map_query_adds_map_id_for_zones() -> None:
    transport = Transport("http://127.0.0.1:8765")
    observer = Observer(transport, WorldCache(transport))
    observer.state.map_id = 0
    assert observer._map_query("/api/v1/map/zones", None) == {"map_id": 0}
    assert observer._map_query("/api/v1/map/weather", None) == {"map_id": 0}
    assert observer._map_query("/api/v1/map/plants", None) == {"map_id": 0}
    assert observer._map_query("/api/v1/map/creatures/summary", None) == {"map_id": 0}
    assert observer._map_query("/api/v1/resources/summary", None) == {"map_id": 0}
    assert observer._map_query("/api/v1/colonists", None) is None


def test_apply_maps_empty_clears_stale_map_id() -> None:
    transport = Transport("http://127.0.0.1:8765")
    observer = Observer(transport, WorldCache(transport))
    observer.state.map_id = 0
    observer._apply_maps([])
    assert observer.state.map_id is None


@pytest.mark.asyncio
async def test_wait_until_playable_skips_game_state_until_maps_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    maps_hits = {"n": 0}

    class FakeTransport:
        async def request(self, method: str, route: str, **_kwargs: object) -> TransportResult:
            calls.append(route)
            data: object
            if route == "/api/v1/maps":
                maps_hits["n"] += 1
                data = [] if maps_hits["n"] < 2 else [{"id": 0, "is_player_home": True}]
            elif route == "/api/v1/game/state":
                data = {
                    "program_state": "Playing",
                    "current_view": "Map",
                    "map_count": 1,
                    "colonist_count": 3,
                    "game_tick": 12,
                }
            else:
                data = None
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data, errors=[], warnings=[]),
            )

    async def no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    transport = FakeTransport()
    observer = Observer(transport, WorldCache(transport))  # type: ignore[arg-type]
    ok = await observer.wait_until_playable(timeout=5.0, raise_on_timeout=False)
    assert ok is True
    first_state = calls.index("/api/v1/game/state")
    assert calls[:first_state] == ["/api/v1/maps", "/api/v1/maps"]


@pytest.mark.asyncio
async def test_wait_until_playable_backs_off_during_map_initializing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    states = ["MapInitializing", "Playing"]

    class FakeTransport:
        async def request(self, method: str, route: str, **_kwargs: object) -> TransportResult:
            calls.append(route)
            if route == "/api/v1/maps":
                data: object = [{"id": 0, "is_player_home": True}]
            elif route == "/api/v1/game/state":
                program = states.pop(0) if states else "Playing"
                data = {
                    "program_state": program,
                    "current_view": "Map",
                    "map_count": 1,
                    "colonist_count": 3,
                    "game_tick": 20,
                }
            else:
                data = None
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data, errors=[], warnings=[]),
            )

    delays: list[float] = []

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(asyncio, "sleep", record_sleep)
    transport = FakeTransport()
    observer = Observer(transport, WorldCache(transport))  # type: ignore[arg-type]
    ok = await observer.wait_until_playable(timeout=20.0, raise_on_timeout=False)
    assert ok is True
    assert delays and delays[0] >= 8.0
    assert calls.count("/api/v1/game/state") == 2


def test_flatten_colonist_rows_unwraps_live_detailed() -> None:
    from rimplayer.observer import flatten_colonist_rows

    rows = flatten_colonist_rows(
        [
            {
                "pawn": {"id": 7, "name": "Marta"},
                "detailes": {
                    "work_info": {"skills": [{"name": "Medicine", "level": 8}]},
                },
            }
        ]
    )
    assert rows[0]["id"] == 7
    assert rows[0]["skills"]["Medicine"]["level"] == 8


def test_hostiles_from_enemies_count() -> None:
    from rimplayer.observer import hostiles_from_creatures

    assert hostiles_from_creatures({"enemies_count": 2, "insectoids_count": 0}) == [
        {"count": 2, "source": "creatures_summary"}
    ]
    assert hostiles_from_creatures({"enemies_count": 0}) == []
