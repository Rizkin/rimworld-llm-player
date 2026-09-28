from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any

# Live Core WorkTypeDefs. BedRest is not a WorkTypeDef (live refusal).
SAFE_FLOOR = {
    "Firefighter": 1,
    "Patient": 1,
    "PatientBedRest": 1,
}

DAY0_PRIORITIES = {
    "Firefighter": 1,
    "Patient": 1,
    "PatientBedRest": 1,
    "Doctor": 1,
    "Hauling": 2,
    "Growing": 2,
    "Cooking": 2,
    "Construction": 3,
    "Mining": 4,
    "Research": 4,
}


def apply_safety_floor(priorities: dict[str, int]) -> dict[str, int]:
    merged = dict(priorities)
    for key, value in SAFE_FLOOR.items():
        current = int(merged.get(key, 4))
        if current == 0 or current > value:
            merged[key] = value
    return merged


def work_type_def_names(defs: object) -> set[str] | None:
    """Return live WorkTypeDef names from GET /api/v1/def/all, or None if unknown."""
    payload = defs
    if isinstance(defs, dict):
        payload = defs.get("work_type_defs") or defs.get("workTypes") or defs
    if not isinstance(payload, list) or not payload:
        return None
    names: set[str] = set()
    for item in payload:
        if isinstance(item, str) and item.strip():
            names.add(item.strip())
            continue
        if not isinstance(item, dict):
            continue
        name = item.get("def_name") or item.get("defName") or item.get("name")
        if name:
            names.add(str(name).strip())
    return names or None


def _pawn_payload(pawn: dict[str, Any]) -> dict[str, Any]:
    nested = pawn.get("pawn") or pawn.get("colonist")
    if isinstance(nested, dict):
        info = pawn.get("detailes") or pawn.get("details") or pawn
        if isinstance(info, dict):
            merged = dict(nested)
            merged.update({k: v for k, v in info.items() if k not in {"pawn", "colonist"}})
            return merged
        return nested
    return pawn


def pawn_work_rows(pawn: dict[str, Any]) -> list[dict[str, Any]]:
    info = _pawn_payload(pawn)
    work_info = info.get("work_info") if isinstance(info.get("work_info"), dict) else info
    rows = work_info.get("work_priorities") if isinstance(work_info, dict) else None
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, dict)]
    return []


# WorkTypeDef → incapability / WorkTag aliases (case-insensitive).
# Covers CTRL-001 Hunting/Hauling plus Firefighter/Cooking food+fire reflexes.
_WORK_INCAP_ALIASES: dict[str, frozenset[str]] = {
    "firefighter": frozenset({"firefighter", "firefighting"}),
    "hauling": frozenset({"hauling", "manualdumb", "dumb labor", "dumb_labor"}),
    "hunting": frozenset({"hunting", "violence", "violent"}),
    "cooking": frozenset({"cooking"}),
    "growing": frozenset({"growing", "plantwork", "plants"}),
    "construction": frozenset({"construction", "manualskilled", "skilled labor"}),
    "doctor": frozenset({"doctor", "caring"}),
}


def pawn_disabled_work_types(pawn: dict[str, Any]) -> set[str]:
    info = _pawn_payload(pawn)
    raw = info.get("disabled_work_types") or info.get("disabledWorkTypes") or []
    names: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                names.add(item.strip())
            elif isinstance(item, dict):
                name = item.get("def_name") or item.get("work_type") or item.get("name")
                if name:
                    names.add(str(name).strip())
    return names


def pawn_incapability_tokens(pawn: dict[str, Any]) -> set[str]:
    info = _pawn_payload(pawn)
    raw = (
        info.get("incapabilities")
        or info.get("incapable_of")
        or info.get("disabled_work")
        or []
    )
    tokens: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                tokens.add(item.strip().lower())
            elif isinstance(item, dict):
                name = item.get("def_name") or item.get("name") or item.get("label")
                if name:
                    tokens.add(str(name).strip().lower())
    return tokens


def work_type_blocked(pawn: dict[str, Any], work: str) -> bool:
    """True when set_work_priority for this WorkTypeDef must not be emitted."""
    work_key = work.strip().lower()
    if not work_key:
        return True
    disabled = {name.lower() for name in pawn_disabled_work_types(pawn)}
    if work_key in disabled:
        return True
    for row in pawn_work_rows(pawn):
        name = str(row.get("work_type") or row.get("work") or row.get("def_name") or "")
        if name.lower() == work_key and row.get("is_totally_disabled"):
            return True
    incap = pawn_incapability_tokens(pawn)
    if work_key in incap:
        return True
    aliases = _WORK_INCAP_ALIASES.get(work_key, frozenset())
    if incap & aliases:
        return True
    return False


