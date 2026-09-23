"""Canonical alert pipeline: normalize, lifecycle, routing, AI summaries, dashboard."""

from __future__ import annotations

from pathlib import Path

from rimplayer.alerts import (
    AlertCategory,
    AlertKind,
    AlertNormalizer,
    AlertSeverity,
    AlertTracker,
    active_alerts,
    build_epoch_alert_summary,
    build_grand_alert_summary,
    classify_label,
    lethal_needs_targets,
    needle_alert_lines,
    planner_alerts,
    report_alert_stats,
    route_alert,
)
from rimplayer.ledger import Ledger
from rimplayer.planner.router import build_observation
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.models import ColonyEpochSignals
from rimplayer.strategy.needle_context import (
    MAX_NEEDLE_CONTEXT_CHARS,
    NeedleContextBuilder,
    NeedleContextRequest,
    OperationalDomain,
)
from rimplayer.strategy.regime_change import detect_regime_changes, enrich_signals_from_alerts

_LIVE_ALERTS = [
    {
        "label": "Need warm clothes",
        "explanation": "All of your colonists will lack warm clothes when the cold season comes.",
        "priority": "High",
        "targets": [649, 655],
        "cells": [],
    },
    {
        "label": "Starvation",
        "explanation": "These colonists are starving:\n  - Scott\r\n  - Beniko\r\n  - Bentley\n\nGet them some food.",
        "priority": "High",
        "targets": [649, 652, 655],
        "cells": [],
    },
    {"label": "3 colonists idle", "explanation": "...", "priority": "Medium", "targets": [], "cells": []},
]


def _state(alerts: list[dict[str, object]], tick: int, day: int = 0) -> ColonyState:
    state = ColonyState(game_tick=tick, day=day, pawns=[{"id": 649}, {"id": 652}, {"id": 655}], alerts=alerts)
    state.derived = compute_derived(state)
    return state


def test_active_alerts_dedupes_and_sorts_by_priority() -> None:
    rows = active_alerts(_state(_LIVE_ALERTS + [_LIVE_ALERTS[1]], 10))
    assert [r["label"] for r in rows] == ["Need warm clothes", "Starvation", "3 colonists idle"]
    assert planner_alerts(_state(_LIVE_ALERTS, 10))[1] == {
        "kind": "STARVATION",
        "label": "Starvation",
        "priority": "High",
        "targets": 3,
    }


def test_classify_live_and_hint_labels() -> None:
    assert classify_label("Starvation") is AlertKind.STARVATION
    assert classify_label("Exhaustion") is AlertKind.EXHAUSTION
    assert classify_label("Medical treatment needed") is AlertKind.NEEDS_TREATMENT
    assert classify_label("Colonist needs rescue") is AlertKind.COLONIST_DOWNED
    assert classify_label("Colonist left unburied") is AlertKind.UNBURIED
    assert classify_label("3 colonists idle") is AlertKind.IDLE
    assert classify_label("Need warm clothes") is AlertKind.UNKNOWN_RIMWORLD_ALERT
    assert classify_label("Manhunter pack") is AlertKind.MANHUNTER
    assert classify_label("Predator hunting Beniko") is AlertKind.HOSTILE_PRESENT
    assert classify_label("Fire in the home area") is AlertKind.FIRE_ACTIVE
    assert classify_label("Low food") is AlertKind.FOOD_LOW


