from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rimplayer.food_thaw import food_thaw_02_enabled, growing_zone_body
from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, EnvironmentClass, FoodBand, Priority
from rimplayer.playbooks.crashlanded import forbiddable_unforbid_target, nearest_weapon_id
from rimplayer.power import (
    flickable_generators_to_reenable,
    power_outage_pressure,
)
from rimplayer.state import ColonyState
from rimplayer.work_policy import (
    WorkPriorityMode,
    infer_work_priority_mode,
    work_priority_already_effective,
    work_priority_readback,
    work_type_blocked,
)

WILD_HARVEST_TOKENS = ("tree", "berry", "healroot")
_FOOD_ALERT_TOKENS = ("low food", "need meal", "starvation", "hungry")
_MEAL_BUILDING_TOKENS = ("stove", "campfire", "nutrient")
FOOD_BLOCKED_NO_FEASIBLE_SOURCE = "FOOD_BLOCKED_NO_FEASIBLE_SOURCE"

# Deterministic productive path order (fastest feasible first).
_FOOD_CANDIDATE_ORDER = (
    "harvest_edible_plant",
    "hunt_safe_animal",
    "cook_available_raw",
    "expand_crops",
    "plant_fast_crop",
)


def _plant_rows(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        rows = payload.get("plants") or payload.get("items") or []
        if isinstance(rows, list):
            return [item for item in rows if isinstance(item, dict)]
    return []


def _animal_rows(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        rows = payload.get("animals") or payload.get("items") or []
        if isinstance(rows, list):
            return [item for item in rows if isinstance(item, dict)]
    return []


def _harvestable_wild(plant: dict[str, Any]) -> bool:
    growth = plant.get("growth")
    if growth is not None:
        try:
            return float(growth) >= 0.95
        except (TypeError, ValueError):
            return False
    name = str(plant.get("def_name") or plant.get("label") or "").lower()
    return any(token in name for token in WILD_HARVEST_TOKENS)


def _pawn_cell(pawn: dict[str, Any]) -> tuple[int, int] | None:
    """Map (x, z) from live position DTOs.

    Colonists/buildings use ``{x, y:0, z}``. Live ``/map/animals`` rows use
    ``{x, y:map, z:0}`` (y is north-south). Prefer the non-altitude axis.
    """
    pos = pawn.get("position")
    if not isinstance(pos, dict):
        return None
    try:
        if pos.get("x") is None:
            return None
        x = int(pos["x"])
        raw_z = pos.get("z")
        raw_y = pos.get("y")
        if raw_z is not None and raw_y is not None:
            zi, yi = int(raw_z), int(raw_y)
            if zi == 0 and yi != 0:
                return x, yi
            return x, zi
        if raw_z is not None:
            return x, int(raw_z)
        if raw_y is not None:
            return x, int(raw_y)
    except (TypeError, ValueError):
        return None
    return None


def _colonist_centroid(state: ColonyState) -> tuple[int, int] | None:
    cells = [_pawn_cell(pawn) for pawn in state.living()]
    present = [cell for cell in cells if cell is not None]
    if not present:
        return None
    return (
        sum(cell[0] for cell in present) // len(present),
        sum(cell[1] for cell in present) // len(present),
    )


def _is_dangerous_animal(animal: dict[str, Any]) -> bool:
    """Skip anything the live payload marks as hostile. Unknown fields are not hunted blindly."""
    if animal.get("manhunter") is True or animal.get("predator") is True:
        return True
    if animal.get("dangerous") is True or animal.get("hostile") is True:
        return True
    faction = str(animal.get("faction") or "").lower()
    if faction and faction not in {"", "null", "none"} and "player" in faction:
        # Owned pets/livestock — not a wild food hunt target.
        return True
    kind = str(
        animal.get("kind")
        or animal.get("def_name")
        or animal.get("def")
        or animal.get("label")
        or animal.get("name")
        or ""
    ).lower()
    return "boom" in kind


def _huntable_animals(
    animals: list[dict[str, Any]], home: tuple[int, int] | None
) -> list[tuple[dict[str, Any], tuple[int, int]]]:
    if home is None:
        return []
    ranked: list[tuple[int, dict[str, Any], tuple[int, int]]] = []
    for animal in animals:
        if _is_dangerous_animal(animal):
            continue
        cell = _pawn_cell(animal)
        if cell is None:
            continue
        dist = abs(cell[0] - home[0]) + abs(cell[1] - home[1])
        if dist > 40:
            continue
        ranked.append((dist, animal, cell))
    ranked.sort(key=lambda row: row[0])
    return [(animal, cell) for _dist, animal, cell in ranked]


def _food_alert_pressure(state: ColonyState) -> bool:
    """RimWorld Low food / Need meal alerts while derived food_band may still look STABLE."""
    for alert in state.alerts or []:
        if isinstance(alert, dict):
            label = str(alert.get("label") or "").lower()
            kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
            if "FOOD" in kind or "STARV" in kind:
                return True
            text = label
        else:
            text = str(alert).lower()
        if any(tok in text for tok in _FOOD_ALERT_TOKENS):
            return True
    return False


def food_pressure_active(state: ColonyState) -> bool:
    """Executable food labour is warranted — band, RimWorld food alerts, or starvation."""
    band = state.derived.food_band
    if band in {FoodBand.CRITICAL, FoodBand.LOW}:
        return True
    if _food_alert_pressure(state):
        return True
    if int(state.derived.starving_colonists or 0) > 0:
        return True
    # Resource nutrition can stay high while /map/things has no accessible food.
    if int(state.derived.accessible_food_stacks or 0) <= 0 and float(state.derived.food_days or 0) < 1.5:
        return True
    return False


def _alert_label_text(alert: object) -> str:
    if isinstance(alert, dict):
        return str(alert.get("label") or "").lower()
    return str(alert).lower()


def cooking_infrastructure_available(state: ColonyState) -> bool:
    """True only when a meal source building is observed (stove/campfire/dispenser)."""
    if any("need meal source" in _alert_label_text(a) for a in state.alerts or []):
        return False
    for building in state.buildings or []:
        if not isinstance(building, dict):
            continue
        name = str(building.get("def_name") or building.get("label") or "").lower()
        if any(token in name for token in _MEAL_BUILDING_TOKENS):
            return True
    # No stove evidence → do not prefer Cooking (priority alone cannot create meals).
    return False


def _raw_food_available(state: ColonyState) -> bool:
    for thing in state.things or []:
        if not isinstance(thing, dict) or thing.get("is_forbidden") is True:
            continue
        name = str(thing.get("def_name") or thing.get("label") or "").lower()
        if name.startswith("raw") or "meat" in name or "rice" in name or "corn" in name:
            return True
        cats = thing.get("categories") or thing.get("thing_categories") or []
        if isinstance(cats, list) and any("foodraw" in str(c).lower() for c in cats):
            return True
    return False


def _weapon_alert_blocked_pawn_ids(state: ColonyState) -> set[int] | None:
    """None = no weapon alert. Non-empty = those pawn ids. Empty set = colony-wide block."""
    blocked: set[int] = set()
    saw_alert = False
    for alert in state.alerts or []:
        if not isinstance(alert, dict):
            label = str(alert).lower()
            if "hunter lacks" in label or "suitable weapon" in label:
                saw_alert = True
            continue
        label = _alert_label_text(alert)
        if "hunter lacks" not in label and "suitable weapon" not in label:
            continue
        saw_alert = True
        for target in alert.get("targets") or []:
            try:
                pid = int(target)
            except (TypeError, ValueError):
                continue
            if pid > 0:
                blocked.add(pid)
    if not saw_alert:
        return None
    return blocked


def hunting_labour_available(state: ColonyState, pawn: dict[str, Any] | None = None) -> bool:
    """False when this hunter (or every hunter) lacks a suitable weapon."""
    blocked = _weapon_alert_blocked_pawn_ids(state)
    if blocked is None:
        return True
    if not blocked:
        # Alert present without targets — treat as colony-wide.
        return False
    if pawn is None:
        # Colony-level: available if any living pawn is not on the blocked list.
        for living in state.living():
            pid = int(living.get("id") or living.get("pawn_id") or 0)
            if pid > 0 and pid not in blocked and not work_type_blocked(living, "Hunting"):
                return True
        return False
    pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
    return pid > 0 and pid not in blocked


def growing_labour_available(state: ColonyState) -> bool:
    """False when environment marks farming as impractical (no growable season/terrain)."""
    return EnvironmentClass.NO_PRACTICAL_FARMING not in (state.environment or [])


FOOD_WORK_PRIORITY = 1


def _food_work_needs_write(pawn: dict[str, Any], work: str, mode: WorkPriorityMode) -> bool:
    """ADR-V2_1-FOOD-THAW-01 §4.1: write 1 only when the readback shows it changes job selection.

    Absent row reads 0 (enable). Simple-equivalent: any present row is satisfied (ranks are
    inert). Manual-observed: only a row reading 1 is satisfied. An unknown work list still
    writes, bounded by the §4.3 back-stop.
    """
    current = work_priority_readback(pawn, work)
    if current is None:
        return True
    return not work_priority_already_effective(current, FOOD_WORK_PRIORITY, mode)


def _food_chain(
    state: ColonyState, pawn: dict[str, Any], allowed: Callable[[str], bool]
) -> list[str]:
    if cooking_infrastructure_available(state):
        works = [w for w in ("Cooking", "Hauling") if allowed(w)]
        if works:
            return works
    if hunting_labour_available(state, pawn) and allowed("Hunting"):
        return ["Hunting"]
    if growing_labour_available(state) and allowed("Growing"):
        return ["Growing"]
    return []


def _capable_food_labour_exists(state: ColonyState, pawn: dict[str, Any]) -> bool:
    """§4.4: a satisfied food work is still feasible labour."""
    return bool(_food_chain(state, pawn, lambda work: not work_type_blocked(pawn, work)))


def food_priority_work_types(state: ColonyState) -> list[str]:
    """Colony-level fallback chain: cook(+haul) → hunt → grow."""
    if cooking_infrastructure_available(state):
        return ["Cooking", "Hauling"]
    if hunting_labour_available(state):
        return ["Hunting"]
    if growing_labour_available(state):
        return ["Growing"]
    return []


def food_priority_works_for_pawn(
    state: ColonyState,
    pawn: dict[str, Any],
    *,
    refused_works: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Per-pawn food works: skip blocked/refused/already-effective; fall through the chain."""
    refused = refused_works or set()
    mode = infer_work_priority_mode(state.living())

    def allowed(work: str) -> bool:
        if work in refused or work_type_blocked(pawn, work):
            return False
        return _food_work_needs_write(pawn, work, mode)

    return _food_chain(state, pawn, allowed)


def _observed_plants(state: ColonyState) -> list[dict[str, Any]]:
    plants = _plant_rows(state.raw_strategic.get("/api/v1/map/plants"))
    if plants:
        return plants
    stored = state.resources.get("stored")
    if isinstance(stored, dict):
        return _plant_rows(stored.get("plants"))
    return []


def _observed_animals(state: ColonyState) -> list[dict[str, Any]]:
    return _animal_rows(state.raw_strategic.get("/api/v1/map/animals"))


def _has_growing_zone(state: ColonyState) -> bool:
    for zone in state.zones or []:
        if not isinstance(zone, dict):
            continue
        ztype = str(zone.get("type") or zone.get("zone_type") or "").lower()
        label = str(zone.get("label") or zone.get("name") or "").lower()
        if "growing" in ztype or "grow" in label:
            return True
    return False


def _expand_crop_intent(state: ColonyState, tick: int) -> ActionIntent | None:
    """Use an already-validated farm SpatialCandidate — never invent coordinates."""
    if not growing_labour_available(state):
        return None
    if _has_growing_zone(state):
        return None
    for candidate in state.candidates or []:
        name = str(getattr(candidate, "name", "") or "")
        if not name.startswith("farm"):
            continue
        if not getattr(candidate, "valid", False):
            continue
        cells = list(getattr(candidate, "cells", None) or [])
        if len(cells) < 2:
            continue
        a, b = cells[0], cells[-1]
        try:
            ax, az = int(a.get("x")), int(a.get("z"))
            bx, bz = int(b.get("x")), int(b.get("z"))
        except (TypeError, ValueError, AttributeError):
            continue
        return intent(
            source="production",
            priority=Priority.P5_CRITICAL_INFRA,
            kind="growing_zone_create",
            semantic="growing_zone_create",
            args={
                "body": growing_zone_body(
                    map_id=state.map_id or 0,
                    point_a={"x": ax, "y": 0, "z": az},
                    point_b={"x": bx, "y": 0, "z": bz},
                    plant_def="Plant_Rice" if food_thaw_02_enabled() else "Rice",
                    name=name,
                )
            },
            created_game_tick=tick,
            action_class=ActionClass.DESIGNATION,
            idempotency_key=f"food-expand-crops:{name}",
            claim_ownership=False,
        )
    return None


def food_candidate_feasibility(state: ColonyState) -> dict[str, Any]:
    """Which supported food paths are feasible right now (deterministic order)."""
    plants = _observed_plants(state)
    harvest_ok = any(_harvestable_wild(p) and isinstance(p.get("position"), dict) for p in plants)
    animals = _observed_animals(state)
    home = _colonist_centroid(state)
    hunt_targets = _huntable_animals(animals, home) if hunting_labour_available(state) else []
    cook_ok = (
        cooking_infrastructure_available(state)
        and _raw_food_available(state)
        and any(
            not work_type_blocked(p, "Cooking")
            for p in state.living()
        )
    )
    expand_ok = (
        growing_labour_available(state)
        and not _has_growing_zone(state)
        and any(
            str(getattr(c, "name", "") or "").startswith("farm") and getattr(c, "valid", False)
            for c in (state.candidates or [])
        )
    )
    # plant_fast_crop requires an existing growing zone + sow labour; no sow mutation yet.
    plant_ok = growing_labour_available(state) and _has_growing_zone(state)
    feasible = {
        "harvest_edible_plant": harvest_ok,
        "hunt_safe_animal": bool(hunt_targets),
        "cook_available_raw": cook_ok,
        "expand_crops": expand_ok,
        "plant_fast_crop": plant_ok,
    }
    ordered = [name for name in _FOOD_CANDIDATE_ORDER if feasible[name]]
    labour = any(_capable_food_labour_exists(state, pawn) for pawn in state.living())
    return {
        "feasible": feasible,
        "ordered": ordered,
        "blocked": not ordered and not labour,
        "blocker": FOOD_BLOCKED_NO_FEASIBLE_SOURCE if not ordered and not labour else None,
    }


def _power_recovery_intents(state: ColonyState) -> list[ActionIntent]:
    """Re-enable flicked-off fuel generators via allowlisted toggle_building_power.

    Never uses rimplayer-test routes. Emits nothing when no flickable recovery
    target exists (no spam loop). Explicit switch-off is recovered even when
    derived outage pressure has not yet flipped (harness can detect earlier).
    """
    power = state.power if isinstance(state.power, dict) else {}
    outage = power_outage_pressure(power, list(state.alerts or []))
    candidates = flickable_generators_to_reenable(
        list(state.buildings or []),
        power,
        outage=outage,
    )
    tick = state.game_tick
    intents: list[ActionIntent] = []
    for row in candidates[:2]:
        bid = int(row["id"])
        intents.append(
            intent(
                source="production",
                priority=Priority.P5_CRITICAL_INFRA,
                kind="toggle_building_power",
                semantic="toggle_building_power",
                args={
                    "query": {"buildingId": str(bid), "powerOn": "true"},
                    "body": {},
                },
                created_game_tick=tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"power-recover-on:{bid}",
                cooldown_game_ticks=2500,
                claim_ownership=False,
            )
        )
    return intents


def _weapon_thing_rows(state: ColonyState) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in state.things or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("def_name") or item.get("def") or "").lower()
        if any(
            token in name
            for token in ("pistol", "rifle", "bow", "revolver", "gladius", "knife", "club")
        ):
            rows.append(item)
    return rows


def _hunting_equip_intents(state: ColonyState, tick: int) -> list[ActionIntent]:
    """Unforbid/equip weapons for hunters blocked by the live weapon alert (food path)."""
    blocked = _weapon_alert_blocked_pawn_ids(state)
    if not blocked:
        return []
    intents: list[ActionIntent] = []
    # Crashlanded drop pods leave weapons forbidden — unforbid a few so equip can resolve.
    # Only provably forbiddable live rows; this path never forbids.
    weapon_ids: list[int] = []
    for item in _weapon_thing_rows(state):
        wid = forbiddable_unforbid_target(item)
        if wid is None or wid in weapon_ids:
            continue
        weapon_ids.append(wid)
        if len(weapon_ids) >= 3:
            break
    if weapon_ids:
        intents.append(
            intent(
                source="production",
                priority=Priority.P5_CRITICAL_INFRA,
                kind="set_forbidden",
                semantic="set_forbidden",
                args={
                    "body": {
                        "thing_ids": weapon_ids,
                        "map_id": state.map_id or 0,
                        "forbidden": False,
                    }
                },
                created_game_tick=tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"food-weapon-unforbid:{','.join(str(i) for i in weapon_ids)}",
                claim_ownership=False,
            )
        )

    living_by_id = {
        int(p.get("id") or p.get("pawn_id") or 0): p
        for p in state.living()
        if isinstance(p, dict)
    }
    for pid in sorted(blocked):
        if pid <= 0:
            continue
        pawn = living_by_id.get(pid)
        if pawn is None or pawn.get("equipment"):
            continue
        if work_type_blocked(pawn, "Hunting"):
            continue
        weapon_id = nearest_weapon_id(state, pawn)
        if weapon_id is None:
            continue
        intents.append(
            intent(
                source="production",
                priority=Priority.P5_CRITICAL_INFRA,
                kind="equip",
                semantic="equip_generic_job",
                args={
                    "body": {
                        "pawn_id": pid,
                        "job_def": "Equip",
                        "target_thing_id": weapon_id,
                    }
                },
                created_game_tick=tick,
                target_pawn_ids=[pid],
                action_class=ActionClass.JOB,
                idempotency_key=f"food-hunt-equip:{pid}:{weapon_id}",
                claim_ownership=False,
            )
        )
    return intents


def production_intents(state: ColonyState) -> list[ActionIntent]:
    intents: list[ActionIntent] = []
    tick = state.game_tick
    intents.extend(_power_recovery_intents(state))
    if not food_pressure_active(state):
        return intents

    # Feasibility pre-check: do not emit harvest/hunt/expand when no candidate path
    # is feasible (avoids FOOD_ADMIN_RESPONSE_ONLY spam loops).
    feas = food_candidate_feasibility(state)
    if feas.get("blocker") == FOOD_BLOCKED_NO_FEASIBLE_SOURCE:
        return intents

    ordered = set(feas.get("ordered") or [])
    # bill_add query allowlist accepts building_id (BillAddQuery). Prefer harvest/hunt
    # for food EFFECT; cook bills remain playbook/P005 until live EFFECT_VERIFIED.
    # Order: harvest → equip hunters → hunt → expand crops.
    # claim_ownership=False: designations must not steal pawns from medical / third worker.
    if "harvest_edible_plant" in ordered:
        plants = _observed_plants(state)
        harvested = 0
        for plant in plants:
            if harvested >= 8:
                break
            if not _harvestable_wild(plant):
                continue
            pos = plant.get("position") or {}
            if not isinstance(pos, dict):
                continue
            x = int(pos.get("x") or 0)
            z = int(pos.get("z") or 0)
            intents.append(
                intent(
                    source="production",
                    priority=Priority.P5_CRITICAL_INFRA,
                    kind="tree_harvest",
                    semantic="tree_harvest",
                    args={
                        "body": {
                            "map_id": state.map_id or 0,
                            "type": "harvest",
                            "point_a": {"x": x, "y": 0, "z": z},
                            "point_b": {"x": x, "y": 0, "z": z},
                        }
                    },
                    created_game_tick=tick,
                    action_class=ActionClass.DESIGNATION,
                    idempotency_key=f"harvest-cell:{x}:{z}",
                    claim_ownership=False,
                )
            )
            harvested += 1

    if "hunt_safe_animal" in ordered:
        intents.extend(_hunting_equip_intents(state, tick))
        if hunting_labour_available(state):
            animals = _observed_animals(state)
            home = _colonist_centroid(state)
            hunted = 0
            for animal, (x, z) in _huntable_animals(animals, home):
                if hunted >= 2:
                    break
                intents.append(
                    intent(
                        source="production",
                        priority=Priority.P5_CRITICAL_INFRA,
                        kind="safe_hunt",
                        semantic="safe_hunt",
                        args={
                            "body": {
                                "map_id": state.map_id or 0,
                                "type": "hunt",
                                "point_a": {"x": x, "y": 0, "z": z},
                                "point_b": {"x": x, "y": 0, "z": z},
                            }
                        },
                        created_game_tick=tick,
                        action_class=ActionClass.DESIGNATION,
                        idempotency_key=f"hunt:{animal.get('id')}",
                        claim_ownership=False,
                    )
                )
                hunted += 1

    if "expand_crops" in ordered:
        expand = _expand_crop_intent(state, tick)
        if expand is not None:
            intents.append(expand)
    return intents
