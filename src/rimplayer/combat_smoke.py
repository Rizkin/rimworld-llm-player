from __future__ import annotations

import asyncio
import time
from typing import Any

from rimplayer.arbiter import sort_intents
from rimplayer.combat import CombatDirector
from rimplayer.config import Settings, get_settings
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger
from rimplayer.loop import release_combat_if_idle
from rimplayer.map_analyst import MapAnalyst
from rimplayer.medical import medical_intents
from rimplayer.models import ActionClass, ActionResult, CombatPhase, Priority
from rimplayer.observer import Observer
from rimplayer.playbooks.crashlanded import nearest_weapon_id
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState

log = get_logger(__name__)

ACCEPTED = {
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
}

LOAD_CANDIDATES = (
    "rimplayer_gate5_temperate",
    "rimplayer_gate5_arid",
    "rimplayer_gate5_cold",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
)


class CombatSmokeRunner:
    """Gate 6: equip, draft, move, ownership, threat-clear, undraft, medical. No god-mode."""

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
        self.combat = CombatDirector(analyst)
        self._drill_step = "equip_draft"
        self._clear_observations = 0
        self._hostiles_seen = False

    async def run(self, *, poll_seconds: float = 2.0, play_speed: int = 3) -> dict[str, Any]:
        report: dict[str, Any] = {
            "suite": "combat",
            "ok": False,
            "sse_required": False,
            "sse_connected": False,
            "ai_mode": "none",
            "planner_invoked": False,
            "god_mode": False,
        }
        started_wall = time.time()
        try:
            await self.lifecycle.attach_or_cold_start()
            await self.lifecycle.wait_for_api()
            playable = await self.observer.wait_until_playable(
                timeout=15.0,
                lifecycle=False,
                raise_on_timeout=False,
            )
            loaded: str | None = None
            if not playable:
                loaded = await self._load_colony()
                if loaded is None:
                    report["reason"] = "no_playable_colony"
                    return report
            report["loaded_save"] = loaded or "attached"
            verified = self.saves.latest_verified()
            if verified:
                path = self.saves.existing_save_path(verified)
                if path is not None:
                    self.observer.bind_save_config(path)
            baseline = await self.observer.poll_fast()
            await self.observer.poll_config()
            await self.observer.poll_construction()
            await self.observer.poll_strategic(force=True)
            await self.observer.world_cache.ensure(
                self.observer.state.map_id, self.observer.state.starting_tile
            )
            self.analyst.analyze(self.observer.state, self.observer.world_cache)
            pid = rimworld_pid()
            if pid is None or not baseline.observation.bound_to(pid):
                report["reason"] = "stale_pid_at_baseline"
                return report
            if baseline.derived.living_colonists <= 0:
                report["reason"] = "startup_population"
                return report
            await self.executor.execute(
                intent(
                    source="gate6",
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": play_speed}},
                    created_game_tick=baseline.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"gate6:speed:{play_speed}",
                )
            )
            self.executor.arbiter.reset_volatile()
            self.combat.reset()
            demonstrated = {
                "weapon_assignment": False,
                "draft": False,
                "movement": False,
                "ownership": False,
                "threat_clear": False,
                "undraft": False,
                "medical": False,
            }
            result_log: dict[str, str] = {}
            start_tick = self.observer.state.game_tick
            hostiles_now = bool(self.observer.state.hostiles) or bool(
                self.observer.state.derived.hostile_presence
            )
            wall_limit = 600.0 if hostiles_now else 240.0
            last_advance = time.monotonic()
            started = time.time()
            while True:
                if time.time() - started > wall_limit:
                    report["reason"] = "wall_timeout"
                    break
                state = self.observer.state
                await self.observer.poll_construction()
                await self.observer.poll_strategic()
                self.analyst.analyze(state, self.observer.world_cache)
                await dismiss_blocking(self.executor, state)
                if state.hostiles or state.derived.hostile_presence:
                    self._hostiles_seen = True
                    self._clear_observations = 0
                else:
                    self._clear_observations += 1
                if self._hostiles_seen:
                    intents = self.combat.plan(state)
                else:
                    # The drill drafts and holds pawns itself; the director would undraft them
                    # immediately in NO_THREAT (that is the intended live behaviour).
                    state.combat_phase = self.combat.phase
                    intents = self._drill_intents(state)
                medical = medical_intents(state, self.combat.is_drafted)
                intents.extend(medical)
                if not medical:
                    demonstrated["medical"] = True
                    result_log.setdefault("medical", "NO_TARGET")
                for item in sort_intents(intents):
                    result = await self.executor.execute(item)
                    self._note(item, result, demonstrated, result_log)
                snapshot = self.executor.arbiter.snapshot()
                if any(owner == "combat" for owner in snapshot.values()):
                    demonstrated["ownership"] = True
                release_combat_if_idle(self.combat, state, self.executor)
                if self._weapons_ready(state):
                    demonstrated["weapon_assignment"] = True
                    result_log.setdefault("weapon_assignment", "already_equipped_or_no_target")
                if self._hostiles_seen and self.combat.phase in {
                    CombatPhase.THREAT_CLEAR,
                    CombatPhase.RECOVERY,
                    CombatPhase.NO_THREAT,
                }:
                    demonstrated["threat_clear"] = True
                    result_log.setdefault("threat_clear", self.combat.phase.value)
                if not self._hostiles_seen and self._clear_observations >= 3:
                    demonstrated["threat_clear"] = True
                    result_log.setdefault("threat_clear", "no_hostiles_safe_window")
                await asyncio.sleep(poll_seconds)
                state = await self.observer.poll_fast()
                if rimworld_pid() != pid or not state.observation.bound_to(pid):
                    report["reason"] = "stale_pid"
                    break
                if state.derived.living_colonists <= 0:
                    report["reason"] = "population_zero"
                    break
                if state.game_tick > start_tick:
                    last_advance = time.monotonic()
                if time.monotonic() - last_advance >= 90.0:
                    report["reason"] = "tick_stalled"
                    break
                if all(demonstrated.values()):
                    break
            saved = await self.saves.save(
                self.executor, self.observer.state.game_tick, "rimplayer_gate6_combat"
            )
            missing = [name for name, done in demonstrated.items() if not done]
            ok = (
                report.get("reason") is None
                and not missing
                and self.observer.state.derived.living_colonists > 0
                and not self.observer._sse_connected
            )
            report.update(
                {
                    "ok": ok,
                    "demonstrated": demonstrated,
                    "result_log": result_log,
                    "hostiles_seen": self._hostiles_seen,
                    "combat_phase": self.combat.phase.value,
                    "ownership": self.executor.arbiter.snapshot(),
                    "population": self.observer.state.derived.living_colonists,
                    "parser_errors": self.observer.transport.parser_errors,
                    "mutation_attempts": self.executor.mutation_attempts,
                    "sse_connected": self.observer._sse_connected,
                    "save_name": saved,
                    "start_tick": start_tick,
                    "end_tick": self.observer.state.game_tick,
                    "drill_step": self._drill_step,
                }
            )
            if not ok and report.get("reason") is None:
                report["reason"] = f"missing:{','.join(missing)}" if missing else "combat_smoke_failed"
            return report
        except (LifecycleError, TimeoutError) as exc:
            report["reason"] = str(exc)
            return report
        finally:
            report["elapsed_s"] = round(time.time() - started_wall, 3)

    async def _load_colony(self) -> str | None:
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

    def _weapons_ready(self, state: ColonyState) -> bool:
        living = state.living()
        if not living:
            return False
        if any(pawn.get("equipment") for pawn in living):
            return True
        return not any(nearest_weapon_id(state, pawn) for pawn in living)

    def _drill_intents(self, state: ColonyState) -> list[ActionIntent]:
        tick = state.game_tick
        fighters = self.combat.fighters(state)
        intents: list[ActionIntent] = []
        if self._drill_step == "equip_draft":
            intents.extend(self.combat.equip_intents(state, fighters, tick))
            for pawn in fighters:
                pawn_id = int(pawn.get("id") or 0)
                if not pawn_id:
                    continue
                if not self.combat.is_drafted(pawn):
                    intents.append(
                        intent(
                            source="combat",
                            priority=Priority.P2_COMBAT,
                            kind="set_draft",
                            semantic="set_draft",
                            args={"body": {"pawn_id": pawn_id, "is_drafted": True}},
                            created_game_tick=tick,
                            target_pawn_ids=[pawn_id],
                            idempotency_key=f"draft:{pawn_id}:on",
                        )
                    )
            fighter_ids = [int(p.get("id") or 0) for p in fighters if int(p.get("id") or 0)]
            if not fighter_ids or all(
                self.combat.is_drafted(p) for p in fighters if int(p.get("id") or 0)
            ):
                self._drill_step = "rally"
        elif self._drill_step == "rally":
            rally = self.analyst.candidate(state, "defense_rally_A")
            if rally and rally.cells:
                cell = rally.cells[0]
                for pawn in fighters:
                    pawn_id = int(pawn.get("id") or 0)
                    if not pawn_id:
                        continue
                    intents.append(
                        intent(
                            source="combat",
                            priority=Priority.P2_COMBAT,
                            kind="goto",
                            semantic="goto",
                            args={
                                "body": {
                                    "pawn_id": pawn_id,
                                    "job_def": "Goto",
                                    "target_position": cell,
                                }
                            },
                            created_game_tick=tick,
                            target_pawn_ids=[pawn_id],
                            action_class=ActionClass.JOB,
                            idempotency_key=f"rally:{pawn_id}:{cell['x']}:{cell['z']}",
                        )
                    )
            self._drill_step = "hold"
        elif self._drill_step == "hold":
            if self._clear_observations >= 3:
                self._drill_step = "undraft"
        elif self._drill_step == "undraft":
            for pawn in state.living():
                pawn_id = int(pawn.get("id") or 0)
                if pawn_id and self.combat.is_drafted(pawn):
                    intents.append(
                        intent(
                            source="combat",
                            priority=Priority.P2_COMBAT,
                            kind="set_draft",
                            semantic="set_draft",
                            args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
                            created_game_tick=tick,
                            target_pawn_ids=[pawn_id],
                            idempotency_key=f"draft:{pawn_id}:off",
                        )
                    )
            if not intents:
                self._drill_step = "done"
        return intents

    def _note(
        self,
        item: ActionIntent,
        result: ActionResult,
        demonstrated: dict[str, bool],
        result_log: dict[str, str],
    ) -> None:
        accepted = result in ACCEPTED
        self.combat.note_draft_result(item, result)
        if item.kind == "equip" and accepted:
            demonstrated["weapon_assignment"] = True
            result_log["weapon_assignment"] = result.value
        if item.kind == "set_draft" and item.args.get("body", {}).get("is_drafted") is True and accepted:
            demonstrated["draft"] = True
            result_log["draft"] = result.value
        if item.kind == "set_draft" and item.args.get("body", {}).get("is_drafted") is False:
            posted = result in {
                ActionResult.SUCCESS,
                ActionResult.ACCEPTED_PENDING,
                ActionResult.PARTIAL_ACCEPTANCE,
            }
            if posted:
                demonstrated["undraft"] = True
                result_log["undraft"] = result.value
                self._drill_step = "done"
        if item.kind == "goto" and accepted:
            demonstrated["movement"] = True
            result_log["movement"] = result.value
        if item.kind == "medical_tend" and accepted:
            demonstrated["medical"] = True
            result_log["medical"] = result.value
        if item.kind == "bed_rest" and accepted:
            demonstrated["medical"] = True
            result_log.setdefault("medical", result.value)
