"""ADR-V2_1-FIRE-DOMAIN-01 §4.1: fire_emergency comes from alert labels, never explanation text.

Replays every saved live ``GET /api/v1/ui/alerts`` sample in the repo artifacts through
``compute_derived`` and compares it with the pre-fix substring rule.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.alerts.models import AlertKind
from rimplayer.alerts.normalizer import classify_label
from rimplayer.state import ColonyState, compute_derived

ROOT = Path(__file__).resolve().parents[2]
BUILD_CONTRACT_PROBE = (
    ROOT / "artifacts" / "rimapi_build_contract" / "20260928_161738" / "work" / "PROBE_RESULTS.json"
)
REPLAY_GLOBS = (
    "artifacts/rimapi_build_contract/*/work/PROBE_RESULTS.json",
    "artifacts/dialog_thaw_probe/*/READBACKS/*.json",
    "artifacts/outcome_fixes/*/LIVE_CHECKS.json",
    "artifacts/scenarios/**/*.json",
)
MEAL_SOURCE_LABEL = "Need meal source"
# UNVERIFIED: no fire alert was ever captured live on the pinned build (ADR §1.4 / §4.7).
# RimWorld's vanilla Alert_Fire label is used; the normalizer classifies any label containing
# "fire" as FIRE_ACTIVE. Live L2 must record the real label before re-lock.
UNVERIFIED_FIRE_LABEL = "Fire"


def _legacy_fire_flag(alerts: list[dict[str, Any]], fires: list[dict[str, Any]]) -> bool:
    """The pre-fix derive (state.py @ 7d3eb90): substring over the whole alert row."""
    return bool(fires) or any("fire" in str(alert).lower() for alert in alerts)


def _is_alert_rows(value: object) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(row, dict) and "label" in row and "explanation" in row for row in value)
    )


def _alert_samples(node: object, out: list[list[dict[str, Any]]]) -> None:
    if _is_alert_rows(node):
        out.append(node)  # type: ignore[arg-type]
        return
    if isinstance(node, dict):
        for value in node.values():
            _alert_samples(value, out)
    elif isinstance(node, list):
        for value in node:
            _alert_samples(value, out)


def _replay_samples() -> list[tuple[str, list[dict[str, Any]]]]:
    samples: list[tuple[str, list[dict[str, Any]]]] = []
    seen: set[Path] = set()
    for pattern in REPLAY_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            found: list[list[dict[str, Any]]] = []
            _alert_samples(payload, found)
            rel = path.relative_to(ROOT).as_posix()
            samples.extend((rel, rows) for rows in found)
    return samples


def _derived_fire(alerts: list[dict[str, Any]], fires: list[dict[str, Any]] | None = None) -> bool:
    state = ColonyState(game_tick=10, alerts=alerts, fires=fires or [])
    return compute_derived(state).fire_emergency


def _meal_source_alert() -> dict[str, Any]:
    samples: list[list[dict[str, Any]]] = []
    _alert_samples(json.loads(BUILD_CONTRACT_PROBE.read_text(encoding="utf-8")), samples)
    for rows in samples:
        for row in rows:
            if row.get("label") == MEAL_SOURCE_LABEL:
                return row
    raise AssertionError("saved live 'Need meal source' alert not found in build-contract probe")


def test_saved_live_meal_source_alert_mentions_campfire_only_in_explanation() -> None:
    row = _meal_source_alert()
    assert "fire" not in row["label"].lower()
    assert "campfire" in row["explanation"].lower()
    assert classify_label(row["label"]) is AlertKind.NO_FOOD_SOURCE


def test_meal_source_alert_tripped_legacy_rule() -> None:
    row = _meal_source_alert()
    assert _legacy_fire_flag([row], []) is True


def test_meal_source_alert_is_not_fire() -> None:
    assert _derived_fire([_meal_source_alert()]) is False


def test_campfire_in_explanation_is_not_fire() -> None:
    alert = {
        "label": "Need meal source",
        "explanation": "Build a stove, campfire, or nutrient dispenser.",
        "priority": "Medium",
        "targets": [],
        "cells": [],
    }
    assert _derived_fire([alert]) is False


@pytest.mark.parametrize("field", ["priority", "targets", "cells", "explanation"])
def test_non_label_fields_are_never_searched(field: str) -> None:
    alert: dict[str, Any] = {"label": "Need defenses", "explanation": "", "priority": "High",
                             "targets": [], "cells": []}
    alert[field] = "fire" if field in {"priority", "explanation"} else ["fire"]
    assert _derived_fire([alert]) is False


def test_fire_labelled_alert_is_fire_unverified_label() -> None:
    alert = {"label": UNVERIFIED_FIRE_LABEL, "explanation": "", "priority": "High",
             "targets": [], "cells": []}
    assert classify_label(UNVERIFIED_FIRE_LABEL) is AlertKind.FIRE_ACTIVE
    assert _derived_fire([alert]) is True
    assert _derived_fire([_meal_source_alert(), alert]) is True


def test_fires_list_still_sets_flag() -> None:
    assert _derived_fire([], fires=[{"id": 9}]) is True
    assert _derived_fire([_meal_source_alert()], fires=[{"id": 9}]) is True


def test_no_alerts_no_fires_is_not_fire() -> None:
    assert _derived_fire([]) is False


def test_replay_saved_live_alert_samples() -> None:
    samples = _replay_samples()
    assert samples, "no saved /ui/alerts samples found under artifacts/"
    meal_samples = 0
    true_to_false = 0
    false_to_true: list[str] = []
    for source, rows in samples:
        legacy = _legacy_fire_flag(rows, [])
        new = _derived_fire(rows)
        label_fire = any(classify_label(str(r.get("label") or "")) is AlertKind.FIRE_ACTIVE for r in rows)
        assert new is label_fire, source
        if any(r.get("label") == MEAL_SOURCE_LABEL for r in rows):
            meal_samples += 1
            assert legacy is True, source
            assert new is False, source
        if legacy and not new:
            true_to_false += 1
        if new and not legacy:
            false_to_true.append(source)
    assert meal_samples >= 1
    assert true_to_false >= meal_samples
    assert false_to_true == []
