"""Deterministic faction and settlement names. Ledger is the source of truth."""

from __future__ import annotations

from rimplayer.ledger import Ledger

_PREFIX = {
    "faction": "Faction",
    "colony": "Colony",
    "settlement": "Colony",
    "site": "Site",
    "outpost": "Outpost",
}


def name_kind(window_type: str, title: str, body: str) -> str:
    kind = window_type.strip()
    blob = f"{kind} {title} {body}".lower()
    if kind == "Dialog_NamePlayerFaction" or (
        "nameplayerfaction" in kind.lower() and "settlement" not in kind.lower()
    ):
        return "faction"
    if kind == "Dialog_NamePlayerFactionAndSettlement" or "factionandsettlement" in kind.lower():
        return "faction_and_settlement"
    if "outpost" in blob:
        return "outpost"
    if "site" in blob and "settlement" not in blob and "colony" not in blob:
        return "site"
    return "colony"


def format_name(kind: str, index: int) -> str:
    if kind == "faction":
        counter = "faction"
    elif kind in {"colony", "settlement", "faction_and_settlement"}:
        counter = "colony"
    else:
        counter = kind
    prefix = _PREFIX.get(counter)
    if prefix is None:
        raise ValueError(f"unknown name kind {kind}")
    if index < 1 or index > 999:
        raise ValueError("name index out of range")
    return f"{prefix}-{index:03d}"


def allocate_name(
    ledger: Ledger | None,
    *,
    run_id: str | None,
    timeline_id: str | None,
    fingerprint: str,
    kind: str,
    memory: dict[str, str],
) -> str:
    """Same fingerprint in the same run always returns the same name."""
    counter_kind = (
        "faction"
        if kind == "faction"
        else "colony"
        if kind in {"colony", "settlement", "faction_and_settlement"}
        else kind
    )
    if ledger is not None and run_id is not None:
        return ledger.assign_dialog_name(
            run_id=run_id,
            timeline_id=timeline_id,
            kind=counter_kind,
            fingerprint=f"{fingerprint}:{counter_kind}",
        )
    key = f"{fingerprint}:{counter_kind}"
    existing = memory.get(key)
    if existing is not None:
        return existing
    used = {value for value in memory.values() if value.startswith(_PREFIX[counter_kind] + "-")}
    index = 1
    while format_name(counter_kind, index) in used:
        index += 1
    assigned = format_name(counter_kind, index)
    memory[key] = assigned
    return assigned


def allocate_pair(
    ledger: Ledger | None,
    *,
    run_id: str | None,
    timeline_id: str | None,
    fingerprint: str,
    memory: dict[str, str],
) -> tuple[str, str]:
    faction = allocate_name(
        ledger,
        run_id=run_id,
        timeline_id=timeline_id,
        fingerprint=fingerprint,
        kind="faction",
        memory=memory,
    )
    colony = allocate_name(
        ledger,
        run_id=run_id,
        timeline_id=timeline_id,
        fingerprint=fingerprint,
        kind="colony",
        memory=memory,
    )
    return faction, colony
