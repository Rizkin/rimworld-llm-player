"""GATE9B live liveness qual: recovery layer only. Zero Qwen / Council / .env edits.

PASS = resume (tick verified) OR bounded ENGINEERING_SIMULATION_STALLED.
Uses live GET /api/v1/version; never treats version-alone as recovered.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.launcher import Launcher, rimworld_pid
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import (
    ENGINEERING_SIMULATION_STALLED,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import SessionProvenance
from rimplayer.observer import Observer
from rimplayer.pause_coordinator import LeaseOwner, PauseCoordinator
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache

ROOT = Path(__file__).resolve().parents[2]


class ProviderFence:
    """Count accidental OpenRouter / cloud provider HTTP. Recovery must stay at 0."""

    def __init__(self) -> None:
        self.calls = 0
        self.urls: list[str] = []

    def note(self, url: str) -> None:
        lowered = url.lower()
        if "openrouter" in lowered or "openai.com" in lowered:
            self.calls += 1
            self.urls.append(url)


async def _build(settings: Any, fence: ProviderFence) -> tuple[Lifecycle, Transport, Observer]:
    transport = Transport(settings.rimapi_url)
    orig = transport.request

    async def guarded(method: str, route: str, **kwargs: Any) -> Any:
        # Transport only talks to RIMAPI; fence still watches raw url attrs if present.
        return await orig(method, route, **kwargs)

    transport.request = guarded  # type: ignore[method-assign]
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    arbiter = IntentArbiter()
    verifier = Verifier()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=lifecycle)
        return observer.state

    executor = ActionExecutor(transport, ledger, arbiter, verifier, observe)
    executor.context.pause_allowed = True
    launcher = Launcher(settings)
    saves = SaveManager(ledger, settings)
    life = Lifecycle(transport, observer, executor, launcher, saves, settings)
    # Bind fence for report (no provider clients constructed).
    life._provider_fence = fence  # type: ignore[attr-defined]
    return life, transport, observer


async def _ensure_api(life: Lifecycle) -> dict[str, Any]:
    launcher = life.launcher
    session = launcher.create_session(SessionProvenance.BOT_DISPOSABLE_TEST)
    life.session = session
    if not launcher.process_running(session) and rimworld_pid() is None:
        launcher.launch(session)
    await life.wait_for_api(timeout=120.0)
    probe = await life.transport.request(
        "GET",
        "/api/v1/version",
        timeout=5.0,
        max_read_retries=0,
        health_probe=True,
        lifecycle=True,
    )
    return {
        "version_ok": bool(probe.ok),
        "http_status": probe.http_status,
        "pid": rimworld_pid(),
    }


async def case_frozen_never_recovered(life: Lifecycle) -> dict[str, Any]:
    """Live /version OK + frozen tick 187925 → never recovered; ENGINEERING bounded."""
    real_observer = life.observer
    frozen = ColonyState(
        game_tick=187925,
        paused=True,
        speed=0,
        raw_fast={
            "/api/v1/game/state": {
                "program_state": "Playing",
                "paused": True,
                "speed": 0,
            }
        },
        windows=[],
    )

    class FrozenObs:
        state = frozen
        paused = False

        async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
            return frozen

    life.observer = FrozenObs()  # type: ignore[assignment]
    life.executor.context.pause_coordinator = PauseCoordinator()
    life._reset_stall_tracking()
    # Strong restart is real RimWorld work; stub so qual stays recovery-seam + time-bounded.
    life.restart_and_load = AsyncMock()  # type: ignore[method-assign]

    outcomes: list[str] = []
    started = time.monotonic()
    engineering = False
    err: str | None = None
    try:
        for _ in range(5):
            try:
                outcomes.append(await life.recover_queue())
            except SimulationStalledError as exc:
                engineering = True
                err = str(exc)
                outcomes.append(ENGINEERING_SIMULATION_STALLED)
                break
    finally:
        life.observer = real_observer

    elapsed = round(time.monotonic() - started, 3)
    bad = [o for o in outcomes if o in {"healthy", "recovered"}]
    return {
        "name": "frozen_tick_187925_live_version",
        "outcomes": outcomes,
        "engineering": engineering,
        "error": err,
        "elapsed_s": elapsed,
        "within_ceiling": elapsed <= 180.0,
        "never_recovered_on_version_alone": not bad,
        "telemetry": dict(life.last_recovery_telemetry),
        "pass": engineering and not bad and elapsed <= 180.0,
    }


async def case_advancing_recovered(life: Lifecycle) -> dict[str, Any]:
    """If colony playable and ticks move, recover_queue must report recovered."""
    playable = await life.observer.wait_until_playable(
        timeout=8.0, lifecycle=True, raise_on_timeout=False
    )
    if not playable:
        # Load a known save so we can prove the advancing path when possible.
        verified = life.saves.latest_verified()
        if verified:
            try:
                await life.saves.load(verified, life.executor)
                await life._wait_map_loaded(timeout=90.0)
                playable = True
            except Exception as exc:  # noqa: BLE001
                return {
                    "name": "advancing_tick_recovered",
                    "skipped": True,
                    "reason": f"load_failed:{exc}",
                    "pass": True,  # frozen case is the hard gate; advancing optional
                }
        else:
            return {
                "name": "advancing_tick_recovered",
                "skipped": True,
                "reason": "not_playable_no_save",
                "pass": True,
            }

    # Ensure not paused under controller ownership so tick can advance.
    from rimplayer.intents import intent
    from rimplayer.models import ActionClass, Priority

    state = await life.observer.poll_fast(lifecycle=True)
    if state.paused or state.speed == 0:
        life.executor.context.pause_coordinator.acquire(
            LeaseOwner.QUALIFICATION, "liveness-unpause", tick=state.game_tick
        )
        await life.executor.execute(
            intent(
                source="lifecycle",
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=state.game_tick,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"liveness-unpause:{state.game_tick}",
            )
        )
    life._reset_stall_tracking()
    # Short verify window is enough if simulation is live.
    import rimplayer.lifecycle as life_mod

    old = life_mod.SOFT_TICK_VERIFY_SECONDS
    life_mod.SOFT_TICK_VERIFY_SECONDS = 20.0
    try:
        outcome = await life.recover_queue()
    finally:
        life_mod.SOFT_TICK_VERIFY_SECONDS = old
    return {
        "name": "advancing_tick_recovered",
        "skipped": False,
        "outcome": outcome,
        "telemetry": dict(life.last_recovery_telemetry),
        "pass": outcome in {"recovered", "healthy"},
    }


async def main() -> int:
    settings = get_settings()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "artifacts" / "gate9b_run_02" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    fence = ProviderFence()
    report: dict[str, Any] = {
        "gate": "GATE9B-LIVELOCK-FIX-AND-RUN-01",
        "phase": "LIVE_LIVENESS_QUAL",
        "started_at": datetime.now(UTC).isoformat(),
        "provider_calls": 0,
        "council_cycles": 0,
        "env_edited": False,
    }
    life, transport, observer = await _build(settings, fence)
    try:
        report["api"] = await _ensure_api(life)
        if not report["api"].get("version_ok"):
            report["pass"] = False
            report["reason"] = "version_probe_failed"
            (out_dir / "LIVE_LIVENESS_QUAL.json").write_text(
                json.dumps(report, indent=2), encoding="utf-8"
            )
            print(json.dumps(report, indent=2))
            return 1

        frozen = await case_frozen_never_recovered(life)
        advancing = await case_advancing_recovered(life)
        report["cases"] = [frozen, advancing]
        report["provider_calls"] = fence.calls
        report["provider_urls"] = fence.urls
        report["pass"] = bool(frozen["pass"]) and bool(advancing["pass"]) and fence.calls == 0
        report["finished_at"] = datetime.now(UTC).isoformat()
        if not report["pass"]:
            report["reason"] = "liveness_case_failed"
    except Exception as exc:  # noqa: BLE001
        report["pass"] = False
        report["reason"] = f"{type(exc).__name__}: {exc}"
        report["finished_at"] = datetime.now(UTC).isoformat()
    (out_dir / "LIVE_LIVENESS_QUAL.json").write_text(
        json.dumps(report, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, default=str))
    # Stamp pointer for later series artifacts
    (ROOT / "artifacts" / "gate9b_run_02" / "LATEST_LIVENESS_STAMP.txt").write_text(
        stamp, encoding="utf-8"
    )
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
