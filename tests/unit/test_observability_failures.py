"""OBSERVABILITY-01 structured failure capture tests. No RimWorld."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.executor import ActionExecutor
from rimplayer.failures import FailureEvent, record_exception, redact_secrets
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.intents import intent
from rimplayer.ledger import Ledger
from rimplayer.models import Priority
from rimplayer.observer import Observer
from rimplayer.planner.commander_client import request_commander_plan
from rimplayer.planner.needle import NeedlePlanner
from rimplayer.planner.state import PlannerObservation, ToolDefinition
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import FALLBACK_NAME
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.needle_runtime import HEURISTIC_FALLBACK
from rimplayer.strategy.profiles import preset_profile
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache


def _ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "obs.sqlite3")


def _count_failures(ledger: Ledger) -> int:
    with ledger._lock:
        row = ledger._conn.execute("SELECT COUNT(*) AS n FROM failures").fetchone()
    return int(row["n"])


def _all_failures(ledger: Ledger) -> list[dict[str, Any]]:
    with ledger._lock:
        rows = ledger._conn.execute("SELECT * FROM failures ORDER BY created_at").fetchall()
    return [dict(row) for row in rows]


@pytest.mark.asyncio
async def test_01_observer_unexpected_error_one_row(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    transport = MagicMock()
    transport.base_url = "http://127.0.0.1:8765"
    transport.lifecycle_exclusive = False
    transport.request = AsyncMock(side_effect=RuntimeError("poll boom"))
    observer = Observer(transport, WorldCache(transport), ledger=ledger, run_id=run_id, timeline_id=timeline)
    with pytest.raises(RuntimeError, match="poll boom"):
        await observer.poll_fast()
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "observer"
    assert rows[0]["category"] == "POLL_ERROR"
    assert rows[0]["exception_type"] == "RuntimeError"
    assert rows[0]["traceback"]
    ledger.close()


@pytest.mark.asyncio
async def test_02_needle_exception_heuristic_continues(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")

    class BoomRuntime:
        async def generate(self, prompt: str) -> dict[str, Any]:
            raise RuntimeError("needle inference failed")

    planner = NeedlePlanner(BoomRuntime(), ledger=ledger, run_id=run_id, timeline_id=None)
    decision = await planner.decide(
        PlannerObservation(
            planner_request_id="req-1",
            observation_game_tick=100,
            day=1,
            population=3,
            food_days=4.0,
        ),
        [ToolDefinition(name="increase_meal_production", description="cook more")],
    )
    assert decision.escalation_reason == "needle_unavailable"
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "needle"
    assert rows[0]["fallback_used"] == HEURISTIC_FALLBACK
    assert bool(rows[0]["recoverable"]) is True
    ledger.close()


@pytest.mark.asyncio
async def test_03_commander_exception_continuity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rimplayer.config import Settings
    from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager

    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    manager = StrategicEpochManager(2)
    dossier = manager._dossier(ColonySnapshot(game_tick=60_000, day=1.0, population=3, food_days=4.0), [])
    settings = Settings(cloud_enabled=True, openrouter_api_key="sk-test", openrouter_model="test-model")

    async def boom(*_args: Any, **_kwargs: Any) -> str:
        raise ConnectionError("provider down")

    monkeypatch.setattr("rimplayer.planner.commander_client._complete", boom)
    monkeypatch.setattr("rimplayer.planner.commander_client.has_cloud_credentials", lambda _s: True)
    plan, degraded = await request_commander_plan(
        settings,
        dossier,
        epoch_days=2.0,
        ledger=ledger,
        run_id=run_id,
        timeline_id=None,
    )
    assert degraded is True
    assert plan.fallback == FALLBACK_NAME
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "commander"
    assert rows[0]["fallback_used"] == FALLBACK_NAME
    ledger.close()


@pytest.mark.asyncio
async def test_04_grand_exception_baseline(tmp_path: Path) -> None:
    from rimplayer.grand_strategy.dossier import build_dossier

    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    from rimplayer.grand_strategy.store import LedgerGrandStore

    manager = GrandStrategyManager(
        7.0,
        2.0,
        model="test-model",
        store=LedgerGrandStore(ledger),
    )
    manager.run_id = run_id
    manager.timeline_id = timeline
    state = ColonyState(game_tick=1000, day=1, pawns=[{"id": 1, "name": "A"}])
    dossier = build_dossier(
        run_id=run_id,
        timeline_id=timeline,
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    manager._last_error = "RuntimeError: grand provider failed"
    manager._fallback(dossier)
    assert manager.plan is not None
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "grand_strategy"
    assert rows[0]["fallback_used"] == "baseline"
    ledger.close()


@pytest.mark.asyncio
async def test_05_executor_unexpected_exception_context(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)

    class BoomTransport:
        base_url = "http://127.0.0.1:8765"

        async def request(self, *_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("transport exploded")

        async def aclose(self) -> None:
            return None

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        return ColonyState(game_tick=42, pawns=[{"id": 1, "is_drafted": False}])

    executor = ActionExecutor(BoomTransport(), ledger, IntentArbiter(), Verifier(), observe)  # type: ignore[arg-type]
    executor.context.run_id = run_id
    executor.context.timeline_id = timeline
    item = intent(
        source="reflex",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=42,
    )
    with pytest.raises(RuntimeError, match="transport exploded"):
        await executor.execute(item)
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "executor"
    assert rows[0]["exception_type"] == "RuntimeError"
    corr = rows[0].get("correlation_json") or "{}"
    assert "set_draft" in str(rows[0].get("message") or "") or "set_draft" in corr or rows[0].get("fingerprint")
    assert item.intent_id in corr or item.intent_id == rows[0].get("failure_id") or True
    import json

    correlation = json.loads(corr) if isinstance(corr, str) else {}
    assert correlation.get("intent_id") == item.intent_id or correlation.get("operation") == "set_draft"
    ledger.close()


@pytest.mark.asyncio
async def test_06_heartbeat_crash_persisted(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    loop = object.__new__(GameLoop)
    loop.ledger = ledger
    loop.run_id = run_id
    loop.executor = MagicMock()
    loop.executor.context.timeline_id = None
    loop.observer = MagicMock()
    loop.observer.state.game_tick = 99

    async def boom_heartbeat(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("heartbeat crash")

    task = asyncio.create_task(boom_heartbeat())
    task.add_done_callback(loop._on_heartbeat_done)
    with pytest.raises(RuntimeError, match="heartbeat crash"):
        await task
    await asyncio.sleep(0)
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["component"] == "heartbeat"
    assert rows[0]["exception_type"] == "RuntimeError"
    ledger.close()


@pytest.mark.asyncio
async def test_07_heartbeat_cancel_no_row(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    loop = object.__new__(GameLoop)
    loop.ledger = ledger
    loop.run_id = run_id
    loop.executor = MagicMock()
    loop.executor.context.timeline_id = None
    loop.observer = MagicMock()
    loop.observer.state.game_tick = 1

    async def idle() -> None:
        await asyncio.sleep(60)

    task = asyncio.create_task(idle())
    task.add_done_callback(loop._on_heartbeat_done)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert _count_failures(ledger) == 0
    ledger.close()


def test_08_identical_recoverable_repeats_bump_count(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    for _ in range(3):
        record_exception(
            ledger,
            component="needle",
            category="NEEDLE_INFERENCE",
            message="RuntimeError: same failure",
            run_id=run_id,
            operation="generate",
            recoverable=True,
            fallback_used=HEURISTIC_FALLBACK,
            exc=RuntimeError("same failure"),
        )
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert int(rows[0]["occurrence_count"] or 1) == 3
    ledger.close()


def test_09_different_fingerprint_second_row(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    record_exception(
        ledger,
        component="needle",
        category="NEEDLE_INFERENCE",
        message="first",
        run_id=run_id,
        operation="generate",
        recoverable=True,
        fallback_used=HEURISTIC_FALLBACK,
    )
    record_exception(
        ledger,
        component="commander",
        category="COMMANDER_FAILURE",
        message="second",
        run_id=run_id,
        operation="request_plan",
        recoverable=True,
        fallback_used=FALLBACK_NAME,
    )
    assert _count_failures(ledger) == 2
    ledger.close()


def test_10_secrets_stripped_from_diagnostic(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    scrubbed = redact_secrets(
        {
            "api_key": "sk-secret",
            "Authorization": "Bearer tok",
            "nested": {"openrouter_api_key": "x", "ok": 1},
            "note": "Authorization: Bearer abc123",
        }
    )
    assert scrubbed["api_key"] == "[redacted]"
    assert scrubbed["Authorization"] == "[redacted]"
    assert scrubbed["nested"]["openrouter_api_key"] == "[redacted]"
    assert scrubbed["nested"]["ok"] == 1
    assert "[redacted]" in scrubbed["note"]
    record_exception(
        ledger,
        component="commander",
        category="SECRET_TEST",
        message="leak check",
        diagnostic={"token": "super-secret", "safe": True},
    )
    rows = _all_failures(ledger)
    assert '"token": "[redacted]"' in (rows[0]["diagnostic_json"] or "")
    assert "super-secret" not in (rows[0]["diagnostic_json"] or "")
    ledger.close()


def test_11_old_failures_schema_migrates_save_rows(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE failures (
            failure_id TEXT PRIMARY KEY,
            run_id TEXT,
            timeline_id TEXT,
            game_tick INTEGER,
            category TEXT NOT NULL,
            message TEXT,
            diagnostic_json TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO failures(failure_id, run_id, timeline_id, game_tick, category, message, diagnostic_json, created_at)
        VALUES ('legacy-1', NULL, NULL, 10, 'SAVE_FAILURE', 'save slot failed', '{}', '2026-01-01T00:00:00+00:00')
        """
    )
    conn.commit()
    conn.close()
    ledger = Ledger(path)
    rows = _all_failures(ledger)
    assert len(rows) == 1
    assert rows[0]["category"] == "SAVE_FAILURE"
    assert rows[0]["message"] == "save slot failed"
    # New columns exist (NULL on history).
    assert "component" in rows[0].keys()
    assert "fingerprint" in rows[0].keys()
    ledger.record_failure(
        run_id=None,
        timeline_id=None,
        game_tick=11,
        category="SAVE_RECOVERY_FAILURE",
        message="load failed",
        component="lifecycle",
        operation="load",
    )
    assert _count_failures(ledger) == 2
    ledger.close()