# Pawn_WorkSettings.GetPriority returns this for any stored value > 0 on a humanlike pawn
# while PlaySettings.useWorkPriorities is false (VERIFIED_BINARY). RIMAPI 1.10.0 cannot read
# the setting, so the mode is inferred from readback values only.
SIMPLE_MODE_PRIORITY = 3


class WorkPriorityMode(StrEnum):
    SIMPLE_EQUIVALENT = "SIMPLE_EQUIVALENT"
    MANUAL_OBSERVED = "MANUAL_OBSERVED"


def pawn_work_priority_map(pawn: dict[str, Any] | None) -> dict[str, int] | None:
    """Effective priority per work type (lower-case key); None when no work list was read.

    RIMAPI only lists rows with GetPriority > 0, so a work type missing from a present list
    is 0 or incapable.
    """
    if not isinstance(pawn, dict):
        return None
    info = _pawn_payload(pawn)
    container: object = info.get("work_info")
    if not isinstance(container, dict):
        container = info.get("colonist_work_info")
    if not isinstance(container, dict):
        container = info
    rows = container.get("work_priorities") if isinstance(container, dict) else None
    if not isinstance(rows, list):
        return None
    values: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("work_type") or row.get("work") or row.get("def_name")
        raw = row.get("priority")
        if raw is None:
            raw = row.get("value")
        if not name or raw is None or isinstance(raw, bool):
            continue
        try:
            values[str(name).strip().lower()] = int(raw)
        except (TypeError, ValueError):
            continue
    return values


def work_priority_readback(pawn: dict[str, Any] | None, work: str) -> int | None:
    """Effective priority for one work type: absent row = 0; None when the list is unknown."""
    values = pawn_work_priority_map(pawn)
    if values is None:
        return None
    return max(0, values.get(work.strip().lower(), 0))


def _humanlike_readback(pawn: dict[str, Any]) -> bool:
    """Only humanlike pawns have a skill tracker, so a skills readback proves humanlike."""
    info = _pawn_payload(pawn)
    skills = info.get("skills")
    if isinstance(skills, (dict, list)) and skills:
        return True
    for key in ("work_info", "colonist_work_info"):
        work = info.get(key)
        if isinstance(work, dict) and isinstance(work.get("skills"), list) and work["skills"]:
            return True
    return False


def infer_work_priority_mode(pawns: Iterable[dict[str, Any]]) -> WorkPriorityMode:
    """MANUAL_OBSERVED only when a present row of a humanlike colonist reads other than 3."""
    for pawn in pawns:
        if not isinstance(pawn, dict) or not _humanlike_readback(pawn):
            continue
        values = pawn_work_priority_map(pawn) or {}
        if any(value > 0 and value != SIMPLE_MODE_PRIORITY for value in values.values()):
            return WorkPriorityMode.MANUAL_OBSERVED
    return WorkPriorityMode.SIMPLE_EQUIVALENT


def work_priority_already_effective(
    current: int | None, requested: int, mode: WorkPriorityMode
) -> bool:
    """True when writing ``requested`` cannot change job selection given the readback."""
    if current is None:
        return False
    if requested <= 0:
        return current <= 0
    if current <= 0:
        return False
    if mode == WorkPriorityMode.SIMPLE_EQUIVALENT:
        return True
    return current == requested


def pawn_enabled_work_types(
    pawn: dict[str, Any],
    live_names: set[str] | None = None,
) -> list[str]:
    """Live WorkTypeDef names this pawn can receive a priority for."""
    disabled = {name.lower() for name in pawn_disabled_work_types(pawn)}
    enabled: list[str] = []
    seen: set[str] = set()
    rows = pawn_work_rows(pawn)
    if rows:
        for row in rows:
            if row.get("is_totally_disabled"):
                continue
            name = row.get("work_type") or row.get("work") or row.get("def_name")
            if not name:
                continue
            text = str(name).strip()
            key = text.lower()
            if not text or key in seen or key in disabled:
                continue
            if live_names is not None and text not in live_names:
                continue
            seen.add(key)
            enabled.append(text)
        return enabled
    if live_names:
        return [name for name in live_names if name.lower() not in disabled]
    return []


def day0_work_priorities(
    pawn: dict[str, Any],
    live_names: set[str] | None = None,
) -> dict[str, int]:
    capable = {name.lower(): name for name in pawn_enabled_work_types(pawn, live_names)}
    if not capable:
        return {}
    chosen: dict[str, int] = {}
    for work, priority in DAY0_PRIORITIES.items():
        actual = capable.get(work.lower())
        if actual is None:
            continue
        chosen[actual] = priority
    if not chosen:
        return {}
    floored = apply_safety_floor(chosen)
    return {name: value for name, value in floored.items() if name.lower() in capable}
