"""Track D dashboard backend: SQLite truth, query failure visibility, run scoping."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.check import run_dashboard_check
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository, QuerySection
from rimplayer.dashboard.sampler import record_live_sample
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState, DerivedMetrics


def _ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "dash.sqlite3")


def _seed_rich(ledger: Ledger) -> tuple[str, str]:
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="seed-d", starting_tile="99")
    ledger.record_action(
        intent_id="act-d1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=100,
        map_id=0,
        world_seed="seed-d",
        starting_tile="99",
        source="reflex",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        result="SUCCESS",
    )
    ledger.open_alert(
        run_id=run_id,
        timeline_id=timeline,
        label="Starvation",
        priority="Critical",
        explanation=None,
        targets=[1],
        game_tick=90,
        day=0,
        kind="STARVATION",
    )
    ledger.record_failure(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=95,
        category="observer_timeout",
        message="poll lagged",
        recoverable=True,
        fallback_used="last_good_snapshot",
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=110,
        route="needle",
        proposal={"accepted": [{"tool": "cook", "args": {}}]},
        confidence=0.7,
        result="accepted",
        trigger="food_low",
        strategy_title="Cook",
        short_rationale="Food low",
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=120,
        route="hybrid",
        proposal={"goal": "commander"},
        confidence=0.5,
        result="accepted",
        trigger="epoch",
        strategy_title="Commander plan",
        short_rationale="Epoch boundary",
    )
    ledger.save_grand_cycle(
        grand_strategy_id="gs-d",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        planned_end_tick=7_200_000,
        personality="Survivalist",
        model="test",
        provider="test",
        dossier_hash="hash",
        strategic_thesis="Survive winter",
        doctrine_json=json.dumps(
            {
                "commander_brief": "Food first",
                "primary_goals": [{"title": "Food"}],
                "hard_constraints": [],
                "strategic_risks": [],
            }
        ),
        risk_register_json="[]",
        phase_guidance_json="[]",
        analysis_summary="secret",
        status="ACTIVE",
    )
    ledger.create_epoch(
        epoch_id="ep-d",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        start_day=0,
        planned_end_day=2,
        personality_name="Survivalist",
        policy_vector_json="{}",
        commander_model="test",
        short_rationale="Kitchen",
        plan_json=json.dumps({"objectives": [{"title": "Cook"}]}),
    )
    ledger.record_checkpoint(
        run_id=run_id,
        timeline_id=timeline,
        save_name="Autosave-d",
        game_tick=200,
        verified=True,
    )
    ledger.record_rag_retrieval(
        retrieval_id="rag-d1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=115,
        layer="grand",
        rag_mode="shadow",
        selected_count=2,
    )
    ledger.record_rag_retrieval(
        retrieval_id="rag-d2",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=116,
        layer="commander",
        rag_mode="shadow",
        selected_count=1,
    )
    ledger.upsert_dialog_event(
        {
            "event_id": "dlg-d1",
            "run_id": run_id,
            "timeline_id": timeline,
            "game_tick": 105,
            "day": 0,
            "fingerprint": "fp-info-letter",
            "category": "INFO",
            "severity": "info",
            "title": "Section8 letter",
            "body_hash": "hash-d",
            "body_summary": "deterministic fixture letter",
            "status": "RESOLVED",
            "action": "close_window",
            "window_type": "Dialog_MessageBox",
            "first_seen_tick": 100,
            "attempt_count": 1,
            "escalated": 0,
        }
    )
    ledger.insert_dialog_attempt(
        {
            "attempt_id": "dlg-att-1",
            "event_id": "dlg-d1",
            "run_id": run_id,
            "timeline_id": timeline,
            "game_tick": 106,
            "day": 0,
            "fingerprint": "fp-info-letter",
            "attempt_number": 1,
            "action": "close_window",
            "strategy": "known_safe",
            "success": 1,
            "error": None,
            "assigned_name": None,
        }
    )
    ledger.insert_dialog_resolution(
        {
            "resolution_id": "dlg-res-1",
            "event_id": "dlg-d1",
            "run_id": run_id,
            "timeline_id": timeline,
            "game_tick": 107,
            "day": 0,
            "fingerprint": "fp-info-letter",
            "category": "INFO",
            "title": "Section8 letter",
            "body_hash": "hash-d",
            "body_summary": "deterministic fixture letter",
            "status": "RESOLVED",
            "action": "close_window",
            "success": 1,
            "error": None,
            "resolved_at": None,
            "escalated": 0,
            "assigned_name": None,
        }
    )
    record_live_sample(
        ledger,
        ColonyState(
            game_tick=250,
            day=0,
            speed=3,
            pawns=[{"id": 1, "name": "Ada"}],
            derived=DerivedMetrics(living_colonists=1, food_days=2.5),
        ),
        run_id=run_id,
        timeline_id=timeline,
        extra={"ai_mode": "hybrid", "needle_runtime": "16L"},
    )
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    return run_id, timeline


def test_controller_and_dashboard_share_absolute_db_path(tmp_path: Path) -> None:
    from rimplayer.config import Settings

    settings = Settings(rimplayer_db=tmp_path / "shared.sqlite3")
    controller = settings.db_path()
    dashboard = (tmp_path / "shared.sqlite3").resolve()
    assert controller == dashboard
    assert controller.is_absolute()


def test_db_mismatch_surfaces_error_not_empty_healthy(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _seed_rich(ledger)
    ledger.close()
    other = tmp_path / "other.sqlite3"
    Ledger(other).close()
    code, report = run_dashboard_check(ledger.path, controller_db_path=other)
    assert code == 2
    truth = report["truth"]
    assert isinstance(truth, dict)
    assert truth["db_paths_match"] is False
    assert truth["data_health"]["status"] == "DASHBOARD_DB_MISMATCH"
    assert any("DASHBOARD_DB_MISMATCH" in str(item) for item in truth["mismatches"]) or truth[
        "data_health"
    ]["status"] == "DASHBOARD_DB_MISMATCH"


def test_seeded_projection_exposes_all_sections(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id, timeline = _seed_rich(ledger)
    ledger.close()
    repo = DashboardRepository(ledger.path)
    state = DashboardProjection(repo).build(run_id)
    assert state.run.run_id == run_id
    assert state.run.timeline_id == timeline
    assert len(state.actions) >= 1
    assert len(state.alerts) >= 1
    assert state.watchdog.failure_count >= 1
    assert state.planner.decision_id is not None
    assert state.doctrine.present is True
    assert state.epoch.present is True
    assert state.lifecycle.last_verified_save == "Autosave-d"
    counts = repo.row_counts(run_id=run_id)
    assert counts["actions"] >= 1
    assert counts["alerts"] >= 1
    assert counts["failures"] >= 1
    assert counts["planner_decisions"] >= 1
    assert counts["saves"] >= 1
    assert counts["grand_strategy_cycles"] >= 1
    assert counts["strategic_epochs"] >= 1
    assert counts["rag_retrievals"] >= 1
    assert state.data_health.status == "OK"
    assert state.truth is not None
    assert state.truth.db_reachable is True


def test_empty_db_is_no_data_not_query_failed(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build_live()
    assert state.run.badge == "NO_RUN"
    assert state.data_health.status == "NO_DATA"
    assert state.actions == []
    assert not any(e.status == "QUERY_FAILED" for e in state.data_health.projection_errors)


def test_query_failure_is_degraded_not_quiet_empty(tmp_path: Path, monkeypatch: object) -> None:
    ledger = _ledger(tmp_path)
    run_id, _ = _seed_rich(ledger)
    ledger.close()
    repo = DashboardRepository(ledger.path)
    real_query = repo._query

    def flaky(name: str, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, object]]:
        if name == "alerts":
            return repo._record(
                QuerySection(name="alerts", status="QUERY_FAILED", rows=[], error="simulated alert failure")
            )
        return real_query(name, sql, params)

    monkeypatch.setattr(repo, "_query", flaky)  # type: ignore[attr-defined]
    state = DashboardProjection(repo).build(run_id)
    assert state.data_health.status == "DEGRADED"
    assert any(e.section == "alerts" and e.status == "QUERY_FAILED" for e in state.data_health.projection_errors)
    assert state.controller.note is not None
    assert "DEGRADED" in state.controller.note or "DATA_ERROR" in (state.controller.note or "")
    # Actions still project; optional failure must not crash.
    assert len(state.actions) >= 1
    assert state.alerts == []


def test_corrupt_optional_snapshot_does_not_crash(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="none")
    ledger._conn.execute(
        """
        INSERT INTO dashboard_snapshots(run_id, timeline_id, game_tick, payload_json, updated_at)
        VALUES (?, NULL, 1, ?, ?)
        """,
        (run_id, "{not-json", "2020-01-01T00:00:00+00:00"),
    )
    ledger._conn.commit()
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.run_id == run_id
    assert state.data_health.status == "DATA_ERROR"
    assert any(e.status == "CORRUPT_ROW" for e in state.data_health.projection_errors)


def test_newest_run_is_current_and_ordering(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    older = ledger.start_run(ai_mode="none")
    time.sleep(0.02)
    newer = ledger.start_run(ai_mode="hybrid")
    ledger.close()
    view = DashboardProjection(DashboardRepository(ledger.path))
    live = view.build_live()
    assert live.run.run_id == newer
    runs = view.list_runs()
    assert [item.run_id for item in runs[:2]] == [newer, older]


def test_run_detail_uses_supplied_id_not_latest(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    older = ledger.start_run(ai_mode="none")
    ledger.record_action(
        intent_id="old-a",
        run_id=older,
        timeline_id=None,
        game_tick=1,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="day0",
        kind="set_forbidden",
        semantic="set_forbidden",
        priority=4,
        args={},
        result="SUCCESS",
    )
    time.sleep(0.02)
    newer = ledger.start_run(ai_mode="hybrid")
    ledger.record_action(
        intent_id="new-a",
        run_id=newer,
        timeline_id=None,
        game_tick=2,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="day0",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={},
        result="SUCCESS",
    )
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(older)
    assert state.run.run_id == older
    assert [a.intent_id for a in state.actions] == ["old-a"]


def test_sections_belong_to_requested_run(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    a, ta = _seed_rich(ledger)
    time.sleep(0.02)
    b = ledger.start_run(ai_mode="none")
    tb = ledger.start_timeline(b, world_seed="other", starting_tile="1")
    ledger.record_action(
        intent_id="only-b",
        run_id=b,
        timeline_id=tb,
        game_tick=9,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="reflex",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={},
        result="SUCCESS",
    )
    ledger.close()
    state_a = DashboardProjection(DashboardRepository(ledger.path)).build(a)
    assert all(True for _ in state_a.actions)  # scoped by SQL; no b action
    assert "only-b" not in [row.intent_id for row in state_a.actions]
    assert state_a.run.timeline_id == ta
    state_b = DashboardProjection(DashboardRepository(ledger.path)).build(b)
    assert [row.intent_id for row in state_b.actions] == ["only-b"]
    assert state_b.doctrine.present is False


def test_stale_snapshot_fresh_heartbeat_and_stale_heartbeat(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    record_live_sample(
        ledger,
        ColonyState(game_tick=10, derived=DerivedMetrics(living_colonists=1, food_days=2.0)),
        run_id=run_id,
        timeline_id=None,
        extra={},
    )
    ledger._conn.execute(
        "UPDATE dashboard_snapshots SET updated_at = ? WHERE run_id = ?",
        ("2020-01-01T00:00:00+00:00", run_id),
    )
    ledger._conn.commit()
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    ledger.close()
    repo = DashboardRepository(ledger.path)
    stale_snap = DashboardProjection(repo).build(run_id)
    assert stale_snap.run.badge == "CONTROLLER_ALIVE_STATE_STALE"

    ledger2 = Ledger(ledger.path)
    ledger2._conn.execute(
        "UPDATE controller_heartbeats SET updated_at = ? WHERE run_id = ?",
        ("2020-01-01T00:00:00+00:00", run_id),
    )
    ledger2._conn.commit()
    ledger2.close()
    stale_beat = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert stale_beat.run.badge == "CONTROLLER_DISCONNECTED"


def test_completed_historical_run_stays_finished(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="none")
    ledger._conn.execute("UPDATE runs SET outcome = ? WHERE run_id = ?", ("SURVIVAL_PASS", run_id))
    ledger._conn.commit()
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.run.badge == "FINISHED"
    assert state.run.outcome == "SURVIVAL_PASS"
    runs = DashboardProjection(DashboardRepository(ledger.path)).list_runs()
    assert any(item.run_id == run_id and item.outcome == "SURVIVAL_PASS" for item in runs)


def test_diagnostics_endpoint_and_no_rimworld_mutation_routes(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id, _ = _seed_rich(ledger)
    ledger.close()
    client = TestClient(create_app(ledger.path, controller_db_path=ledger.path))
    diag = client.get("/api/dashboard/diagnostics")
    assert diag.status_code == 200
    body = diag.json()
    assert body["truth"]["run_id"] == run_id
    assert body["truth"]["db_paths_match"] is True
    schema = client.get("/openapi.json").json()
    for path, methods in schema["paths"].items():
        extra = set(methods) - {"get", "websocket"}
        if not extra:
            continue
        assert extra <= {"put"}, path
        assert path.startswith("/api/dashboard/config/"), path


def test_dashboard_check_prints_ok_on_match(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _seed_rich(ledger)
    ledger.close()
    code, report = run_dashboard_check(ledger.path, controller_db_path=ledger.path)
    assert code == 0
    assert report["ok"] is True