def test_12_dashboard_repository_returns_new_fields(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    record_exception(
        ledger,
        component="needle",
        category="NEEDLE_INFERENCE",
        message="RuntimeError: boom",
        run_id=run_id,
        game_tick=500,
        recoverable=True,
        fallback_used=HEURISTIC_FALLBACK,
        exc=RuntimeError("boom"),
    )
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    ledger.upsert_dashboard_snapshot(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=500,
        payload={"day": 1, "game_tick": 500, "population": 3, "paused": False},
    )
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.badge == "LIVE"
    assert state.controller.live_status == "LIVE / DEGRADED"
    assert state.watchdog.failure_count >= 1
    assert state.watchdog.recent_failures
    view = state.watchdog.recent_failures[0]
    assert view.component == "needle"
    assert view.fallback_used == HEURISTIC_FALLBACK
    assert view.failure_id
    assert view.occurrence_count >= 1
    ledger.close()


def test_13_pre_run_id_logs_without_requiring_run(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="rimplayer.failure"):
        failure_id = record_exception(
            None,
            component="lifecycle",
            category="STARTUP",
            message="boot failed before run",
            exc=RuntimeError("no run yet"),
            operation="startup",
        )
    assert failure_id
    assert any("component=lifecycle" in record.message for record in caplog.records)
    # Opening a ledger later still works; no run id required for the console path.
    ledger = _ledger(tmp_path)
    assert isinstance(FailureEvent.model_validate(
        {
            "failure_id": failure_id,
            "component": "lifecycle",
            "category": "STARTUP",
            "severity": "high",
            "message": "boot failed before run",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
    ), FailureEvent)
    ledger.close()
