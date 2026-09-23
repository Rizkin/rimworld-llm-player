"""Dashboard controller-config mutation isolation and personality/cadence requests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.config_schema import CadenceConfigBody, PersonalityConfigBody
from rimplayer.dashboard.routes import assert_dashboard_mutation_isolation
from rimplayer.dashboard.strategy_config import apply_personality_request, enqueue_personality
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.ledger import Ledger
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _client(tmp_path: Path) -> tuple[TestClient, str, Ledger]:
    db = tmp_path / "cfg.sqlite3"
    ledger = Ledger(db)
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.close()
    client = TestClient(create_app(db, config_dir=tmp_path / "profiles"))
    return client, run_id, Ledger(db)


def test_dashboard_package_does_not_import_mutation_writers() -> None:
    assert_dashboard_mutation_isolation()


def test_personality_put_persists_pending_and_gameloop_applies(tmp_path: Path) -> None:
    client, run_id, ledger = _client(tmp_path)
    body = {
        "run_id": run_id,
        "preset": "Technologist",
    }
    response = client.put("/api/dashboard/config/personality", json=body)
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "PENDING"
    assert payload["policy_change_pending"] is True
    assert payload["desired"]["preset"] == "Technologist"
    request_id = payload["request_id"]
    pending = ledger.get_controller_config_request(request_id)
    assert pending is not None
    assert pending["status"] == "PENDING"

    grand = GrandStrategyManager(10, 2, model="openai/gpt-5.6-sol-pro", origin_tick=0)
    # Seed an active Moderate doctrine personality version so the change dirties Grand.
    grand.note_personality(preset_profile(PersonalityPreset.MODERATE))
    profile = apply_personality_request(
        ledger,
        tmp_path / "profiles",
        pending,
        tick=12_000,
    )
    assert profile.preset == PersonalityPreset.TECHNOLOGIST
    applied = ledger.get_controller_config_request(request_id)
    assert applied is not None
    assert applied["status"] == "APPLIED"
    assert applied["applied_tick"] == 12_000
    assert grand.note_personality(profile) is True
    assert grand.needs_grand(12_000) is True
    stored = ledger.load_run_controller_config(run_id)
    assert stored is not None
    assert stored["personality"]["preset"] == "Technologist"
    ledger.close()


def test_invalid_preset_is_422(tmp_path: Path) -> None:
    client, run_id, ledger = _client(tmp_path)
    response = client.put(
        "/api/dashboard/config/personality",
        json={"run_id": run_id, "preset": "NotARealPreset"},
    )
    assert response.status_code == 422
    assert ledger.list_pending_controller_configs(run_id) == []
    ledger.close()


def test_forbidden_gameplay_fields_rejected(tmp_path: Path) -> None:
    client, run_id, ledger = _client(tmp_path)
    for payload in (
        {"run_id": run_id, "preset": "Moderate", "route": "/api/v1/game/speed"},
        {"run_id": run_id, "preset": "Moderate", "pawn_id": 3},
        {"run_id": run_id, "preset": "Moderate", "coordinates": {"x": 1, "y": 2}},
        {"run_id": run_id, "preset": "Moderate", "action": "draft"},
        {"run_id": run_id, "preset": "Moderate", "rimapi_url": "http://127.0.0.1:8765"},
        {
            "run_id": run_id,
            "grand_strategy_days": 10,
            "strategic_epoch_days": 2,
            "needle_interval_hours": 6,
            "method": "POST",
        },
    ):
        path = (
            "/api/dashboard/config/cadence"
            if "grand_strategy_days" in payload
            else "/api/dashboard/config/personality"
        )
        response = client.put(path, json=payload)
        assert response.status_code == 422, payload
    ledger.close()


def test_cadence_put_and_bounds(tmp_path: Path) -> None:
    client, run_id, ledger = _client(tmp_path)
    ok = client.put(
        "/api/dashboard/config/cadence",
        json={
            "run_id": run_id,
            "grand_strategy_days": 10,
            "strategic_epoch_days": 2,
            "needle_interval_hours": 6,
        },
    )
    assert ok.status_code == 200
    bad = client.put(
        "/api/dashboard/config/cadence",
        json={
            "run_id": run_id,
            "grand_strategy_days": 4,
            "strategic_epoch_days": 3,
            "needle_interval_hours": 6,
        },
    )
    assert bad.status_code == 422
    ledger.close()


def test_openapi_mutations_are_config_only(tmp_path: Path) -> None:
    client, _run_id, ledger = _client(tmp_path)
    schema = client.get("/openapi.json").json()
    for path, methods in schema["paths"].items():
        extra = set(methods) - {"get"}
        if not extra:
            continue
        assert extra <= {"put"}, path
        assert path.startswith("/api/dashboard/config/"), path
    ledger.close()


def test_personality_schema_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        PersonalityConfigBody.model_validate(
            {"run_id": "r1", "preset": "Moderate", "draft": True}
        )
    with pytest.raises(ValidationError):
        CadenceConfigBody.model_validate(
            {
                "run_id": "r1",
                "grand_strategy_days": 10,
                "strategic_epoch_days": 2,
                "needle_interval_hours": 6,
                "pause": True,
            }
        )


def test_enqueue_does_not_write_active_before_apply(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "q.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    body = PersonalityConfigBody(run_id=run_id, preset=PersonalityPreset.TECHNOLOGIST)
    result = enqueue_personality(ledger, tmp_path / "profiles", body, raw=body.model_dump(mode="json"))
    assert result["status"] == "PENDING"
    assert not (tmp_path / "profiles" / "active.json").exists()
    ledger.close()
