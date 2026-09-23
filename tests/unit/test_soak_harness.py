"""Offline tests for Track I soak harness (I001–I040). No RimWorld, no 50-day run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.qualification.commands import cmd_qualify
from rimplayer.qualification.soak.artifacts import (
    SoakArtifactDir,
    progress_row,
    render_soak_report_md,
)
from rimplayer.qualification.soak.classify import SoakResultClass, classify_soak_result
from rimplayer.qualification.soak.constants import (
    CHECKPOINT_DAYS,
    TARGET_ELAPSED_TICKS,
    TICK_STALL_WALL_SECONDS,
    WD_ACTION_NO_EFFECT_LOOP,
    WD_TICK_STALL,
)
from rimplayer.qualification.soak.dashboard_proc import DashboardProcess, ensure_dashboard_before_timer
from rimplayer.qualification.soak.elapsed import (
    elapsed_days,
    elapsed_ticks,
    resolve_target_ticks,
    target_reached,
)
from rimplayer.qualification.soak.lock import (
    SoakLockError,
    build_lock_payload,
    load_lock,
    lock_path,
    pick_representative_tile,
    register_soak50_lock,
    require_pre50_ready,
    write_lock_once,
)
from rimplayer.qualification.soak.metrics import growth_snapshot
from rimplayer.qualification.soak.runner import (
    SoakMonitorState,
    apply_progress_and_checkpoints,
    refuse_live_soak_reasons,
    run_soak_offline_self_check,
    run_soak_phase,
)
from rimplayer.qualification.soak.watchdogs import (
    ActionSpamTracker,
    evaluate_action_spam,
    evaluate_cloud_timeout,
    evaluate_dashboard_health,
    evaluate_db_health,
    evaluate_needle_timeout,
    evaluate_pending_horizon,
    evaluate_planner_spam,
    evaluate_rag_failure,
    evaluate_tick_stall,
)


def test_i009_i010_elapsed_ticks_not_absolute() -> None:
    # Absolute tick 3.1e6 with start 100_000 → elapsed 3.0e6.
    assert elapsed_ticks(current_tick=3_100_000, start_tick=100_000) == 3_000_000
    assert target_reached(current_tick=3_100_000, start_tick=100_000)
    assert not target_reached(current_tick=2_999_999, start_tick=0)
    assert TARGET_ELAPSED_TICKS == 3_000_000
    assert resolve_target_ticks(50) == 3_000_000
    assert elapsed_days(current_tick=120_000, start_tick=0) == 2.0


def test_i003_i007_lock_immutable_no_overwrite(tmp_path: Path) -> None:
    payload = build_lock_payload(
        world_seed="seed-a",
        tile_id="42",
        storyteller="Randy",
        difficulty="Adventure Story",
        dlc_set=["Royalty", "Ideology", "Biotech", "Anomaly"],
        climate="temperate",
        biome="TemperateForest",
    )
    path = lock_path(tmp_path)
    write_lock_once(path, payload)
    loaded = load_lock(tmp_path)
    assert loaded["world_seed"] == "seed-a"
    assert loaded["tile_id"] == "42"
    assert loaded["target_ticks"] == 3_000_000
    assert loaded["reroll_allowed"] is False
    with pytest.raises(SoakLockError, match="immutable"):
        write_lock_once(path, payload)


def test_i003_register_lock_requires_pre50(tmp_path: Path) -> None:
    payload = build_lock_payload(
        world_seed="s",
        tile_id="1",
        storyteller="Randy",
        difficulty="Medium",
        dlc_set=[],
    )
    with pytest.raises(SoakLockError, match="PRE50_READY"):
        register_soak50_lock(tmp_path, payload, require_ready=True)
    assert not lock_path(tmp_path).is_file()

    pre50 = tmp_path / "pre50"
    pre50.mkdir()
    (pre50 / "PRE50_READINESS_REPORT.md").write_text(
        "# report\n\nPRE50_READY=true\n", encoding="utf-8"
    )
    require_pre50_ready(tmp_path)
    written = register_soak50_lock(tmp_path, payload, require_ready=True)
    assert written["lock_hash"]
    assert lock_path(tmp_path).is_file()


def test_i005_tile_from_world_grid_not_hardcoded() -> None:
    grid = {
        "tiles": [
            {
                "id": 101,
                "biome": "TemperateForest",
                "temperature": 18.0,
                "rainfall": 1200.0,
                "hilliness": "Flat",
            },
            {
                "id": 202,
                "biome": "Ocean",
                "temperature": 18.0,
                "rainfall": 1200.0,
                "hilliness": "Flat",
            },
        ]
    }
    tile = pick_representative_tile(grid)
    assert tile is not None
    assert str(tile["id"]) == "101"


def test_i008_i015_i020_artifacts_progress_checkpoints(tmp_path: Path) -> None:
    art = SoakArtifactDir.create(tmp_path, stamp="TESTSOAK")
    art.write_in_flight({"game_started": False})
    assert art.in_flight_path.is_file()
    monitor = SoakMonitorState(start_tick=10_000, target_ticks=3_000_000)
    # Day 0 at origin.
    fired = apply_progress_and_checkpoints(
        art,
        monitor,
        current_tick=10_000,
        run_id="run-1",
        timeline_id="tl-1",
        population=3,
        food_days=4.0,
    )
    assert 0 in fired
    assert art.progress_path.is_file()
    line = art.progress_path.read_text(encoding="utf-8").strip().splitlines()[0]
    row = json.loads(line)
    assert row["run_id"] == "run-1"
    assert row["tick"] == 10_000
    assert "failure_count" in row
    # Day 2 = 120_000 elapsed.
    fired2 = apply_progress_and_checkpoints(
        art,
        monitor,
        current_tick=10_000 + 120_000,
        run_id="run-1",
        timeline_id="tl-1",
        population=3,
    )
    assert 2 in fired2
    with pytest.raises(FileExistsError):
        art.write_checkpoint_report(2, {"day": 2})
    art.clear_in_flight()
    assert not art.in_flight_path.is_file()


def test_i017_all_checkpoint_days_covered() -> None:
    assert list(CHECKPOINT_DAYS) == [0, 2, 5, 10, 20, 30, 40, 50]


def test_i011_i012_tick_stall_excludes_intentional_pause() -> None:
    stall = evaluate_tick_stall(
        last_tick=100,
        current_tick=100,
        wall_seconds_since_progress=60.0,
        pause_owner="NONE",
        stall_limit_s=TICK_STALL_WALL_SECONDS,
    )
    assert stall is not None
    assert stall.code == WD_TICK_STALL
    assert stall.severity == "fail_fast"

    exempt = evaluate_tick_stall(
        last_tick=100,
        current_tick=100,
        wall_seconds_since_progress=60.0,
        pause_owner="GRAND_STRATEGY_REVIEW",
        stall_limit_s=TICK_STALL_WALL_SECONDS,
    )
    assert exempt is None


def test_i013_stall_diagnosis_fields() -> None:
    finding = evaluate_tick_stall(
        last_tick=50,
        current_tick=50,
        wall_seconds_since_progress=90.0,
        pause_owner="NONE",
        rimworld_alive=False,
        rimapi_up=True,
        observer_fresh=True,
    )
    assert finding is not None
    assert finding.details["rimworld_alive"] is False
    assert "rimworld_process_gone" in finding.message


def test_watchdogs_action_planner_pending_db_dashboard_cloud_needle_rag() -> None:
    spam = evaluate_action_spam(
        semantic="set_work_priority",
        target=1,
        desired_state={"Growing": 1},
        had_effect=False,
        recent_same_count=5,
    )
    assert spam is not None
    assert spam.code == WD_ACTION_NO_EFFECT_LOOP

    tracker = ActionSpamTracker()
    last = None
    for _ in range(5):
        last = tracker.note(
            semantic="harvest",
            target=9,
            desired_state="done",
            had_effect=False,
        )
    assert last is not None

    planner = evaluate_planner_spam(
        layer="grand",
        proposal={"goal": "walls"},
        blocked=True,
        recent_equivalent_count=3,
        reason="blocked",
    )
    assert planner is not None

    pending = evaluate_pending_horizon(
        pending_actions=[{"id": "a1", "created_game_tick": 0, "semantic": "goto"}],
        current_tick=20_000,
        horizon_ticks=15_000,
    )
    assert pending is not None

    db = evaluate_db_health(writable=False)
    assert db is not None and db.severity == "fail_fast"

    dash = evaluate_dashboard_health(http_ok=False)
    assert dash is not None

    cloud = evaluate_cloud_timeout(timed_out=True, provider="openrouter", model="x")
    assert cloud is not None and cloud.severity == "degrade"

    needle = evaluate_needle_timeout(timed_out=True)
    assert needle is not None and needle.severity == "degrade"

    rag = evaluate_rag_failure(failed=True, mode="shadow")
    assert rag is not None and rag.details["block_game"] is False


def test_i023_i032_classification_rollback_and_recovery() -> None:
    clean = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=2,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=False,
        process_recovery_used=False,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    assert clean == SoakResultClass.CLEAN_50D_PASS

    rolled = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=2,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=True,
        process_recovery_used=False,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    assert rolled == SoakResultClass.ENGINEERING_FAIL

    recovered = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=2,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=False,
        process_recovery_used=True,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    assert recovered == SoakResultClass.COMPLETED_WITH_RECOVERY

    wipe = classify_soak_result(
        elapsed_ticks_value=1_000_000,
        population_end=0,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=False,
        process_recovery_used=False,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    assert wipe == SoakResultClass.COLONY_WIPE


def test_i021_save_verify_and_i040_end_report(tmp_path: Path) -> None:
    art = SoakArtifactDir.create(tmp_path, stamp="SAVECHK")
    missing = tmp_path / "nope.rws"
    assert art.verify_save_exists(missing) is False
    present = tmp_path / "ok.rws"
    present.write_bytes(b"rws")
    assert art.verify_save_exists(present) is True
    md = render_soak_report_md(
        {"result_class": "ENGINEERING_FAIL", "elapsed_ticks": 12, "artifact_dir": str(art.root)}
    )
    path = art.write_report_md(md)
    assert path.is_file()
    assert "ENGINEERING_FAIL" in path.read_text(encoding="utf-8")


def test_i024_i028_dashboard_restart_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    dash = DashboardProcess(port=8799)

    def bind(target: DashboardProcess) -> None:
        def fake_start(*, command=None):  # noqa: ANN001
            del command
            target.proc = type("P", (), {"poll": lambda self: None, "pid": 1})()  # type: ignore[assignment]

        def fake_stop() -> None:
            target.proc = None

        def fake_health(**_kwargs: object) -> dict:
            if target.restarts_used == 0:
                return {"ok": False, "error": "down"}
            return {"ok": True, "status_code": 200}

        monkeypatch.setattr(target, "start", fake_start)
        monkeypatch.setattr(target, "stop", fake_stop)
        monkeypatch.setattr(target, "health_check", fake_health)
        monkeypatch.setattr(target, "wait_healthy", fake_health)

    bind(dash)
    result = ensure_dashboard_before_timer(dash, timeout_s=0.1)
    assert result["ok"] is True
    assert dash.restarts_used == 1

    # Budget exhausted → stop before game timer.
    dash2 = DashboardProcess(port=8798)
    dash2.restart_budget = 0
    monkeypatch.setattr(dash2, "start", lambda **k: None)
    monkeypatch.setattr(dash2, "stop", lambda: None)
    monkeypatch.setattr(dash2, "health_check", lambda **k: {"ok": False})
    monkeypatch.setattr(dash2, "wait_healthy", lambda **k: {"ok": False, "timed_out": True})
    bad = ensure_dashboard_before_timer(dash2, timeout_s=0.1)
    assert bad["ok"] is False
    assert bad.get("stop_before_game_timer") is True


def test_i029_no_auto_controller_restart_on_clean_path() -> None:
    # Crash artifact path records automatic_restart=False (see runner live exception handler).
    # Classification: process recovery → COMPLETED_WITH_RECOVERY, never CLEAN.
    result = classify_soak_result(
        elapsed_ticks_value=3_000_000,
        population_end=1,
        engineering_failure=False,
        controller_stayed_up=True,
        dashboard_truthful_or_one_restart=True,
        manual_intervention=False,
        rollback_used=False,
        process_recovery_used=True,
        save_recovery_used=False,
        unresolved_engineering=False,
    )
    assert result != SoakResultClass.CLEAN_50D_PASS


def test_i033_i039_growth_snapshot(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite3"
    db.write_bytes(b"x" * 100)
    snap = growth_snapshot(
        db_path=db,
        wall_seconds=120.0,
        get_count=60,
        mutation_count=6,
        failure_count=1,
        dashboard_rss_mb=40.0,
    )
    assert snap["sqlite_bytes"] == 100
    assert snap["get_per_minute"] == 30.0
    assert snap["mutation_per_minute"] == 3.0
    assert snap["failure_count"] == 1


def test_monitor_stall_and_target(tmp_path: Path) -> None:
    mon = SoakMonitorState(start_tick=0, target_ticks=1000)
    assert mon.note_tick(10, now=100.0) is None
    finding = mon.note_tick(10, pause_owner="NONE", now=100.0 + TICK_STALL_WALL_SECONDS + 1)
    assert finding is not None
    assert mon.reached_target(1000)
    assert not mon.reached_target(999)


def test_offline_self_check_and_cmd_qualify_soak(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    result = run_soak_offline_self_check(tmp_path)
    assert result["ok"] is True
    assert result["live_soak_executed"] is False
    assert result["soak50_lock_registered"] is False
    assert not lock_path(tmp_path).is_file()

    code = cmd_qualify(settings, "soak", days=50, live=False)
    assert code == 0

    # Live without PRE50/lock must refuse, not start soak.
    live = run_soak_phase(settings, days=50, offline_only=False)
    assert live["refused"] is True
    assert "PRE50_READY_not_true" in live["reasons"]
    assert live["live_soak_executed"] is False


def test_refuse_reasons_and_progress_row_schema() -> None:
    reasons = refuse_live_soak_reasons(Path("/no/such/pre50"))
    assert "PRE50_READY_not_true" in reasons
    assert "soak50_lock_missing" in reasons
    row = progress_row(
        run_id="r",
        timeline_id="t",
        elapsed_days_value=5.0,
        tick=300_000,
        population=3,
        food_days=2.5,
        threat={"hostile_count": 0},
        power={"margin": 1.0},
        temperature_danger=False,
        alerts=1,
        grand="ok",
        commander="ok",
        needle="ok",
        rag_mode={"grand": "shadow"},
        dashboard_health="ok",
        save_status="verified",
        failure_count=0,
    )
    for key in (
        "wall_time",
        "run_id",
        "timeline_id",
        "elapsed_days",
        "tick",
        "population",
        "food_days",
        "threat",
        "power",
        "temperature_danger",
        "alerts",
        "grand",
        "commander",
        "needle",
        "rag_mode",
        "dashboard_health",
        "save_status",
        "failure_count",
    ):
        assert key in row
