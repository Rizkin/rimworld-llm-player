"""Compare SQLite-derived projection vs HTTP vs WS vs visible DOM."""

from __future__ import annotations

from typing import Any


def dig(payload: dict[str, Any] | None, path: str) -> Any:
    if payload is None or path in {"", "N/A_archived_no_ws"}:
        return None
    cur: Any = payload
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def food_days_dom(value: Any) -> str:
    if value is None:
        return "NOT_RECORDED"
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "NOT_RECORDED"


def population_dom(value: Any) -> str:
    if value is None:
        return "—"
    return str(int(value))


def threat_dom(state: dict[str, Any]) -> str:
    game = state.get("game") if isinstance(state.get("game"), dict) else {}
    phase = game.get("combat_phase")
    if not phase:
        return "unknown"
    if phase in {"NO_THREAT", "THREAT_CLEAR"}:
        return "clear"
    hostile = game.get("hostile_count")
    if hostile is None:
        return str(phase)
    return f"{phase} · {hostile}"


def stale_dom(value: Any) -> str:
    return "stale" if bool(value) else "live"


def mode_dom(state: dict[str, Any]) -> str:
    run = state.get("run") if isinstance(state.get("run"), dict) else {}
    game = state.get("game") if isinstance(state.get("game"), dict) else {}
    controller = state.get("controller") if isinstance(state.get("controller"), dict) else {}
    concerns = state.get("concerns") if isinstance(state.get("concerns"), list) else []
    badge = str(run.get("badge") or "")
    if badge in {"COLONY_WIPE", "CONTROLLER_ERROR"}:
        return "emergency"
    phase = str(game.get("combat_phase") or "").upper()
    if phase in {"ENGAGE", "DRAFT", "RALLY", "PREPARE", "THREAT_DETECTED"}:
        return "emergency"
    for item in concerns:
        if isinstance(item, dict) and "crit" in str(item.get("severity") or "").lower():
            return "emergency"
    if game.get("paused") is True or badge.startswith("GAME_PAUSED_") or badge == "PAUSED":
        return "paused"
    phase_text = f"{controller.get('epoch_phase') or ''} {controller.get('grand_strategy_phase') or ''}".upper()
    if "REVIEW" in phase_text:
        return "review"
    return "normal"


def layer_dom(state: dict[str, Any]) -> str:
    run = state.get("run") if isinstance(state.get("run"), dict) else {}
    if not run.get("run_id"):
        return "none"
    dialogs = state.get("dialogs") if isinstance(state.get("dialogs"), dict) else {}
    controller = state.get("controller") if isinstance(state.get("controller"), dict) else {}
    game = state.get("game") if isinstance(state.get("game"), dict) else {}
    concerns = state.get("concerns") if isinstance(state.get("concerns"), list) else []
    doctrine = state.get("doctrine") if isinstance(state.get("doctrine"), dict) else {}
    epoch = state.get("epoch") if isinstance(state.get("epoch"), dict) else {}
    dialog_hot = bool(dialogs.get("instrumented")) and str(dialogs.get("status")) in {
        "DETECTED",
        "RESOLVING",
        "ESCALATED",
    }
    if dialog_hot:
        return "Blocking Dialog Manager"
    if run.get("badge") == "RECOVERING" or (
        isinstance(controller.get("watchdog"), str) and "recover" in controller["watchdog"].lower()
    ):
        return "Lifecycle recovery"
    phase = str(game.get("combat_phase") or "").upper()
    if phase in {"ENGAGE", "DRAFT", "RALLY", "PREPARE", "THREAT_DETECTED"}:
        return "Reflex"
    if any(isinstance(c, dict) and "crit" in str(c.get("severity") or "").lower() for c in concerns):
        return "Reflex"
    grand = str(controller.get("grand_strategy_phase") or "").upper()
    if "REVIEW" in grand or "PLAN" in grand:
        return "Grand Strategist"
    epoch_phase = str(controller.get("epoch_phase") or "").upper()
    commander = str(controller.get("commander_status") or "").upper()
    if "REVIEW" in epoch_phase or "REVIEW" in commander:
        return "Commander"
    route = controller.get("planner_route")
    if route in {"needle", "hybrid"}:
        return "Needle 3"
    if epoch.get("present"):
        return "Commander"
    if doctrine.get("present"):
        return "Grand Strategist"
    if route == "deterministic":
        return "Reflex"
    return "Needle 3"


