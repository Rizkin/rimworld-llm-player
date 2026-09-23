from __future__ import annotations

from typing import Any

from rimplayer.logging import get_logger
from rimplayer.transport import Transport

log = get_logger(__name__)

STATIC_ROUTES = (
    ("/api/v1/map/terrain", True),
    ("/api/v1/map/ore", False),
    ("/api/v1/maps", False),
    ("/api/v1/world/tile", True),
    ("/api/v1/def/all", False),
)


class WorldCache:
    """Fetch-once-per-map static data until invalidated."""

    def __init__(self, transport: Transport) -> None:
        self.transport = transport
        self.map_id: int | None = None
        self.terrain: Any = None
        self.ore: Any = None
        self.maps: Any = None
        self.tile: Any = None
        self.defs: Any = None
        self.fertility: Any = None
        self.water: Any = None
        self.mountains: Any = None
        self.dimensions: dict[str, int] | None = None

    def invalidate(self) -> None:
        self.map_id = None
        self.terrain = None
        self.ore = None
        self.maps = None
        self.tile = None
        self.defs = None
        self.fertility = None
        self.water = None
        self.mountains = None
        self.dimensions = None

    async def ensure(self, map_id: int | None, world_tile: int | str | None = None) -> None:
        if map_id is not None and self.map_id == map_id and self.terrain is not None:
            return
        self.invalidate()
        self.map_id = map_id
        maps = await self.transport.request("GET", "/api/v1/maps")
        self.maps = maps.envelope.data if maps.envelope else None
        query = {"map_id": map_id} if map_id is not None else None
        terrain = await self.transport.request("GET", "/api/v1/map/terrain", query=query)
        self.terrain = terrain.envelope.data if terrain.envelope else None
        ore = await self.transport.request("GET", "/api/v1/map/ore", query=query)
        self.ore = ore.envelope.data if ore.envelope else None
        if world_tile is not None:
            tile = await self.transport.request("GET", "/api/v1/world/tile", query={"id": world_tile})
            if not tile.ok:
                tile = await self.transport.request(
                    "GET", "/api/v1/world/tile/details", query={"id": world_tile}
                )
            self.tile = tile.envelope.data if tile.envelope else None
        if self.defs is None:
            defs = await self.transport.request("GET", "/api/v1/def/all")
            self.defs = defs.envelope.data if defs.envelope else None
        if isinstance(self.terrain, dict):
            self.dimensions = {
                "width": int(self.terrain.get("width") or self.terrain.get("map_width") or 0),
                "height": int(self.terrain.get("height") or self.terrain.get("map_height") or 0),
            }
            self.fertility = self.terrain.get("fertility")
            self.water = self.terrain.get("water") or self.terrain.get("water_grid")
            self.mountains = self.terrain.get("rock") or self.terrain.get("mountain")
