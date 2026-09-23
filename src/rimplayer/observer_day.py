from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.observer import FAST_ROUTES, Observer
from rimplayer.saves import SaveManager

log = get_logger(__name__)

TICKS_PER_DAY = 60_000
DEFAULT_POLL_SECONDS = 8.0
NO_TICK_ADVANCE_SECONDS = 90.0
READ_CONCURRENCY_LIMIT = 4

STATE_ROUTES = [
    ("GET", "/api/v1/game/state", None),
    ("GET", "/api/v1/datetime", None),
    ("GET", "/api/v1/colonists/positions", None),
]
COLONIST_ROUTES = [
    ("GET", "/api/v1/colonists", None),
    ("GET", "/api/v1/ui/alerts", None),
]
AMBIENT_ROUTES = [
    ("GET", "/api/v1/ui/windows", None),
    ("GET", "/api/v1/map/weather", None),
    ("GET", "/api/v1/map/creatures/summary", None),
]


def cadenced_fast_routes(poll_index: int) -> list[tuple[str, str, None]]:
    routes = list(STATE_ROUTES)
    if poll_index % 4 == 0:
        routes.extend(COLONIST_ROUTES)
    if poll_index % 8 == 0:
        routes.extend(AMBIENT_ROUTES)
    return routes


class ObserverDayRunner:
    """Gate 2: observer-only in-game day. No mutations, no SSE, no AI."""

    def __init__(
        self,
        observer: Observer,
        lifecycle: Lifecycle,
        executor: ActionExecutor,
        saves: SaveManager,
        settings: Settings | None = None,
    ) -> None:
        self.observer = observer
        self.lifecycle = lifecycle
        self.executor = executor
        self.saves = saves
        self.settings = settings or get_settings()

    async def run(
        self,
        *,
        days: int = 1,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        ticks_per_day: int = TICKS_PER_DAY,
    ) -> dict[str, Any]:
        target_ticks = max(1, days) * ticks_per_day
        wall_limit = max(120.0, (target_ticks / 60.0) * 2.5)
        report: dict[str, Any] = {
            "suite": "observer_day",
            "ok": False,
            "sse_required": False,
            "max_concurrent_reads": 0,
            "read_concurrency_limit": READ_CONCURRENCY_LIMIT,
            "route_counts": {},
            "pid_bound": False,
            "parser_errors": 0,
            "unhandled_errors": 0,
            "mutations": 0,
        }
        transport = self.observer.transport
        transport.block_mutations = True
        started_wall = time.time()
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=180.0,
                lifecycle=False,
                raise_on_timeout=False,
            )
            if not playable:
                report["reason"] = "map_not_playable"
                return report
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            baseline = await self.observer.poll_fast()
            await self.observer.poll_config()
            start_pid = rimworld_pid()
            if start_pid is None or not baseline.observation.bound_to(start_pid):
                report["reason"] = "stale_pid_at_baseline"
                return report
            if baseline.derived.living_colonists <= 0:
                report["reason"] = "startup_population"
                return report
            if baseline.paused:
                report["reason"] = "game_paused"
                return report
            start_tick = baseline.game_tick
            report["start_tick"] = start_tick
            report["start_pid"] = start_pid
            report["start_map_id"] = baseline.map_id
            report["start_population"] = baseline.derived.living_colonists
            transport.reset_request_stats()
            transport.block_mutations = True
            log.info(
                "observer day clock start tick=%s pid=%s target_ticks=%s",
                start_tick,
                start_pid,
                target_ticks,
            )
            last_advance = time.monotonic()
            poll_index = 0
            latest_tick = start_tick
            while True:
                if time.time() - started_wall > wall_limit:
                    report["reason"] = "wall_timeout"
                    break
                await asyncio.sleep(poll_seconds)
                poll_index += 1
                try:
                    state = await self.observer.poll_fast(routes=cadenced_fast_routes(poll_index))
                except Exception as exc:
                    report["unhandled_errors"] = int(report["unhandled_errors"]) + 1
                    report["reason"] = f"observer_crash:{exc}"
                    log.warning("observer day poll crashed: %s", exc)
                    break
                pid = rimworld_pid()
                if pid != start_pid or not state.observation.bound_to(start_pid):
                    report["reason"] = "stale_pid"
                    break
                if state.map_id is not None and baseline.map_id is not None:
                    if state.map_id != baseline.map_id:
                        report["reason"] = "map_identity"
                        break
                if state.derived.living_colonists <= 0:
                    report["reason"] = "population_zero"
                    break
                latest_tick = state.game_tick
                if latest_tick > start_tick and latest_tick != report.get("end_tick"):
                    last_advance = time.monotonic()
                report["end_tick"] = latest_tick
                if latest_tick - start_tick >= target_ticks:
                    break
                if time.monotonic() - last_advance >= NO_TICK_ADVANCE_SECONDS:
                    report["reason"] = "tick_stalled"
                    break
            end_tick = int(report.get("end_tick") or latest_tick)
            ticks_observed = max(0, end_tick - start_tick)
            mutations = self.executor.mutation_attempts + transport.mutation_requests
            pid_bound = rimworld_pid() == start_pid and bool(
                self.observer.state.observation.bound_to(start_pid)
            )
            ok = (
                ticks_observed >= target_ticks
                and int(report["parser_errors"]) + transport.parser_errors == 0
                and int(report["unhandled_errors"]) == 0
                and mutations == 0
                and pid_bound
                and report.get("reason") is None
            )
            report.update(
                {
                    "ok": ok,
                    "end_tick": end_tick,
                    "ticks_observed": ticks_observed,
                    "target_ticks": target_ticks,
                    "parser_errors": transport.parser_errors,
                    "mutations": mutations,
                    "sse_required": False,
                    "sse_connected": self.observer._sse_connected,
                    "max_concurrent_reads": transport.max_concurrent_reads,
                    "route_counts": dict(transport.route_counts),
                    "pid_bound": pid_bound,
                    "polls": poll_index,
                    "elapsed_s": round(time.time() - started_wall, 3),
                    "end_population": self.observer.state.derived.living_colonists,
                    "end_map_id": self.observer.state.map_id,
                    "fast_routes_available": [route for _method, route, _q in FAST_ROUTES],
                }
            )
            if not ok and report.get("reason") is None:
                report["reason"] = "ticks_short" if ticks_observed < target_ticks else "observer_day_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["unhandled_errors"] = int(report["unhandled_errors"]) + 1
            report["reason"] = str(exc)
            return report
        finally:
            transport.block_mutations = False
            report["mutations"] = self.executor.mutation_attempts + transport.mutation_requests
            report["elapsed_s"] = round(time.time() - started_wall, 3)
