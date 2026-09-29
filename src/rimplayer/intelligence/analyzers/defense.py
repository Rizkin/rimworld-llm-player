"""Defense intelligence analyzer (H101–H110).

Topology + observed buildings + derived combat roster. Combat FROZEN —
no mutations, no forced killbox, no raid-path claims.
"""

from __future__ import annotations

from typing import Any

from rimplayer.alerts.models import AlertKind
from rimplayer.intelligence.models.common import FieldProvenance, ProvenancedInt, SeverityBand
from rimplayer.intelligence.models.defense import (
    CombatRosterEntry,
    CriticalAsset,
    DefenseApproach,
    DefenseDossier,
    DefenseGeometrySlice,
    DefenseProgression,
    FireSafetySlice,
    SafeZoneSlice,
)
from rimplayer.intelligence.models.local_map import LocalMapDossier, RegionKind
from rimplayer.state import ColonyState, alert_kinds_present


def _pi(
    value: int | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedInt:
    return ProvenancedInt(value=value, provenance=provenance, source_path=source_path)


def _building_def(building: dict[str, Any]) -> str:
    return str(building.get("def_name") or building.get("def") or "").strip()


def _is_finished(building: dict[str, Any]) -> bool:
    return not bool(building.get("is_blueprint") or building.get("unfinished"))


def _count_def_substrings(buildings: list[Any], needles: tuple[str, ...]) -> int:
    count = 0
    for raw in buildings:
        if not isinstance(raw, dict) or not _is_finished(raw):
            continue
        name = _building_def(raw).lower()
        if any(n in name for n in needles):
            count += 1
    return count


def _roster_from_state(state: ColonyState) -> list[CombatRosterEntry]:
    rows: list[CombatRosterEntry] = []
    for pawn in state.living():
        if not isinstance(pawn, dict):
            continue
        pid_raw = pawn.get("id") or pawn.get("pawn_id")
        try:
            pid = int(pid_raw) if pid_raw is not None else None
        except (TypeError, ValueError):
            pid = None
        caps = set(pawn.get("incapabilities") or pawn.get("incapable_of") or [])
        violence = "Violence" in caps
        downed = pawn.get("downed") is True
        capable = (not violence) and (not downed)
        rows.append(
            CombatRosterEntry(
                pawn_id=pid,
                combat_capable=capable,
                violence_incapable=violence,
                downed=downed,
                equipment_status="UNKNOWN",
                notes=["Equipment not reliably observed — matrix #105 PARTIAL"],
                provenance=FieldProvenance.DERIVED,
            )
        )
    return rows


def _critical_assets(state: ColonyState) -> list[CriticalAsset]:
    assets: list[CriticalAsset] = []
    seen: set[str] = set()
    for raw in state.buildings:
        if not isinstance(raw, dict) or not _is_finished(raw):
            continue
        def_name = _building_def(raw)
        if not def_name:
            continue
        lower = def_name.lower()
        kind = None
        note = None
        if "bed" in lower:
            kind, note = "HOUSING", "Colonist rest capacity"
        elif "research" in lower or "hi-techresearchbench" in lower or "simpleresearchbench" in lower:
            kind, note = "RESEARCH", "Research progression asset"
        elif "batter" in lower or "generator" in lower or "solar" in lower or "wind" in lower or "geothermal" in lower:
            kind, note = "POWER", "Power infrastructure"
        elif "cooler" in lower or "heater" in lower or "campfire" in lower:
            kind, note = "TEMPERATURE", "Temperature control"
        elif "turret" in lower:
            kind, note = "DEFENSE", "Automated defense"
        if kind is None:
            continue
        bid_raw = raw.get("id") or raw.get("thing_id")
        try:
            bid = int(bid_raw) if bid_raw is not None else None
        except (TypeError, ValueError):
            bid = None
        asset_id = f"asset.{kind.lower()}.{bid if bid is not None else def_name}"
        if asset_id in seen:
            continue
        seen.add(asset_id)
        assets.append(
            CriticalAsset(
                asset_id=asset_id,
                kind=kind,
                label=def_name,
                building_def=def_name,
                building_id=bid,
                protection_note=note,
            )
        )
    # Cap for planner briefs.
    return assets[:40]


def _preferred_approaches(
    local_map: LocalMapDossier | None,
    *,
    wall_count: int,
) -> list[DefenseApproach]:
    approaches: list[DefenseApproach] = []
    if local_map is None:
        return [DefenseApproach.UNKNOWN]
    choke = local_map.chokepoint_count
    mountain = local_map.mountain_cell_count or 0
    if choke > 0:
        approaches.append(DefenseApproach.CHOKEPOINT_FOCUS)
    if mountain > 0 and local_map.width and local_map.height:
        if mountain / max(local_map.width * local_map.height, 1) > 0.08:
            approaches.append(DefenseApproach.MOUNTAIN_BACKED)
    if wall_count > 0:
        approaches.append(DefenseApproach.PERIMETER)
    if not approaches:
        approaches.append(DefenseApproach.OPEN_FIELD_DELAY)
    return approaches


def _progression(
    *,
    wall_count: int,
    barricade_count: int,
    turret_count: int,
    chokepoint_count: int,
) -> tuple[DefenseProgression, FieldProvenance]:
    if turret_count > 0 and (wall_count > 0 or barricade_count > 0):
        return DefenseProgression.ADVANCED, FieldProvenance.DERIVED
    if wall_count > 0 and chokepoint_count > 0:
        return DefenseProgression.INTERMEDIATE, FieldProvenance.DERIVED
    if wall_count > 0 or barricade_count > 0:
        return DefenseProgression.BASIC, FieldProvenance.DERIVED
    return DefenseProgression.MINIMAL, FieldProvenance.DERIVED


def analyze_defense(
    state: ColonyState,
    *,
    local_map: LocalMapDossier | None = None,
    observation_tick: int | None = None,
) -> DefenseDossier:
    """Derive DefenseDossier — analysis only, CombatDirector unchanged."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    notes: list[str] = []
    degraded = local_map is None

    wall_count = _count_def_substrings(state.buildings, ("wall",))
    barricade_count = _count_def_substrings(state.buildings, ("sandbag", "barricade", "embrasure"))
    turret_count = _count_def_substrings(state.buildings, ("turret",))

    choke_ids: list[str] = []
    approach_ids: list[str] = []
    choke_n = 0
    approach_n = 0
    if local_map is not None:
        choke_ids = [r.region_id for r in local_map.regions if r.kind == RegionKind.CHOKE]
        approach_ids = [r.region_id for r in local_map.regions if r.kind == RegionKind.APPROACH]
        choke_n = int(local_map.chokepoint_count or len(choke_ids))
        approach_n = int(local_map.approach_count or len(approach_ids))
    else:
        notes.append("LOCAL_MAP missing — geometry UNKNOWN/degraded")

    progression, prog_prov = _progression(
        wall_count=wall_count,
        barricade_count=barricade_count,
        turret_count=turret_count,
        chokepoint_count=choke_n,
    )

    preferred = _preferred_approaches(local_map, wall_count=wall_count)

    geometry = DefenseGeometrySlice(
        chokepoint_region_ids=choke_ids,
        approach_region_ids=approach_ids,
        chokepoint_count=_pi(
            choke_n if local_map is not None else None,
            FieldProvenance.DERIVED if local_map is not None else FieldProvenance.UNKNOWN,
            "local_map.chokepoint_count",
        ),
        approach_count=_pi(
            approach_n if local_map is not None else None,
            FieldProvenance.DERIVED if local_map is not None else FieldProvenance.UNKNOWN,
            "local_map.approach_count",
        ),
        wall_like_count=_pi(wall_count, FieldProvenance.OBSERVED, "buildings[*].def"),
        barricade_like_count=_pi(barricade_count, FieldProvenance.OBSERVED, "buildings[*].def"),
        turret_like_count=_pi(turret_count, FieldProvenance.OBSERVED, "buildings[*].def"),
        preferred_approaches=preferred,
        killbox_forced=False,
        notes=[
            "Exact raid paths NOT claimed (C017 / H101).",
            f"Preferred approaches: {', '.join(a.value for a in preferred)}",
        ],
    )

    combat_n = int(state.derived.combat_capable_colonists) if state.derived else None
    hostile_n = int(state.derived.hostile_count) if state.derived else None
    roster = _roster_from_state(state)
    if combat_n is None:
        combat_n = sum(1 for r in roster if r.combat_capable)

    fire_emergency = bool(state.derived.fire_emergency) if state.derived else None
    # Labels only: explanation text such as "Build a stove, campfire, ..." must not trip fire.
    fire_alert = AlertKind.FIRE_ACTIVE in alert_kinds_present(state.alerts or [])
    if fire_emergency is None and (state.fires or fire_alert):
        fire_emergency = True
    fire_sev = SeverityBand.UNKNOWN
    if fire_emergency is True:
        fire_sev = SeverityBand.HIGH
    elif fire_emergency is False:
        fire_sev = SeverityBand.LOW

    fire = FireSafetySlice(
        fire_emergency=fire_emergency,
        fire_emergency_provenance=(
            FieldProvenance.DERIVED if fire_emergency is not None else FieldProvenance.UNKNOWN
        ),
        fire_alert_observed=fire_alert if state.alerts is not None else None,
        severity=fire_sev,
        notes=["Full fire-spread map NOT_EXPOSED (matrix #108)"],
    )

    notes.append("Combat FROZEN — dossier analysis only; no draft/equip/combat intents")
    return DefenseDossier(
        observation_tick=tick,
        progression=progression,
        progression_provenance=prog_prov,
        geometry=geometry,
        combat_capable_count=_pi(
            combat_n,
            FieldProvenance.DERIVED,
            "derived.combat_capable_colonists",
        ),
        hostile_count=_pi(
            hostile_n,
            FieldProvenance.DERIVED if hostile_n is not None else FieldProvenance.UNKNOWN,
            "derived.hostile_count",
        ),
        roster=roster,
        critical_assets=_critical_assets(state),
        safe_zones=SafeZoneSlice(),
        fire_safety=fire,
        degraded=degraded,
        notes=notes,
    )


def planner_defense_view(dossier: DefenseDossier) -> dict[str, Any]:
    """Planner-safe defense summary — region IDs, not cells."""
    return {
        "progression": dossier.progression.value,
        "chokepoint_region_ids": list(dossier.geometry.chokepoint_region_ids),
        "approach_region_ids": list(dossier.geometry.approach_region_ids),
        "preferred_approaches": [a.value for a in dossier.geometry.preferred_approaches],
        "killbox_forced": dossier.geometry.killbox_forced,
        "combat_capable": dossier.combat_capable_count.value,
        "hostile_count": dossier.hostile_count.value,
        "critical_asset_kinds": sorted({a.kind for a in dossier.critical_assets}),
        "fire_emergency": dossier.fire_safety.fire_emergency,
        "safe_zones_status": dossier.safe_zones.status,
    }
