from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.observer import Observer
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState
from rimplayer.verification import zone_matches_name

log = get_logger(__name__)

STOCKPILE_ROUTE = "/api/v1/map/zone/stockpile"
ZONE_NAME = "gate3_replay"
PLACEMENT_OFFSETS = ((4, 1), (6, 3), (-5, 2))
RECT_SIZE = 2
MAX_CREATE_ATTEMPTS = 3
ZONE_APPEAR_POLLS = 5
ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
}
RETRYABLE_CREATE = {
    ActionResult.REJECTED,
    ActionResult.FAILED_VERIFIED,
    ActionResult.UNKNOWN_RESULT,
}


def offset_rect(
    x: int, z: int, dx: int, dz: int, size: int
) -> tuple[dict[str, int], dict[str, int]]:
    return (
        {"x": x + dx, "y": 0, "z": z + dz},
        {"x": x + dx + size, "y": 0, "z": z + dz + size},
    )


def named_zones(zones: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [zone for zone in zones if zone_matches_name(zone, name)]


def colonist_xz(state: ColonyState) -> tuple[int, int] | None:
    for pawn in state.living():
        pos = pawn.get("position") or pawn.get("pos") or {}
        if isinstance(pos, dict) and pos.get("x") is not None:
            return int(pos["x"]), int(pos.get("z") or 0)
    positions = state.raw_fast.get("/api/v1/colonists/positions")
    if isinstance(positions, list):
        for item in positions:
            if not isinstance(item, dict) or item.get("x") is None:
                continue
            return int(item["x"]), int(item.get("z") or 0)
    return None


def stockpile_intent(
    *,
    name: str,
    map_id: int,
    point_a: dict[str, int],
    point_b: dict[str, int],
    tick: int,
    idempotency_key: str,
) -> ActionIntent:
    return intent(
        source="gate3",
        priority=Priority.P7_MAINTENANCE,
        kind="stockpile_create",
        semantic="stockpile_create",
        args={"body": {"map_id": map_id, "point_a": point_a, "point_b": point_b, "name": name}},
        created_game_tick=tick,
        action_class=ActionClass.DESIGNATION,
        idempotency_key=idempotency_key,
    )


class ReplayRunner:
    """Gate 3: live equivalent-intent replay. One writer, no duplicate stockpile."""

    def __init__(
        self,
        observer: Observer,
        lifecycle: Lifecycle,
        executor: ActionExecutor,
        saves: SaveManager,
        ledger: Ledger,
        settings: Settings | None = None,
    ) -> None:
        self.observer = observer
        self.lifecycle = lifecycle
        self.executor = executor
        self.saves = saves
        self.ledger = ledger
        self.settings = settings or get_settings()

    def _stockpile_posts(self) -> int:
        return int(self.observer.transport.route_counts.get(STOCKPILE_ROUTE, 0))

    async def _wait_named_zone(self, name: str, *, wait_s: float) -> list[dict[str, Any]]:
        found = named_zones(self.observer.state.zones, name)
        if found:
            return found
        for _ in range(ZONE_APPEAR_POLLS):
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            await self.observer.poll_construction()
            found = named_zones(self.observer.state.zones, name)
            if found:
                return found
        return []

    async def run(self, *, zone_appear_wait_s: float = 0.4) -> dict[str, Any]:
        report: dict[str, Any] = {
            "suite": "replay",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "parser_errors": 0,
            "unhandled_errors": 0,
            "stockpile_posts": 0,
            "named_zone_count": 0,
            "zone_name": ZONE_NAME,
            "bills": "NOT_RUN",
            "blueprint": "NOT_RUN",
        }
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
            await self.observer.poll_construction()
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
            map_id = int(self.observer.state.map_id if self.observer.state.map_id is not None else 0)
            report["start_tick"] = baseline.game_tick
            report["start_pid"] = start_pid
            report["start_map_id"] = map_id
            report["start_population"] = baseline.derived.living_colonists
            report["zones_before"] = list(self.observer.state.zones)
            self.observer.transport.reset_request_stats()
            self.executor.mutation_attempts = 0

            create = await self._create_or_reuse(
                map_id=map_id,
                tick=self.observer.state.game_tick,
                wait_s=zone_appear_wait_s,
            )
            report["create"] = create
            if not create.get("ok"):
                report["reason"] = create.get("reason") or "create_failed"
                return report
            posts_after_create = self._stockpile_posts()
            report["stockpile_posts_after_create"] = posts_after_create

            body = create["body"]
            same = stockpile_intent(
                name=ZONE_NAME,
                map_id=map_id,
                point_a=body["point_a"],
                point_b=body["point_b"],
                tick=self.observer.state.game_tick,
                idempotency_key="gate3:stockpile:create",
            )
            same_result = await self.executor.execute(same)
            report["same_key_result"] = same_result.value
            report["stockpile_posts_after_same_key"] = self._stockpile_posts()
            if same_result != ActionResult.ALREADY_SATISFIED:
                report["reason"] = "same_key_not_already_satisfied"
                return report
            if self._stockpile_posts() != posts_after_create:
                report["reason"] = "same_key_posted"
                return report

            equiv = stockpile_intent(
                name=ZONE_NAME,
                map_id=map_id,
                point_a=body["point_a"],
                point_b=body["point_b"],
                tick=self.observer.state.game_tick,
                idempotency_key="gate3:stockpile:equiv",
            )
            equiv_result = await self.executor.execute(equiv)
            report["equivalent_key_result"] = equiv_result.value
            report["stockpile_posts_after_equiv"] = self._stockpile_posts()
            if equiv_result != ActionResult.ALREADY_SATISFIED:
                report["reason"] = "equivalent_key_not_already_satisfied"
                return report
            if self._stockpile_posts() != posts_after_create:
                report["reason"] = "equivalent_key_posted"
                return report

            await self.observer.poll_construction()
            named = named_zones(self.observer.state.zones, ZONE_NAME)
            report["named_zone_count"] = len(named)
            report["zones_after"] = list(self.observer.state.zones)
            if len(named) != 1:
                report["reason"] = "duplicate_or_missing_zone"
                return report

            run_id = self.ledger.start_run(ai_mode=self.settings.ai_mode.value)
            timeline = self.ledger.start_timeline(run_id)
            self.ledger.add_pending(
                intent_id="gate3-stale",
                run_id=run_id,
                timeline_id=timeline,
                kind="stockpile_create",
                semantic="stockpile_create",
                args=body,
                created_game_tick=self.observer.state.game_tick,
                deadline_game_tick=self.observer.state.game_tick + 15000,
            )
            pending_before = self.ledger.list_pending(timeline)
            self.ledger.invalidate_future_state(timeline)
            pending_after = self.ledger.list_pending(timeline)
            report["rollback"] = {
                "pending_before": len(pending_before),
                "pending_after": len(pending_after),
            }
            if not pending_before or pending_after:
                report["reason"] = "stale_rollback"
                return report

            pid_bound = rimworld_pid() == start_pid and bool(
                self.observer.state.observation.bound_to(start_pid)
            )
            parser_errors = self.observer.transport.parser_errors
            ok = (
                pid_bound
                and parser_errors == 0
                and int(report["unhandled_errors"]) == 0
                and len(named) == 1
                and same_result == ActionResult.ALREADY_SATISFIED
                and equiv_result == ActionResult.ALREADY_SATISFIED
                and self._stockpile_posts() == posts_after_create
                and not self.observer._sse_connected
            )
            report.update(
                {
                    "ok": ok,
                    "pid_bound": pid_bound,
                    "parser_errors": parser_errors,
                    "sse_connected": self.observer._sse_connected,
                    "mutation_attempts": self.executor.mutation_attempts,
                    "stockpile_posts": self._stockpile_posts(),
                    "route_counts": dict(self.observer.transport.route_counts),
                    "run_id": run_id,
                }
            )
            if not ok and report.get("reason") is None:
                report["reason"] = "replay_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["unhandled_errors"] = int(report["unhandled_errors"]) + 1
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started_wall, 3)
            report["stockpile_posts"] = self._stockpile_posts()
            report["sse_connected"] = self.observer._sse_connected

    async def _create_or_reuse(
        self,
        *,
        map_id: int,
        tick: int,
        wait_s: float,
    ) -> dict[str, Any]:
        existing = named_zones(self.observer.state.zones, ZONE_NAME)
        cell = colonist_xz(self.observer.state)
        if existing:
            zone = existing[0]
            body = {
                "map_id": map_id,
                "point_a": {"x": 0, "y": 0, "z": 0},
                "point_b": {"x": 2, "y": 0, "z": 2},
                "name": ZONE_NAME,
            }
            if cell is not None:
                a, b = offset_rect(cell[0], cell[1], PLACEMENT_OFFSETS[0][0], PLACEMENT_OFFSETS[0][1], RECT_SIZE)
                body["point_a"] = a
                body["point_b"] = b
            return {
                "ok": True,
                "created": False,
                "result": ActionResult.ALREADY_SATISFIED.value,
                "reason": "preexisting",
                "body": body,
                "zone": zone,
            }
        if cell is None:
            return {"ok": False, "reason": "no_colonist_cell"}
        last_result: ActionResult | None = None
        last_error: str | None = None
        last_body: dict[str, Any] | None = None
        for dx, dz in PLACEMENT_OFFSETS[:MAX_CREATE_ATTEMPTS]:
            a, b = offset_rect(cell[0], cell[1], dx, dz, RECT_SIZE)
            last_body = {"map_id": map_id, "point_a": a, "point_b": b, "name": ZONE_NAME}
            item = stockpile_intent(
                name=ZONE_NAME,
                map_id=map_id,
                point_a=a,
                point_b=b,
                tick=tick,
                idempotency_key="gate3:stockpile:create",
            )
            last_result = await self.executor.execute(item)
            last_error = self.executor.last_api_error
            log.info("gate3 stockpile create result=%s offset=(%s,%s)", last_result, dx, dz)
            if last_result in ACCEPTED:
                found = await self._wait_named_zone(ZONE_NAME, wait_s=wait_s)
                if not found:
                    return {
                        "ok": False,
                        "created": True,
                        "result": last_result.value,
                        "reason": "zone_not_listed_after_create",
                        "body": last_body,
                        "zones": list(self.observer.state.zones),
                        "api_error": last_error,
                    }
                return {
                    "ok": True,
                    "created": last_result != ActionResult.ALREADY_SATISFIED,
                    "result": last_result.value,
                    "body": last_body,
                    "zone": found[0],
                    "api_error": last_error,
                }
            if last_result not in RETRYABLE_CREATE:
                break
        return {
            "ok": False,
            "created": False,
            "result": last_result.value if last_result else None,
            "reason": "create_rejected",
            "body": last_body,
            "api_error": last_error,
        }
