"""Harness tests for the qualification campaign (no RimWorld, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rimplayer.config import AiMode, Settings
from rimplayer.qualification.commands import cmd_qualify
from rimplayer.qualification.gates import GateBlocked, require_offline_pass
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import (
    FailureRecord,
    create_run,
    load_run,
)


def test_second_run_creates_new_timestamp(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    first = create_run(settings.artifacts_dir)
    second = create_run(settings.artifacts_dir)
    assert first.root != second.root
    assert first.root.is_dir()
    assert second.root.is_dir()
    assert (first.root / "MATRIX.json").is_file()
    assert (second.root / "MATRIX.json").is_file()


def test_cloud_and_hierarchy_refuse_without_offline(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    run = create_run(settings.artifacts_dir)
    with pytest.raises(GateBlocked):
        require_offline_pass(run, "cloud")
    with pytest.raises(GateBlocked):
        require_offline_pass(run, "hierarchy")
    with pytest.raises(GateBlocked):
        require_offline_pass(run, "five-day")
    assert cmd_qualify(settings, "cloud") == 2
    assert cmd_qualify(settings, "hierarchy") == 2
    assert cmd_qualify(settings, "lifecycle") == 2


def test_lifecycle_qualify_gated_cloud_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unit tests never launch RimWorld; lifecycle may run only after cloud PASS."""
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "lifecycle") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    # Cloud still NOT_RUN → blocked
    assert cmd_qualify(settings, "lifecycle") == 2

    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    called: list[str] = []

    def fake_lifecycle(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "requested_cycles": 3,
            "completed_cycles": 3,
            "successful_cycles": 3,
            "bridge_health_all_ok": True,
            "planner_writes": [],
            "failure_class": None,
            "cycles": [],
        }

    monkeypatch.setattr(
        "rimplayer.qualification.commands.run_lifecycle_phase", fake_lifecycle
    )
    code = cmd_qualify(settings, "lifecycle")
    assert code == 0
    assert called
    life_run = load_run(tmp_path / "qualification" / called[0])
    assert life_run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value
    assert life_run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
    assert life_run.offline_passed()


def test_dialogs_qualify_gated_lifecycle_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "dialogs") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    assert cmd_qualify(settings, "dialogs") == 2

    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    called: list[str] = []

    def fake_dialogs(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "naming_e2e": {"ok": True},
            "bridge_health": {"ok": True},
            "offline": {
                "ok": True,
                "unknown_fail_closed_ok": True,
                "pause_ownership_ok": True,
            },
            "failure_class": None,
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_dialogs_phase", fake_dialogs)
    code = cmd_qualify(settings, "dialogs")
    assert code == 0
    assert called
    dialogs_run = load_run(tmp_path / "qualification" / called[0])
    assert dialogs_run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value
    assert dialogs_run.gate_status("lifecycle") == EvidenceLevel.LIVE_EXERCISED.value


def test_actions_qualify_gated_dialogs_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "actions") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    assert cmd_qualify(settings, "actions") == 2

    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    called: list[str] = []

    def fake_actions(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "required_pass": ["pause_resume", "speed"],
            "required_fail": [],
            "not_testable": ["equipment", "medical", "bills"],
            "idempotency_ok": True,
            "write_timeout_reconcile_ok": True,
            "offline": {"ok": True, "write_timeout_reconcile_ok": True},
            "bridge_health": {"ok": True},
            "actions": {},
            "failure_class": None,
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_actions_phase", fake_actions)
    code = cmd_qualify(settings, "actions")
    assert code == 0
    assert called
    actions_run = load_run(tmp_path / "qualification" / called[0])
    assert actions_run.gate_status("actions") == EvidenceLevel.E2E_PASS.value
    assert actions_run.gate_status("dialogs") == EvidenceLevel.E2E_PASS.value


def test_combat_qualify_gated_actions_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "combat") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    assert cmd_qualify(settings, "combat") == 2

    prior.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    called: list[str] = []

    def fake_combat(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "result_level": EvidenceLevel.E2E_PASS.value,
            "offline": {"ok": True},
            "bridge_health": {"ok": True},
            "live": {
                "ok": True,
                "hostiles_seen": True,
                "evidence": {
                    "wave1_draft": True,
                    "stand_down": True,
                    "wave2_redraft": True,
                    "wave_ids": [1, 2],
                    "keys_disjoint": True,
                    "stand_down_reason": "draft_cap",
                },
            },
            "failure_class": None,
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_combat_phase", fake_combat)
    code = cmd_qualify(settings, "combat")
    assert code == 0
    assert called
    combat_run = load_run(tmp_path / "qualification" / called[0])
    assert combat_run.gate_status("combat") == EvidenceLevel.E2E_PASS.value
    assert combat_run.gate_status("actions") == EvidenceLevel.E2E_PASS.value


def test_combat_offline_fixtures_pass() -> None:
    from rimplayer.qualification.combat import _run_offline_fixtures

    result = _run_offline_fixtures()
    assert result["ok"] is True
    assert result["passive_insectoids_no_draft"] is True
    assert result["wave_keys_change_on_redraft"] is True


def test_hierarchy_qualify_gated_combat_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "hierarchy") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    assert cmd_qualify(settings, "hierarchy") == 2

    prior.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    called: list[str] = []

    def fake_hierarchy(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "result_level": EvidenceLevel.E2E_PASS.value,
            "metrics": {
                "grand_real_provider_success": 1,
                "commander_real_provider_success": 1,
                "needle_real_calls": 2,
                "needle_runtime": "REAL_LOCAL_AI_16L",
                "shared_boundaries_expected": 1,
                "shared_boundaries_completed": 1,
                "ticks_resumed": True,
            },
            "failure_class": None,
            "failure_reasons": [],
        }

    monkeypatch.setattr(
        "rimplayer.qualification.commands.run_hierarchy_phase", fake_hierarchy
    )
    code = cmd_qualify(settings, "hierarchy")
    assert code == 0
    assert called
    hierarchy_run = load_run(tmp_path / "qualification" / called[0])
    assert hierarchy_run.gate_status("hierarchy") == EvidenceLevel.E2E_PASS.value
    assert hierarchy_run.gate_status("combat") == EvidenceLevel.E2E_PASS.value