def alert_counts_dom(state: dict[str, Any]) -> str:
    panel = state.get("alert_panel") if isinstance(state.get("alert_panel"), dict) else {}
    if panel.get("clear"):
        return "ALERTS CLEAR"
    return (
        f"CRITICAL {panel.get('critical_count', 0)}  "
        f"WARNING {panel.get('warning_count', 0)}  "
        f"WATCH {panel.get('watch_count', 0)}"
    )


def speed_label(state: dict[str, Any]) -> str:
    game = state.get("game") if isinstance(state.get("game"), dict) else {}
    if game.get("paused"):
        return "paused"
    speed = game.get("speed")
    if speed is None:
        return "—"
    return f"x{speed}"


def dialog_status_dom(state: dict[str, Any]) -> str:
    dialogs = state.get("dialogs") if isinstance(state.get("dialogs"), dict) else {}
    status = str(dialogs.get("status") or "NONE")
    return status.replace("_", " ")


def intel_dom(state: dict[str, Any]) -> str:
    intel = state.get("intelligence") if isinstance(state.get("intelligence"), dict) else {}
    return str(intel.get("freshness_label") or "NO_DATA")


def expected_dom(contract: dict[str, Any], state: dict[str, Any]) -> Any:
    cid = contract["id"]
    compare = contract["compare"]
    if cid == "C_DIALOG_STATUS" or contract.get("dom_transform") == "underscores_to_spaces":
        return dialog_status_dom(state)
    if compare == "run_id_prefix8":
        rid = dig(state, "run.run_id")
        if not rid:
            return "—"
        return str(rid)[:8]
    if compare == "food_days_dom":
        return food_days_dom(dig(state, "game.food_days"))
    if compare == "population_dom":
        return population_dom(dig(state, "game.population"))
    if compare == "threat_dom":
        return threat_dom(state)
    if compare == "stale_dom":
        return stale_dom(dig(state, "game.snapshot_stale"))
    if compare == "mode_dom":
        return mode_dom(state)
    if compare == "layer_dom":
        return layer_dom(state)
    if compare == "intel_dom":
        return intel_dom(state)
    if compare == "alert_counts_dom":
        return alert_counts_dom(state)
    if compare == "nullable_dash":
        path = contract["http_path"]
        if cid == "C_PERSONALITY":
            doctrine = state.get("doctrine") if isinstance(state.get("doctrine"), dict) else {}
            epoch = state.get("epoch") if isinstance(state.get("epoch"), dict) else {}
            value = doctrine.get("personality") or epoch.get("personality")
            return value if value else "—"
        if cid == "C_AI_MODE":
            value = dig(state, "run.ai_mode")
            return value if value else "ai —"
        value = dig(state, path)
        return value if value not in (None, "") else "—"
    if contract.get("dom_extract") == "tick_from_day_tick":
        return dig(state, "game.game_tick")
    if contract.get("dom_extract") == "day_from_day_tick":
        return dig(state, "game.day")
    if contract.get("dom_extract") == "speed_label":
        return speed_label(state)
    if contract.get("dom_extract") == "save_line":
        life = state.get("lifecycle") if isinstance(state.get("lifecycle"), dict) else {}
        save = life.get("last_verified_save") or "—"
        tick = life.get("last_save_tick")
        tick_s = "—" if tick is None else str(tick)
        return f"Save {save} at tick {tick_s}"
    if contract.get("dom_extract") == "controller_loop_ms":
        metrics = state.get("metrics") if isinstance(state.get("metrics"), dict) else {}
        val = metrics.get("controller_loop_ms_latest")
        if val is None:
            return "Controller loop NOT_RECORDED"
        return f"Controller loop {val} ms"
    if contract.get("dom_extract") == "intel_refresh_ms":
        metrics = state.get("metrics") if isinstance(state.get("metrics"), dict) else {}
        val = metrics.get("intelligence_refresh_ms_latest")
        if val is None:
            return "Intelligence refresh NOT_RECORDED"
        return f"Intelligence refresh {val} ms"
    if contract.get("dom_extract") == "colonist_count_summary":
        colonists = state.get("colonists") if isinstance(state.get("colonists"), list) else []
        n = len(colonists)
        if n == 0:
            return "No colonist snapshot."
        return f"{n} colonists in the snapshot."
    if contract.get("dom_extract") == "archived_banner":
        rid = dig(state, "run.run_id")
        return f"Reading archived run {rid}" if rid else None
    if compare == "exact":
        path = contract["http_path"]
        value = dig(state, path)
        prefix = contract.get("dom_prefix")
        if cid == "C_SYSTEM_RUN_ID":
            if not value:
                return "Run none"
            return f"Run {value}"
        if cid == "C_NEEDLE_RUNTIME":
            controller = state.get("controller") if isinstance(state.get("controller"), dict) else {}
            shown = controller.get("needle_runtime") or controller.get("planner_route")
            return f"Needle {shown}"
        if cid == "C_COMMANDER_LAYER":
            controller = state.get("controller") if isinstance(state.get("controller"), dict) else {}
            epoch = state.get("epoch") if isinstance(state.get("epoch"), dict) else {}
            shown = (
                controller.get("commander_status")
                or epoch.get("status")
                or controller.get("epoch_phase")
                or "—"
            )
            return f"Commander {shown}"
        if cid == "C_GRAND_LAYER":
            controller = state.get("controller") if isinstance(state.get("controller"), dict) else {}
            doctrine = state.get("doctrine") if isinstance(state.get("doctrine"), dict) else {}
            shown = controller.get("grand_strategy_phase") or doctrine.get("status") or "—"
            return f"Grand {shown}"
        if cid == "C_RUN_BADGE":
            return dig(state, "run.badge")
        if prefix and value is not None:
            return f"{prefix}{value}"
        return value
    return dig(state, contract["http_path"])


