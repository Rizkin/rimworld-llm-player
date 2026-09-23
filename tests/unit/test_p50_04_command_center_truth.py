"""P50-04 COMMAND-CENTER-TRUTH offline contract tests (SQL ↔ projection ↔ HTTP ↔ WS)."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.check import main as check_main
from rimplayer.dashboard.check import run_dashboard_check
from rimplayer.dashboard.perf_fixture import seed_rich_contract_run
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.ledger import Ledger


def test_dashboard_db_mismatch_status(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "dash.sqlite3")
    seed_rich_contract_run(ledger)
    ledger.close()
    other = tmp_path / "other.sqlite3"
    Ledger(other).close()
    code, report = run_dashboard_check(ledger.path, controller_db_path=other)
    assert code == 2
    truth = report["truth"]
    assert isinstance(truth, dict)
    assert truth["db_paths_match"] is False
    assert truth["data_health"]["status"] == "DASHBOARD_DB_MISMATCH"
    assert any("DASHBOARD_DB_MISMATCH" in str(item) for item in truth["mismatches"])


def test_sql_projection_http_ws_contract(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "contract.sqlite3")
    run_id, timeline = seed_rich_contract_run(ledger)
    ledger.close()

    repo = DashboardRepository(ledger.path)
    sql_actions = repo.actions(run_id, limit=40)
    sql_alerts = repo.alerts(run_id, limit=40)
    sql_failures = repo.failures(run_id, limit=40)
    assert len(sql_actions) >= 1
    assert len(sql_alerts) >= 1
    assert len(sql_failures) >= 1

    state = DashboardProjection(repo, controller_db_path=ledger.path).build(run_id)
    assert state.run.run_id == run_id
    assert state.run.timeline_id == timeline
    assert len(state.actions) == len(sql_actions)
    assert len(state.alerts) == len(sql_alerts)
    assert state.watchdog.failure_count == len(sql_failures)
    assert state.truth is not None
    assert state.truth.db_paths_match is True
    assert state.truth.counts.get("actions", 0) >= 1
    assert state.metrics.controller_loop_ms_latest == 42.0
    # SCR-P50-04 applied: fixture writes intelligence_refresh_ms=18.5
    assert state.metrics.intelligence_refresh_ms_latest == 18.5
    latest = state.metrics.samples[-1]
    assert latest.power_grid_status == "OK"
    assert latest.wealth_status == "OK"
    assert latest.controller_loop_ms == 42.0
    assert latest.intelligence_refresh_ms == 18.5

    client = TestClient(create_app(ledger.path, controller_db_path=ledger.path))
    live = client.get("/api/dashboard/live").json()
    assert live["run"]["run_id"] == run_id
    assert live["truth"]["run_id"] == run_id
    assert len(live["actions"]) == len(state.actions)
    assert live["metrics"]["controller_loop_ms_latest"] == 42.0

    detail = client.get(f"/api/dashboard/runs/{run_id}").json()
    assert detail["run"]["run_id"] == run_id
    assert detail["run"]["timeline_id"] == timeline

    timeline_http = client.get(f"/api/dashboard/runs/{run_id}/timeline").json()
    assert isinstance(timeline_http, list)
    assert len(timeline_http) == len(detail["timeline"])

    diag = client.get("/api/dashboard/diagnostics", params={"run_id": run_id}).json()
    assert diag["ok"] is True
    assert diag["truth"]["run_id"] == run_id
    assert diag["truth"]["websocket_status"] == "N/A"
    assert "snapshot_age_seconds" in diag["truth"]

    with client.websocket_connect("/ws/live") as socket:
        message = socket.receive_json()
    assert message["type"] == "snapshot"
    assert message["data"]["run"]["run_id"] == run_id
    assert len(message["data"]["actions"]) == len(state.actions)


def test_run_selection_never_swaps_and_timeline_scoped(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "runs.sqlite3")
    older, older_tl = seed_rich_contract_run(ledger)
    time.sleep(0.02)
    newer = ledger.start_run(ai_mode="none")
    newer_tl = ledger.start_timeline(newer, world_seed="other", starting_tile="9")
    ledger.record_action(
        intent_id="only-newer",
        run_id=newer,
        timeline_id=newer_tl,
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

    client = TestClient(create_app(ledger.path, controller_db_path=ledger.path))
    live = client.get("/api/dashboard/live").json()
    assert live["run"]["run_id"] == newer

    archived = client.get(f"/api/dashboard/runs/{older}").json()
    assert archived["run"]["run_id"] == older
    assert archived["run"]["timeline_id"] == older_tl
    assert "only-newer" not in [a["intent_id"] for a in archived["actions"]]
    assert any(a["intent_id"] == "p50-act-1" for a in archived["actions"])

    runs = client.get("/api/dashboard/runs").json()
    assert runs[0]["run_id"] == newer
    assert any(item["run_id"] == older for item in runs)


def test_corrupt_json_is_data_error_not_silent_empty(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "corrupt.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    ledger._conn.execute(  # noqa: SLF001
        """
        INSERT INTO dashboard_snapshots(run_id, timeline_id, game_tick, payload_json, updated_at)
        VALUES (?, NULL, 1, ?, ?)
        """,
        (run_id, "{not-json", "2020-01-01T00:00:00+00:00"),
    )
    ledger._conn.commit()  # noqa: SLF001
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.data_health.status == "DATA_ERROR"
    assert any(e.status == "CORRUPT_ROW" for e in state.data_health.projection_errors)
    assert state.colonists == []


def test_unknown_vs_zero_metric_semantics(tmp_path: Path) -> None:
    from rimplayer.dashboard.metric_extract import extract_metric_sample
    from rimplayer.state import ColonyState, DerivedMetrics

    missing = extract_metric_sample(
        ColonyState(game_tick=1, power={}, resources={}),
        include_process_rss=False,
    )
    assert missing.power_generation is None
    assert missing.wealth is None
    assert missing.intelligence_refresh_ms is None

    zero = extract_metric_sample(
        ColonyState(
            game_tick=1,
            power={"current_power": 0.0, "total_consumption": 0.0},
            resources={"wealth": 0},
            derived=DerivedMetrics(living_colonists=0, food_days=0.0),
        ),
        extra={"loop_duration_ms": 0.0},
        include_process_rss=False,
    )
    assert zero.power_generation == 0.0
    assert zero.wealth == 0.0
    assert zero.controller_loop_ms == 0.0
    assert zero.population == 0


def test_dashboard_check_run_alias(tmp_path: Path, monkeypatch: object) -> None:
    ledger = Ledger(tmp_path / "alias.sqlite3")
    run_id, _ = seed_rich_contract_run(ledger)
    ledger.close()
    monkeypatch.setattr(  # type: ignore[attr-defined]
        "rimplayer.config.get_settings",
        lambda: type("S", (), {"db_path": lambda self: ledger.path})(),
    )
    code = check_main(["--run", run_id, "--db", str(ledger.path)])
    assert code == 0
