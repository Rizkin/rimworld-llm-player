from __future__ import annotations

import random
import time
from typing import Any

from rimplayer.config import AiMode, Settings, get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult
from rimplayer.observer import Observer
from rimplayer.saves import SaveManager
from rimplayer.tile_select import (
    RANDOM_CLIMATES,
    climate_matches,
    pick_random_tiles,
    tile_classes,
)

log = get_logger(__name__)

ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
}

LOAD_CANDIDATES = (
    "rimplayer_gate8_regression",
    "rimplayer_gate7c_hybrid",
    "rimplayer_gate5_temperate",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class RandomSmokeRunner:
    """Gate 9A: random settleable tiles per climate profile, start until Playing."""

    def __init__(
        self,
        observer: Observer,
        lifecycle: Lifecycle,
        executor: ActionExecutor,
        saves: SaveManager,
        ledger: Ledger,
        analyst: MapAnalyst,
        settings: Settings | None = None,
    ) -> None:
        self.observer = observer
        self.lifecycle = lifecycle
        self.executor = executor
        self.saves = saves
        self.ledger = ledger
        self.analyst = analyst
        self.settings = settings or get_settings()

    async def run(self, *, rng_seed: int | None = None) -> dict[str, Any]:
        report: dict[str, Any] = {
            "suite": "random",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": AiMode.NONE.value,
            "god_mode": False,
            "climates": {},
        }
        started = time.time()
        seed_used = int(rng_seed if rng_seed is not None else random.SystemRandom().randrange(1, 2**31))
        rng = random.Random(seed_used)
        report["rng_seed"] = seed_used
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0, lifecycle=False, raise_on_timeout=False
            )
            if not playable:
                loaded = await self._load_world()
                if loaded is None:
                    report["reason"] = "no_playable_colony"
                    return report
                report["grid_save"] = loaded
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            await self.observer.poll_fast()
            await self.observer.poll_config()
            world_seed = self.observer.state.world_seed
            if not world_seed:
                report["reason"] = "missing_world_seed"
                return report
            report["world_seed"] = world_seed
            grid = await self.observer.transport.request("GET", "/api/v1/world/grid")
            payload = grid.envelope.data if grid.envelope else None
            picked = pick_random_tiles(payload, rng)
            report["tiles"] = {
                name: {
                    "id": tile.get("id"),
                    "biome": tile.get("biome"),
                    "temperature": tile.get("temperature"),
                    "rainfall": tile.get("rainfall"),
                    "hilliness": tile.get("hilliness"),
                    "classes": [item.value for item in tile_classes(tile)],
                    "match": (
                        "absolute" if climate_matches(tile, name) else "relative"
                    ),
                }
                for name, tile in picked.items()
            }
            missing = [name for name in RANDOM_CLIMATES if name not in picked]
            if missing:
                report["reason"] = f"missing_tiles:{','.join(missing)}"
                report["climates"] = {name: {"ok": False, "reason": "no_matching_tile"} for name in missing}
                return report
            climates: dict[str, Any] = {}
            for name in RANDOM_CLIMATES:
                climates[name] = await self._start_climate(
                    climate=name,
                    tile=picked[name],
                    world_seed=world_seed,
                )
                if climates[name].get("reason") in {"start_game_failed", "start_game_dialog"}:
                    break
            report["climates"] = climates
            report["sse_connected"] = self.observer._sse_connected
            ok = (
                all(climates.get(name, {}).get("ok") is True for name in RANDOM_CLIMATES)
                and not self.observer._sse_connected
            )
            report["ok"] = ok
            if not ok and report.get("reason") is None:
                failed = next(
                    (name for name, row in climates.items() if not row.get("ok")),
                    "random_smoke_failed",
                )
                report["reason"] = climates.get(failed, {}).get("reason") or failed
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started, 3)

    async def _start_climate(
        self,
        *,
        climate: str,
        tile: dict[str, Any],
        world_seed: str,
    ) -> dict[str, Any]:
        tile_id = str(tile["id"])
        row: dict[str, Any] = {
            "ok": False,
            "climate": climate,
            "tile_id": tile_id,
            "requested_seed": world_seed,
        }
        start_result = await self.lifecycle.start_new_colony(
            world_seed=world_seed,
            starting_tile=tile_id,
        )
        row["start_result"] = start_result.value
        if start_result != ActionResult.SUCCESS:
            row["reason"] = (
                "start_game_dialog" if start_result == ActionResult.REJECTED else "start_game_failed"
            )
            return row
        baseline = await self.observer.poll_fast()
        await self.observer.poll_config()
        pid = rimworld_pid()
        if pid is None or not baseline.observation.bound_to(pid):
            row["reason"] = "stale_pid_at_baseline"
            return row
        actual_tile = str(self.observer.state.starting_tile or "")
        if actual_tile != tile_id:
            row["reason"] = "tile_mismatch"
            row["actual_tile"] = actual_tile
            return row
        if self.observer.state.world_seed != world_seed:
            row["reason"] = "seed_mismatch"
            row["actual_seed"] = self.observer.state.world_seed
            return row
        if self.observer.state.derived.living_colonists <= 0:
            row["reason"] = "startup_population"
            return row
        saved = await self.saves.save(
            self.executor, self.observer.state.game_tick, f"rimplayer_gate9a_{climate}"
        )
        row.update(
            {
                "ok": True,
                "population": self.observer.state.derived.living_colonists,
                "food_days": self.observer.state.derived.food_days,
                "day": self.observer.state.day,
                "game_tick": self.observer.state.game_tick,
                "biome": tile.get("biome"),
                "temperature": tile.get("temperature"),
                "rainfall": tile.get("rainfall"),
                "hilliness": tile.get("hilliness"),
                "save_name": saved,
                "sse_connected": self.observer._sse_connected,
            }
        )
        return row

    async def _load_world(self) -> str | None:
        for name in LOAD_CANDIDATES:
            if self.saves.existing_save_path(name) is None:
                continue
            result = await self.saves.load(name, self.executor)
            if result in ACCEPTED:
                await self.lifecycle._wait_map_loaded()
                playable = await self.observer.wait_until_playable(
                    timeout=30.0, lifecycle=False, raise_on_timeout=False
                )
                if playable:
                    return name
        return None