def normalize_dom_text(contract: dict[str, Any], text: str | None) -> Any:
    if text is None:
        return None
    extract = contract.get("dom_extract")
    if extract == "tick_from_day_tick":
        # "1 / 2500"
        if "/" in text:
            right = text.split("/", 1)[1].strip()
            try:
                return int(right.replace("—", "").strip() or "nan")
            except ValueError:
                return None if "—" in right else right
        return text
    if extract == "day_from_day_tick":
        left = text.split("/", 1)[0].strip()
        try:
            return int(left.replace("—", "").strip() or "nan")
        except ValueError:
            return None if "—" in left else left
    if contract["id"] == "C_MODE":
        return text.strip().lower()
    if contract["id"] == "C_RUN_BADGE":
        return text.strip()
    if contract["id"] == "C_DIALOG_STATUS":
        return text.strip()
    if contract["id"] == "C_INTEL_FRESHNESS":
        return text.strip()
    if contract["id"] == "C_ARCHIVED_BANNER":
        return text  # checked via contains
    if contract["id"] == "C_COLONIST_COUNT":
        return text
    if contract["id"] == "C_AI_MODE":
        return text.strip()
    return text.strip()


def values_equal(contract: dict[str, Any], expected: Any, actual: Any, *, body_text: str | None = None) -> bool:
    if contract["id"] == "C_ARCHIVED_BANNER":
        if not expected:
            return False
        return expected in (body_text or "")
    if contract["id"] == "C_COLONIST_COUNT":
        if expected is None or actual is None:
            return False
        exp_s = str(expected)
        act_s = str(actual)
        if exp_s in act_s or act_s in exp_s:
            return True
        import re

        em = re.search(r"(\d+)", exp_s)
        am = re.search(r"(\d+)", act_s)
        return bool(em and am and em.group(1) == am.group(1))
    if contract["id"] in {"C_MODE", "C_PAUSED_FLAG"}:
        return str(expected or "").strip().lower() == str(actual or "").strip().lower()
    if contract["id"] == "C_ALERT_COUNTS":
        import re

        def _norm_alerts(value: Any) -> str:
            return re.sub(r"\s+", " ", str(value or "").strip())

        return _norm_alerts(expected) == _norm_alerts(actual)
    if contract.get("dom_extract") in {"tick_from_day_tick", "day_from_day_tick"}:
        if expected is None and (actual is None or actual == "—"):
            return True
        try:
            return int(expected) == int(actual)
        except (TypeError, ValueError):
            return expected == actual
    if expected is None and actual in (None, "—", "", "NOT_RECORDED"):
        if contract["id"] in {"C_FOOD_DAYS"}:
            return actual == "NOT_RECORDED"
        return True
    return expected == actual


def classify_mismatch(
    *,
    sqlite_v: Any,
    http_v: Any,
    ws_v: Any,
    dom_v: Any,
    ws_applicable: bool,
) -> str:
    stages: list[str] = []
    if http_v != sqlite_v:
        stages.append("SQLITE_HTTP")
    if ws_applicable and ws_v != sqlite_v:
        stages.append("SQLITE_WS")
    if dom_v != sqlite_v and not (sqlite_v is None and dom_v in (None, "—")):
        # DOM compared on transformed expected; caller passes transformed sqlite as sqlite_v for DOM
        stages.append("SQLITE_DOM")
    if len(stages) > 1:
        return "MULTIPLE"
    return stages[0] if stages else "SQLITE_DOM"