def test_hierarchy_evaluate_rejects_fallback_only() -> None:
    from rimplayer.qualification.hierarchy import _evaluate

    ok, reasons, metrics = _evaluate(
        ai_mode="hybrid",
        grand={
            "pause_calls": 2,
            "resume_calls": 2,
            "grand_scheduled": 2,
            "needle_briefs": 2,
            "status_label": "GRAND_STRATEGY_DEGRADED",
            "missed_boundary_count": 0,
        },
        epoch={
            "epochs_started": 3,
            "epochs_completed": 2,
            "real_needle_calls": 1,
            "heuristic_fallback_calls": 0,
            "needle_runtime": "REAL_LOCAL_AI_16L",
            "resume_failures": 0,
            "pause_failures": 0,
            "commander_status": "DEGRADED",
            "missed_boundary_count": 0,
        },
        needle={"event_calls": 1},
        dialogs={},
        grand_real=0,
        commander_real=0,
        start_tick=1000,
        end_tick=200_000,
        planner_decisions=1,
        rag_grand_rows=1,
        rag_commander_rows=1,
        rag_needle_injected=0,
    )
    assert ok is False
    assert "GRAND_REAL_PROVIDER_REQUIRED" in reasons
    assert "COMMANDER_REAL_PROVIDER_REQUIRED" in reasons
    assert metrics["shared_boundaries_completed"] == 1


def test_lifecycle_qualify_fail_sets_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    seen: list[str] = []

    def fake_lifecycle(_settings, run):
        seen.append(run.run_id)
        return {
            "ok": False,
            "requested_cycles": 3,
            "completed_cycles": 1,
            "successful_cycles": 0,
            "bridge_health_all_ok": False,
            "planner_writes": [],
            "failure_class": "BRIDGE_HEALTH",
            "cycles": [],
        }

    monkeypatch.setattr(
        "rimplayer.qualification.commands.run_lifecycle_phase", fake_lifecycle
    )
    assert cmd_qualify(settings, "lifecycle") == 2
    loaded = load_run(tmp_path / "qualification" / seen[0])
    assert loaded.gate_status("lifecycle") == EvidenceLevel.FAIL.value
    assert loaded.failures
    assert loaded.failures[-1].classification == "BRIDGE_HEALTH"


