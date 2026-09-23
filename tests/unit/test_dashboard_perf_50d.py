"""Synthetic 50-day dashboard DB perf (offline; no RimWorld / no Playwright)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.metric_extract import estimate_metric_table_mb, projected_50d_sample_rows
from rimplayer.dashboard.perf_fixture import assert_wal_reader_not_blocked, p95_ms, seed_synthetic_50d_metrics
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository


def test_synthetic_50d_http_ws_perf_and_reader(tmp_path: Path) -> None:
    assert projected_50d_sample_rows() == 6000
    assert estimate_metric_table_mb() < 5.0

    # Full 50-day row count for realism; still offline + fast enough for unit gate.
    fixture = seed_synthetic_50d_metrics(tmp_path / "perf50d.sqlite3", rows=6000)
    assert fixture.sample_rows == 6000
    assert fixture.projected_50d_rows == 6000

    repo = DashboardRepository(fixture.db_path)
    state = DashboardProjection(repo).build(fixture.run_id)
    assert len(state.metrics.samples) >= 100  # projection cap
    assert state.metrics.controller_loop_ms_latest is not None

    client = TestClient(create_app(fixture.db_path, controller_db_path=fixture.db_path))
    http_samples: list[float] = []
    for _ in range(20):
        t0 = time.perf_counter()
        response = client.get("/api/dashboard/live")
        http_samples.append((time.perf_counter() - t0) * 1000.0)
        assert response.status_code == 200
        assert response.json()["run"]["run_id"] == fixture.run_id

    metrics_samples: list[float] = []
    for _ in range(20):
        t0 = time.perf_counter()
        response = client.get(f"/api/dashboard/runs/{fixture.run_id}/metrics")
        metrics_samples.append((time.perf_counter() - t0) * 1000.0)
        assert response.status_code == 200

    ws_samples: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        with client.websocket_connect("/ws/live") as socket:
            message = socket.receive_json()
        ws_samples.append((time.perf_counter() - t0) * 1000.0)
        assert message["type"] == "snapshot"

    reader_ms = assert_wal_reader_not_blocked(fixture.db_path, hold_ms=30.0)

    report = {
        "sample_rows": fixture.sample_rows,
        "projected_50d_rows": fixture.projected_50d_rows,
        "seed_wall_ms": round(fixture.seed_wall_ms, 2),
        "http_live_p95_ms": round(p95_ms(http_samples), 2),
        "http_metrics_p95_ms": round(p95_ms(metrics_samples), 2),
        "ws_first_message_p95_ms": round(p95_ms(ws_samples), 2),
        "reader_during_writer_ms": round(reader_ms, 2),
        "estimate_metric_table_mb": round(estimate_metric_table_mb(), 3),
    }
    # Soft offline budgets — catch pathological regressions, not machine noise.
    assert report["http_live_p95_ms"] < 2000.0
    assert report["ws_first_message_p95_ms"] < 2000.0
    assert report["reader_during_writer_ms"] < 2000.0

    out = Path("artifacts/pre50/dashboard")
    out.mkdir(parents=True, exist_ok=True)
    (out / "PERF_50D.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
