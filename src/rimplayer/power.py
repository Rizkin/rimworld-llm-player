"""Live power-grid helpers for observation and minimal recovery.

Authority: GET /api/v1/map/power/info (documented GetMapPowerInfo shape) and
allowlisted POST /api/v1/map/building/power (toggle_building_power).

Does not import qualification.scenarios. Does not call RIMAPI.
"""

from __future__ import annotations

from typing import Any

# Fuel flickable generators — safe re-enable targets (day/night solar does not confound).
_FUEL_FLICKABLE_TOKENS = (
    "woodfiredgenerator",
    "chemfuelpoweredgenerator",
    "geothermalgenerator",
)
_NON_SOURCE_TOKENS = (
    "battery",
    "cooler",
    "heater",
    "lamp",
    "floodlight",
    "stove",
    "smelter",
    "fabricator",
    "machining",
    "nutrientpastedispenser",
)


def _as_float(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def _def_name(row: dict[str, Any] | str | None) -> str:
    if isinstance(row, str):
        return row
    if not isinstance(row, dict):
        return ""
    return str(
        row.get("def_name") or row.get("defName") or row.get("label") or row.get("name") or ""
    )


def margin_from_power_payload(power: dict[str, Any] | None) -> float | None:
    """Net generation − consumption from a power/info payload.

    Missing fields → None (UNKNOWN), never a healthy 0.0 default.
    Live keys: current_power − total_consumption (documented RIMAPI shape).
    """
    if not isinstance(power, dict) or not power:
        return None
    for key in ("margin", "net", "power_margin", "currentNetPower"):
        value = _as_float(power.get(key))
        if value is not None:
            return value
    current = _as_float(power.get("current_power"))
    if current is None:
        current = _as_float(power.get("current"))
    needed = _as_float(power.get("total_consumption"))
    if needed is None:
        needed = _as_float(power.get("needed") or power.get("consumption"))
    if current is not None and needed is not None:
        return current - needed
    return None


def critical_unpowered_from_payload(
    power: dict[str, Any] | None,
    *,
    buildings: list[dict[str, Any]] | None = None,
    power_margin: float | None = None,
) -> int | None:
    """Count critical unpowered consumers. Empty/missing power bag → None (UNKNOWN)."""
    if not isinstance(power, dict) or not power:
        return None
    for key in ("critical_unpowered", "critical_unpowered_count", "unpowered_count"):
        raw = power.get(key)
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            continue
    consumers_raw = power.get("consume_power_buildings")
    powered_raw = power.get("consumption_power_on")
    if isinstance(consumers_raw, (int, float)) and not isinstance(consumers_raw, bool):
        consumers_n = int(consumers_raw)
        if isinstance(powered_raw, (int, float)) and not isinstance(powered_raw, bool):
            return max(0, consumers_n - int(powered_raw))
    if isinstance(consumers_raw, list) and consumers_raw:
        margin = power_margin if power_margin is not None else margin_from_power_payload(power)
        if margin is None:
            return None
        if margin >= 0:
            return 0
        on_ids: set[int] = set()
        for row in buildings or []:
            if not isinstance(row, dict) or row.get("power_on") is not True:
                continue
            try:
                on_ids.add(int(row.get("id") or row.get("thing_id") or -1))
            except (TypeError, ValueError):
                continue
        count = 0
        for item in consumers_raw:
            try:
                cid = int(item if not isinstance(item, dict) else (item.get("id") or -1))
            except (TypeError, ValueError):
                continue
            if cid not in on_ids:
                count += 1
        return count
    return None


def current_power_from_payload(power: dict[str, Any] | None) -> float | None:
    if not isinstance(power, dict):
        return None
    value = _as_float(power.get("current_power"))
    if value is not None:
        return value
    return _as_float(power.get("current"))


def produce_building_ids(power: dict[str, Any] | None) -> set[int]:
    if not isinstance(power, dict):
        return set()
    rows = power.get("produce_power_buildings") or []
    if not isinstance(rows, list):
        return set()
    out: set[int] = set()
    for item in rows:
        try:
            out.add(int(item))
        except (TypeError, ValueError):
            continue
    return out


def is_fuel_flickable_generator(row: dict[str, Any] | str | None) -> bool:
    name = _def_name(row).lower().replace(" ", "")
    if not name:
        return False
    if any(tok in name for tok in _NON_SOURCE_TOKENS):
        return False
    return any(tok in name for tok in _FUEL_FLICKABLE_TOKENS)


def building_power_switch_off(row: dict[str, Any]) -> bool | None:
    """True/False when the payload exposes flip state; None when UNKNOWN."""
    for key in ("power_on", "PowerOn", "powered", "is_powered", "SwitchIsOn"):
        if key in row:
            return row[key] is False
    nested = row.get("power") or row.get("comp_power")
    if isinstance(nested, dict):
        for key in ("PowerOn", "power_on", "SwitchIsOn"):
            if key in nested:
                return nested[key] is False
    return None


def power_outage_pressure(power: dict[str, Any] | None, alerts: list[Any] | None = None) -> bool:
    """True when live observation shows a generation deficit or power alert."""
    for alert in alerts or []:
        if isinstance(alert, dict):
            kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
            label = str(alert.get("label") or "").lower()
            if "POWER" in kind or any(
                tok in label for tok in ("power shortage", "power failure", "no power", "low power")
            ):
                return True
        else:
            text = str(alert).lower()
            if any(tok in text for tok in ("power shortage", "power failure", "no power")):
                return True
    margin = margin_from_power_payload(power)
    if margin is not None and margin < 0:
        return True
    current = current_power_from_payload(power)
    consumption = _as_float((power or {}).get("total_consumption")) if isinstance(power, dict) else None
    if current is not None and consumption is not None and current <= 0 and consumption > 0:
        return True
    # Generation collapse without crossing into negative margin (live WoodFired cut
    # often leaves a small residual while total_possible_power stays high).
    possible = _as_float((power or {}).get("total_possible_power")) if isinstance(power, dict) else None
    if (
        possible is not None
        and possible > 50.0
        and current is not None
        and current < possible * 0.1
    ):
        return True
    return False


def flickable_generators_to_reenable(
    buildings: list[Any] | None,
    power: dict[str, Any] | None,
    *,
    outage: bool,
) -> list[dict[str, Any]]:
    """Fuel flickable generators that should be turned back on.

    Explicit switch-off is always recovered (even before derived outage pressure).
    UNKNOWN / stale-on heuristics require outage pressure so healthy grids are not
    toggled. Never targets batteries, consumers, solar/wind, or Vanometric.
    """
    producing = produce_building_ids(power)
    candidates: list[dict[str, Any]] = []
    current = current_power_from_payload(power)
    possible = _as_float((power or {}).get("total_possible_power")) if isinstance(power, dict) else None
    collapsed = current is not None and (
        current <= 0
        or (possible is not None and possible > 50.0 and current < possible * 0.1)
    )
    for row in buildings or []:
        if not isinstance(row, dict):
            continue
        if not is_fuel_flickable_generator(row):
            continue
        try:
            bid = int(row.get("id") or row.get("thing_id") or 0)
        except (TypeError, ValueError):
            continue
        if bid <= 0:
            continue
        switch_off = building_power_switch_off(row)
        if switch_off is True:
            candidates.append({"id": bid, "def_name": _def_name(row), "reason": "switch_off"})
            continue
        if not outage:
            continue
        if switch_off is False and not collapsed:
            continue
        if switch_off is False and collapsed:
            candidates.append(
                {
                    "id": bid,
                    "def_name": _def_name(row),
                    "reason": "stale_switch_on_collapsed",
                }
            )
            continue
        # UNKNOWN switch
        if bid not in producing:
            candidates.append(
                {"id": bid, "def_name": _def_name(row), "reason": "absent_from_produce"}
            )
            continue
        if collapsed:
            candidates.append(
                {
                    "id": bid,
                    "def_name": _def_name(row),
                    "reason": "outage_unknown_switch_collapsed",
                }
            )
    # Fixture generators sometimes appear in produce_power_buildings before
    # map/buildings rows catch up. Recover the sole collapsed produce id.
    if outage and collapsed and not candidates and len(producing) == 1:
        sole = next(iter(producing))
        candidates.append(
            {
                "id": int(sole),
                "def_name": "",
                "reason": "sole_produce_id_collapsed",
            }
        )
    candidates.sort(key=lambda item: int(item["id"]))
    return candidates
