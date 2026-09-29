"""Defense analyzer ``fire_alert_observed`` comes from alert labels, never explanation text.

Same rule as ``test_fire_detection`` (ADR-V2_1-FIRE-DOMAIN-01 §4.1), applied to
``analyze_defense``. Replays every saved live ``GET /api/v1/ui/alerts`` sample.
"""

from __future__ import annotations

from typing import Any

from rimplayer.alerts.models import AlertKind
from rimplayer.alerts.normalizer import classify_label
from rimplayer.intelligence.analyzers.defense import analyze_defense
from rimplayer.intelligence.models.common import SeverityBand
from rimplayer.state import ColonyState, compute_derived
from tests.unit.test_fire_detection import (
    MEAL_SOURCE_LABEL,
    UNVERIFIED_FIRE_LABEL,
    _legacy_fire_flag,
    _meal_source_alert,
    _replay_samples,
)


def _dossier(alerts: list[dict[str, Any]], fires: list[dict[str, Any]] | None = None) -> Any:
    state = ColonyState(game_tick=10, alerts=alerts, fires=fires or [])
    state.derived = compute_derived(state)
    return analyze_defense(state).fire_safety


def test_meal_source_alert_is_not_observed_fire() -> None:
    row = _meal_source_alert()
    assert _legacy_fire_flag([row], []) is True
    fire = _dossier([row])
    assert fire.fire_alert_observed is False
    assert fire.fire_emergency is False
    assert fire.severity is SeverityBand.LOW


def test_campfire_in_explanation_is_not_observed_fire() -> None:
    alert = {
        "label": "Need meal source",
        "explanation": "Build a stove, campfire, or nutrient dispenser.",
        "priority": "Medium",
        "targets": [],
        "cells": [],
    }
    assert _dossier([alert]).fire_alert_observed is False


def test_fire_labelled_alert_is_observed_fire_unverified_label() -> None:
    alert = {"label": UNVERIFIED_FIRE_LABEL, "explanation": "", "priority": "High",
             "targets": [], "cells": []}
    fire = _dossier([_meal_source_alert(), alert])
    assert fire.fire_alert_observed is True
    assert fire.fire_emergency is True
    assert fire.severity is SeverityBand.HIGH


def test_replay_saved_live_alert_samples_defense() -> None:
    samples = _replay_samples()
    assert samples, "no saved /ui/alerts samples found under artifacts/"
    meal_samples = 0
    false_to_true: list[str] = []
    for source, rows in samples:
        legacy = _legacy_fire_flag(rows, [])
        observed = _dossier(rows).fire_alert_observed
        label_fire = any(classify_label(str(r.get("label") or "")) is AlertKind.FIRE_ACTIVE for r in rows)
        assert observed is label_fire, source
        if any(r.get("label") == MEAL_SOURCE_LABEL for r in rows):
            meal_samples += 1
            assert legacy is True, source
            assert observed is False, source
        if observed and not legacy:
            false_to_true.append(source)
    assert meal_samples >= 1
    assert false_to_true == []
