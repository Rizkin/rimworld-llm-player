"""Prepare an isolated colony before GameLoop.run.

Attaches when colonists are already alive. Otherwise starts one temperate
Crashlanded game through Lifecycle.start_new_colony. Never uses devquick.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.lifecycle import Lifecycle
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.observer import Observer
from rimplayer.saves import SaveManager, read_save_config
from rimplayer.state import ColonyState
from rimplayer.tile_select import pick_start_tiles

log = logging.getLogger(__name__)

PLAY_SPEED = 3


def should_start_new_colony(*, playable: bool, living_colonists: int) -> bool:
    """A living map is continued. A menu, a wipe, or an empty map starts fresh."""
    return (not playable) or living_colonists <= 0


def newest_seeded_save(save_dir: Path) -> Path | None:
    """Newest isolated save whose XML already records a world seed."""
    if not save_dir.is_dir():
        return None
    files = sorted(save_dir.glob("*.rws"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files:
        if read_save_config(path).get("world_seed"):
            return path
    return None


def played_requested_days(*, day: int, start_day: int, max_days: int) -> bool:
    """max_days counts forward from the first observation, not from day 0."""
    return day >= start_day + max_days


async def ensure_playing_colony(
    observer: Observer,
    lifecycle: Lifecycle,
    saves: SaveManager,
    executor: ActionExecutor,
    *,
    force_new: bool = False,
) -> dict[str, Any]:
    """Return ok when a living colony is loaded and the sim is at speed 3."""
    report: dict[str, Any] = {"ok": False, "suite": "run_prepare"}
    await lifecycle.attach_or_cold_start()
    await lifecycle.wait_for_api()
    playable = await observer.wait_until_playable(
        timeout=15.0,
        lifecycle=False,
        raise_on_timeout=False,
    )
    if playable:
        state = await observer.poll_fast()
        if not force_new and not should_start_new_colony(
            playable=True,
            living_colonists=state.derived.living_colonists,
        ):
            state = await _attach_config(observer, state)
            await _set_speed(executor, state.game_tick, "attached")
            report.update(
                ok=True,
                mode="attached",
                tile_id=state.starting_tile,
                population=state.derived.living_colonists,
                game_tick=state.game_tick,
            )
            return report
    if not playable:
        await saves.load("rimplayer_A", executor)
        await lifecycle._wait_map_loaded()
    await observer.poll_fast()
    if not observer.state.world_seed:
        seeded = newest_seeded_save(saves.save_dir())
        if seeded is not None:
            observer.bind_save_config(seeded)
    await observer.poll_config()
    seed = observer.state.world_seed
    if not seed:
        report["reason"] = "missing_world_seed"
        return report
    grid = await observer.transport.request("GET", "/api/v1/world/grid")
    payload = grid.envelope.data if grid.envelope else None
    tile = pick_start_tiles(payload).get("temperate")
    if tile is None:
        report["reason"] = "missing_temperate_tile"
        report["world_seed"] = seed
        return report
    tile_id = str(tile["id"])
    start_result = await lifecycle.start_new_colony(world_seed=seed, starting_tile=tile_id)
    report["start_result"] = start_result.value
    if start_result != ActionResult.SUCCESS:
        report["reason"] = "start_game_failed"
        report["world_seed"] = seed
        report["tile_id"] = tile_id
        return report
    state = await observer.poll_fast()
    if state.derived.living_colonists <= 0:
        report["reason"] = "startup_population"
        report["world_seed"] = seed
        report["tile_id"] = tile_id
        return report
    await _set_speed(executor, state.game_tick, tile_id)
    report.update(
        ok=True,
        mode="started",
        tile_id=tile_id,
        world_seed=seed,
        population=state.derived.living_colonists,
        game_tick=state.game_tick,
    )
    return report


async def _attach_config(observer: Observer, state: ColonyState) -> ColonyState:
    """Read map seed and settlement tile on attach; a failed read keeps the attach and the prior state.

    Without them ``food_thaw.save_identity`` is None and zone footprints are never persisted.
    """
    try:
        return await observer.poll_config()
    except Exception as exc:
        log.warning("attach config read failed: %s: %s", type(exc).__name__, exc)
        return state


async def _set_speed(executor: ActionExecutor, game_tick: int, tile_id: str) -> None:
    await executor.execute(
        intent(
            source="demo",
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": PLAY_SPEED}},
            created_game_tick=game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"demo:speed:{tile_id}:{PLAY_SPEED}",
        )
    )
