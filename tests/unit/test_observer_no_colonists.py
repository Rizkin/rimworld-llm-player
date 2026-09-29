"""Last colonist dead: RIMAPI returns Ok([]) and the observer must report 0 living colonists.

Night run artifacts/night_run/20260929_211212 step 1: sole colonist Speedy (id 25414) went down at
tick 788194 and died; the controller kept pop=1 for 340k ticks because the empty fast /colonists list
fell back to cached detailed rows, then sent set_work_priority to the dead pawn ("does not have work
settings initialized") and never reached the GameLoop zero-population stop.
"""

from __future__ import annotations

from typing import Any

import pytest

from rimplayer.config import Settings
from rimplayer.models import ApiEnvelope, TransportCategory, TransportResult
from rimplayer.observer import Observer
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache

FAST = "/api/v1/colonists"
DETAILED = "/api/v2/colonists/detailed"
GAME = "/api/v1/game/state"

SPEEDY_FAST = {"id": 25414, "name": "Speedy", "position": {"x": 10, "z": 12}}
SPEEDY_DETAILED = {
    "pawn": {"id": 25414, "name": "Speedy"},
    "details": {"skills": {"Growing": {"level": 4}}},
}


class GetTransport(Transport):
    def __init__(self, payloads: dict[str, object]) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.payloads = payloads

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        if route not in self.payloads:
            return TransportResult(
                category=TransportCategory.API_FAILURE, method=method, route=route, is_mutation=False
            )
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=self.payloads[route], errors=[], warnings=[]),
            is_mutation=False,
        )


async def _alive_observer() -> tuple[Observer, GetTransport]:
    transport = GetTransport(
        {GAME: {"game_tick": 788194}, FAST: [SPEEDY_FAST], DETAILED: [SPEEDY_DETAILED]}
    )
    observer = Observer(transport, WorldCache(transport), Settings())
    await observer.poll_fast()
    await observer.poll_strategic(force=True)
    assert [p["id"] for p in observer.state.living()] == [25414]
    assert observer.state.pawns[0]["skills"]["Growing"]["level"] == 4
    return observer, transport


@pytest.mark.asyncio
async def test_empty_fast_colonists_read_means_no_living_colonists() -> None:
    observer, transport = await _alive_observer()
    transport.payloads[FAST] = []
    transport.payloads[GAME] = {"game_tick": 789050}
    state = await observer.poll_fast()
    assert state.pawns == []
    assert state.living() == []
    assert state.derived.living_colonists == 0


@pytest.mark.asyncio
async def test_failed_fast_colonists_read_keeps_last_known_pawns() -> None:
    observer, transport = await _alive_observer()
    del transport.payloads[FAST]
    state = await observer.poll_fast()
    assert [p["id"] for p in state.living()] == [25414]


@pytest.mark.asyncio
async def test_strategic_poll_does_not_resurrect_the_dead_colonist() -> None:
    observer, transport = await _alive_observer()
    transport.payloads[FAST] = []
    await observer.poll_fast()
    transport.payloads[DETAILED] = []
    state = await observer.poll_strategic(force=True)
    assert state.living() == []
    assert state.derived.living_colonists == 0
    await observer.poll_fast()
    assert observer.state.derived.living_colonists == 0


@pytest.mark.asyncio
async def test_failed_detailed_read_keeps_cached_rows_for_living_pawns() -> None:
    observer, transport = await _alive_observer()
    del transport.payloads[DETAILED]
    state = await observer.poll_strategic(force=True)
    assert state.pawns[0]["skills"]["Growing"]["level"] == 4
    await observer.poll_fast()
    assert observer.state.pawns[0]["skills"]["Growing"]["level"] == 4
