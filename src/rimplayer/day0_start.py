from __future__ import annotations

import asyncio
import time
from collections import Counter
from typing import Any

from rimplayer.alerts import AlertTracker, active_alerts
from rimplayer.arbiter import sort_intents
from rimplayer.combat import CombatDirector
from rimplayer.config import Settings, get_settings
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.farm import refine_farm_candidate
from rimplayer.food_thaw import food_thaw_02_enabled
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.loop import collect_deterministic_intents, release_combat_if_idle
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.observer import Observer
from rimplayer.playbooks.crashlanded import CrashlandedDay0, already_satisfied_ratio
from rimplayer.saves import SaveManager
from rimplayer.state import SpatialCandidate
from rimplayer.tile_select import grid_tile as _grid_tile
from rimplayer.tile_select import pick_start_tiles, tile_classes

log = get_logger(__name__)

TICKS_PER_DAY = 60_000
DEFAULT_POLL_SECONDS = 2.0
NO_TICK_ADVANCE_SECONDS = 90.0
DESIGNATION_ROUTES = (
    "/api/v1/map/zone/stockpile",
    "/api/v1/map/zone/growing",
    "/api/v1/builder/blueprint",
)


def _alive_snapshot(state: Any) -> dict[str, Any]:
    """Last observation while colonists were alive. A wipe erases these signals."""
    derived = state.derived
    return {
        "game_tick": int(state.game_tick),
        "day": int(state.day),
        "population": int(derived.living_colonists),
        "food_days": float(derived.food_days),
        "food_band": derived.food_band.value,
        "hostiles": bool(derived.hostile_presence),
        "hostile_count": int(derived.hostile_count),
        "insectoids_on_map": int(derived.insectoid_count),
        "threat_alerts": int(derived.threat_alerts),
        "under_attack": bool(derived.under_attack),
        "lethal_needs_pawns": int(derived.lethal_needs_pawns),
        "combat_phase": state.combat_phase.value,
        "fresh_wounds": int(derived.fresh_wounds),
        "bleeding": int(derived.bleeding_count),
        "starving": int(derived.starving_colonists),
        "forbidden_food_stacks": int(derived.forbidden_food_stacks),
        "accessible_food_stacks": int(derived.accessible_food_stacks),
        "fire": bool(derived.fire_emergency),
        "temperature_emergency": bool(derived.temperature_emergency),
    }


