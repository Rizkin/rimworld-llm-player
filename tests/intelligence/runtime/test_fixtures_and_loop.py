"""Track F/G — T0–T6 fixtures, perf counters, fake-loop many-cycle."""

from __future__ import annotations

from rimplayer.intelligence.fixtures_runtime import (
    ALL_SCENARIOS,
    build_scenario,
    run_fake_loop_cycles,
)
from rimplayer.intelligence.qualify_runtime import run_offline_selfcheck
from rimplayer.intelligence.runtime import IntelligenceRuntime
from rimplayer.intelligence.store import IntelligenceStore


def test_t0_through_t6_build(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    runtime = IntelligenceRuntime(store, run_id="r", timeline_id="tl")
    for name in ALL_SCENARIOS:
        built = build_scenario(name)
        assert built["name"] == name
        assert "state" in built
        result = runtime.on_startup_playing(
            built["state"],
            raw=built["raw"],
            map_fingerprint=built["map_fingerprint"],
            bundle=built.get("bundle"),
        )
        assert result.intelligence_snapshot_id
        assert result.elapsed_ms >= 0
    perf = runtime.perf.snapshot()
    assert perf["refresh_cycles"] == len(ALL_SCENARIOS)
    assert "domains" in perf
    store.close()


def test_fake_loop_many_cycles_no_hunger_noise(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    runtime = IntelligenceRuntime(store, run_id="r", timeline_id="tl")
    out = run_fake_loop_cycles(runtime, cycles=15)
    assert out["ok"] is True
    assert out["cycles"] == 15
    assert out["hunger_noise_deltas"] == 0
    assert out["rows_written"] > 0
    assert runtime.perf.rows_written > 0
    store.close()


def test_offline_selfcheck_module(tmp_path) -> None:
    summary = run_offline_selfcheck(
        artifact_dir=tmp_path / "artifacts",
        db_path=tmp_path / "selfcheck.db",
    )
    assert summary["ok"] is True
    assert summary["result"] == "OFFLINE_PASS"
    assert summary["mutations"] == 0
    assert summary["live_rimapi"] is False
    ids = {c["id"] for c in summary["checks"]}
    assert {"T0", "T1", "T2", "T3", "T4", "T5", "T6", "FAKE_LOOP", "BRIEFS", "SCHEMA_V2"} <= ids
