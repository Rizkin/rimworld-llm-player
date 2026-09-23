"""Offline tests for scenario baseline-ready / blocking-dialog gate."""

from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from rimplayer.blocking_dialog.classify import classify_window
from rimplayer.models import ActionResult, CombatPhase
from rimplayer.qualification.scenarios.driver import (
    BASELINE_BLOCKED_DIALOG,
    BASELINE_READY,
    ScenarioDriver,
    dialog_rows,
)
from rimplayer.qualification.scenarios.phases import RunnerVerdict
from rimplayer.state import ColonyState, DerivedMetrics

# First-run survival-pack fingerprint for empty Dialog_NamePlayerFactionAndSettlement.
PACK_NAMING_FINGERPRINT = "d275d30351f96242efb98f5c"


def _naming_window() -> dict[str, object]:
    return {
        "window_type": "Dialog_NamePlayerFactionAndSettlement",
        "force_pause": True,
        "title": "",
        "text": "",
    }


def _unknown_window() -> dict[str, object]:
    return {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "title": "Confirm",
        "text": "Destroy the colony?",
        "buttons": ["Yes", "No"],
    }


def test_pack_naming_dialog_is_known_safe() -> None:
    classified = classify_window(_naming_window())
    assert classified.fingerprint == PACK_NAMING_FINGERPRINT
    assert classified.category.value == "NAMING"
    assert classified.safe_to_resolve is True
    assert classified.blocking is True
    rows = dialog_rows([_naming_window()])
    assert rows[0]["fingerprint"] == PACK_NAMING_FINGERPRINT
    assert rows[0]["safe_to_resolve"] is True


def test_temperature_flow_uses_ensure_baseline_ready() -> None:
    from rimplayer.qualification.scenarios.temperature_flow import run_temperature_on_driver

    src = inspect.getsource(run_temperature_on_driver)
    assert "ensure_baseline_ready" in src
    assert "blocking_dialog_at_baseline" not in src
    assert "BASELINE_BLOCKED_DIALOG" in src


def _state(
    *,
    tick: int,
    windows: list[dict[str, object]] | None = None,
    paused: bool = False,
    population: int = 3,
) -> ColonyState:
    return ColonyState(
        game_tick=tick,
        day=2,
        map_id=0,
        paused=paused,
        windows=list(windows or []),
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}][:population],
        derived=DerivedMetrics(living_colonists=population),
        combat_phase=CombatPhase.NO_THREAT,
        raw_fast={"/api/v1/game/state": {"program_state": "Playing"}},
    )


class _FakeObserver:
    def __init__(self, states: list[ColonyState]) -> None:
        self._states = list(states)
        self.state = states[0]

    async def poll_fast(self, *args: Any, **kwargs: Any) -> ColonyState:
        del args, kwargs
        if self._states:
            self.state = self._states.pop(0)
        return self.state

    async def poll_strategic(self, *args: Any, **kwargs: Any) -> None:
        del args, kwargs


class _FakeExecutor:
    def __init__(self, observer: _FakeObserver) -> None:
        self.observer = observer
        self.calls: list[Any] = []
        self.last_api_error: str | None = None
        self.ledger = MagicMock()
        self.context = MagicMock(run_id="run", timeline_id="tl")

    async def execute(self, item: Any) -> ActionResult:
        self.calls.append(item)
        # Naming / close clears force-pause windows.
        if getattr(item, "semantic", "") in {"close_window", "name_faction_and_settlement"} or str(
            getattr(item, "kind", "")
        ).startswith("name_"):
            self.observer.state = _state(
                tick=int(self.observer.state.game_tick) + 1,
                windows=[],
                paused=False,
            )
        return ActionResult.SUCCESS

    async def observe(self, *args: Any, **kwargs: Any) -> ColonyState:
        del args, kwargs
        return self.observer.state


def _driver() -> ScenarioDriver:
    settings = MagicMock()
    drv = ScenarioDriver(settings)
    drv._ledger = MagicMock()
    drv._run_id = "run"
    drv._timeline_id = "tl"
    return drv


