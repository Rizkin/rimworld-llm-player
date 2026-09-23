from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rimplayer.dashboard.app import create_app
from rimplayer.ledger import Ledger


def _app(tmp_path: Path) -> TestClient:
    ledger = Ledger(tmp_path / "api.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.record_action(
        intent_id="act-1",
        run_id=run_id,
        timeline_id=None,
        game_tick=12,
        map_id=0,
        world_seed=None,
        starting_tile=None,
        source="day0",
        kind="set_forbidden",
        semantic="set_forbidden",
        priority=4,
        args={"body": {"thing_ids": [1], "forbidden": False}},
        result="SUCCESS",
    )
    ledger.open_alert(
        run_id=run_id,
        timeline_id=None,
        label="Need colonist beds",
        priority="Medium",
        explanation=None,
        targets=[],
        game_tick=12,
        day=0,
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=None,
        game_tick=12,
        route="needle",
        proposal={"goal": "shelter"},
        confidence=0.8,
        result="accepted",
        trigger="startup",
        short_rationale="No shelter yet.",
    )
    ledger.close()
    return TestClient(create_app(ledger.path))


def test_live_and_history_are_read_only(tmp_path: Path) -> None:
    client = _app(tmp_path)
    live = client.get("/api/dashboard/live")
    assert live.status_code == 200
    body = live.json()
    assert body["run"]["ai_mode"] == "hybrid"
    assert body["actions"][0]["result"] == "SUCCESS"
    assert body["alerts"][0]["label"] == "Need colonist beds"
    assert body["planner"]["trigger"] == "startup"
    assert body["planner"]["short_rationale"] == "No shelter yet."
    runs = client.get("/api/dashboard/runs")
    assert runs.status_code == 200
    run_id = runs.json()[0]["run_id"]
    assert client.get(f"/api/dashboard/runs/{run_id}/timeline").status_code == 200
    assert client.get(f"/api/dashboard/runs/{run_id}/actions").status_code == 200
    assert client.get(f"/api/dashboard/runs/{run_id}/alerts").status_code == 200
    assert client.get(f"/api/dashboard/runs/{run_id}/planner").status_code == 200
    panel = client.get("/api/dashboard/alerts")
    assert panel.status_code == 200
    assert "critical_count" in panel.json()
    assert client.get("/api/dashboard/alerts/active").status_code == 200
    missing = client.get("/api/dashboard/runs/not-a-real-run")
    assert missing.status_code == 404
    schema = client.get("/openapi.json").json()
    for path, methods in schema["paths"].items():
        extra = set(methods) - {"get"}
        if not extra:
            continue
        assert extra <= {"put"}, path
        assert path.startswith("/api/dashboard/config/"), path


def test_websocket_snapshot(tmp_path: Path) -> None:
    client = _app(tmp_path)
    with client.websocket_connect("/ws/live") as socket:
        message = socket.receive_json()
    assert message["type"] == "snapshot"
    assert message["data"]["run"]["run_id"]


def test_strategy_profile_put_does_not_touch_game_routes(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "empty.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.close()
    client = TestClient(create_app(tmp_path / "empty.sqlite3", config_dir=tmp_path / "profiles"))
    current = client.get("/api/dashboard/strategy")
    assert current.status_code == 200
    assert current.json()["active"]["preset"] == "Moderate"
    body = {
        "run_id": run_id,
        "preset": "Survivalist",
    }
    updated = client.put("/api/dashboard/config/personality", json=body)
    assert updated.status_code == 200
    assert updated.json()["status"] == "PENDING"
    assert updated.json()["review_required"] is True
    rejected = client.put(
        "/api/dashboard/config/personality",
        json={"run_id": run_id, "preset": "Survivalist", "route": "/api/v1/game/speed"},
    )
    assert rejected.status_code == 422


def test_empty_database_live_state(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "empty.sqlite3"))
    response = client.get("/api/dashboard/live")
    assert response.status_code == 200
    body = response.json()
    assert body["run"]["badge"] == "NO_RUN"
    assert body["dialogs"]["status"] == "NOT_INSTRUMENTED"
    assert body["dialogs"]["instrumented"] is False


def test_ui_routes_serve_the_shell(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>ops deck</title>", encoding="utf-8")
    client = TestClient(create_app(tmp_path / "empty.sqlite3", dist=dist))
    for path in ("/", "/strategy", "/colonists", "/timeline", "/system", "/runs", "/dialogs", "/run/abc-1"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "ops deck" in response.text
    assert client.get("/not-a-page").status_code == 404
    assert client.get("/api/dashboard/live").status_code == 200
