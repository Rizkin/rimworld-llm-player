"""Endpoint classification is allowlist membership, not a guess about what a route does."""

from __future__ import annotations

import json

from rimplayer.authorization import FORBIDDEN_ROUTES, allowed_mutations
from rimplayer.capability_catalog import (
    CLASS_ADMIN,
    CLASS_PLAYER,
    CLASS_READ,
    CLASS_SYSTEM,
    CLASS_UNKNOWN,
    build_catalogue,
    classify_endpoint,
    write_catalogue,
)


def test_classify_matches_allowlist_and_forbidden_sets() -> None:
    assert classify_endpoint("GET", "/api/v1/game/state") == CLASS_READ
    assert classify_endpoint("POST", "/api/v1/game/speed") == CLASS_PLAYER
    assert classify_endpoint("POST", "/api/v1/pawn/spawn") == CLASS_ADMIN
    assert classify_endpoint("POST", "/api/v1/dev/console") == CLASS_ADMIN
    assert classify_endpoint("POST", "/api/v1/camera/screenshot") == CLASS_UNKNOWN
    for method, route in allowed_mutations():
        assert classify_endpoint(method, route) == CLASS_PLAYER
    for method, route in FORBIDDEN_ROUTES:
        assert classify_endpoint(method, route) == CLASS_ADMIN


def test_unknown_write_is_not_a_player_action() -> None:
    dump = [
        {"method": "GET", "path": "/api/v1/game/state", "category": "Game"},
        {"method": "POST", "path": "/api/v1/game/speed", "category": "Game"},
        {"method": "POST", "path": "/api/v1/item/spawn", "category": "Items"},
        {"method": "POST", "path": "/api/v1/dev/something-new", "category": "Dev"},
        {"method": "POST", "path": "/api/v1/camera/screenshot", "category": "Camera"},
    ]
    catalogue = build_catalogue(dump, source="fixture")
    by_path = {(row["method"], row["path"]): row["classification"] for row in catalogue["endpoints"]}
    assert by_path[("POST", "/api/v1/camera/screenshot")] == CLASS_UNKNOWN
    assert by_path[("POST", "/api/v1/dev/something-new")] == CLASS_SYSTEM
    semantics = {row["semantic"] for row in catalogue["player_actions"]}
    assert "set_draft" in semantics
    assert "pause" in semantics
    assert all(row["live_tested"] is False for row in catalogue["player_actions"])
    assert all(row["certification"] == "NOT_TESTABLE" for row in catalogue["player_actions"])


def test_write_catalogue_does_not_mark_anything_passed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dump = tmp_path / "endpoints.json"
    dump.write_text(
        json.dumps(
            [
                {"method": "GET", "path": "/api/v1/ui/alerts", "category": "UI"},
                {"method": "POST", "path": "/api/v1/things/set-forbidden", "category": "Things"},
            ]
        ),
        encoding="utf-8",
    )
    artifacts = tmp_path / "artifacts"
    write_catalogue(artifacts, dump, matrix_path=tmp_path / "CAPABILITY_MATRIX.md")
    cert = json.loads((artifacts / "capabilities" / "certification.json").read_text(encoding="utf-8"))
    assert cert["mode"] == "not_executed"
    assert {row["status"] for row in cert["actions"]} == {"NOT_TESTABLE"}
    matrix = (tmp_path / "CAPABILITY_MATRIX.md").read_text(encoding="utf-8")
    assert "ADMIN_FORBIDDEN" in matrix
    assert "POST /api/v1/pawn/spawn" in matrix
