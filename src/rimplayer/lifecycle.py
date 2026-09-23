from __future__ import annotations

import asyncio

from rimplayer.config import Settings, difficulty_def_name_for_start, get_settings
from rimplayer.dialogs import (
    blocking_startup_windows,
    confirmable_startup_types,
    dismiss_blocking,
    window_content,
    window_type_name,
)
from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.launcher import (
    IsolatedSession,
    Launcher,
    focus_rimworld_window,
    rimworld_pid,
    rimworld_pids,
)
from rimplayer.logging import get_logger
from rimplayer.models import ActionClass, ActionResult, LifecyclePhase, Priority, SessionProvenance
from rimplayer.observer import Observer
from rimplayer.queue_health import QueueHealthState
from rimplayer.saves import SaveManager, save_file_fingerprint
from rimplayer.transport import Transport

log = get_logger(__name__)


def start_game_bounced(seen: list[str], *, playable: bool, tile_ok: bool) -> bool:
    """Live: start_game can return Playing on the wrong tile without MapInitializing."""
    if not playable or tile_ok:
        return False
    return "mapinitializing" not in {item.lower() for item in seen}

API_WAIT_SECONDS = 90.0
START_WAIT_SECONDS = 180.0
TICK_ADVANCE_SECONDS = 45.0


class LifecycleError(RuntimeError):
    pass


def _is_randy(storyteller: object) -> bool:
    return "randy" in str(storyteller or "").lower()


def _is_adventure(difficulty: object) -> bool:
    text = str(difficulty or "").strip().lower()
    if not text:
        return False
    if "adventure" in text:
        return True
    # Core DifficultyDef Medium label is "adventure story".
    return text == "medium"


def _normalize_storyteller(storyteller: object) -> str | None:
    text = str(storyteller or "").strip().lower()
    if not text:
        return None
    if "randy" in text:
        return "randy"
    if "phoebe" in text:
        return "phoebe"
    if "cassandra" in text:
        return "cassandra"
    return text


def _normalize_difficulty(difficulty: object) -> str | None:
    text = str(difficulty or "").strip().lower()
    if not text:
        return None
    if "adventure" in text or text == "medium":
        return "adventure story"
    return text