class Day0StartRunner:
    """Crashlanded starts. Gate 4 is one day, playbook only. Gate 5 is 3-day AI-off autopilot."""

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
        self._locked_farms: dict[str, SpatialCandidate] = {}
        self.autopilot = False
        self.combat: CombatDirector | None = None
        self.run_id: str | None = None

    async def run(
        self,
        *,
        days: int = 1,
        climates: tuple[str, ...] = ("temperate",),
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        ticks_per_day: int = TICKS_PER_DAY,
        play_speed: int = 3,
        autopilot: bool = False,
        tile_id: str | None = None,
    ) -> dict[str, Any]:
        """Day-0/autopilot smoke. tile_id replays one specific start from the loaded world's grid."""
        self.autopilot = autopilot
        self.combat = CombatDirector(self.analyst) if autopilot else None
        report: dict[str, Any] = {
            "suite": "autopilot" if autopilot else "day0",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": "none",
            "planner_invoked": False,
            "climates": {},
        }
        if tile_id is not None:
            report["targeted_tile"] = str(tile_id)
        started_wall = time.time()
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0,
                lifecycle=False,
                raise_on_timeout=False,
            )
            if not playable:
                log.info("attach was not Playing; loading rimplayer_A to recover a world grid")
                await self.saves.load("rimplayer_A", self.executor)
                await self.lifecycle._wait_map_loaded()
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            await self.observer.poll_fast()
            await self.observer.poll_config()
            seed = self.observer.state.world_seed
            if not seed:
                report["reason"] = "missing_world_seed"
                return report
            report["world_seed"] = seed
            grid = await self.observer.transport.request("GET", "/api/v1/world/grid")
            payload = grid.envelope.data if grid.envelope else None
            picked = pick_start_tiles(payload)
            if tile_id is not None:
                targeted = _grid_tile(payload, str(tile_id))
                if targeted is None:
                    report["reason"] = f"tile_not_in_grid:{tile_id}"
                    return report
                picked = {"targeted": targeted}
                climates = ("targeted",)
            report["tiles"] = {
                name: {
                    "id": tile.get("id"),
                    "biome": tile.get("biome"),
                    "temperature": tile.get("temperature"),
                    "rainfall": tile.get("rainfall"),
                    "hilliness": tile.get("hilliness"),
                    "classes": [item.value for item in tile_classes(tile)],
                }
                for name, tile in picked.items()
            }
            missing = [name for name in climates if name not in picked]
            if missing:
                report["reason"] = f"missing_tiles:{','.join(missing)}"
                return report
            climate_reports: dict[str, Any] = {}
            started_new = False
            for name in climates:
                climate_reports[name] = await self._run_climate(
                    climate=name,
                    tile=picked[name],
                    world_seed=seed,
                    days=days,
                    poll_seconds=poll_seconds,
                    ticks_per_day=ticks_per_day,
                    play_speed=play_speed,
                    start_new=True,
                )
                if climate_reports[name].get("start_result") == ActionResult.SUCCESS.value:
                    started_new = True
                if climate_reports[name].get("ok"):
                    continue
                if climate_reports[name].get("reason") in {
                    "start_game_failed",
                    "start_game_dialog",
                }:
                    break
            if not started_new:
                playable = await self.observer.wait_until_playable(
                    timeout=8.0, lifecycle=False, raise_on_timeout=False
                )
                if not playable:
                    await self.saves.load("rimplayer_A", self.executor)
                    await self.lifecycle._wait_map_loaded()
                tile_id = self.observer.state.starting_tile
                if not tile_id:
                    report["reason"] = "missing_starting_tile"
                    return report
                climate_reports["attached"] = await self._run_climate(
                    climate="attached",
                    tile={"id": tile_id},
                    world_seed=seed,
                    days=days,
                    poll_seconds=poll_seconds,
                    ticks_per_day=ticks_per_day,
                    play_speed=play_speed,
                    start_new=False,
                )
                report["start_game"] = "FAILED_DIALOG_OR_NOT_PLAYABLE"
            report["climates"] = climate_reports
            attached_ok = climate_reports.get("attached", {}).get("ok") is True
            requested_ok = all(climate_reports.get(name, {}).get("ok") is True for name in climates)
            report["ok"] = bool(requested_ok and not self.observer._sse_connected)
            report["attached_day0_ok"] = attached_ok
            report["sse_connected"] = self.observer._sse_connected
            if not report["ok"] and report.get("reason") is None:
                failed = next(
                    (name for name, row in climate_reports.items() if not row.get("ok")),
                    "day0_failed",
                )
                report["reason"] = climate_reports.get(failed, {}).get("reason") or failed
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started_wall, 3)

    async def prepare_climate_colony(
        self,
        *,
        climate: str,
        tile: dict[str, Any],
        world_seed: str,
        play_speed: int,
        start_new: bool,
        speed_source: str | None = None,
    ) -> dict[str, Any]:
        """World/tile/colony construction and Day-0 baseline. Does not run the lifetime loop."""
        tile_id = str(tile["id"])
        row: dict[str, Any] = {
            "ok": False,
            "climate": climate,
            "tile_id": tile_id,
            "sse_required": False,
            "day0_setup_preserved": True,
        }
        self.executor.arbiter.reset_volatile()
        self._locked_farms = {}
        if self.combat is not None:
            self.combat.reset()
        if start_new:
            start_result = await self.lifecycle.start_new_colony(
                world_seed=world_seed,
                starting_tile=tile_id,
            )
            row["start_result"] = start_result.value
            if start_result != ActionResult.SUCCESS:
                row["reason"] = (
                    "start_game_dialog"
                    if start_result == ActionResult.REJECTED
                    else "start_game_failed"
                )
                return row
        else:
            row["start_result"] = "attached"
        baseline = await self.observer.poll_fast()
        await self.observer.poll_config()
        await self.observer.poll_construction()
        await self.observer.poll_strategic(force=True)
        await self.observer.world_cache.ensure(
            self.observer.state.map_id, self.observer.state.starting_tile or tile_id
        )
        self.analyst.analyze(self.observer.state, self.observer.world_cache)
        self.observer.state.defs = self.observer.world_cache.defs
        await self._refine_farms()
        pid = rimworld_pid()
        if pid is None or not baseline.observation.bound_to(pid):
            row["reason"] = "stale_pid_at_baseline"
            return row
        if baseline.derived.living_colonists <= 0:
            row["reason"] = "startup_population"
            return row
        source = speed_source or ("gate5" if self.autopilot else "gate4")
        await self.executor.execute(
            intent(
                source=source,
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": play_speed}},
                created_game_tick=baseline.game_tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"{source}:speed:{climate}:{tile_id}:{play_speed}",
            )
        )
        row.update(
            {
                "ok": True,
                "start_tick": self.observer.state.game_tick,
                "start_pid": pid,
                "start_population": self.observer.state.derived.living_colonists,
                "day_start": self.observer.state.day,
                "food_start": self.observer.state.derived.food_days,
                "environment": [item.value for item in self.observer.state.environment],
                "candidates": [
                    {
                        "name": item.name,
                        "valid": item.valid,
                        "score": item.score,
                        "reasons": list(item.reasons),
                    }
                    for item in self.observer.state.candidates
                ],
            }
        )
        return row

    async def _run_climate(
        self,
        *,
        climate: str,
        tile: dict[str, Any],
        world_seed: str,
        days: int,
        poll_seconds: float,
        ticks_per_day: int,
        play_speed: int,
        start_new: bool,
        save_name: str | None = None,
    ) -> dict[str, Any]:
        tile_id = str(tile["id"])
        row: dict[str, Any] = {
            "ok": False,
            "climate": climate,
            "tile_id": tile_id,
            "sse_required": False,
        }
        playbook = CrashlandedDay0(self.analyst)
        try:
            prepared = await self.prepare_climate_colony(
                climate=climate,
                tile=tile,
                world_seed=world_seed,
                play_speed=play_speed,
                start_new=start_new,
            )
            row.update(prepared)
            if not prepared.get("ok"):
                return row
            start_tick = int(prepared["start_tick"])
            pid = int(prepared["start_pid"])
            target_ticks = max(1, days) * ticks_per_day
            self.observer.transport.reset_request_stats()
            self.executor.mutation_attempts = 0
            results: list[ActionResult] = []
            alerts = AlertTracker(
                self.ledger,
                run_id=self.run_id,
                timeline_id=getattr(getattr(self.executor, "context", None), "timeline_id", None),
            )
            alerts.observe(self.observer.state)
            last_alive = _alive_snapshot(self.observer.state)
            last_cycle: list[ActionResult] = []
            last_advance = time.monotonic()
            wall_limit = max(180.0, (target_ticks / 60.0) * 1.2)
            started = time.time()
            latest_tick = start_tick
            while True:
                if time.time() - started > wall_limit:
                    row["reason"] = "wall_timeout"
                    break
                state = self.observer.state
                await self.observer.poll_construction()
                await self.observer.poll_strategic()
                await self.observer.world_cache.ensure(state.map_id, state.starting_tile or tile_id)
                self.analyst.analyze(state, self.observer.world_cache)
                self._restore_farms()
                if self.autopilot:
                    await dismiss_blocking(self.executor, state)
                cycle: list[ActionResult] = []
                intents: list[ActionIntent] = []
                if self.autopilot and self.combat is not None:
                    intents.extend(
                        collect_deterministic_intents(
                            state, self.combat, playbook, include_day0=False
                        )
                    )
                    intents.extend(playbook.plan(state))
                else:
                    intents.extend(playbook.plan(state))
                for item in sort_intents(intents):
                    result = await self.executor.execute(item)
                    playbook.note_result(item, result, self.executor.last_api_error)
                    if self.combat is not None:
                        self.combat.note_draft_result(item, result)
                    cycle.append(result)
                    results.append(result)
                if self.autopilot and self.combat is not None:
                    release_combat_if_idle(self.combat, state, self.executor)
                last_cycle = cycle
                await asyncio.sleep(poll_seconds)
                state = await self.observer.poll_fast()
                if rimworld_pid() != pid or not state.observation.bound_to(pid):
                    row["reason"] = "stale_pid"
                    break
                alerts.observe(state)
                if state.derived.living_colonists > 0:
                    last_alive = _alive_snapshot(state)
                    last_alive["alerts"] = [a["label"] for a in active_alerts(state)]
                if await self._confirmed_population_zero(poll_seconds):
                    row["reason"] = "population_zero"
                    break
                if state.game_tick > latest_tick:
                    last_advance = time.monotonic()
                latest_tick = state.game_tick
                if latest_tick - start_tick >= target_ticks:
                    break
                if time.monotonic() - last_advance >= NO_TICK_ADVANCE_SECONDS:
                    row["reason"] = "tick_stalled"
                    break
            counts = Counter(item.value for item in results)
            designation_posts = {
                route: int(self.observer.transport.route_counts.get(route, 0))
                for route in DESIGNATION_ROUTES
            }
            replay_ratio = already_satisfied_ratio(last_cycle) if last_cycle else 1.0
            shelter = self.analyst.candidate(self.observer.state, "starter_shelter_A")
            farm = self.analyst.candidate(self.observer.state, "farm_A")
            stock = self.analyst.candidate(self.observer.state, "stockpile_A")
            named_stockpiles = sum(
                1
                for zone in self.observer.state.zones
                if str(zone.get("type") or "") == "Zone_Stockpile"
                or "stockpile" in str(zone.get("label") or zone.get("name") or "").lower()
            )
            pid_bound = rimworld_pid() == pid and bool(self.observer.state.observation.bound_to(pid))
            ticks_observed = max(0, latest_tick - start_tick)
            runaway = any(count > 3 for count in designation_posts.values())
            pop = self.observer.state.derived.living_colonists
            forbidden_left = len(playbook.remaining_forbidden_ids(self.observer.state))
            # A successful unforbid in the last few thousand ticks is not "still forbidden":
            # the things snapshot lags the post, so the playbook flag may not have flipped yet.
            supplies_clear = self.observer.state.things is not None and forbidden_left == 0
            ok = (
                row.get("reason") is None
                and ticks_observed >= target_ticks
                and pop > 0
                and pid_bound
                and not runaway
                and shelter is not None
                and stock is not None
                and self.observer.transport.parser_errors == 0
                and ("supplies_accessible" in playbook.completed or supplies_clear)
                and forbidden_left == 0
            )
            alerts.close(latest_tick)
            checkpoint = save_name or (
                f"rimplayer_gate5_{climate}" if self.autopilot else f"rimplayer_gate4_{climate}"
            )
            saved = await self.saves.save(self.executor, self.observer.state.game_tick, checkpoint)
            row.update(
                {
                    "ok": ok,
                    "end_tick": latest_tick,
                    "ticks_observed": ticks_observed,
                    "target_ticks": target_ticks,
                    "end_population": pop,
                    "pid_bound": pid_bound,
                    "parser_errors": self.observer.transport.parser_errors,
                    "mutation_attempts": self.executor.mutation_attempts,
                    "designation_posts": designation_posts,
                    "result_counts": dict(counts),
                    "last_cycle_already_satisfied_ratio": replay_ratio,
                    "completed_steps": sorted(playbook.completed),
                    "shelter_plan": bool(shelter and shelter.valid),
                    "sleep_plan": bool(shelter and shelter.valid),
                    "food_plan": "food_strategy" in playbook.completed,
                    "growing_viable": bool(farm and farm.valid),
                    "weapons_handled": "weapons_assigned" in playbook.completed,
                    "named_stockpile_count": named_stockpiles,
                    "duplicate_runaway": runaway,
                    "sse_connected": self.observer._sse_connected,
                    "save_name": saved,
                    "last_alive": last_alive,
                    "alerts": alerts.summary(),
                    "route_counts": dict(self.observer.transport.route_counts),
                    "ai_mode": "none",
                    "planner_invoked": False,
                    "food_days": self.observer.state.derived.food_days,
                    "food_band": self.observer.state.derived.food_band.value,
                    "forbidden_supplies_remaining": forbidden_left,
                    "forbidden_food_stacks": self.observer.state.derived.forbidden_food_stacks,
                    "accessible_food_stacks": self.observer.state.derived.accessible_food_stacks,
                    "starving": self.observer.state.derived.starving_colonists,
                    "combat_phase": (
                        self.combat.phase.value if self.combat is not None else "NO_THREAT"
                    ),
                    "combat_waves": self.combat.wave if self.combat is not None else 0,
                    "combat_stand_downs": self.combat.stand_downs if self.combat is not None else 0,
                    "insectoids_on_map": self.observer.state.derived.insectoid_count,
                    "hostile_count": self.observer.state.derived.hostile_count,
                }
            )
            if not ok and row.get("reason") is None:
                row["reason"] = "day0_climate_failed"
            return row
        except (LifecycleError, TimeoutError) as exc:
            row["reason"] = str(exc)
            return row

    async def _confirmed_population_zero(self, poll_seconds: float) -> bool:
        if self.observer.state.derived.living_colonists > 0:
            return False
        if not self._program_playing():
            return False
        for _ in range(2):
            await asyncio.sleep(max(poll_seconds, 0.0))
            state = await self.observer.poll_fast()
            if state.derived.living_colonists > 0:
                return False
            if not self._program_playing():
                return False
        return True

    def _program_playing(self) -> bool:
        game = self.observer.state.raw_fast.get("/api/v1/game/state")
        if isinstance(game, dict):
            return str(game.get("program_state") or "").strip().lower() == "playing"
        return True

    async def _refine_farms(self) -> None:
        state = self.observer.state
        map_id = state.map_id or 0
        updated: list[SpatialCandidate] = []
        locked: dict[str, SpatialCandidate] = {}
        for item in state.candidates:
            # FOOD-THAW-02: a farm refused only by the worst-case zone bound may still be clear per check-zone.
            refinable = item.valid or (
                food_thaw_02_enabled() and any(reason.startswith("zone overlap") for reason in item.reasons)
            )
            if item.name in {"farm_A", "farm_B"} and refinable and item.cells:
                refined = await refine_farm_candidate(
                    self.executor,
                    item,
                    map_id=map_id,
                    tick=state.game_tick,
                )
                updated.append(refined)
                locked[refined.name] = refined
            else:
                updated.append(item)
        state.candidates = updated
        self._locked_farms = locked

    def _restore_farms(self) -> None:
        if not self._locked_farms:
            return
        state = self.observer.state
        state.candidates = [
            self._locked_farms.get(item.name, item) for item in state.candidates
        ]
