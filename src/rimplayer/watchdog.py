from __future__ import annotations

from dataclasses import dataclass

from rimplayer.launcher import IsolatedSession, Launcher
from rimplayer.logging import get_logger
from rimplayer.models import EngineeringFailure
from rimplayer.observer import Observer
from rimplayer.queue_health import QueueHealthState
from rimplayer.state import ColonyState
from rimplayer.transport import Transport

log = get_logger(__name__)


@dataclass
class WatchdogState:
    api_failures: int = 0
    tick_frozen: int = 0
    last_tick: int = -1
    last_pause: bool = False
    unexpected_pause: int = 0
    sse_disconnects: int = 0
    mutation_failures: int = 0
    save_failures: int = 0
    ai_unavailable: bool = False
    reason: str | None = None
    should_relaunch: bool = False
    should_queue_recover: bool = False
    zero_population: bool = False


class Watchdog:
    def __init__(self, launcher: Launcher, observer: Observer, transport: Transport) -> None:
        self.launcher = launcher
        self.observer = observer
        self.transport = transport
        self.state = WatchdogState()

    def inspect(self, colony: ColonyState, session: IsolatedSession | None) -> WatchdogState:
        if self.transport.lifecycle_exclusive or self.observer.paused:
            self.state.reason = "lifecycle_exclusive"
            self.state.should_relaunch = False
            self.state.should_queue_recover = False
            return self.state
        if colony.game_tick == self.state.last_tick:
            self.state.tick_frozen += 1
        else:
            self.state.tick_frozen = 0
        self.state.last_tick = colony.game_tick
        if colony.paused and not colony.windows:
            self.state.unexpected_pause += 1
        else:
            self.state.unexpected_pause = 0
        if colony.derived.living_colonists == 0:
            self.state.zero_population = True
        process_dead = session is not None and not self.launcher.process_running(session)
        api_dead = colony.lifecycle_phase.value in {"PROCESS_PRESENT_API_ABSENT", "API_HUNG"}
        queue_state = self.transport.queue_health.state
        self.state.should_relaunch = False
        self.state.should_queue_recover = False
        if process_dead:
            self.state.reason = EngineeringFailure.RIMWORLD_CRASH.value
            self.state.should_relaunch = True
        elif queue_state == QueueHealthState.SUSPECTED_WEDGED:
            self.state.reason = EngineeringFailure.RIMAPI_FAILURE.value
            if not self.transport.queue_health.recovery_attempted:
                self.state.should_queue_recover = True
            else:
                self.state.should_relaunch = True
        elif self.state.tick_frozen >= 40:
            self.state.reason = EngineeringFailure.RIMAPI_FAILURE.value
            self.state.should_relaunch = True
        elif self.state.zero_population:
            self.state.reason = EngineeringFailure.COLONY_WIPE.value
        else:
            self.state.reason = None
        if api_dead:
            self.state.api_failures += 1
        else:
            self.state.api_failures = 0
        if self.state.api_failures == 1:
            log.info("single API failure recorded; not restarting")
        return self.state
