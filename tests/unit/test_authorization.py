from __future__ import annotations

import pytest
from pydantic import ValidationError

from rimplayer.authorization import (
    DIAGNOSTIC_GET_ROUTES,
    AuthorizationError,
    authorize,
    mutation_for_semantic,
)
from rimplayer.models import DraftStatusRequest


def test_forbidden_route() -> None:
    with pytest.raises(AuthorizationError):
        authorize("POST", "/api/v1/pawn/edit/health", semantic="set_draft", body={"pawn_id": 1})


def test_unknown_route() -> None:
    with pytest.raises(AuthorizationError):
        authorize("POST", "/api/v1/not-a-route", semantic="set_draft", body={})


def test_draft_dto_cannot_serialize_kill() -> None:
    with pytest.raises(ValidationError):
        DraftStatusRequest.model_validate({"pawn_id": 1, "is_drafted": True, "kill": True})
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/pawn/edit/status",
            semantic="set_draft",
            body={"pawn_id": 1, "is_drafted": True, "kill": True},
        )


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        DraftStatusRequest.model_validate({"pawn_id": 1, "is_drafted": True, "resurrect": True})


def test_integer_ids_required() -> None:
    with pytest.raises(ValidationError):
        DraftStatusRequest.model_validate({"pawn_id": "184", "is_drafted": True})


def test_draft_allowlist_ok() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/pawn/edit/status",
        semantic="set_draft",
        body={"pawn_id": 184, "is_drafted": True},
    )
    assert allowed.route.endswith("/pawn/edit/status")
    assert body == {"pawn_id": 184, "is_drafted": True}
    assert query is None
    dumped = DraftStatusRequest(pawn_id=184, is_drafted=True).model_dump()
    assert "kill" not in dumped
    assert "resurrect" not in dumped


def test_set_forbidden_matches_upstream_dto() -> None:
    """Upstream SetForbiddenRequestDto is {thing_ids, map_id, forbidden}; Bruno Things/Set Forbidden."""
    allowed, body, query = authorize(
        "POST",
        "/api/v1/things/set-forbidden",
        semantic="set_forbidden",
        body={"thing_ids": [12345, 12346], "map_id": 0, "forbidden": False},
    )
    assert allowed.route.endswith("/things/set-forbidden")
    assert body == {"thing_ids": [12345, 12346], "map_id": 0, "forbidden": False}
    assert query is None
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/things/set-forbidden",
            semantic="set_forbidden",
            body={"thing_ids": [12345], "forbidden": False},
        )
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/things/set-forbidden",
            semantic="set_forbidden",
            body={"thing_ids": ["12345"], "map_id": 0, "forbidden": False},
        )


def test_run_in_background_json_bool_body() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/game/settings/toggle/run-in-background",
        semantic="run_in_background",
        body=True,
    )
    assert allowed.route.endswith("/toggle/run-in-background")
    assert body is True
    assert query is None
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/game/settings/toggle/run-in-background",
            semantic="run_in_background",
            body={"enabled": True},
        )


def test_direct_job_rejects_haul() -> None:
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/pawn/job",
            semantic="direct_pawn_job",
            body={"pawn_id": 1, "job_def": "Haul"},
        )


def test_cache_control_is_diagnostic_only() -> None:
    assert ("GET", "/api/v1/cache/status") in DIAGNOSTIC_GET_ROUTES
    for semantic, route in (
        ("cache_clear", "/api/v1/cache/clear"),
        ("cache_disable", "/api/v1/cache/disable"),
        ("cache_enable", "/api/v1/cache/enable"),
    ):
        mutation = mutation_for_semantic(semantic)
        assert mutation is not None
        assert mutation.diagnostic_only is True
        assert mutation.route == route
        with pytest.raises(AuthorizationError, match="diagnostic-only"):
            authorize("POST", route, semantic=semantic, body={})
        allowed, body, query = authorize(
            "POST", route, semantic=semantic, body={}, diagnostic_probe=True
        )
        assert allowed.route == route
        assert body == {}
        assert query is None


def test_save_requires_file_name_body() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/game/save",
        semantic="save_game",
        body={"file_name": "rimplayer_A"},
    )
    assert allowed.route == "/api/v1/game/save"
    assert body == {"file_name": "rimplayer_A"}
    assert query is None
    with pytest.raises(AuthorizationError):
        authorize("POST", "/api/v1/game/save", semantic="save_game", body={})
    with pytest.raises(AuthorizationError):
        authorize(
            "POST",
            "/api/v1/game/save",
            semantic="save_game",
            body={"file_name": "rimplayer_A"},
            query={"name": "rimplayer_A"},
        )


def test_load_uses_file_name_body() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/game/load",
        semantic="load_game",
        body={"file_name": "rimplayer_A", "skip_mod_mismatch": True},
    )
    assert allowed.route == "/api/v1/game/load"
    assert body["file_name"] == "rimplayer_A"
    assert body["skip_mod_mismatch"] is True
    assert query is None


def test_check_zone_uses_documented_rectangle() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/builder/check-zone",
        semantic="zone_validate",
        body={
            "map_id": 0,
            "point_a": {"x": 10, "y": 0, "z": 10},
            "point_b": {"x": 12, "y": 0, "z": 12},
        },
    )
    assert allowed.route == "/api/v1/builder/check-zone"
    assert body == {
        "map_id": 0,
        "point_a": {"x": 10, "y": 0, "z": 10},
        "point_b": {"x": 12, "y": 0, "z": 12},
    }
    assert query is None
    with pytest.raises((AuthorizationError, ValidationError)):
        authorize(
            "POST",
            "/api/v1/builder/check-zone",
            semantic="zone_validate",
            body={"map_id": 0, "cells": [{"x": 1, "y": 0, "z": 1}]},
        )


def test_quit_allowlisted_for_lifecycle() -> None:
    allowed, body, query = authorize(
        "POST",
        "/api/v1/game/quit",
        semantic="quit_game",
        body={},
    )
    assert allowed.route == "/api/v1/game/quit"
    assert body == {}
    assert query is None
