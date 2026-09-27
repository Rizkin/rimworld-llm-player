from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools.validation.hierarchy_smoke import cmd_smoke_hierarchy

from rimplayer.blocking_dialog.manager import BlockingDialogManager
from rimplayer.cli import _apply_run_flags, build_parser
from rimplayer.config import AiMode, Settings
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
from rimplayer.grand_strategy.cadence import advance_due_tick
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.grand_strategy.transaction import StrategicReviewPhase
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult
from rimplayer.planner import commander_client
from rimplayer.planner.commander_client import request_commander_plan
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import FALLBACK_NAME, conservative_continuity
from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _grand_dossier(tick: int):
    state = ColonyState(game_tick=tick, day=tick // 60_000, map_id=0, pawns=[{"id": 1}])
    return build_dossier(
        run_id="run",
        timeline_id="timeline",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=1),
    )


def _grand_plan(dossier):
    return baseline_grand_doctrine(
        profile=dossier.user_personality,
        start_tick=dossier.current_tick,
        colony_day=dossier.colony_day,
        population=1,
        food_days=2,
        grand_days=2,
        epoch_days=1,
    )


@pytest.mark.asyncio
async def test_skipped_grand_boundary_fires_once() -> None:
    manager = GrandStrategyManager(
        2,
        1,
        model="openai/gpt-5.6-sol-pro",
        origin_tick=7_196,
    )
    pauses = resumes = 0

    async def pause() -> bool:
        nonlocal pauses
        pauses += 1
        return True

    async def resume(_speed: int) -> bool:
        nonlocal resumes
        resumes += 1
        return True

    async def produce(dossier, _error):
        return _grand_plan(dossier)

    async def commander(_doctrine):
        return conservative_continuity(start_day=0, epoch_length_days=1, epoch_id="epoch")

    async def needle(_brief):
        return None

    await manager.review(
        tick=7_196,
        dossier=_grand_dossier(7_196),
        pause=pause,
        resume=resume,
        produce=produce,
        commander=commander,
        needle=needle,
    )
    assert manager.grand_next_due_tick == 127_196
    assert manager.needs_grand(126_800) is False
    assert manager.needs_grand(128_848) is True
    await manager.review(
        tick=128_848,
        dossier=_grand_dossier(128_848),
        pause=pause,
        resume=resume,
        produce=produce,
        commander=commander,
        needle=needle,
    )
    assert manager.grand_next_due_tick == 247_196
    assert manager.stats.grand_scheduled == 2
    assert manager.stats.missed_boundary_count == 1
    assert pauses == resumes == 2
    assert manager.transaction is not None
    assert manager.transaction.phase == StrategicReviewPhase.COMPLETE


def test_multiple_skipped_boundaries_are_one_catchup() -> None:
    next_due, missed = advance_due_tick(100_000, 1_000_000, 120_000)
    assert next_due == 1_060_000
    assert missed == 8


@pytest.mark.asyncio
async def test_strategist_advances_from_scheduled_boundary() -> None:
    manager = StrategicEpochManager(2)
    first = ColonySnapshot(game_tick=7_196, day=0, population=3, food_days=2)

    async def yes(*_args) -> bool:
        return True

    async def commander(_dossier):
        return conservative_continuity(start_day=0, epoch_length_days=2, epoch_id="epoch"), False

    await manager.review(
        tick=first.game_tick,
        snapshot=first,
        pause=yes,
        resume=yes,
        commander=commander,
        persist=lambda *_args: None,
    )
    assert manager.strategist_next_due_tick == 127_196
    late = first.model_copy(update={"game_tick": 128_848, "day": 2})
    await manager.review(
        tick=late.game_tick,
        snapshot=late,
        pause=yes,
        resume=yes,
        commander=commander,
        persist=lambda *_args: None,
    )
    assert manager.strategist_next_due_tick == 247_196
    assert manager.stats.missed_boundary_count == 1


def test_cli_ai_mode_overrides_environment_settings() -> None:
    ns = build_parser().parse_args(["run", "--ai-mode", "hybrid"])
    settings = _apply_run_flags(ns, Settings(ai_mode=AiMode.NONE))
    assert settings.ai_mode == AiMode.HYBRID


