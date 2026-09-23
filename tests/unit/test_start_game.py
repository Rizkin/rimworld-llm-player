from __future__ import annotations

import pytest
from pydantic import ValidationError

from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.config import Settings, difficulty_def_name_for_start
from rimplayer.lifecycle import start_game_bounced
from rimplayer.models import GameStartRequest


def test_empty_env_difficulty_def_name_becomes_medium() -> None:
    settings = Settings(difficulty_def_name="")
    assert settings.difficulty_def_name == "Medium"
    assert difficulty_def_name_for_start(settings) == "Medium"


def test_display_label_is_not_used_for_start() -> None:
    settings = Settings(
        difficulty_def_name="Adventure Story",
        difficulty_display_name="Adventure Story",
    )
    assert settings.difficulty_def_name == "Medium"
    assert settings.difficulty_display_name == "Adventure Story"
    assert difficulty_def_name_for_start(settings) == "Medium"


def test_game_start_request_rejects_display_label() -> None:
    with pytest.raises(ValidationError):
        GameStartRequest(
            storyteller_name="Randy",
            difficulty_name="Adventure Story",
            map_size=250,
        )
    body = GameStartRequest(
        storyteller_name="Randy",
        difficulty_name="Medium",
        map_size=250,
    )
    assert body.difficulty_name == "Medium"


def test_start_game_authorize_rejects_adventure_story_label() -> None:
    with pytest.raises((AuthorizationError, ValidationError)):
        authorize(
            "POST",
            "/api/v1/game/start",
            semantic="start_game",
            body={
                "storyteller_name": "Randy",
                "difficulty_name": "Adventure Story",
                "map_size": 250,
                "permadeath": False,
            },
        )
    allowed, payload, _query = authorize(
        "POST",
        "/api/v1/game/start",
        semantic="start_game",
        body={
            "storyteller_name": "Randy",
            "difficulty_name": "Medium",
            "map_size": 250,
            "permadeath": False,
        },
    )
    assert allowed.route == "/api/v1/game/start"
    assert payload is not None
    assert payload["difficulty_name"] == "Medium"


def test_start_game_includes_documented_starting_season() -> None:
    allowed, payload, _query = authorize(
        "POST",
        "/api/v1/game/start",
        semantic="start_game",
        body={
            "storyteller_name": "Randy",
            "difficulty_name": "Medium",
            "map_size": 250,
            "permadeath": False,
            "planet_coverage": 0.3,
            "world_seed": "backgammon",
            "starting_tile": "89802",
            "starting_season": "2",
            "overall_rainfall": 2,
            "overall_temperature": 2,
            "overall_population": 2,
            "landmark_density": 2,
        },
    )
    assert allowed.route == "/api/v1/game/start"
    assert payload is not None
    assert payload["starting_season"] == "2"
    assert payload["starting_tile"] == "89802"
    assert payload["difficulty_name"] == "Medium"


def test_start_game_bounced_without_mapinitializing() -> None:
    assert start_game_bounced(["playing", "notinitialized", "playing"], playable=True, tile_ok=False) is True
    assert (
        start_game_bounced(
            ["playing", "notinitialized", "mapinitializing", "playing"],
            playable=True,
            tile_ok=False,
        )
        is False
    )
    assert start_game_bounced(["playing", "notinitialized", "playing"], playable=True, tile_ok=True) is False
