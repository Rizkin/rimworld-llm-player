from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from httpx_sse import aconnect_sse

from rimplayer.config import Settings, get_settings
from rimplayer.food_thaw import food_thaw_02_enabled
from rimplayer.launcher import rimworld_pid
from rimplayer.logging import get_logger
from rimplayer.models import LifecyclePhase
from rimplayer.state import BILLS_READ_ROUTE, ColonyState, ObservationProvenance, compute_derived
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache

log = get_logger(__name__)


def flatten_colonist_rows(payload: object) -> list[dict[str, Any]]:
    """Live v1/v2 detailed colonists wrap the pawn. Fast /colonists is already flat."""
    rows: object = payload
    if isinstance(payload, dict):
        rows = payload.get("colonists") or payload.get("pawns") or []
    if not isinstance(rows, list):
        return []
    flattened: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        inner = item.get("pawn") or item.get("colonist")
        if isinstance(inner, dict):
            merged = dict(inner)
            for key, value in item.items():
                if key in {"pawn", "colonist"}:
                    continue
                if key in {"detailes", "details"} and isinstance(value, dict):
                    merged.update(value)
                elif key not in merged:
                    merged[key] = value
            work = merged.get("work_info") or merged.get("colonist_work_info")
            if isinstance(work, dict) and "skills" not in merged:
                skills_rows = work.get("skills")
                if isinstance(skills_rows, list):
                    merged["skills"] = {
                        str(row.get("name")): row
                        for row in skills_rows
                        if isinstance(row, dict) and row.get("name")
                    }
            flattened.append(merged)
            continue
        if item.get("id") is not None or item.get("pawn_id") is not None:
            flattened.append(item)
    return flattened


def hostiles_from_creatures(creatures: object) -> list[dict[str, Any]]:
    """Live summary uses enemies_count, not a hostiles list.

    insectoids_count is deliberately excluded: live it counts insects anywhere on the map
    (passive hives), and series 2 showed it keeps colonists drafted until they starve. It is
    surfaced separately as DerivedMetrics.insectoid_count (a warning, not combat).
    """
    if isinstance(creatures, list):
        return [item for item in creatures if isinstance(item, dict)]
    if not isinstance(creatures, dict):
        return []
    listed = creatures.get("hostiles") or creatures.get("enemies")
    if isinstance(listed, list):
        return [item for item in listed if isinstance(item, dict)]
    count = 0
    for key in ("enemies_count", "mechanoids_count"):
        try:
            count += int(creatures.get(key) or 0)
        except (TypeError, ValueError):
            continue
    if count > 0:
        return [{"count": count, "source": "creatures_summary"}]
    return []


def _pawn_key(row: dict[str, Any]) -> int:
    try:
        return int(row.get("id") or row.get("pawn_id") or 0)
    except (TypeError, ValueError):
        return 0