def test_unknown_alert_persisted(tmp_path: Path) -> None:
    normalizer = AlertNormalizer()
    alert = normalizer.normalize_row(
        {"label": "WeirdFutureDLCAlert", "priority": "Medium", "targets": [1]},
        map_id=0,
        game_tick=100,
    )
    assert alert is not None
    assert alert.kind is AlertKind.UNKNOWN_RIMWORLD_ALERT
    assert alert.category is AlertCategory.UNKNOWN
    ledger = Ledger(tmp_path / "unknown.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id="t1")
    tracker.observe(_state([{"label": "WeirdFutureDLCAlert", "priority": "Medium", "targets": [1]}], 100))
    history = ledger.alert_history(run_id)
    ledger.close()
    assert len(history) == 1
    assert history[0]["normalized_kind"] == "UNKNOWN_RIMWORLD_ALERT"
    assert history[0]["active"] == 1


def test_lethal_needs_targets_fall_back_to_all_living_when_untargeted() -> None:
    state = _state([{"label": "Exhaustion", "priority": "High", "targets": []}], 10)
    assert lethal_needs_targets(state) == {649: ["EXHAUSTION"], 652: ["EXHAUSTION"], 655: ["EXHAUSTION"]}
    state = _state(_LIVE_ALERTS, 10)
    assert lethal_needs_targets(state) == {649: ["STARVATION"], 652: ["STARVATION"], 655: ["STARVATION"]}
    assert state.derived.lethal_needs_pawns == 3


def test_tracker_records_open_and_clear_transitions_only(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "alerts.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id="t1")
    tracker.observe(_state(_LIVE_ALERTS, 1000))
    tracker.observe(_state(_LIVE_ALERTS, 2000))
    tracker.observe(_state([_LIVE_ALERTS[0]], 3000, day=1))
    tracker.observe(_state(_LIVE_ALERTS[:2], 4000, day=1))
    tracker.close(5000)
    history = ledger.alert_history(run_id)
    events = ledger.alert_events(run_id=run_id)
    ledger.close()
    by_label: dict[str, list[dict[str, object]]] = {}
    for row in history:
        by_label.setdefault(str(row["label"]), []).append(row)
    assert len(by_label["Need warm clothes"]) == 1
    assert by_label["Need warm clothes"][0]["cleared_tick"] == 5000
    starvation = by_label["Starvation"]
    assert [r["first_seen_tick"] for r in starvation] == [1000, 4000]
    assert starvation[0]["cleared_tick"] == 3000
    assert starvation[0]["active"] == 0
    assert starvation[1]["cleared_tick"] == 5000
    assert starvation[0]["targets_json"] == "[649, 652, 655]"
    assert starvation[0]["priority"] == "CRITICAL"
    assert starvation[0]["normalized_kind"] == "STARVATION"
    assert starvation[0]["category"] == "SURVIVAL"
    assert starvation[0]["first_seen_wall_time"] is not None
    assert '"label": "Starvation"' in str(starvation[0]["raw_payload_json"])
    idle = by_label["3 colonists idle"][0]
    assert idle["cleared_tick"] == 3000
    summary = tracker.summary()
    assert summary["Starvation"] == {"kind": "STARVATION", "opened": 2, "active_ticks": 2000}
    assert summary["Need warm clothes"]["kind"] == "UNKNOWN_RIMWORLD_ALERT"
    assert summary["Need warm clothes"]["opened"] == 1
    assert summary["Need warm clothes"]["active_ticks"] == 3000
    assert any(e["event_type"] == "NEW" for e in events)
    assert any(e["event_type"] == "RESOLVED" for e in events)


def test_hundred_identical_polls_one_row(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "dup.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id="t1")
    for tick in range(100, 1100, 10):
        tracker.observe(_state([_LIVE_ALERTS[1]], tick))
    history = ledger.alert_history(run_id)
    events = ledger.alert_events(run_id=run_id)
    ledger.close()
    assert len(history) == 1
    assert history[0]["active"] == 1
    assert history[0]["occurrence_count"] >= 90
    assert sum(1 for e in events if e["event_type"] == "NEW") == 1


def test_lifecycle_escalate_resolve_reopen(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "life.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id="t1")
    low = {"label": "Low food", "priority": "Medium", "targets": []}
    state = _state([low], 1000)
    state.derived.food_days = 2.5
    tracker.observe(state)
    state = _state([low], 2000)
    state.derived.food_days = 0.4
    state.derived.starving_colonists = 0
    tracker.observe(state)
    active = tracker.active_canonical
    assert active and active[0].severity >= AlertSeverity.DANGER
    tracker.observe(_state([], 3000))
    assert not tracker.active_canonical
    tracker.observe(_state([low], 4000))
    history = ledger.alert_history(run_id)
    events = ledger.alert_events(run_id=run_id)
    ledger.close()
    assert len(history) >= 2
    assert any(e["event_type"] == "ESCALATED" for e in events)
    assert any(e["event_type"] == "REOPENED" for e in events)
    assert any(e["event_type"] == "RESOLVED" for e in events)


def test_timeline_rollback_deactivates_future_alerts(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "tl.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    tracker = AlertTracker(ledger, run_id=run_id, timeline_id="future")
    tracker.observe(_state(_LIVE_ALERTS, 5000))
    assert ledger.active_alerts(run_id=run_id)
    ledger.invalidate_future_state("future")
    active = ledger.active_alerts(run_id=run_id, timeline_id="future")
    history = ledger.alert_history(run_id)
    ledger.close()
    assert active == []
    assert history  # historical rows remain
    assert all(row["active"] == 0 for row in history)


def test_ledger_migrates_old_alerts_table(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "old.sqlite3"
    con = sqlite3.connect(path)
    con.execute(
        """
        CREATE TABLE alerts (
            alert_id TEXT PRIMARY KEY, run_id TEXT, timeline_id TEXT, label TEXT NOT NULL,
            priority TEXT, explanation TEXT, targets_json TEXT, first_seen_tick INTEGER,
            first_seen_day INTEGER, last_seen_tick INTEGER, cleared_tick INTEGER,
            created_at TEXT NOT NULL
        )
        """
    )
    con.commit()
    con.close()
    ledger = Ledger(path)
    run_id = ledger.start_run(ai_mode="none")
    alert_id = ledger.open_alert(
        run_id=run_id,
        timeline_id=None,
        label="Starvation",
        kind="STARVATION",
        priority="High",
        explanation=None,
        targets=[1],
        game_tick=5,
        day=0,
        category="SURVIVAL",
        severity=60,
    )
    ledger.clear_alert(alert_id, game_tick=9)
    row = ledger.alert_history(run_id)[0]
    ledger.close()
    assert row["normalized_kind"] == "STARVATION"
    assert row["active"] == 0
    assert row["category"] == "SURVIVAL"


def test_tracker_without_ledger_still_summarizes_and_builds_planner_view() -> None:
    tracker = AlertTracker(None)
    tracker.observe(_state(_LIVE_ALERTS, 0))
    view_open = tracker.planner_view(_state(_LIVE_ALERTS, 300))
    tracker.observe(_state([], 500))
    assert tracker.summary()["Starvation"] == {"kind": "STARVATION", "opened": 1, "active_ticks": 500}
    starving = [a for a in view_open["active_alerts"] if a["kind"] == "STARVATION"][0]
    assert starving["kind"] == "STARVATION"
    assert starving["targets"] == [649, 652, 655]
    assert starving["age_ticks"] == 300
    view_closed = tracker.planner_view(_state([], 850))
    assert view_closed["active_alerts"] == []
    cleared = {(r["kind"], r["event"], r["ticks_ago"]) for r in view_closed["recent_alert_transitions"]}
    assert ("STARVATION", "CLEARED", 350) in cleared


def test_planner_observation_carries_alerts_and_starvation_threat() -> None:
    tracker = AlertTracker(None)
    state = _state(_LIVE_ALERTS, 10)
    tracker.observe(state)
    obs = build_observation(state, [], [], alert_view=tracker.planner_view(state))
    assert {"kind": "STARVATION", "label": "Starvation", "priority": "High", "targets": 3} in obs.alerts
    assert "starvation" in obs.threats
    assert obs.mood_risks == []
    assert obs.active_alerts[0]["kind"] in {"STARVATION", "UNKNOWN_RIMWORLD_ALERT"}
    dumped = obs.model_dump()
    assert dumped["alerts"][1]["label"] == "Starvation"
    assert dumped["defenses"]["insectoids_on_map"] == 0


def test_routing_starvation_wakes_reflex() -> None:
    alert = AlertNormalizer().normalize_row(_LIVE_ALERTS[1], game_tick=1)
    assert alert is not None
    decision = route_alert(alert)
    assert decision.wake_reflex is True
    assert decision.controller_priority == 1
    assert decision.operational_domain == "FOOD"


def test_needle_domain_filter_and_budget() -> None:
    normalizer = AlertNormalizer()
    starvation = normalizer.normalize_row(_LIVE_ALERTS[1], game_tick=10)
    research = normalizer.normalize_row(
        {"label": "Research finished", "priority": "Low", "targets": []},
        game_tick=10,
    )
    food_low = normalizer.normalize_row(
        {"label": "Low food", "priority": "Medium", "targets": []},
        game_tick=10,
        food_days=1.0,
    )
    assert starvation is not None and research is not None and food_low is not None
    alerts = [starvation, research, food_low]
    food_lines = needle_alert_lines(alerts, domain="FOOD", now_tick=100, max_lines=5)
    assert any("starvation" in line.lower() for line in food_lines)
    assert all("research" not in line.lower() for line in food_lines)
    assert len(food_lines) <= 5
    obs = build_observation(_state(_LIVE_ALERTS, 10), [], [])
    built = NeedleContextBuilder().build(
        NeedleContextRequest(
            observation=obs,
            canonical_alerts=alerts,
            domain_override=OperationalDomain.FOOD,
        )
    )
    assert built.context_chars <= MAX_NEEDLE_CONTEXT_CHARS
    assert built.call_needle is True
    assert "ALERT" in built.text or "starvation" in built.text.lower() or "food" in built.text.lower()


def test_commander_and_grand_summaries() -> None:
    rows = [
        {
            "normalized_kind": "FOOD_LOW",
            "category": "FOOD",
            "severity": 40,
            "first_seen_tick": 0,
            "cleared_tick": 1000,
            "active": 0,
        },
        {
            "normalized_kind": "FOOD_LOW",
            "category": "FOOD",
            "severity": 40,
            "first_seen_tick": 2000,
            "cleared_tick": 3000,
            "active": 0,
        },
        {
            "normalized_kind": "STARVATION",
            "category": "SURVIVAL",
            "severity": 60,
            "first_seen_tick": 2500,
            "cleared_tick": 4000,
            "active": 0,
        },
        {
            "normalized_kind": "POWER_SHORTAGE",
            "category": "POWER",
            "severity": 40,
            "first_seen_tick": 100,
            "cleared_tick": None,
            "active": 1,
            "last_seen_tick": 5000,
        },
    ]
    epoch = build_epoch_alert_summary(rows, epoch_start_tick=0, epoch_end_tick=5000)
    assert epoch.counts_by_kind["FOOD_LOW"] == 2
    assert "FOOD_LOW" in epoch.repeated_kinds
    assert any("food system" in lesson for lesson in epoch.strategic_lessons)
    grand = build_grand_alert_summary(rows, end_tick=5000)
    assert grand.top_repeated_families
    assert grand.critical_incident_counts.get("STARVATION") == 1
    stats = report_alert_stats(rows)
    assert stats["critical_incidents"] >= 1
    assert stats["most_repeated"]["kind"] == "FOOD_LOW"


def test_ui_blocker_create_and_resolve(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "bdm.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    alert_id = ledger.open_alert(
        run_id=run_id,
        timeline_id="t1",
        label="Blocking dialog detected",
        kind="BLOCKING_DIALOG",
        category="UI_BLOCKER",
        priority="medium",
        severity=40,
        explanation="NAMING Colony",
        targets=[],
        game_tick=10,
        day=0,
        source_type="blocking_dialog",
        fingerprint="BLOCKING_DIALOG:fp1:Blocking dialog detected",
    )
    row = ledger.alert_by_id(alert_id)
    assert row is not None
    assert row["category"] == "UI_BLOCKER"
    assert row["normalized_kind"] == "BLOCKING_DIALOG"
    ledger.clear_alert(alert_id, game_tick=20)
    cleared = ledger.alert_by_id(alert_id)
    ledger.close()
    assert cleared is not None
    assert cleared["active"] == 0
    assert cleared["lifecycle_state"] == "RESOLVED"


def test_regime_change_ignores_ordinary_alert() -> None:
    signals = ColonyEpochSignals(population=3, baseline_population=3, starving_colonists=0)
    enriched = enrich_signals_from_alerts(
        signals,
        [
            {
                "normalized_kind": "IDLE",
                "severity": 10,
                "active": 1,
                "first_seen_tick": 0,
                "targets_json": "[]",
            }
        ],
        population=3,
        now_tick=10_000,
    )
    assert detect_regime_changes(enriched) == []
    enriched2 = enrich_signals_from_alerts(
        signals,
        [
            {
                "normalized_kind": "STARVATION",
                "severity": 60,
                "active": 1,
                "first_seen_tick": 0,
                "targets_json": "[1, 2]",
            }
        ],
        population=3,
        now_tick=20_000,
    )
    assert enriched2.starving_colonists >= 2
    assert any(item.kind.value == "SURVIVAL_COLLAPSE" for item in detect_regime_changes(enriched2))