def test_cloud_qualify_gated_offline_no_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unit tests never hit OpenRouter; cloud may run only after offline PASS."""
    settings = Settings(
        artifacts_dir=tmp_path,
        cloud_enabled=True,
        openrouter_api_key="test-key-not-used",
    )
    assert cmd_qualify(settings, "cloud") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)

    called: list[str] = []

    def fake_cloud(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "grand_provider_success": True,
            "commander_provider_success": True,
            "failure_class": None,
            "grand": {"provider_success": True},
            "commander": {"provider_success": True},
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_cloud_phase", fake_cloud)
    code = cmd_qualify(settings, "cloud")
    assert code == 0
    assert called
    cloud_run = load_run(tmp_path / "qualification" / called[0])
    assert cloud_run.gate_status("cloud") == EvidenceLevel.LIVE_EXERCISED.value
    assert cloud_run.offline_passed()


def test_cloud_qualify_fail_sets_failure_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(artifacts_dir=tmp_path, openrouter_api_key="x", cloud_enabled=True)
    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    seen: list[str] = []

    def fake_cloud(_settings, run):
        seen.append(run.run_id)
        return {
            "ok": False,
            "grand_provider_success": False,
            "commander_provider_success": True,
            "failure_class": "SCHEMA_REJECTED",
            "grand": {"failure_class": "SCHEMA_REJECTED"},
            "commander": {"provider_success": True},
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_cloud_phase", fake_cloud)
    assert cmd_qualify(settings, "cloud") == 2
    loaded = load_run(tmp_path / "qualification" / seen[0])
    assert loaded.gate_status("cloud") == EvidenceLevel.FAIL.value
    assert loaded.failures
    assert loaded.failures[-1].classification == "SCHEMA_REJECTED"


def test_normalize_failure_class_aliases() -> None:
    from rimplayer.qualification.cloud import normalize_failure_class

    assert normalize_failure_class("READ_TIMEOUT") == "TIMEOUT"
    assert normalize_failure_class("EMPTY_RESPONSE") == "PROVIDER_ERROR"
    assert normalize_failure_class("AUTH_ERROR") == "AUTH_ERROR"
    assert normalize_failure_class("OUTER_ASYNC_TIMEOUT") == "TIMEOUT"
    assert normalize_failure_class("POOL_TIMEOUT") == "TIMEOUT"


def test_normalize_failure_class_timeout_chain_never_provider_error() -> None:
    import httpx

    from rimplayer.cloud.failures import classify_http_failure
    from rimplayer.qualification.cloud import CLOUD_FAILURE_CLASSES, normalize_failure_class

    cases: list[tuple[BaseException, str]] = [
        (TimeoutError(), "TIMEOUT"),
        (httpx.PoolTimeout("pool"), "TIMEOUT"),
        (httpx.ReadTimeout("read"), "TIMEOUT"),
        (httpx.ConnectTimeout("connect"), "CONNECTION_ERROR"),
    ]
    for exc, expected in cases:
        normalized = normalize_failure_class(classify_http_failure(exc))
        assert normalized == expected, (type(exc).__name__, normalized)
        assert normalized in CLOUD_FAILURE_CLASSES


def test_full_does_not_invoke_hierarchy_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
        rimplayer_db=tmp_path / "db.sqlite3",
        ai_mode="hybrid",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text("BOT_DISPOSABLE_TEST\n", encoding="utf-8")

    called: list[str] = []

    def fake_offline(run, *, repo_root):
        del repo_root
        run.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
        called.append("offline")
        return {"ok": True}

    monkeypatch.setattr("rimplayer.qualification.commands.run_offline_suite", fake_offline)
    monkeypatch.setattr(
        "rimplayer.qualification.commands.certify_environment",
        lambda *a, **k: {"result": "OFFLINE_PASS"},
    )
    code = cmd_qualify(settings, "full")
    assert code == 0
    assert called == ["offline"]


def test_campaign_stop_on_bad_provenance(tmp_path: Path) -> None:
    from rimplayer.launcher import USER_LUDEON_CONFIG

    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=USER_LUDEON_CONFIG,
        ai_mode="hybrid",
    )
    code = cmd_qualify(settings, "offline")
    assert code == 2
    # stopped runs are skipped by latest_incomplete; load newest instead
    base = tmp_path / "qualification"
    newest = sorted(base.iterdir())[-1]
    loaded = load_run(newest)
    assert loaded.stopped is True
    assert loaded.failures
    assert loaded.failures[0].failure_id == "Q-001"


def test_environment_repair_syncs_modsconfig_and_bridge(tmp_path: Path) -> None:
    from rimplayer.qualification.commands import cmd_qualify

    game_root = tmp_path / "RimWorld"
    mods = game_root / "Mods"
    mods.mkdir(parents=True)
    (game_root / "RimWorldWin64.exe").write_bytes(b"")
    savedata = tmp_path / "rimworld_data"
    savedata.mkdir()
    (savedata / "rimplayer_session.txt").write_text("session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8")
    (savedata / "Config").mkdir()
    (savedata / "Config" / "ModsConfig.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<ModsConfigData><activeMods>"
        "<li>brrainz.harmony</li><li>ludeon.rimworld</li><li>redeyedev.rimapi</li>"
        "</activeMods></ModsConfigData>\n",
        encoding="utf-8",
    )

    repo_root = Path(__file__).resolve().parents[2]
    source_dll = repo_root / "mods" / "RimPlayerBridge" / "1.5" / "Assemblies" / "RimPlayerBridge.dll"
    if not source_dll.is_file():
        pytest.skip("built RimPlayerBridge.dll missing")

    settings = Settings(
        artifacts_dir=tmp_path / "artifacts",
        rimworld_savedata_dir=savedata,
        rimworld_executable=str(game_root / "RimWorldWin64.exe"),
        rimplayer_db=tmp_path / "db.sqlite3",
        ai_mode="hybrid",
    )
    code = cmd_qualify(settings, "environment", repair=True, configured_ai_mode=AiMode.HYBRID)
    assert code == 0
    base = tmp_path / "artifacts" / "qualification"
    newest = sorted(base.iterdir())[-1]
    sync = json.loads((newest / "00_environment" / "environment_sync.json").read_text(encoding="utf-8"))
    assert sync["bridge_present"] is True
    assert sync["missing_mods"] == []
    assert "rimplayer.bridge" in sync["modsconfig_actual"]
    assert (mods / "RimPlayerBridge" / "1.5" / "Assemblies" / "RimPlayerBridge.dll").is_file()


def test_failure_ids_append_and_retest_keeps_q001(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    first = run.add_failure(
        feature="offline.pytest",
        expected="exit 0",
        actual="exit 1",
        classification="OFFLINE_SUITE",
        artifact="01_offline/pytest.log",
    )
    assert first.failure_id == "Q-001"
    second = run.add_failure(
        feature="offline.mypy",
        expected="exit 0",
        actual="exit 1",
        classification="OFFLINE_SUITE",
        artifact="01_offline/mypy.log",
    )
    assert second.failure_id == "Q-002"
    run.failures[0] = FailureRecord(
        failure_id="Q-001",
        run=run.run_id,
        tick=None,
        feature="offline.pytest",
        expected="exit 0",
        actual="exit 1",
        classification="OFFLINE_SUITE",
        artifact="01_offline/pytest.log",
        fixed=True,
        retest_artifact="01_offline/pytest_retest.log",
    )
    run._write_failures()
    reloaded = load_run(run.root)
    assert reloaded.failures[0].failure_id == "Q-001"
    assert reloaded.failures[0].fixed is True
    assert reloaded.failures[0].retest_artifact.endswith("pytest_retest.log")
    assert len(reloaded.failures) == 2


def test_faults_qualify_gated_dashboard_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "faults") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    assert cmd_qualify(settings, "faults") == 2

    prior.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    called: list[str] = []

    def fake_faults(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "result_level": EvidenceLevel.E2E_PASS.value,
            "offline_ok": True,
            "live_ok": True,
            "faults": {
                "grand_network_failure": {"ok": True},
                "timeline_rollback": {"ok": True},
            },
            "failure_class": None,
            "failure_reasons": [],
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_faults_phase", fake_faults)
    code = cmd_qualify(settings, "faults")
    assert code == 0
    assert called
    faults_run = load_run(tmp_path / "qualification" / called[0])
    assert faults_run.gate_status("faults") == EvidenceLevel.E2E_PASS.value
    assert faults_run.gate_status("dashboard") == EvidenceLevel.E2E_PASS.value


def test_dlc_qualify_gated_faults_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "dlc") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    assert cmd_qualify(settings, "dlc") == 2

    prior.set_gate("faults", EvidenceLevel.E2E_PASS.value)
    called: list[str] = []

    def fake_dlc(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "result_level": EvidenceLevel.OFFLINE_PASS.value,
            "offline_ok": True,
            "live_ok": False,
            "dlcs": {
                "royalty": {"ok": True, "level": EvidenceLevel.OFFLINE_PASS.value},
                "ideology": {"ok": True, "level": EvidenceLevel.OFFLINE_PASS.value},
                "biotech": {"ok": True, "level": EvidenceLevel.OFFLINE_PASS.value},
                "anomaly": {"ok": True, "level": EvidenceLevel.OFFLINE_PASS.value},
            },
            "failure_class": None,
            "failure_reasons": [],
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_dlc_phase", fake_dlc)
    code = cmd_qualify(settings, "dlc")
    assert code == 0
    assert called
    dlc_run = load_run(tmp_path / "qualification" / called[0])
    assert dlc_run.gate_status("dlc") == EvidenceLevel.OFFLINE_PASS.value
    assert dlc_run.gate_status("faults") == EvidenceLevel.E2E_PASS.value


def test_five_day_qualify_gated_dlc_no_rimworld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        artifacts_dir=tmp_path,
        rimworld_savedata_dir=tmp_path / "rimworld_data",
    )
    (tmp_path / "rimworld_data").mkdir()
    (tmp_path / "rimworld_data" / "rimplayer_session.txt").write_text(
        "session_provenance=BOT_DISPOSABLE_TEST\n", encoding="utf-8"
    )
    assert cmd_qualify(settings, "five-day") == 2

    prior = create_run(settings.artifacts_dir)
    prior.set_gate("offline", EvidenceLevel.OFFLINE_PASS.value)
    prior.set_gate("cloud", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("lifecycle", EvidenceLevel.LIVE_EXERCISED.value)
    prior.set_gate("dialogs", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("actions", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("combat", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("hierarchy", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("dashboard", EvidenceLevel.E2E_PASS.value)
    prior.set_gate("faults", EvidenceLevel.E2E_PASS.value)
    assert cmd_qualify(settings, "five-day") == 2

    prior.set_gate("dlc", EvidenceLevel.OFFLINE_PASS.value)
    called: list[str] = []

    def fake_five(settings_arg, run):
        del settings_arg
        called.append(run.run_id)
        return {
            "ok": True,
            "result_level": EvidenceLevel.E2E_PASS.value,
            "campaign_status": "PASS",
            "planned_runs": 6,
            "completed_runs": 6,
            "controller_failures": 0,
            "gameplay_losses": 1,
            "gameplay_passes": 5,
            "intervals": {"grand_days": 10, "strategist_days": 2.0, "needle_hours": 6.0},
            "failure_class": None,
            "failure_reasons": [],
        }

    monkeypatch.setattr("rimplayer.qualification.commands.run_five_day_phase", fake_five)
    code = cmd_qualify(settings, "five-day")
    assert code == 0
    assert called
    five_run = load_run(tmp_path / "qualification" / called[0])
    assert five_run.gate_status("five-day") == EvidenceLevel.E2E_PASS.value
    assert five_run.ready_for_gate_9b is False


def test_five_day_classifies_gameplay_wipe_not_controller() -> None:
    from rimplayer.qualification.five_day import classify_colony_row

    row = classify_colony_row(
        {
            "population_start": 3,
            "population_end": 0,
            "days_played": 2,
            "max_days": 5,
            "food_end": 0.0,
        }
    )
    assert row["bucket"] == "gameplay_loss"
    assert row["controller_critical"] is False
    assert row["gameplay_loss"] is True


def test_dlc_offline_suite_passes() -> None:
    from rimplayer.qualification.dlc import DLC_NAMES, qualify_dlc_offline

    for name in DLC_NAMES:
        result = qualify_dlc_offline(name)
        assert result["ok"] is True, (name, result)
        assert result["level"] == EvidenceLevel.OFFLINE_PASS.value


def test_qualify_report_derives_readiness_false_without_campaign(tmp_path: Path) -> None:
    from rimplayer.qualification.commands import cmd_qualify
    from rimplayer.qualification.report import (
        EvidencePointer,
        collect_requirements,
        derive_readiness,
    )

    settings = Settings(artifacts_dir=tmp_path, ai_mode="hybrid")
    # Empty artifacts → FileNotFoundError → exit 2
    assert cmd_qualify(settings, "report") == 2

    # Synthetic incomplete requirements must not flip ready true.
    reqs = {
        "q001_fixed_retested": EvidencePointer(ok=True, requirement="q001"),
        "bridge_live_health": EvidencePointer(ok=False, requirement="bridge", detail="missing"),
        "dlc_honest_level": EvidencePointer(ok=True, requirement="dlc", blocking=False),
    }
    ready, blockers = derive_readiness(reqs)
    assert ready is False
    assert any("bridge" in item for item in blockers)
    # collect_requirements on empty dir yields blockers (no crash)
    collected = collect_requirements(tmp_path, tmp_path)
    ready2, blockers2 = derive_readiness(collected)
    assert ready2 is False
    assert blockers2


@pytest.mark.asyncio
async def test_faults_offline_suite_passes(tmp_path: Path) -> None:
    from rimplayer.qualification.faults import run_offline_faults

    result = await run_offline_faults(tmp_path)
    assert result["ok"] is True
    for name, row in result["faults"].items():
        assert row["ok"] is True, name