def test_qualify_ai_mode_flag_overrides_settings() -> None:
    ns = build_parser().parse_args(["qualify", "offline", "--ai-mode", "hybrid"])
    settings = _apply_run_flags(ns, Settings(ai_mode=AiMode.NONE))
    assert settings.ai_mode == AiMode.HYBRID
    bare = build_parser().parse_args(["qualify", "offline"])
    unchanged = _apply_run_flags(bare, Settings(ai_mode=AiMode.NONE))
    assert unchanged.ai_mode == AiMode.NONE


@pytest.mark.asyncio
async def test_hierarchy_smoke_none_fails_before_gameplay_and_writes_artifact(
    tmp_path: Path,
) -> None:
    settings = Settings(ai_mode=AiMode.NONE, artifacts_dir=tmp_path)
    assert await cmd_smoke_hierarchy(settings) == 2
    artifacts = list((tmp_path / "rimapi_live").glob("hierarchy_smoke_*.json"))
    assert len(artifacts) == 1
    payload = json.loads(artifacts[0].read_text(encoding="utf-8"))
    assert payload["failure_reasons"] == ["ALL_LAYER_SMOKE_INVALID_CONFIGURATION"]


@pytest.mark.asyncio
async def test_commander_repairs_once_then_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = StrategicEpochManager(1)
    dossier = manager._dossier(
        ColonySnapshot(game_tick=0, day=0, population=3, food_days=2),
        [],
    )
    good = conservative_continuity(
        start_day=0, epoch_length_days=1, epoch_id="epoch"
    ).model_copy(update={"fallback": None})
    invalid = good.model_dump(mode="json")
    invalid["unexpected"] = True
    responses = [json.dumps(invalid), good.model_dump_json()]

    async def complete(*_args, **_kwargs):
        return responses.pop(0)

    monkeypatch.setattr(commander_client, "_complete", complete)
    plan, degraded = await request_commander_plan(
        Settings(openrouter_api_key="test", cloud_enabled=True),
        dossier,
        epoch_days=1,
    )
    assert degraded is False
    assert plan.fallback is None
    assert responses == []


@pytest.mark.asyncio
async def test_commander_invalid_twice_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = StrategicEpochManager(1)
    dossier = manager._dossier(
        ColonySnapshot(game_tick=0, day=0, population=3, food_days=2),
        [],
    )

    async def complete(*_args, **_kwargs):
        return '{"unexpected": true}'

    monkeypatch.setattr(commander_client, "_complete", complete)
    plan, degraded = await request_commander_plan(
        Settings(openrouter_api_key="test", cloud_enabled=True),
        dossier,
        epoch_days=1,
    )
    assert degraded is True
    assert plan.fallback == FALLBACK_NAME


class _DialogExecutor:
    last_api_error = None

    async def execute(self, _item):
        return ActionResult.SUCCESS


@pytest.mark.asyncio
async def test_unknown_dialog_vanishing_is_resolved_externally() -> None:
    manager = BlockingDialogManager(None, run_id="run", timeline_id="timeline")
    window = {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "title": "Confirm",
        "text": "Destroy the colony?",
        "buttons": ["Yes", "No"],
    }
    present = ColonyState(game_tick=10, windows=[window])
    first = await manager.handle(present, _DialogExecutor(), refresh=lambda: present)
    assert first.should_pause is True
    absent = ColonyState(game_tick=10, windows=[])
    second = await manager.handle(absent, _DialogExecutor(), refresh=lambda: absent)
    assert second.should_pause is False
    assert manager.summary()["events"][0]["status"] == "RESOLVED_EXTERNALLY"


def test_fresh_heartbeat_keeps_stale_game_state_connected(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "heartbeat.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.upsert_dashboard_snapshot(
        run_id=run_id,
        timeline_id=None,
        game_tick=100,
        payload={"game_tick": 100},
    )
    ledger._conn.execute(
        "UPDATE dashboard_snapshots SET updated_at = '2000-01-01T00:00:00+00:00' WHERE run_id = ?",
        (run_id,),
    )
    ledger._conn.commit()
    ledger.touch_controller_heartbeat(run_id, state_hint="GAME_PAUSED_AI_REVIEW")
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.badge == "GAME_PAUSED_AI_REVIEW"
    assert state.game.snapshot_stale is True
    ledger.close()