class Lifecycle:
    def __init__(
        self,
        transport: Transport,
        observer: Observer,
        executor: ActionExecutor,
        launcher: Launcher,
        saves: SaveManager,
        settings: Settings | None = None,
    ) -> None:
        self.transport = transport
        self.observer = observer
        self.executor = executor
        self.launcher = launcher
        self.saves = saves
        self.settings = settings or get_settings()
        self.session: IsolatedSession | None = None
        self.relaunch_attempts = 0

    def _record_lifecycle_failure(
        self,
        *,
        category: str,
        operation: str,
        exc: BaseException,
        message: str | None = None,
    ) -> None:
        from rimplayer.failures import record_exception

        ledger = getattr(self.saves, "ledger", None) or getattr(self.executor, "ledger", None)
        ctx = getattr(self.executor, "context", None)
        record_exception(
            ledger,
            component="lifecycle",
            category=category,
            message=message or f"{type(exc).__name__}: {exc}",
            run_id=getattr(ctx, "run_id", None) or getattr(self.saves, "run_id", None),
            timeline_id=getattr(ctx, "timeline_id", None) or getattr(self.saves, "timeline_id", None),
            game_tick=self.observer.state.game_tick if self.observer is not None else None,
            exc=exc,
            operation=operation,
            recoverable=True,
        )

    def _phase(self, cycle: int | None, phase: str, **fields: object) -> None:
        extras = " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)
        if cycle is None:
            log.info("phase=%s %s", phase, extras.strip())
            return
        log.info("cycle=%s phase=%s %s", cycle, phase, extras.strip())

    def begin_exclusive(self) -> None:
        if self.transport is not None:
            self.transport.lifecycle_exclusive = True
            self.transport.queue_health.reset()
        if self.observer is not None:
            self.observer.pause()

    def end_exclusive(self) -> None:
        if self.observer is not None:
            self.observer.resume()
        if self.transport is not None:
            self.transport.lifecycle_exclusive = False

    def _lifecycle_poll(self) -> bool:
        return bool(self.transport is not None and self.transport.lifecycle_exclusive)

    async def wait_for_api(self, timeout: float = API_WAIT_SECONDS) -> None:
        exclusive = self._lifecycle_poll()
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            health = self.transport.queue_health
            if not exclusive and not health.allows_traffic(health_probe=True):
                await asyncio.sleep(min(1.0, health.remaining_backoff() or 1.0))
                continue
            result = await self.transport.request(
                "GET",
                "/api/v1/version",
                timeout=5.0,
                max_read_retries=0,
                health_probe=True,
                lifecycle=True,
                quiet_network=True,
            )
            if result.ok:
                return
            if not exclusive and health.state == QueueHealthState.SUSPECTED_WEDGED:
                if health.health_probes_since_wedge >= 1 and health.remaining_backoff() == 0:
                    raise LifecycleError("RIMAPI queue suspected wedged")
                await asyncio.sleep(health.remaining_backoff() or health.backoff_seconds)
                continue
            await asyncio.sleep(1.5)
        raise LifecycleError("timed out waiting for RIMAPI")

    def classify_phase(self) -> LifecyclePhase:
        session = self.session
        if session is None or not self.launcher.process_running(session):
            api_guess = self.observer.state.raw_fast.get("/api/v1/version")
            if api_guess:
                return LifecyclePhase.API_HUNG
            return LifecyclePhase.PROCESS_ABSENT
        if self.observer.state.raw_fast.get("/api/v1/game/state"):
            return LifecyclePhase.MAP_LOADED
        windows = self.observer.state.windows
        if any("world" in str(item).lower() for item in windows):
            return LifecyclePhase.WORLD_GENERATION
        if self.observer.state.raw_fast.get("/api/v1/version") is not None:
            return LifecyclePhase.MAIN_MENU
        return LifecyclePhase.PROCESS_PRESENT_API_ABSENT

    async def attach_or_cold_start(
        self,
        provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST,
    ) -> IsolatedSession:
        try:
            session = self.launcher.create_session(provenance)
            self.session = session
            if self.launcher.process_running(session):
                log.info("attaching to running RimWorld process")
                session.pid = rimworld_pid()
                focus_rimworld_window()
                await self.wait_for_api()
                playable = await self.observer.wait_until_playable(
                    timeout=8.0,
                    lifecycle=self._lifecycle_poll(),
                    raise_on_timeout=False,
                )
                if playable:
                    await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
                return session
            return await self.cold_start(provenance)
        except Exception as exc:
            self._record_lifecycle_failure(
                category="LIFECYCLE_LAUNCH",
                operation="launch",
                exc=exc,
            )
            raise

    async def cold_start(
        self,
        provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST,
    ) -> IsolatedSession:
        session = self.launcher.create_session(provenance)
        self.session = session
        self.launcher.launch(session)
        await self._wait_new_pid(session)
        focus_rimworld_window()
        await self.wait_for_api()
        playable = await self.observer.wait_until_playable(
            timeout=8.0,
            lifecycle=self._lifecycle_poll(),
            raise_on_timeout=False,
        )
        if playable:
            await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
        return session

    async def _wait_new_pid(self, session: IsolatedSession, timeout: float = 30.0) -> int | None:
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            pid = rimworld_pid()
            if pid is not None:
                session.pid = pid
                return pid
            await asyncio.sleep(0.5)
        session.pid = rimworld_pid()
        return session.pid

    async def start_or_load_colony(self, save_name: str | None = None) -> None:
        if save_name:
            await self.saves.load(save_name, self.executor)
            await self._wait_map_loaded()
            path = self.saves.existing_save_path(save_name)
            if path is not None:
                self.observer.bind_save_config(path)
            return
        settings = self.settings
        difficulty = difficulty_def_name_for_start(settings)
        await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={
                    "body": {
                        "storyteller_name": settings.storyteller,
                        "difficulty_name": difficulty,
                        "map_size": settings.map_size,
                        "permadeath": False,
                    }
                },
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
            )
        )
        await self._wait_map_loaded()

    async def start_new_colony(
        self,
        *,
        world_seed: str,
        starting_tile: str,
        planet_coverage: float = 0.3,
    ) -> ActionResult:
        """Start a Crashlanded game from the main menu. Never uses devquick.

        Live: POST /game/start while Playing left program_state=NotInitialized with no map.
        Go to main menu first, then start, then wait for Playing.
        """
        settings = self.settings
        difficulty = difficulty_def_name_for_start(settings)
        body = {
            "storyteller_name": settings.storyteller,
            "difficulty_name": difficulty,
            "map_size": settings.map_size,
            "permadeath": False,
            "planet_coverage": planet_coverage,
            "world_seed": world_seed,
            "starting_tile": str(starting_tile),
            # Documented POST /game/start example. Live InitGameFromConfiguration
            # Int32.Parse(null) when this string is omitted.
            "starting_season": "2",
            "overall_rainfall": 2,
            "overall_temperature": 2,
            "overall_population": 2,
            "landmark_density": 2,
        }
        program = (await self._current_program_state()).lower()
        seen = [program] if program else []
        if program == "playing":
            await self.executor.execute(
                intent(
                    source="lifecycle",
                    priority=Priority.P0_LIFECYCLE,
                    kind="main_menu",
                    semantic="main_menu",
                    args={},
                    created_game_tick=0,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"main-menu:{world_seed}:{starting_tile}",
                )
            )
            menu_state = await self._wait_until_not_playing()
            log.info("main menu program_state=%s before start_game tile=%s", menu_state, starting_tile)
            seen.append(menu_state.lower())
        posted = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={"body": body},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"start:{world_seed}:{starting_tile}",
            )
        )
        log.info(
            "start_game tile=%s posted=%s difficulty_name=%s error=%s",
            starting_tile,
            posted,
            difficulty,
            self.executor.last_api_error,
        )
        if posted not in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
            return posted
        verified = await self._wait_new_game_ready(
            expected_tile=str(starting_tile),
            seen=seen,
            timeout=300.0,
        )
        if verified:
            return ActionResult.SUCCESS
        retry_menu = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="main_menu",
                semantic="main_menu",
                args={},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"main-menu-retry:{world_seed}:{starting_tile}",
            )
        )
        log.info("start_game retry main_menu result=%s tile=%s", retry_menu, starting_tile)
        await self._wait_until_not_playing()
        posted = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="start_game",
                semantic="start_game",
                args={"body": body},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"start-retry:{world_seed}:{starting_tile}",
            )
        )
        log.info(
            "start_game retry tile=%s posted=%s error=%s",
            starting_tile,
            posted,
            self.executor.last_api_error,
        )
        if posted not in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
            return posted
        verified = await self._wait_new_game_ready(
            expected_tile=str(starting_tile),
            seen=[(await self._current_program_state()).lower()],
            timeout=300.0,
        )
        if not verified:
            return ActionResult.FAILED_VERIFIED
        return ActionResult.SUCCESS

    async def _list_windows(self) -> list[dict[str, object]]:
        windows = await self.transport.request(
            "GET",
            "/api/v1/ui/windows",
            lifecycle=self._lifecycle_poll(),
        )
        data = windows.envelope.data if windows.envelope else None
        rows = data if isinstance(data, list) else []
        return [item for item in rows if isinstance(item, dict)]

    async def _confirm_startup_dialogs(self, windows: list[dict[str, object]]) -> None:
        types = confirmable_startup_types(windows)
        if not types:
            return
        await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="close_window",
                semantic="close_window",
                args={"body": {"window_types": types, "force_pause_only": True}},
                created_game_tick=self.observer.state.game_tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"start-confirm:{self.observer.state.game_tick}:{','.join(types)}",
            )
        )

    async def _wait_new_game_ready(
        self,
        *,
        expected_tile: str,
        seen: list[str],
        timeout: float,
    ) -> bool:
        """ACCEPTED_PENDING is not success. Require NotInitialized → (MapInitializing) → Playing + tile."""
        deadline = asyncio.get_event_loop().time() + timeout
        self.observer.world_cache.invalidate()
        while asyncio.get_event_loop().time() < deadline:
            windows = await self._list_windows()
            blocked = blocking_startup_windows(windows)
            if blocked:
                sample = blocked[0]
                log.warning(
                    "start_game blocked by %s content=%s tile=%s",
                    window_type_name(sample),
                    window_content(sample) or "<no text fields on /ui/windows>",
                    expected_tile,
                )
                return False
            await self._confirm_startup_dialogs(windows)
            playable = await self.observer.wait_until_playable(
                timeout=min(12.0, max(1.0, deadline - asyncio.get_event_loop().time())),
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=False,
            )
            game = self.observer.state.raw_fast.get("/api/v1/game/state")
            program = ""
            if isinstance(game, dict):
                program = str(game.get("program_state") or "").strip().lower()
            if program and (not seen or seen[-1] != program):
                seen.append(program)
            if not playable:
                continue
            await self.observer.poll_config(lifecycle=self._lifecycle_poll())
            actual_tile = str(self.observer.state.starting_tile or "")
            map_ok = self.observer.state.map_id is not None
            tile_ok = actual_tile == str(expected_tile)
            log.info(
                "start_game states=%s tile_expected=%s tile_actual=%s map_id=%s",
                seen,
                expected_tile,
                actual_tile,
                self.observer.state.map_id,
            )
            if start_game_bounced(seen, playable=True, tile_ok=tile_ok):
                log.warning(
                    "start_game bounced without MapInitializing tile_expected=%s tile_actual=%s",
                    expected_tile,
                    actual_tile,
                )
                return False
            if map_ok and tile_ok and "playing" in seen:
                try:
                    await self._wait_map_loaded(
                        timeout=min(60.0, max(5.0, deadline - asyncio.get_event_loop().time()))
                    )
                except LifecycleError as exc:
                    log.warning("start_game playable but map load failed: %s", exc)
                    return False
                return True
        log.warning("start_game never reached Playing+tile states=%s tile=%s", seen, expected_tile)
        return False

    async def _current_program_state(self) -> str:
        result = await self.transport.request(
            "GET",
            "/api/v1/game/state",
            lifecycle=self._lifecycle_poll(),
            quiet_network=True,
        )
        data = result.envelope.data if result.envelope else None
        if isinstance(data, dict):
            return str(data.get("program_state") or "")
        return ""

    async def _wait_until_not_playing(self, timeout: float = 45.0) -> str:
        deadline = asyncio.get_event_loop().time() + timeout
        latest = await self._current_program_state()
        while asyncio.get_event_loop().time() < deadline:
            latest = await self._current_program_state()
            if latest.strip().lower() not in {"", "playing"}:
                return latest
            await asyncio.sleep(1.0)
        return latest

    async def _wait_map_loaded(self, timeout: float = START_WAIT_SECONDS) -> None:
        try:
            await self.observer.wait_until_playable(
                timeout=timeout,
                lifecycle=self._lifecycle_poll(),
                raise_on_timeout=True,
            )
        except TimeoutError as exc:
            raise LifecycleError(str(exc)) from exc
        await self.observer.poll_fast(lifecycle=self._lifecycle_poll())
        if self.observer.state.derived.living_colonists > 0:
            return
        raise LifecycleError("timed out waiting for map load")

    async def verify_startup(
        self,
        *,
        lifecycle: bool = False,
        required_pid: int | None = None,
        min_tick: int | None = None,
    ) -> dict[str, object]:
        state = await self.observer.poll_fast(lifecycle=lifecycle or self._lifecycle_poll())
        await self.observer.poll_config(lifecycle=lifecycle or self._lifecycle_poll())
        state = self.observer.state
        if not lifecycle:
            await self.observer.poll_strategic(force=True, lifecycle=self._lifecycle_poll())
        observation = state.observation
        pid_ok = required_pid is None or observation.bound_to(
            required_pid, min_tick=min_tick or 0
        )
        report: dict[str, object] = {
            "player_map": state.map_id is not None or bool(state.raw_fast.get("/api/v1/game/state")),
            "starting_population_viable": state.derived.living_colonists > 0,
            "storyteller": state.storyteller,
            "difficulty": state.difficulty,
            "world_seed": state.world_seed,
            "world_seed_source": state.world_seed_source,
            "tile": state.starting_tile,
            "difficulty_source": state.difficulty_source,
            "fresh": observation.fresh,
            "observation_pid": observation.process_pid,
            "observation_tick": observation.observed_game_tick,
            "pid_bound": pid_ok,
            "blocking_dialog": any(
                item.get("force_pause") for item in state.windows if isinstance(item, dict)
            ),
        }
        if required_pid is not None and not pid_ok:
            report["stale_observation"] = True
        return report

    async def restart_and_load(self, save_name: str) -> None:
        if self.relaunch_attempts >= self.settings.max_rimworld_relaunch_attempts:
            raise LifecycleError("relaunch attempts exhausted")
        held = self._lifecycle_poll()
        if not held:
            self.begin_exclusive()
        try:
            try:
                await self._stop_rimworld()
                self.relaunch_attempts += 1
                if self.observer is not None:
                    self.observer.invalidate()
                await self.cold_start(
                    self.session.provenance if self.session else SessionProvenance.BOT_DISPOSABLE_TEST
                )
                await self.saves.load(save_name, self.executor)
                path = self.saves.existing_save_path(save_name)
                if path is not None:
                    self.observer.bind_save_config(path)
                await self._wait_map_loaded()
            except Exception as exc:
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RESTART",
                    operation="restart",
                    exc=exc,
                )
                raise
        finally:
            if not held:
                self.end_exclusive()

    async def _stop_rimworld(self) -> None:
        if self.session is None or not self.launcher.process_running(self.session):
            return
        try:
            await self.wait_for_api(timeout=60.0)
        except LifecycleError:
            log.warning("API not ready after save; posting quit anyway")
        await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="quit_game",
                semantic="quit_game",
                args={"body": {}},
                created_game_tick=self.observer.state.game_tick,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"quit:{self.observer.state.game_tick}",
            )
        )
        deadline = asyncio.get_event_loop().time() + 90.0
        while asyncio.get_event_loop().time() < deadline:
            if not self.launcher.process_running(self.session) and not rimworld_pids():
                await asyncio.sleep(2.0)
                return
            await asyncio.sleep(0.5)
        self.launcher.terminate(self.session)
        extra = asyncio.get_event_loop().time() + 15.0
        while asyncio.get_event_loop().time() < extra:
            if not self.launcher.process_running(self.session) and not rimworld_pids():
                await asyncio.sleep(2.0)
                return
            await asyncio.sleep(0.5)
        raise LifecycleError("could not stop RimWorld process")

    async def recover(self) -> None:
        health = self.transport.queue_health
        if not health.recovery_attempted:
            try:
                outcome = await self.recover_queue()
            except Exception as exc:
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RECOVER",
                    operation="recover",
                    exc=exc,
                )
                raise
            if outcome in {"healthy", "reloaded"}:
                return
            if outcome == "failed_no_save":
                err = LifecycleError("no verified save for queue recovery")
                self._record_lifecycle_failure(
                    category="LIFECYCLE_RECOVER",
                    operation="recover",
                    exc=err,
                )
                raise err
        verified = self.saves.latest_verified()
        if verified is None:
            err = LifecycleError("no verified save for recovery")
            self._record_lifecycle_failure(
                category="LIFECYCLE_RECOVER",
                operation="recover",
                exc=err,
            )
            raise err
        await self.restart_and_load(verified)

    async def recover_queue(self) -> str:
        """Backoff, one health probe, then map reload before process restart."""
        health = self.transport.queue_health
        wait = health.remaining_backoff()
        log.info(
            "queue recovery backoff %.1fs last=%s %s mutation=%s",
            wait,
            health.last_method,
            health.last_route,
            health.last_was_mutation,
        )
        if wait > 0:
            await asyncio.sleep(wait)
        probe = await self.transport.request(
            "GET",
            "/api/v1/version",
            timeout=5.0,
            max_read_retries=0,
            health_probe=True,
            lifecycle=self._lifecycle_poll(),
        )
        if probe.ok:
            return "healthy"
        health.recovery_attempted = True
        verified = self.saves.latest_verified()
        process_up = self.session is not None and self.launcher.process_running(self.session)
        if verified and process_up:
            reloaded = await self._try_map_reload(verified)
            if reloaded:
                try:
                    await self.wait_for_api(timeout=30.0)
                    return "reloaded"
                except LifecycleError:
                    log.warning("map reload did not restore RIMAPI")
            return "failed_restart"
        if not verified:
            log.warning("queue wedged with no verified save; not restarting RimWorld")
            return "failed_no_save"
        return "failed_restart"

    async def _try_map_reload(self, save_name: str) -> bool:
        self.transport.queue_health.allow_next_recovery_request()
        result = await self.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="load_game",
                semantic="load_game",
                args={"body": {"file_name": save_name, "skip_mod_mismatch": True}},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"queue-reload:{save_name}",
            )
        )
        return result in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}

    async def _wait_tick_advance(self, pid: int, start_tick: int) -> int:
        if self.observer.state.paused:
            await self.executor.execute(
                intent(
                    source="lifecycle",
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": 1}},
                    created_game_tick=start_tick,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"unpause:{pid}:{start_tick}",
                )
            )
        deadline = asyncio.get_event_loop().time() + TICK_ADVANCE_SECONDS
        latest = start_tick
        while asyncio.get_event_loop().time() < deadline:
            state = await self.observer.poll_fast(lifecycle=True)
            if not state.observation.bound_to(pid):
                await asyncio.sleep(1.0)
                continue
            latest = state.game_tick
            if latest > start_tick:
                return latest
            await asyncio.sleep(1.0)
        raise LifecycleError(
            f"game tick did not advance after recovery (pid={pid} tick={latest} start={start_tick})"
        )

    def _configuration_accepted(
        self,
        before: dict[str, object],
        after: dict[str, object],
    ) -> bool:
        after_story = after.get("storyteller")
        after_diff = after.get("difficulty")
        after_seed = after.get("world_seed")
        after_tile = after.get("tile")
        return (
            _is_randy(after_story)
            and _is_adventure(after_diff)
            and bool(after_seed)
            and after_tile is not None
            and _normalize_storyteller(after_story) == _normalize_storyteller(before.get("storyteller"))
            and _normalize_difficulty(after_diff) == _normalize_difficulty(before.get("difficulty"))
            and after_seed == before.get("world_seed")
            and str(after_tile) == str(before.get("tile"))
        )

    async def run_gate1_cycle(self, *, cycle: int) -> dict[str, object]:
        """cold/attach -> colony -> verified save -> restart -> load -> continue."""
        report: dict[str, object] = {
            "cycle": cycle,
            "ok": False,
            "mechanism_ok": False,
            "configuration_accepted": False,
        }
        if self.launcher is not None and hasattr(self.launcher, "assert_unattended_executable"):
            self.launcher.assert_unattended_executable()
        await self.attach_or_cold_start()
        old_pid = rimworld_pid()
        if self.session is not None:
            self.session.pid = old_pid
        report["old_pid"] = old_pid
        state = self.observer.state
        await dismiss_blocking(self.executor, state)
        phase = self.classify_phase()
        report["phase_before"] = phase.value
        if phase != LifecyclePhase.MAP_LOADED or state.derived.living_colonists <= 0:
            await self.start_or_load_colony(self.saves.latest_verified())
            await dismiss_blocking(self.executor, self.observer.state)
        startup = await self.verify_startup()
        report["startup"] = startup
        if not startup.get("starting_population_viable"):
            report["reason"] = "startup_population"
            return report
        checkpoint_tick = self.observer.state.game_tick
        report["checkpoint_tick"] = checkpoint_tick
        self._phase(cycle, "PRE_SAVE", pid=old_pid, tick=checkpoint_tick)
        self.begin_exclusive()
        observers_resumed = False
        try:
            self._phase(cycle, "QUIESCE_OBSERVERS")
            save_name = await self.saves.save(self.executor, checkpoint_tick)
            report["save"] = save_name
            if not save_name:
                report["reason"] = "save_not_verified"
                return report
            checkpoint_path = self.saves.existing_save_path(save_name)
            if checkpoint_path is None:
                report["reason"] = "save_not_verified"
                return report
            self.observer.bind_save_config(checkpoint_path)
            fingerprint = save_file_fingerprint(checkpoint_path)
            report.update(fingerprint)
            startup = await self.verify_startup(lifecycle=True)
            report["startup"] = startup
            self._phase(cycle, "SAVE_VERIFIED", tick=checkpoint_tick)
            self._phase(cycle, "PROCESS_STOPPING", pid=old_pid)
            await self._stop_rimworld()
            if rimworld_pids():
                raise LifecycleError("old RimWorld PID still present after stop")
            self._phase(cycle, "PROCESS_EXIT_CONFIRMED", pid=old_pid)
            if self.observer is not None:
                self.observer.invalidate()
            if self.relaunch_attempts >= self.settings.max_rimworld_relaunch_attempts:
                raise LifecycleError("relaunch attempts exhausted")
            self._phase(cycle, "LAUNCHING_NEW_PROCESS")
            self.relaunch_attempts += 1
            provenance = (
                self.session.provenance if self.session else SessionProvenance.BOT_DISPOSABLE_TEST
            )
            session = self.launcher.create_session(provenance)
            self.session = session
            self.launcher.launch(session)
            new_pid = await self._wait_new_pid(session)
            report["new_pid"] = new_pid
            self._phase(cycle, "NEW_PID", pid=new_pid)
            if new_pid is None or new_pid == old_pid:
                raise LifecycleError(f"new PID {new_pid} is not distinct from old PID {old_pid}")
            self._phase(cycle, "WAITING_FOR_WINDOW")
            focused = focus_rimworld_window()
            report["window_focused"] = focused
            self._phase(cycle, "WAITING_FOR_API")
            await self.wait_for_api()
            version = await self.transport.request(
                "GET",
                "/api/v1/version",
                timeout=5.0,
                max_read_retries=0,
                health_probe=True,
                lifecycle=True,
            )
            if not version.ok:
                raise LifecycleError("fresh /version failed after new PID launched")
            self._phase(cycle, "API_READY")
            report["fresh_version"] = True
            await self.saves.load(save_name, self.executor)
            self.observer.bind_save_config(checkpoint_path)
            await self._wait_map_loaded()
            self._phase(cycle, "SAVE_LOADED")
            after = await self.verify_startup(
                lifecycle=True,
                required_pid=new_pid,
                min_tick=checkpoint_tick,
            )
            report["after_restart"] = after
            if after.get("stale_observation"):
                report["reason"] = "stale_post_restart_observation"
                return report
            if not after.get("fresh") or not after.get("pid_bound"):
                report["reason"] = "stale_post_restart_observation"
                return report
            if not after.get("starting_population_viable"):
                report["reason"] = "load_population"
                return report
            raw_tick = after.get("observation_tick")
            fresh_tick = raw_tick if isinstance(raw_tick, int) else 0
            if fresh_tick < checkpoint_tick:
                report["reason"] = "fresh_tick_before_checkpoint"
                return report
            self._phase(cycle, "FRESH_STATE_VERIFIED", tick=fresh_tick)
            continued_tick = await self._wait_tick_advance(new_pid, fresh_tick)
            report["continue_tick"] = continued_tick
            self._phase(cycle, "TICK_ADVANCE_VERIFIED", tick=continued_tick)
            mechanism_ok = (
                bool(save_name)
                and old_pid is not None
                and new_pid != old_pid
                and bool(report.get("fresh_version"))
                and bool(after.get("player_map"))
                and bool(after.get("starting_population_viable"))
                and continued_tick > fresh_tick
            )
            report["mechanism_ok"] = mechanism_ok
            report["configuration_accepted"] = self._configuration_accepted(startup, after)
            report["ok"] = mechanism_ok
            if not mechanism_ok:
                report["reason"] = "mechanism_incomplete"
                return report
            self._phase(cycle, "PASS")
            return report
        finally:
            self.end_exclusive()
            observers_resumed = self.observer is None or not self.observer.paused
            report["observers_resumed"] = observers_resumed
            if self.executor is not None and self.observer is not None:
                await dismiss_blocking(self.executor, self.observer.state)