@pytest.mark.asyncio
async def test_ensure_baseline_ready_resolves_known_naming() -> None:
    world = {"windows": [_naming_window()], "tick": 100, "paused": True}

    class Obs:
        def __init__(self) -> None:
            self.state = self._build()

        def _build(self) -> ColonyState:
            return _state(
                tick=int(world["tick"]),
                windows=list(world["windows"]),  # type: ignore[arg-type]
                paused=bool(world["paused"]),
            )

        async def poll_fast(self, *args: Any, **kwargs: Any) -> ColonyState:
            del args, kwargs
            self.state = self._build()
            return self.state

        async def poll_strategic(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs
            self.state = self._build()

    class Exec:
        def __init__(self, obs: Obs) -> None:
            self.obs = obs
            self.last_api_error: str | None = None
            self.ledger = MagicMock()
            self.context = MagicMock(run_id="run", timeline_id="tl")

        async def execute(self, item: Any) -> ActionResult:
            kind = str(getattr(item, "kind", "") or "")
            semantic = str(getattr(item, "semantic", "") or "")
            if semantic.startswith("name_") or kind.startswith("name_") or semantic == "close_window":
                world["windows"] = []
                world["paused"] = False
                world["tick"] = int(world["tick"]) + 1
            elif semantic == "set_speed":
                world["paused"] = False
                world["tick"] = int(world["tick"]) + 50
            self.obs.state = self.obs._build()
            return ActionResult.SUCCESS

        async def observe(self, *args: Any, **kwargs: Any) -> ColonyState:
            del args, kwargs
            return await self.obs.poll_fast()

    observer = Obs()
    life = MagicMock()
    life.executor = Exec(observer)
    saves = MagicMock()

    async def _sleep(_s: float) -> None:
        return None

    with (
        patch("rimplayer.qualification.scenarios.driver.rimworld_pid", return_value=1),
        patch("rimplayer.qualification.scenarios.driver.asyncio.sleep", new=_sleep),
    ):
        result = await _driver().ensure_baseline_ready(
            observer=observer,  # type: ignore[arg-type]
            life=life,
            saves=saves,
            baseline_name="rimplayer_survival_pack_baseline",
            baseline_tick=100,
            baseline_colonist_ids=[1, 2, 3],
        )

    assert result["ready"] is True
    assert result["status"] == BASELINE_READY
    assert result["resolve_attempted"] is True
    assert result["resolve_cleared"] is True
    assert result["dialogs_before"][0]["fingerprint"] == PACK_NAMING_FINGERPRINT
    assert result["ticks_advancing"] is True


@pytest.mark.asyncio
async def test_ensure_baseline_ready_unknown_reload_clean_continues() -> None:
    unknown = _unknown_window()
    observer = _FakeObserver(
        [
            _state(tick=200, windows=[unknown], paused=True),
            _state(tick=200, windows=[], paused=False),  # after reload strategic
        ]
    )
    life = MagicMock()
    life.executor = _FakeExecutor(observer)
    saves = MagicMock()
    drv = _driver()

    async def fake_reload(**kwargs: Any) -> dict[str, Any]:
        del kwargs
        observer.state = _state(tick=200, windows=[], paused=False)
        return {
            "ok": True,
            "blocking_dialog": False,
            "hostile_after": 0,
            "hostile_presence_after": False,
            "population_after": 3,
            "drafted_after": [],
            "combat_phase_after": CombatPhase.NO_THREAT.value,
        }

    with patch("rimplayer.qualification.scenarios.driver.rimworld_pid", return_value=1):
        drv.cleanup_or_reset = AsyncMock(side_effect=fake_reload)  # type: ignore[method-assign]
        result = await drv.ensure_baseline_ready(
            observer=observer,
            life=life,
            saves=saves,
            baseline_name="rimplayer_survival_pack_baseline",
            baseline_tick=200,
            baseline_colonist_ids=[1, 2, 3],
        )

    assert result["ready"] is False
    assert result["reason"] == BASELINE_BLOCKED_DIALOG
    assert result["suite_continue"] is True
    assert result["runner_verdict"] == RunnerVerdict.PASS.value
    assert result["reload"]["ok"] is True


@pytest.mark.asyncio
async def test_ensure_baseline_ready_dialog_survives_reset_stops_suite() -> None:
    unknown = _unknown_window()
    observer = _FakeObserver(
        [
            _state(tick=300, windows=[unknown], paused=True),
            _state(tick=300, windows=[unknown], paused=True),  # after reload still blocked
        ]
    )
    life = MagicMock()
    life.executor = _FakeExecutor(observer)
    saves = MagicMock()
    drv = _driver()

    async def fake_reload(**kwargs: Any) -> dict[str, Any]:
        del kwargs
        observer.state = _state(tick=300, windows=[unknown], paused=True)
        return {
            "ok": False,
            "blocking_dialog": True,
            "hostile_after": 0,
            "hostile_presence_after": False,
            "population_after": 3,
            "drafted_after": [],
            "combat_phase_after": CombatPhase.NO_THREAT.value,
        }

    with patch("rimplayer.qualification.scenarios.driver.rimworld_pid", return_value=1):
        drv.cleanup_or_reset = AsyncMock(side_effect=fake_reload)  # type: ignore[method-assign]
        result = await drv.ensure_baseline_ready(
            observer=observer,
            life=life,
            saves=saves,
            baseline_name="rimplayer_survival_pack_baseline",
            baseline_tick=300,
            baseline_colonist_ids=[1, 2, 3],
        )

    assert result["ready"] is False
    assert result["reason"] == BASELINE_BLOCKED_DIALOG
    assert result["suite_continue"] is False
    assert result["runner_verdict"] == RunnerVerdict.RESET_FAIL.value
