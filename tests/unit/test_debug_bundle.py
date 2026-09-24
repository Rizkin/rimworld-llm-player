"""Focused tests for ACTIVE_DIAGNOSTIC debug bundle (no RimWorld, no network)."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.config import Settings
from rimplayer.diagnostic.bundle import (
    SCHEMA_ID,
    collect_debug_bundle,
    write_debug_bundle,
)
from rimplayer.diagnostic.commands import cmd_diagnose
from rimplayer.diagnostic.run import create_run
from rimplayer.diagnostic.stages import IMPLEMENTED_STAGES, STAGE_NAMES
from rimplayer.ledger import Ledger


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        artifacts_dir=tmp_path / "artifacts",
        rimplayer_db=tmp_path / "rimplayer.sqlite3",
        intelligence_db_path=tmp_path / "intelligence.db",
        rimapi_url="http://127.0.0.1:9",  # closed port; probe must fail offline-safe
    )


def _seed_ledger(path: Path) -> tuple[str, str]:
    ledger = Ledger(path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="seed-b", starting_tile="1")
    ledger.record_action(
        intent_id="act-b1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=42,
        map_id=0,
        world_seed="seed-b",
        starting_tile="1",
        source="reflex",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        result="SUCCESS",
    )
    ledger.add_pending(
        intent_id="pend-b1",
        run_id=run_id,
        timeline_id=timeline,
        kind="goto",
        semantic="goto",
        args={"body": {"pawn_id": 1, "x": 1, "z": 1}},
        created_game_tick=40,
        deadline_game_tick=100,
    )
    ledger.record_failure(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=41,
        category="observer_timeout",
        message="poll lagged",
        recoverable=True,
        fallback_used="last_good_snapshot",
    )
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    ledger.upsert_dashboard_snapshot(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=42,
        payload={"ok": True},
    )
    ledger.record_checkpoint(
        run_id=run_id,
        timeline_id=timeline,
        save_name="BOT_DISPOSABLE_TEST",
        game_tick=42,
        verified=True,
    )
    ledger.save_grand_cycle(
        grand_strategy_id="gs-b",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        planned_end_tick=1000,
        personality="Survivalist",
        model="test",
        provider="test",
        dossier_hash="hash",
        strategic_thesis="Survive",
        doctrine_json=json.dumps({"commander_brief": "Food"}),
        risk_register_json="[]",
        phase_guidance_json="[]",
        analysis_summary="test",
        status="ACTIVE",
    )
    ledger.create_epoch(
        epoch_id="ep-b",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        start_day=0.0,
        planned_end_day=1.0,
        personality_name="Survivalist",
        policy_vector_json="{}",
        commander_model="test",
        short_rationale="epoch",
        plan_json=json.dumps({"goals": []}),
    )
    ledger.record_metric_sample_if_due(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=42,
        grand_status="ACTIVE",
        commander_status="OK",
        needle_runtime="heuristic",
        min_gap_ticks=0,
    )
    return run_id, timeline


def test_bundle_stage_registered() -> None:
    assert "bundle" in STAGE_NAMES
    assert "bundle" in IMPLEMENTED_STAGES


def test_collect_bundle_missing_db_offline_safe(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = collect_debug_bundle(settings, diagnostic_run_id="diag-1", probe_rimapi=False)
    assert payload["schema"] == SCHEMA_ID
    assert payload["run_id"] is None
    assert payload["rimapi"]["status"] == "skipped"
    assert payload["dashboard"]["exists"] is False
    assert payload["dashboard"]["health"] in {"NO_DATA", "DATA_ERROR"}
    assert payload["failures"]["count"] == 0
    assert "traceback" not in json.dumps(payload)


def test_collect_bundle_reads_sqlite_fields(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    run_id, timeline_id = _seed_ledger(settings.db_path())
    payload = collect_debug_bundle(settings, diagnostic_run_id="diag-2", probe_rimapi=False)
    assert payload["run_id"] == run_id
    assert payload["timeline_id"] == timeline_id
    assert payload["game_tick"] == 42
    assert payload["controller_heartbeat"]["state_hint"] == "LIVE"
    assert payload["failures"]["count"] >= 1
    assert payload["recent_actions"]["count"] >= 1
    assert payload["pending_actions"]["count"] >= 1
    assert payload["saves"]["count"] >= 1
    assert payload["hierarchy"]["grand"]["latest_cycle"] is not None
    assert payload["hierarchy"]["commander"]["latest_epoch"] is not None
    assert payload["hierarchy"]["needle"]["runtime"] == "heuristic"
    assert payload["dashboard"]["exists"] is True
    assert payload["dashboard"]["health"] == "OK"
    # Bounded: no raw args / stack traces in failure dump.
    failure = payload["failures"]["latest"][0]
    assert "traceback" not in failure
    assert "message" in failure
    action = payload["recent_actions"]["items"][0]
    assert "args_json" not in action


def test_write_debug_bundle_artifact_layout(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed_ledger(settings.db_path())
    run = create_run(settings.artifacts_dir)
    payload = write_debug_bundle(run, settings, probe_rimapi=False)
    bundle_path = run.root / "DEBUG_BUNDLE.json"
    assert bundle_path.is_file()
    loaded = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert loaded["schema"] == SCHEMA_ID
    assert loaded["diagnostic_run_id"] == run.run_id
    assert (run.root / "25_bundle" / "summary.json").is_file()
    assert run.stage_status("bundle") == "PASS"
    assert payload["run_id"] is not None


def test_cmd_diagnose_bundle(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed_ledger(settings.db_path())
    code = cmd_diagnose(settings, "bundle", resume=False)
    assert code == 0
    latest = (settings.artifacts_dir / "diagnostic" / "LATEST").read_text(encoding="utf-8").strip()
    root = Path(latest)
    assert (root / "DEBUG_BUNDLE.json").is_file()
    data = json.loads((root / "DEBUG_BUNDLE.json").read_text(encoding="utf-8"))
    assert data["schema"] == SCHEMA_ID
    assert data["rimapi"]["status"] in {"unreachable", "reachable", "alternate_reachable"}