def merge_pawn_rows(
    fast_rows: list[dict[str, Any]], detailed_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Fast /colonists rows win for shared keys; detailed rows contribute skills, hediffs, needs, work_info.

    Live fast rows omit skills/hediffs/is_drafted; replacing pawns wholesale on every fast poll
    (twice per executed intent) left hediff- and skill-based logic blind between strategic polls.
    """
    if not detailed_rows:
        return fast_rows
    detailed_by_id = {_pawn_key(row): row for row in detailed_rows if _pawn_key(row)}
    if not fast_rows:
        return detailed_rows
    merged: list[dict[str, Any]] = []
    for row in fast_rows:
        base = detailed_by_id.get(_pawn_key(row))
        if base is None:
            merged.append(row)
            continue
        combined = dict(base)
        combined.update(row)
        merged.append(combined)
    return merged


def _read_no_colonists(payload: object) -> bool:
    """A successful colonists read that lists nobody.

    RIMAPI builds both colonist lists from PawnsFinder.AllMapsCaravansAndTravelingTransportPods_Alive_Colonists
    and returns Ok([]) once the last colonist is dead (VERIFIED_BINARY), so cached detailed rows must not
    stand in for pawns. A failed read (None) keeps the last known rows.
    """
    if isinstance(payload, dict):
        payload = payload.get("colonists", payload.get("pawns"))
    return isinstance(payload, list) and not payload


def game_is_playable(game: object) -> bool:
    """True when live /game/state says the map is playable, not MapInitializing."""
    if not isinstance(game, dict):
        return False
    program = str(game.get("program_state") or "").strip().lower()
    if program == MAP_INITIALIZING_PROGRAM_STATE:
        return False
    if program and program != PLAYABLE_PROGRAM_STATE:
        return False
    view = str(game.get("current_view") or "").strip().lower()
    if view and view != "map":
        return False
    maps = game.get("map_count")
    if maps is not None:
        try:
            if int(maps) < 1:
                return False
        except (TypeError, ValueError):
            return False
    colonists = game.get("colonist_count")
    if colonists is not None:
        try:
            if int(colonists) < 1:
                return False
        except (TypeError, ValueError):
            return False
    if not program and maps is None and colonists is None:
        return False
    return True


class ObserverPaused(RuntimeError):
    pass


FAST_ROUTES = [
    ("GET", "/api/v1/game/state", None),
    ("GET", "/api/v1/datetime", None),
    ("GET", "/api/v1/colonists/positions", None),
    ("GET", "/api/v1/colonists", None),
    ("GET", "/api/v1/ui/alerts", None),
    ("GET", "/api/v1/ui/windows", None),
    ("GET", "/api/v1/map/weather", None),
    ("GET", "/api/v1/map/creatures/summary", None),
]

# Live GET /api/v1/game/state field. Do not poll FAST_ROUTES during MapInitializing.
PLAYABLE_PROGRAM_STATE = "playing"
MAP_INITIALIZING_PROGRAM_STATE = "mapinitializing"

STRATEGIC_ROUTES = [
    ("GET", "/api/v2/colonists/detailed", None),
    ("GET", "/api/v1/colonists/detailed", None),
    ("GET", "/api/v1/resources/summary", None),
    ("GET", "/api/v1/resources/stored", None),
    ("GET", "/api/v1/map/buildings", None),
    ("GET", "/api/v1/map/zones", None),
    ("GET", "/api/v1/map/farm/summary", None),
    ("GET", "/api/v1/map/rooms", None),
    ("GET", "/api/v1/map/power/info", None),
    ("GET", "/api/v1/map/work-tables", None),
    ("GET", "/api/v1/research/summary", None),
    ("GET", "/api/v1/research/progress", None),
    # Documented research tree (projects[].name) — allowlist for set_research DefNames (R-3).
    ("GET", "/api/v1/research/tree", None),
    ("GET", "/api/v1/map/animals", None),
    # Live GET /map/things?map_id=0 is ~1.3k rows (mostly chunks) and carries is_forbidden,
    # which resources/summary hides. Needed: a fresh start has every supply forbidden.
    ("GET", "/api/v1/map/things", None),
    # Live GET /map/plants?map_id=0 returns 20k+ plants and stalls the sim. Harvest from stored plants.
]

# Live GET /api/v1/map/zones without map_id returns 404. Bundled docs use ?map_id=0.
# Live GET /api/v1/map/buildings?map_id=0 returns 200.
# Live GET /api/v1/map/weather without map_id returns 404; ?map_id=0 returns 200.
# Live GET plants/animals/creatures/resources/farm/rooms/power/work-tables are 404 without map_id.
MAP_ID_QUERY_ROUTES = frozenset({
    "/api/v1/map/zones",
    "/api/v1/map/buildings",
    "/api/v1/map/weather",
    "/api/v1/map/plants",
    "/api/v1/map/animals",
    "/api/v1/map/creatures/summary",
    "/api/v1/resources/summary",
    "/api/v1/resources/stored",
    "/api/v1/map/farm/summary",
    "/api/v1/map/rooms",
    "/api/v1/map/power/info",
    "/api/v1/map/work-tables",
    "/api/v1/map/things",
})

# Targeted post-write readbacks (subset of STRATEGIC_ROUTES), tried in order.
READBACK_ROUTES: dict[str, tuple[str, ...]] = {
    "set_work_priority": ("/api/v2/colonists/detailed", "/api/v1/colonists/detailed"),
    "set_forbidden": ("/api/v1/map/things",),
    "set_research": ("/api/v1/research/progress",),
}
# Bill writes are proven by one GET /buildings/bills?building_id=<query building_id>.
BILL_READBACK_SEMANTICS = frozenset({"bill_update", "bill_suspend", "bill_delete"})


class Observer:
    def __init__(
        self,
        transport: Transport,
        world_cache: WorldCache,
        settings: Settings | None = None,
        *,
        ledger: Any | None = None,
        run_id: str | None = None,
        timeline_id: str | None = None,
    ) -> None:
        self.transport = transport
        self.world_cache = world_cache
        self.settings = settings or get_settings()
        self.ledger = ledger
        self.run_id = run_id
        self.timeline_id = timeline_id
        self._last_strategic_wall = 0.0
        self._last_strategic_tick = -10**9
        self._sse_wakeup = asyncio.Event()
        self._sse_task: asyncio.Task[None] | None = None
        self._sse_connected = False
        self.state = ColonyState()
        self.wakeup_callback: Callable[[str], None] | None = None
        # Receives every game tick this observer reads; must not perform I/O.
        self.tick_callback: Callable[[int], object] | None = None
        # Called after each full fast poll with the cached state, and with the tick carried by each SSE
        # heartbeat. Consumers read cached data only: no RIMAPI request, no mutation.
        self.fast_poll_callback: Callable[[ColonyState], object] | None = None
        self.heartbeat_tick_callback: Callable[[int], object] | None = None
        self.paused = False
        self._config_save_path: Path | None = None
        self._fast_pawns: list[dict[str, Any]] = []
        self._detailed_pawns: list[dict[str, Any]] = []

    @property
    def last_strategic_tick(self) -> int | None:
        """Game tick of the last completed strategic poll; None before the first one."""
        return self._last_strategic_tick if self._last_strategic_tick >= 0 else None

    def _notify_tick(self, tick: int) -> None:
        if self.tick_callback is not None and tick > 0:
            self.tick_callback(tick)

    def bind_run(
        self,
        *,
        ledger: Any | None = None,
        run_id: str | None = None,
        timeline_id: str | None = None,
    ) -> None:
        if ledger is not None:
            self.ledger = ledger
        if run_id is not None:
            self.run_id = run_id
        if timeline_id is not None:
            self.timeline_id = timeline_id

    def _record_observer_failure(
        self,
        *,
        category: str,
        exc: BaseException,
        operation: str,
        message: str | None = None,
    ) -> None:
        from rimplayer.failures import record_exception

        record_exception(
            self.ledger,
            component="observer",
            category=category,
            message=message or f"{type(exc).__name__}: {exc}",
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            game_tick=self.state.game_tick if self.state.game_tick else None,
            exc=exc,
            operation=operation,
            recoverable=True,
        )

    async def start_sse(self) -> None:
        if self._sse_task is None:
            self._sse_task = asyncio.create_task(self._sse_loop(), name="rimapi-sse")
            self._sse_task.add_done_callback(self._on_sse_done)

    def _on_sse_done(self, task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            return
        self._record_observer_failure(
            category="SSE_TASK_DEATH",
            exc=exc,
            operation="sse_task",
            message=f"SSE task died: {type(exc).__name__}: {exc}",
        )

    async def stop_sse(self) -> None:
        if self._sse_task:
            self._sse_task.cancel()
            try:
                await self._sse_task
            except asyncio.CancelledError:
                pass
            self._sse_task = None

    async def _sse_loop(self) -> None:
        url = f"{self.transport.base_url}/api/v1/events"
        while True:
            if self.paused or self.transport.lifecycle_exclusive:
                self._sse_connected = False
                await asyncio.sleep(0.5)
                continue
            try:
                async with aconnect_sse(self.transport._client, "GET", url) as source:
                    self._sse_connected = True
                    async for event in source.aiter_sse():
                        self._sse_wakeup.set()
                        if self.wakeup_callback:
                            self.wakeup_callback(event.event)
                        self._on_sse_event(event.event, event.data)
            except asyncio.CancelledError:
                self._sse_connected = False
                raise
            except Exception as exc:
                self._sse_connected = False
                log.info("SSE disconnected: %s", exc)
                self._record_observer_failure(
                    category="SSE_ERROR",
                    exc=exc,
                    operation="sse_loop",
                )
                await asyncio.sleep(2.0)

    def _on_sse_event(self, name: str, data: str) -> None:
        """RIMAPI ``heartbeat`` data is ``{"timestamp", "tick"}`` (live capture, ~3 s interval)."""
        if name != "heartbeat" or self.heartbeat_tick_callback is None:
            return
        try:
            payload = json.loads(data)
            tick = int(payload["tick"]) if isinstance(payload, dict) else 0
        except (ValueError, TypeError, KeyError):
            return
        if tick <= 0:
            return
        try:
            self.heartbeat_tick_callback(tick)
        except Exception:
            log.warning("heartbeat tick callback failed", exc_info=True)

    def _notify_fast_poll(self, state: ColonyState) -> None:
        if self.fast_poll_callback is None:
            return
        try:
            self.fast_poll_callback(state)
        except Exception:
            log.warning("fast poll callback failed", exc_info=True)

    def consume_wakeup(self) -> bool:
        if self._sse_wakeup.is_set():
            self._sse_wakeup.clear()
            return True
        return False

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def invalidate(self) -> None:
        """Drop snapshots so a pre-restart PID cannot satisfy post-restart checks."""
        self.state = ColonyState()
        self._fast_pawns = []
        self._detailed_pawns = []

    def bind_save_config(self, path: Path | None) -> None:
        """XML seed/difficulty may come only from this checkpoint file, never 'latest save'."""
        if path is None:
            self._config_save_path = None
            return
        self._config_save_path = path.resolve() if path.exists() else path

    def stamp(self, pid: int | None) -> ColonyState:
        self.state.observation = ObservationProvenance(
            process_pid=pid,
            observed_wall_time=time.time(),
            observed_game_tick=self.state.game_tick,
            fresh=bool(self.state.raw_fast.get("/api/v1/game/state")),
        )
        return self.state

    async def poll_fast(
        self,
        *,
        lifecycle: bool = False,
        routes: list[tuple[str, str, None]] | None = None,
    ) -> ColonyState:
        if self.paused and not lifecycle:
            raise ObserverPaused("observer paused for lifecycle exclusive mode")
        try:
            return await self._poll_fast_body(lifecycle=lifecycle, routes=routes)
        except ObserverPaused:
            raise
        except Exception as exc:
            self._record_observer_failure(
                category="POLL_ERROR",
                exc=exc,
                operation="poll_fast",
            )
            raise

    async def _poll_fast_body(
        self,
        *,
        lifecycle: bool = False,
        routes: list[tuple[str, str, None]] | None = None,
    ) -> ColonyState:
        raw: dict[str, Any] = dict(self.state.raw_fast)
        selected = routes if routes is not None else FAST_ROUTES
        for method, route, query in selected:
            result = await self.transport.request(
                method,
                route,
                query=self._map_query(route, query),
                lifecycle=lifecycle,
            )
            raw[route] = result.envelope.data if result.envelope else None
        game = raw.get("/api/v1/game/state") or {}
        if not isinstance(game, dict):
            game = {}
        weather = raw.get("/api/v1/map/weather") or {}
        if not isinstance(weather, dict):
            weather = {}
        windows = raw.get("/api/v1/ui/windows") or []
        alerts = raw.get("/api/v1/ui/alerts") or []
        colonists = raw.get("/api/v1/colonists") or []
        creatures = raw.get("/api/v1/map/creatures/summary") or {}
        datetime_data = raw.get("/api/v1/datetime") or {}
        ticks = int(game.get("game_tick") or game.get("ticks") or 0)
        day = ticks // 60000 if ticks else int((datetime_data or {}).get("day") or 0)
        hostiles = hostiles_from_creatures(creatures)
        self.state.game_tick = ticks
        self._notify_tick(ticks)
        self.state.day = day
        self.state.paused = bool(game.get("is_paused") or game.get("paused"))
        self.state.speed = int(game.get("speed") or (0 if self.state.paused else 1))
        self.state.storyteller = game.get("storyteller")
        self._fast_pawns = flatten_colonist_rows(colonists)
        if _read_no_colonists(raw.get("/api/v1/colonists")):
            self._detailed_pawns = []
        self.state.pawns = merge_pawn_rows(self._fast_pawns, self._detailed_pawns)
        self.state.alerts = list(alerts) if isinstance(alerts, list) else []
        self.state.windows = list(windows) if isinstance(windows, list) else []
        self.state.weather = weather if isinstance(weather, dict) else {}
        self.state.hostiles = hostiles
        self.state.raw_fast = raw
        if self.state.map_id is None:
            positions = raw.get("/api/v1/colonists/positions")
            if isinstance(positions, list):
                for item in positions:
                    if isinstance(item, dict) and item.get("map_id") is not None:
                        self.state.map_id = int(item["map_id"])
                        break
        if raw.get("/api/v1/game/state") is not None:
            self.state.lifecycle_phase = LifecyclePhase.MAP_LOADED
        self.state.derived = compute_derived(self.state)
        stamped = self.stamp(rimworld_pid())
        if routes is None:
            self._notify_fast_poll(stamped)
        return stamped

    async def wait_until_playable(
        self,
        *,
        timeout: float = 180.0,
        lifecycle: bool = False,
        raise_on_timeout: bool = True,
    ) -> bool:
        """Wait until /maps has a home and /game/state program_state is Playing.

        Poll GET /maps until a player map exists. Do not call /game/state during
        MapInitializing except as a slow backed-off readiness check.
        """
        deadline = asyncio.get_event_loop().time() + timeout
        last_logged: tuple[str, int | None] | None = None
        state_delay = 8.0
        while asyncio.get_event_loop().time() < deadline:
            maps = await self.transport.request("GET", "/api/v1/maps", lifecycle=lifecycle)
            self._apply_maps(maps.envelope.data if maps.envelope else None)
            maps_ok = self.state.map_id is not None
            if not maps_ok:
                marker: tuple[str, int | None] = ("no_map", None)
                if marker != last_logged:
                    log.info("waiting for playable map maps_empty=true")
                    last_logged = marker
                await asyncio.sleep(2.0)
                continue
            state = await self.transport.request(
                "GET",
                "/api/v1/game/state",
                lifecycle=lifecycle,
                quiet_network=True,
            )
            game = state.envelope.data if state.envelope else None
            self.state.raw_fast["/api/v1/game/state"] = game
            program = str(game.get("program_state") or "") if isinstance(game, dict) else ""
            program_key = program.strip().lower()
            if program_key == MAP_INITIALIZING_PROGRAM_STATE:
                marker = (program, self.state.map_id)
                if marker != last_logged:
                    log.info(
                        "waiting for playable map program_state=%s map_id=%s backoff=%s",
                        program,
                        self.state.map_id,
                        state_delay,
                    )
                    last_logged = marker
                await asyncio.sleep(state_delay)
                state_delay = min(state_delay * 1.5, 16.0)
                continue
            if maps_ok and game_is_playable(game):
                if isinstance(game, dict):
                    ticks = int(game.get("game_tick") or game.get("ticks") or 0)
                    self.state.game_tick = ticks
                    self._notify_tick(ticks)
                    self.state.paused = bool(game.get("is_paused") or game.get("paused"))
                    self.state.storyteller = game.get("storyteller")
                self.state.lifecycle_phase = LifecyclePhase.MAP_LOADED
                self.stamp(rimworld_pid())
                log.info(
                    "map playable program_state=%s tick=%s map_id=%s",
                    (game or {}).get("program_state") if isinstance(game, dict) else None,
                    self.state.game_tick,
                    self.state.map_id,
                )
                return True
            marker = (program, self.state.map_id)
            if marker != last_logged:
                log.info("waiting for playable map program_state=%s map_id=%s", program, self.state.map_id)
                last_logged = marker
            await asyncio.sleep(2.0)
        if raise_on_timeout:
            raise TimeoutError("timed out waiting for playable map (not MapInitializing)")
        return False

    def _apply_maps(self, payload: object) -> None:
        maps = payload
        if isinstance(maps, dict):
            maps = maps.get("maps") or maps.get("data") or []
        if not isinstance(maps, list):
            return
        home: dict[str, Any] | None = None
        for item in maps:
            if not isinstance(item, dict):
                continue
            if item.get("is_player_home") is True:
                home = item
                break
            if home is None:
                home = item
        if home is None:
            self.state.map_id = None
            return
        map_id = home.get("id")
        if map_id is not None:
            self.state.map_id = int(map_id)
        seed = home.get("seed")
        if seed is not None:
            self.state.map_seed = int(seed)

    def _map_query(self, route: str, query: dict[str, Any] | None) -> dict[str, Any] | None:
        if route not in MAP_ID_QUERY_ROUTES:
            return query
        map_id = self.state.map_id if self.state.map_id is not None else 0
        merged = dict(query or {})
        merged["map_id"] = map_id
        return merged

    def _apply_zones(self, payload: object) -> None:
        if food_thaw_02_enabled():
            listed = payload.get("zones") if isinstance(payload, dict) else payload
            self.state.zones_read_failed = not isinstance(listed, list)
        rows: object = payload
        if isinstance(payload, dict):
            rows = payload.get("zones")
            if rows is None:
                rows = []
        if not isinstance(rows, list):
            self.state.zones = []
            return
        self.state.zones = [zone for zone in rows if isinstance(zone, dict)]

    def _apply_buildings(self, payload: object) -> None:
        if isinstance(payload, list):
            self.state.buildings = [item for item in payload if isinstance(item, dict)]
            return
        if isinstance(payload, dict):
            rows = payload.get("buildings")
            if isinstance(rows, list):
                self.state.buildings = [item for item in rows if isinstance(item, dict)]
                return
        self.state.buildings = []

    async def poll_construction(self, *, lifecycle: bool = False) -> ColonyState:
        """Read zones and buildings with the live map_id query. Used by designation verify."""
        if self.paused and not lifecycle:
            raise ObserverPaused("observer paused for lifecycle exclusive mode")
        zones = await self.transport.request(
            "GET",
            "/api/v1/map/zones",
            query=self._map_query("/api/v1/map/zones", None),
            lifecycle=lifecycle,
        )
        self._apply_zones(zones.envelope.data if zones.envelope else None)
        buildings = await self.transport.request(
            "GET",
            "/api/v1/map/buildings",
            query=self._map_query("/api/v1/map/buildings", None),
            lifecycle=lifecycle,
        )
        self._apply_buildings(buildings.envelope.data if buildings.envelope else None)
        return self.stamp(rimworld_pid())

    def _apply_settlements(self, payload: object) -> None:
        rows = payload
        if isinstance(rows, dict):
            rows = rows.get("settlements") or rows.get("data") or []
        if not isinstance(rows, list):
            return
        chosen: dict[str, Any] | None = None
        for item in rows:
            if not isinstance(item, dict):
                continue
            raw_faction = item.get("faction")
            faction = raw_faction if isinstance(raw_faction, dict) else {}
            if faction.get("is_player") is True:
                chosen = item
                break
            if chosen is None:
                chosen = item
        if chosen is None:
            return
        tile = chosen.get("tile_id")
        if tile is None:
            tile = chosen.get("tile")
        if tile is not None:
            self.state.starting_tile = str(tile)

    def _apply_save_config(self) -> None:
        from rimplayer.saves import read_save_config

        path = self._config_save_path
        if path is None or not path.is_file():
            return
        config = read_save_config(path)
        source = str(path.resolve())
        if config.get("world_seed"):
            self.state.world_seed = str(config["world_seed"])
            self.state.world_seed_source = source
        if config.get("difficulty"):
            label = config.get("difficulty_label")
            def_name = config.get("difficulty")
            self.state.difficulty = str(label or def_name)
            self.state.difficulty_source = source
        if self.state.starting_tile is None and config.get("starting_tile"):
            self.state.starting_tile = str(config["starting_tile"])
        if self.state.storyteller is None and config.get("storyteller"):
            self.state.storyteller = str(config["storyteller"])

    async def poll_config(self, *, lifecycle: bool = False) -> ColonyState:
        if self.paused and not lifecycle:
            raise ObserverPaused("observer paused for lifecycle exclusive mode")
        maps = await self.transport.request("GET", "/api/v1/maps", lifecycle=lifecycle)
        self._apply_maps(maps.envelope.data if maps.envelope else None)
        settlements = await self.transport.request(
            "GET",
            "/api/v1/world/player/settlements",
            lifecycle=lifecycle,
        )
        self._apply_settlements(settlements.envelope.data if settlements.envelope else None)
        self._apply_save_config()
        return self.stamp(rimworld_pid())

    def _apply_detailed(self, normalized: list[dict[str, Any]]) -> None:
        self._detailed_pawns = normalized
        self.state.pawns = merge_pawn_rows(self._fast_pawns, normalized)

    def _apply_things(self, things: list[Any]) -> None:
        self.state.things = [row for row in things if isinstance(row, dict)]
        # Live Fire rows are omitted from GET /map/things (verified). Keep any
        # previously seeded fires (scenario list-fires overlay) so fire_emergency
        # and effect checks still work; replace when things actually include Fire.
        fire_from_things = [
            row
            for row in self.state.things
            if str(row.get("def_name") or row.get("defName") or "").lower() == "fire"
        ]
        if fire_from_things:
            self.state.fires = fire_from_things

    def _apply_readback(self, route: str, data: object) -> bool:
        if route.endswith("/colonists/detailed"):
            normalized = flatten_colonist_rows(data)
            if not normalized:
                return False
            self._apply_detailed(normalized)
            return True
        if route == "/api/v1/map/things":
            if not isinstance(data, list):
                return False
            self._apply_things(data)
            return True
        if route == "/api/v1/research/progress":
            if not isinstance(data, dict):
                return False
            research = dict(self.state.research) if isinstance(self.state.research, dict) else {}
            research["progress"] = data
            self.state.research = research
            return True
        return False

    async def refresh_readback(
        self,
        semantic: str | None,
        *,
        lifecycle: bool = False,
        query: dict[str, Any] | None = None,
    ) -> ColonyState | None:
        """Re-read only the strategic route that proves ``semantic``; None when unavailable."""
        if semantic in BILL_READBACK_SEMANTICS:
            if self.paused and not lifecycle:
                return None
            return await self._refresh_bills(query, lifecycle=lifecycle)
        routes = READBACK_ROUTES.get(semantic or "")
        if not routes or (self.paused and not lifecycle):
            return None
        for route in routes:
            result = await self.transport.request(
                "GET",
                route,
                query=self._map_query(route, None),
                lifecycle=lifecycle,
            )
            envelope = result.envelope
            data = envelope.data if envelope is not None and envelope.success else None
            if self._apply_readback(route, data):
                return self.state.model_copy(deep=True)
        return None

    async def _refresh_bills(
        self, query: dict[str, Any] | None, *, lifecycle: bool = False
    ) -> ColonyState | None:
        raw_id = (query or {}).get("building_id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            return None
        result = await self.transport.request(
            "GET", BILLS_READ_ROUTE, query={"building_id": raw_id}, lifecycle=lifecycle
        )
        envelope = result.envelope
        data = envelope.data if envelope is not None and envelope.success else None
        if not isinstance(data, list):
            return None
        rows = [{**bill, "building_id": raw_id} for bill in data if isinstance(bill, dict)]
        self.state.bills = [
            bill for bill in self.state.bills if bill.get("building_id") != raw_id
        ] + rows
        raw = dict(self.state.raw_strategic or {})
        by_building = dict(raw.get(BILLS_READ_ROUTE) or {})
        by_building[raw_id] = rows
        raw[BILLS_READ_ROUTE] = by_building
        self.state.raw_strategic = raw
        return self.state.model_copy(deep=True)

    async def poll_strategic(self, force: bool = False, *, lifecycle: bool = False) -> ColonyState:
        now_wall = time.monotonic()
        enough_ticks = (
            self.state.game_tick - self._last_strategic_tick
            >= self.settings.strategic_refresh_game_ticks
        )
        enough_wall = (
            now_wall - self._last_strategic_wall
            >= self.settings.strategic_min_wall_interval_seconds
        )
        if self.paused and not lifecycle:
            return self.state
        if not force and not (enough_ticks and enough_wall):
            return self.state
        raw: dict[str, Any] = {}
        for method, route, query in STRATEGIC_ROUTES:
            result = await self.transport.request(
                method,
                route,
                query=self._map_query(route, query),
                lifecycle=lifecycle,
            )
            raw[route] = result.envelope.data if result.envelope else None
        detailed = raw.get("/api/v2/colonists/detailed") or raw.get("/api/v1/colonists/detailed")
        normalized = flatten_colonist_rows(detailed)
        if normalized or _read_no_colonists(detailed):
            self._apply_detailed(normalized)
        resources = raw.get("/api/v1/resources/summary") or {}
        stored = raw.get("/api/v1/resources/stored")
        if isinstance(resources, dict):
            self.state.resources = dict(resources)
            if stored is not None:
                self.state.resources["stored"] = stored
        things = raw.get("/api/v1/map/things")
        if isinstance(things, list):
            self._apply_things(things)
        self._apply_buildings(raw.get("/api/v1/map/buildings"))
        self._apply_zones(raw.get("/api/v1/map/zones"))
        farms = raw.get("/api/v1/map/farm/summary") or {}
        self.state.farms = farms if isinstance(farms, dict) else {}
        rooms_payload = raw.get("/api/v1/map/rooms")
        if isinstance(rooms_payload, dict):
            rooms_payload = rooms_payload.get("rooms")
        self.state.rooms = [row for row in (rooms_payload or []) if isinstance(row, dict)]
        power = raw.get("/api/v1/map/power/info") or {}
        self.state.power = power if isinstance(power, dict) else {}
        research = raw.get("/api/v1/research/summary") or {}
        progress = raw.get("/api/v1/research/progress")
        tree = raw.get("/api/v1/research/tree")
        if isinstance(research, dict):
            self.state.research = dict(research)
            if progress is not None:
                self.state.research["progress"] = progress
            if isinstance(tree, dict) and isinstance(tree.get("projects"), list):
                self.state.research["projects"] = tree["projects"]
            elif isinstance(tree, list):
                self.state.research["projects"] = tree
        elif isinstance(tree, dict) and isinstance(tree.get("projects"), list):
            self.state.research = {"projects": tree["projects"]}
        elif isinstance(tree, list):
            self.state.research = {"projects": tree}
        tables = raw.get("/api/v1/map/work-tables") or []
        if isinstance(tables, list):
            bills: list[dict[str, Any]] = []
            by_building: dict[Any, list[dict[str, Any]]] = {}
            for table in tables:
                if not isinstance(table, dict):
                    continue
                building_id = table.get("id") or table.get("thing_id")
                if building_id is None:
                    continue
                billed = await self.transport.request(
                    "GET",
                    BILLS_READ_ROUTE,
                    query={"building_id": building_id},
                    lifecycle=lifecycle,
                )
                data = billed.envelope.data if billed.envelope else None
                if isinstance(data, list):
                    rows: list[dict[str, Any]] = []
                    for bill in data:
                        if isinstance(bill, dict):
                            bill["building_id"] = building_id
                            rows.append(bill)
                    by_building[building_id] = rows
                    bills.extend(rows)
            self.state.bills = bills
            raw[BILLS_READ_ROUTE] = by_building
        self.state.raw_strategic = raw
        if not self.transport.lifecycle_exclusive:
            await self.world_cache.ensure(self.state.map_id, self.state.starting_tile)
        # SCR-P50-01: attach WorldObservation bag from already-fetched payloads only.
        try:
            from rimplayer.intelligence.collectors.world import WorldRawInputs
            from rimplayer.intelligence.collectors.world_observation import WorldCollector

            collector = WorldCollector()
            raw_inputs = WorldRawInputs.from_colony_state(self.state, self.world_cache)
            self.state.world = collector.collect(
                self.state,
                cache=self.world_cache,
                raw=raw_inputs,
                refresh_static=True,
                refresh_slow=True,
                refresh_event=True,
                prior=getattr(self.state, "world", None),
            )
        except Exception:
            log.debug("world observation bag failed", exc_info=True)
        self.state.derived = compute_derived(self.state)
        self._last_strategic_wall = now_wall
        self._last_strategic_tick = self.state.game_tick
        return self.stamp(rimworld_pid())
