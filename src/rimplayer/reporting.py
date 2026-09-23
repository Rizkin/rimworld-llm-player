from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rimplayer.classify import DiagnosticSignals, classify_run
from rimplayer.config import Settings, get_settings
from rimplayer.ledger import Ledger
from rimplayer.models import GameplayOutcome
from rimplayer.state import ColonyState


def classify_outcome(state: ColonyState, *, days: int, forbidden: bool, manual: bool) -> str | None:
    classified = classify_run(
        state,
        days=days,
        signals=DiagnosticSignals(forbidden=forbidden, manual=manual),
    )
    if classified.outcome == "IN_PROGRESS" and not classified.ended:
        return classified.failure
    if classified.failure and classified.ended and classified.outcome not in {
        GameplayOutcome.HEALTHY_COLONY_PASS.value,
        GameplayOutcome.SURVIVAL_PASS.value,
        GameplayOutcome.COLONY_WIPE.value,
    }:
        return classified.failure
    if classified.ended:
        return classified.outcome
    return None


def write_run_report(run_id: str, payload: dict[str, Any], settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    path = cfg.artifacts_dir / "runs" / run_id
    path.mkdir(parents=True, exist_ok=True)
    target = path / "report.json"
    target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return target


def dashboard_line(state: ColonyState, extra: dict[str, Any]) -> str:
    return (
        f"d{state.day} t{state.game_tick} spd={state.speed} pop={state.derived.living_colonists} "
        f"food={state.derived.food_days:.1f}d temp={state.weather.get('temperature')} "
        f"hostiles={int(state.derived.hostile_presence)} med={state.derived.bleeding_count} "
        f"intent={extra.get('intent')} strategy={extra.get('strategy')} "
        f"route={extra.get('planner_route')} needle={extra.get('needle_confidence')} "
        f"ai={extra.get('ai_health')} save={extra.get('last_save')} "
        f"last={extra.get('last_action')} wd={extra.get('watchdog')}"
    )


def report_from_ledger(ledger: Ledger, run_id: str) -> dict[str, Any]:
    from rimplayer.alerts.summaries import report_alert_stats

    alerts = ledger.alert_history(run_id, limit=500)
    return {
        "run_id": run_id,
        "recent_actions": [],
        "alerts": report_alert_stats(alerts),
        "blocking_dialogs": {
            "events": ledger.list_dialog_events(run_id),
            "attempts": ledger.list_dialog_attempts(run_id),
            "resolutions": ledger.list_dialog_resolutions(run_id),
            "names": ledger.list_dialog_names(run_id),
        },
    }
