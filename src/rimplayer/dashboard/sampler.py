"""Compact colony snapshot for the dashboard. No RIMAPI calls."""

from __future__ import annotations

from typing import Any

from rimplayer.dashboard.metric_extract import METRIC_GAP_TICKS, extract_metric_sample
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState, pawn_draft_flag

_OWNERSHIP_LONG_TICKS = 2500


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _pawn_id(pawn: dict[str, Any]) -> int | None:
    for key in ("id", "pawn_id", "thing_id"):
        parsed = _as_int(pawn.get(key))
        if parsed is not None:
            return parsed
    return None


def _pawn_name(pawn: dict[str, Any], pawn_id: int) -> str:
    raw = pawn.get("name")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, dict):
        for key in ("nick", "nickname", "first", "name"):
            text = raw.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    for key in ("name_short", "label"):
        text = pawn.get(key)
        if isinstance(text, str) and text.strip():
            return text.strip()
    return f"pawn {pawn_id}"


def _need(pawn: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _as_float(pawn.get(key))
        if value is not None:
            return value
    needs = pawn.get("needs")
    if isinstance(needs, dict):
        for key in keys:
            value = _as_float(needs.get(key))
            if value is not None:
                return value
    return None


def _strings(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if not isinstance(value, list):
        return []
    found: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            found.append(item.strip())
        elif isinstance(item, dict):
            for key in ("def_name", "defName", "name", "label"):
                text = item.get(key)
                if isinstance(text, str) and text.strip():
                    found.append(text.strip())
                    break
    return found


def _skills(pawn: dict[str, Any]) -> list[dict[str, Any]]:
    raw = pawn.get("skills")
    rows: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        for name, item in raw.items():
            if isinstance(item, dict):
                level = _as_int(item.get("level") if "level" in item else item.get("Level"))
                passion = item.get("passion") or item.get("Passion")
                rows.append({"name": str(name), "level": level, "passion": passion})
            else:
                rows.append({"name": str(name), "level": _as_int(item), "passion": None})
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("def_name")
            if not isinstance(name, str) or not name:
                continue
            rows.append(
                {
                    "name": name,
                    "level": _as_int(item.get("level")),
                    "passion": item.get("passion"),
                }
            )
    return rows


def _job(pawn: dict[str, Any]) -> str | None:
    for key in ("current_job", "cur_job", "job"):
        value = pawn.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            label = value.get("def_name") or value.get("name") or value.get("job_def")
            if isinstance(label, str) and label.strip():
                return label.strip()
    return None


def _temperature(state: ColonyState) -> float | None:
    weather = state.weather
    for key in ("temperature", "outdoor_temperature", "outdoorTemp"):
        value = _as_float(weather.get(key))
        if value is not None:
            return value
    return None


def _alert_counts(state: ColonyState) -> tuple[int, int]:
    critical = 0
    high = 0
    for row in state.alerts:
        if not isinstance(row, dict):
            continue
        label = str(row.get("priority") or "").lower()
        if "crit" in label:
            critical += 1
        elif "high" in label:
            high += 1
    return critical, high


def colonist_payload(
    state: ColonyState,
    *,
    ownership: list[dict[str, int | str]],
    drafted: dict[int, bool],
) -> list[dict[str, Any]]:
    owners = {int(row["pawn_id"]): row for row in ownership if "pawn_id" in row}
    cards: list[dict[str, Any]] = []
    for pawn in state.living():
        pawn_id = _pawn_id(pawn)
        if pawn_id is None:
            continue
        owner = owners.get(pawn_id)
        draft = drafted.get(pawn_id)
        if draft is None:
            draft = pawn_draft_flag(pawn)
        cards.append(
            {
                "pawn_id": pawn_id,
                "name": _pawn_name(pawn, pawn_id),
                "downed": pawn.get("downed") if isinstance(pawn.get("downed"), bool) else None,
                "bleeding": pawn.get("bleeding") if isinstance(pawn.get("bleeding"), bool) else None,
                "hunger": _need(pawn, "hunger", "food"),
                "rest": _need(pawn, "rest", "sleep"),
                "mood": _need(pawn, "mood"),
                "current_job": _job(pawn),
                "drafted": draft,
                "traits": _strings(pawn.get("traits")),
                "incapabilities": _strings(pawn.get("incapabilities") or pawn.get("disabled_work")),
                "skills": _skills(pawn),
                "ownership": owner,
                "observed_tick": state.game_tick,
            }
        )
    return cards


def build_snapshot_payload(
    state: ColonyState,
    *,
    extra: dict[str, Any],
    ownership: list[dict[str, int | str]],
    drafted: dict[int, bool],
) -> dict[str, Any]:
    critical, high = _alert_counts(state)
    derived = state.derived
    return {
        "game_tick": state.game_tick,
        "day": state.day,
        "speed": state.speed,
        "paused": state.paused,
        "temperature": _temperature(state),
        "population": derived.living_colonists,
        "food_days": derived.food_days,
        "medicine": derived.medicine,
        "accessible_food_stacks": derived.accessible_food_stacks,
        "forbidden_food_stacks": derived.forbidden_food_stacks,
        "bed_capacity": derived.bed_capacity,
        "shelter_capacity": derived.shelter_capacity,
        "combat_phase": state.combat_phase.value,
        "hostile_count": derived.hostile_count,
        "insectoid_count": derived.insectoid_count,
        "hostile_presence": derived.hostile_presence,
        "under_attack": derived.under_attack,
        "bleeding_count": derived.bleeding_count,
        "starving_colonists": derived.starving_colonists,
        "fire_emergency": derived.fire_emergency,
        "active_critical_alerts": critical,
        "active_high_alerts": high,
        "storyteller": state.storyteller,
        "difficulty": state.difficulty,
        "world_seed": state.world_seed,
        "starting_tile": state.starting_tile,
        "environment": [item.value for item in state.environment],
        "strategy": extra.get("strategy"),
        "planner_route": extra.get("planner_route"),
        "needle_confidence": extra.get("needle_confidence"),
        "ai_mode": extra.get("ai_health"),
        "watchdog": extra.get("watchdog"),
        "last_save": extra.get("last_save"),
        "last_action": extra.get("last_action"),
        "needle_runtime": extra.get("needle_runtime"),
        "needle_generation": extra.get("needle_generation"),
        "needle_layers": extra.get("needle_layers"),
        "needle_weights_path": extra.get("needle_weights_path"),
        "needle_weights_sha256": extra.get("needle_weights_sha256"),
        "epoch_phase": extra.get("epoch_phase"),
        "commander_status": extra.get("commander_status"),
        "grand_strategy_phase": extra.get("grand_strategy_phase"),
        "dialog_manager": extra.get("dialog_manager"),
        "blocking_dialog": extra.get("blocking_dialog"),
        "dialog_pause_owner": extra.get("dialog_pause_owner"),
        "ai_cadence": extra.get("ai_cadence"),
        "colonists": colonist_payload(state, ownership=ownership, drafted=drafted),
        "ownership_long_ticks": _OWNERSHIP_LONG_TICKS,
    }


def record_live_sample(
    ledger: Ledger,
    state: ColonyState,
    *,
    run_id: str,
    timeline_id: str | None,
    extra: dict[str, Any],
    ownership: list[dict[str, int | str]] | None = None,
    drafted: dict[int, bool] | None = None,
) -> None:
    try:
        payload = build_snapshot_payload(
            state,
            extra=extra,
            ownership=ownership or [],
            drafted=drafted or {},
        )
        ledger.upsert_dashboard_snapshot(
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=state.game_tick,
            payload=payload,
        )
        metrics = extract_metric_sample(
            state,
            extra=extra,
            sqlite_path=ledger.path,
            log_path=None,
            include_process_rss=True,
        )
        ledger.record_metric_sample_if_due(
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=state.game_tick,
            min_gap_ticks=METRIC_GAP_TICKS,
            **metrics.as_record(),
        )
    except Exception as exc:
        from rimplayer.failures import record_exception

        record_exception(
            ledger,
            component="dashboard",
            category="DASHBOARD_SNAPSHOT",
            message=f"{type(exc).__name__}: {exc}",
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=state.game_tick,
            exc=exc,
            operation="record_live_sample",
            recoverable=True,
        )
