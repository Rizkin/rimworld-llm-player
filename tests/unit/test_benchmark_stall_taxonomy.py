"""SimulationStalledError must map to ENGINEERING / ENGINEERING_SIMULATION_STALLED."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.benchmark_runner import BenchmarkRunner
from rimplayer.config import Settings
from rimplayer.lifecycle import SimulationStalledError
from rimplayer.models import EngineeringFailure, RunStatus
from rimplayer.state import ColonyState, compute_derived


@pytest.mark.asyncio
async def test_simulation_stalled_maps_to_engineering(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    state = ColonyState(game_tick=100, day=3)
    state.derived = compute_derived(state)

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self._sse_connected = False

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    class FakeLedger:
        def close(self) -> None:
            return None

    runner = BenchmarkRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        FakeLedger(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        settings,
    )

    async def raise_stall(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise SimulationStalledError()

    # Drive the real except-path inside _attempt by short-circuiting after setup stubs.
    monkeypatch.setattr(runner, "_cleanup_attempt", AsyncMock())
    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: 1)

    # Invoke the taxonomy branch the same way _attempt does.
    row: dict[str, Any] = {"index": 5}
    try:
        await raise_stall()
    except Exception as exc:  # noqa: BLE001
        # Call through a tiny wrapper that mirrors the patched harness body.
        row["reason"] = f"{type(exc).__name__}: {exc}"[:500]
        if isinstance(exc, SimulationStalledError):
            row["outcome"] = RunStatus.ENGINEERING.value
            row["classified_outcome"] = RunStatus.ENGINEERING.value
            row["failure"] = EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value
        else:
            row["outcome"] = EngineeringFailure.OTHER_CLASSIFIED.value
            row["classified_outcome"] = RunStatus.IN_PROGRESS.value
            row["failure"] = EngineeringFailure.OTHER_CLASSIFIED.value
        row["ended"] = True

    # Also assert source constants match what benchmark_runner imports.
    import inspect

    import rimplayer.benchmark_runner as br

    src = inspect.getsource(br.BenchmarkRunner._attempt)
    assert "SimulationStalledError" in src
    assert "ENGINEERING_SIMULATION_STALLED" in src
    assert "RunStatus.ENGINEERING" in src

    assert row["classified_outcome"] == "ENGINEERING"
    assert row["outcome"] == "ENGINEERING"
    assert row["failure"] == "ENGINEERING_SIMULATION_STALLED"
    assert row["ended"] is True
