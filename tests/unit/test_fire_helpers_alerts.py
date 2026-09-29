"""fire_helpers.fire_alerts must classify by alert label/kind, never by explanation text."""

from __future__ import annotations

from types import SimpleNamespace

from rimplayer.qualification.scenarios.fire_helpers import fire_alerts, fire_detected, fire_snapshot

_MEAL_EXPLANATION = (
    "Your colonists need a place to cook meals. Build a stove, campfire, or nutrient dispenser."
)
MEAL_SOURCE = {
    "label": "Need meal source",
    "explanation": _MEAL_EXPLANATION,
    "priority": "Medium",
    "targets": [],
    "cells": [],
}
LIVE_FIRE = {
    "label": "Fire!",
    "explanation": "There is a fire in the home area.",
    "priority": "Critical",
    "targets": [34911],
    "cells": [],
}


def test_need_meal_source_dict_is_not_fire() -> None:
    assert fire_alerts([MEAL_SOURCE]) == []


def test_need_meal_source_plain_string_is_not_fire() -> None:
    assert fire_alerts(["Need meal source"]) == []
    assert fire_alerts([f"Need meal source: {_MEAL_EXPLANATION}"]) == []
    assert fire_alerts([str(MEAL_SOURCE)]) == []


def test_live_fire_alert_is_fire() -> None:
    assert fire_alerts([MEAL_SOURCE, LIVE_FIRE]) == [LIVE_FIRE]


def test_canonical_fire_kind_is_fire() -> None:
    row = {"kind": "FIRE_ACTIVE", "label": ""}
    assert fire_alerts([row]) == [row]


def test_fire_snapshot_ignores_meal_source() -> None:
    state = SimpleNamespace(alerts=[MEAL_SOURCE], things=[], fires=[], derived=None, game_tick=1)
    snap = fire_snapshot(state)
    assert snap["fire_alert"] is False
    assert fire_detected(snap) is False

    state.alerts = [MEAL_SOURCE, LIVE_FIRE]
    snap = fire_snapshot(state)
    assert snap["fire_alert"] is True
    assert fire_detected(snap) is True
