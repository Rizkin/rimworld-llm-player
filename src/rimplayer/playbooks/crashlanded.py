from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Any

from rimplayer.food_thaw import growing_zone_body
from rimplayer.intents import ActionIntent, intent
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, EnvironmentClass, Priority
from rimplayer.state import ColonyState
from rimplayer.work_policy import day0_work_priorities, pawn_work_rows, work_type_def_names

# Live categories on a fresh start: corpses and chunks are forbidden too and must stay so.
NEVER_UNFORBID_CATEGORY_PREFIXES = ("Corpses", "Chunks", "StoneChunks")
UNFORBID_BATCH = 64
# A SUCCESS that leaves is_forbidden true is retried once the things snapshot can have
# refreshed. Two confirmations means the API accepted the call and the thing stayed forbidden
# (live: InsectJelly 46052). It is then ignored so one such stack cannot fail the day.
UNFORBID_CONFIRM_TICKS = 3000
UNFORBID_CONFIRMATIONS = 2
_THING_NOT_FOUND = re.compile(r"Thing (\d+) not found", re.IGNORECASE)
# Food reflex idempotency-key prefix; also the back-stop key of ADR-V2_1-FOOD-THAW-01 §4.3.
FOOD_BACKSTOP_PREFIX = "foodcrit:"
# Not sent to RimWorld: the pair may be proposed again. REJECTED is refused via `work:` keys.
_FOOD_BACKSTOP_SKIP = frozenset(
    {
        ActionResult.DEFERRED,
        ActionResult.DEFERRED_PAUSED_UNKNOWN,
        ActionResult.CIRCUIT_OPEN,
        ActionResult.CAPABILITY_MISSING,
        ActionResult.REJECTED,
    }
)


def forbidden_supply_ids(state: ColonyState) -> list[int]:
    """Forbidden thing ids colonists should be allowed to use, from live GET /map/things."""
    ids: list[int] = []
    for row in state.things or []:
        if row.get("is_forbidden") is not True:
            continue
        cats = [str(c) for c in (row.get("categories") or [])]
        if any(c.startswith(NEVER_UNFORBID_CATEGORY_PREFIXES) for c in cats):
            continue
        ident = row.get("thing_id") or row.get("id")
        if isinstance(ident, int):
            ids.append(ident)
    return sorted(set(ids))


def forbiddable_unforbid_target(row: object) -> int | None:
    """Thing id when a live /map/things row may be unforbidden (ADR-V2_1-EQUIP-THAW-01 §3.1).

    ``is_forbidden`` reads CompForbiddable, so only a strict ``True`` proves the thing is
    forbiddable; ForbidUtility.SetForbidden silently ignores things without the comp.
    """
    if not isinstance(row, dict) or row.get("is_forbidden") is not True:
        return None
    categories = row.get("categories") or []
    if not isinstance(categories, list):
        return None
    if any(str(c).startswith(NEVER_UNFORBID_CATEGORY_PREFIXES) for c in categories):
        return None
    ident = row.get("thing_id") if row.get("thing_id") is not None else row.get("id")
    if isinstance(ident, bool) or not isinstance(ident, int) or ident <= 0:
        return None
    return ident


class CrashlandedDay0:
    """Idempotent Crashlanded Day-0 survival state machine."""

    def __init__(self, analyst: MapAnalyst) -> None:
        self.analyst = analyst
        self.completed: set[str] = set()
        self.unavailable: set[str] = set()
        # `foodcrit:{pawn}:{work}` pairs already written this food-pressure episode.
        self.food_backstop: set[str] = set()
        self.vanished_things: set[int] = set()
        self.stuck_forbidden: set[int] = set()
        self._unforbid_posted_tick: dict[int, int] = {}
        self._unforbid_confirmations: dict[int, int] = {}
        self._shelter_anchor: dict[str, int] | None = None
        self._shelter_accepted = False

    def plan(self, state: ColonyState) -> list[ActionIntent]:
        intents: list[ActionIntent] = []
        tick = state.game_tick
        intents.extend(self._supplies_intents(state, tick))
        stock = self.analyst.candidate(state, "stockpile_A")
        farm = self.analyst.candidate(state, "farm_A")
        shelter = self.analyst.candidate(state, "starter_shelter_A")
        if stock and stock.valid and not self._has_stockpile(state):
            a, b = self.analyst.rect_points(stock)
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P6_DAY0,
                    kind="stockpile_create",
                    semantic="stockpile_create",
                    args={"body": {"map_id": state.map_id or 0, "point_a": a, "point_b": b, "name": "stockpile_A"}},
                    created_game_tick=tick,
                    action_class=ActionClass.DESIGNATION,
                    idempotency_key="day0:stockpile_A",
                )
            )
        else:
            self.completed.add("storage_exists")
        farming = EnvironmentClass.NO_PRACTICAL_FARMING not in state.environment
        if "growing_zone" in self.unavailable:
            self.completed.add("growing_zone")
        elif farming and farm and farm.valid and farm.cells and not self._has_growing(state):
            a, b = self.analyst.rect_points(farm)
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P6_DAY0,
                    kind="growing_zone_create",
                    semantic="growing_zone_create",
                    args={
                        "body": growing_zone_body(
                            map_id=state.map_id or 0,
                            point_a=a,
                            point_b=b,
                            plant_def="Plant_Potato",
                            name="farm_A",
                        )
                    },
                    created_game_tick=tick,
                    action_class=ActionClass.DESIGNATION,
                    idempotency_key="day0:farm_A",
                )
            )
        else:
            self.completed.add("growing_zone")
        if self._shelter_accepted or (shelter and shelter.valid and self._has_beds(state, len(state.living()))):
            self._shelter_accepted = True
            self.completed.add("sleeping_capacity")
            self.completed.add("enclosed_shelter")
        elif shelter and shelter.valid:
            if self._shelter_anchor is None:
                self._shelter_anchor = dict(self.analyst.rect_points(shelter)[0])
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P6_DAY0,
                    kind="blueprint_place",
                    semantic="blueprint_place",
                    args={
                        "body": {
                            "map_id": state.map_id or 0,
                            "position": dict(self._shelter_anchor),
                            "blueprint": _shelter_blueprint(),
                        }
                    },
                    created_game_tick=tick,
                    action_class=ActionClass.LONG_RUNNING,
                    idempotency_key="day0:shelter_A",
                )
            )
        else:
            self.completed.add("sleeping_capacity")
            self.completed.add("enclosed_shelter")
        for pawn in state.living():
            pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            if not pawn_id:
                continue
            if "work_policy" not in self.completed:
                intents.extend(self._work_policy_intents(pawn, tick, state))
            if "weapons_assigned" not in self.completed and not pawn.get("equipment"):
                weapon_id = nearest_weapon_id(state, pawn)
                if weapon_id is not None:
                    intents.append(
                        intent(
                            source="day0",
                            priority=Priority.P6_DAY0,
                            kind="equip",
                            semantic="equip_generic_job",
                            args={
                                "body": {
                                    "pawn_id": pawn_id,
                                    "job_def": "Equip",
                                    "target_thing_id": weapon_id,
                                }
                            },
                            created_game_tick=tick,
                            target_pawn_ids=[pawn_id],
                            action_class=ActionClass.JOB,
                            idempotency_key=f"day0:equip:{pawn_id}:{weapon_id}",
                        )
                    )
        if state.living() and "work_policy" not in self.completed:
            emitted_work = any(item.kind == "set_work_priority" for item in intents)
            has_work_data = any(pawn_work_rows(pawn) for pawn in state.living())
            if emitted_work or has_work_data:
                self.completed.add("work_policy")
        if "weapons_assigned" not in self.completed:
            living = state.living()
            if living and all(pawn.get("equipment") for pawn in living):
                self.completed.add("weapons_assigned")
            elif not any(nearest_weapon_id(state, pawn) for pawn in living):
                self.completed.add("weapons_assigned")
        if state.bills:
            self.completed.add("meal_production")
        else:
            stove = next(
                (
                    b
                    for b in state.buildings
                    if "stove" in str(b.get("def_name", "")).lower()
                    or "fueledstove" in str(b.get("def_name", "")).lower()
                ),
                None,
            )
            if stove:
                intents.append(
                    intent(
                        source="day0",
                        priority=Priority.P6_DAY0,
                        kind="bill_add",
                        semantic="bill_add",
                        args={
                            "body": {
                                "recipe_def_name": "CookMealSimple",
                                "repeat_mode": "Forever",
                            },
                            "query": {"building_id": stove.get("id") or stove.get("thing_id")},
                        },
                        created_game_tick=tick,
                        action_class=ActionClass.IMMEDIATE,
                        idempotency_key="day0:simple-meal",
                    )
                )
        if state.derived.food_band.value in {"STABLE", "BUILD_BUFFER"} and not state.research.get("progress"):
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P6_DAY0,
                    kind="set_research",
                    semantic="set_research",
                    args={"query": {"name": "RecurveBow"}},
                    created_game_tick=tick,
                    idempotency_key="day0:research:RecurveBow",
                )
            )
        self.completed.add("construction_resources")
        self.completed.add("food_strategy")
        return intents

    def _supplies_intents(self, state: ColonyState, tick: int) -> list[ActionIntent]:
        if state.things is None:
            return []
        self._confirm_stuck_forbidden(state, tick)
        forbidden = self.remaining_forbidden_ids(state)
        if not forbidden:
            self.completed.add("supplies_accessible")
            return []
        self.completed.discard("supplies_accessible")
        intents: list[ActionIntent] = []
        map_id = state.map_id or 0
        for start in range(0, len(forbidden), UNFORBID_BATCH):
            batch = forbidden[start : start + UNFORBID_BATCH]
            digest = hashlib.sha1(",".join(str(i) for i in batch).encode()).hexdigest()[:12]
            attempt = max(self._unforbid_confirmations.get(thing_id, 0) for thing_id in batch)
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P4_FIRE_STARVE_TEMP,
                    kind="set_forbidden",
                    semantic="set_forbidden",
                    args={"body": {"thing_ids": batch, "map_id": map_id, "forbidden": False}},
                    created_game_tick=tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"day0:unforbid:{digest}:n{attempt}",
                )
            )
        return intents

    def remaining_forbidden_ids(self, state: ColonyState) -> list[int]:
        """Ids still worth blocking the day for.

        A successful unforbid is in flight until the things snapshot can refresh. Counting it
        immediately fails a day that ends inside that window (live 46145, cleared after the run).
        """
        tick = state.game_tick
        in_flight = {
            thing_id
            for thing_id, posted in self._unforbid_posted_tick.items()
            if tick - posted < UNFORBID_CONFIRM_TICKS
        }
        ignore = self.vanished_things | self.stuck_forbidden | in_flight
        return [thing_id for thing_id in forbidden_supply_ids(state) if thing_id not in ignore]

    def _confirm_stuck_forbidden(self, state: ColonyState, tick: int) -> None:
        """A posted id that is still forbidden after the things poll can refresh is one confirmation."""
        still = set(forbidden_supply_ids(state))
        for thing_id, posted_tick in list(self._unforbid_posted_tick.items()):
            if thing_id not in still:
                self._unforbid_posted_tick.pop(thing_id, None)
                continue
            if tick - posted_tick < UNFORBID_CONFIRM_TICKS:
                continue
            self._unforbid_confirmations[thing_id] = self._unforbid_confirmations.get(thing_id, 0) + 1
            self._unforbid_posted_tick.pop(thing_id, None)
            if self._unforbid_confirmations[thing_id] >= UNFORBID_CONFIRMATIONS:
                self.stuck_forbidden.add(thing_id)

    def note_result(
        self,
        item: ActionIntent,
        result: ActionResult,
        api_error: str | None = None,
    ) -> None:
        if item.kind == "blueprint_place" and result in {
            ActionResult.SUCCESS,
            ActionResult.ACCEPTED_PENDING,
            ActionResult.ALREADY_SATISFIED,
            ActionResult.PARTIAL_ACCEPTANCE,
        }:
            self._shelter_accepted = True
        if item.kind == "set_forbidden" and result == ActionResult.REJECTED:
            for thing_id in _thing_not_found_ids(api_error or ""):
                self.vanished_things.add(thing_id)
        if item.kind == "set_forbidden" and result in {
            ActionResult.SUCCESS,
            ActionResult.ACCEPTED_PENDING,
            ActionResult.PARTIAL_ACCEPTANCE,
        }:
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            raw_ids = body.get("thing_ids") if isinstance(body, dict) else None
            for thing_id in raw_ids or []:
                if isinstance(thing_id, int):
                    self._unforbid_posted_tick[thing_id] = item.created_game_tick
        if item.kind == "set_work_priority" and result == ActionResult.REJECTED:
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else item.args
            pawn_id = (body or {}).get("id")
            work = (body or {}).get("work")
            self.unavailable.add(f"work:{pawn_id}:{work}")
        if (
            item.kind == "set_work_priority"
            and item.idempotency_key.startswith(FOOD_BACKSTOP_PREFIX)
            and result not in _FOOD_BACKSTOP_SKIP
        ):
            self.food_backstop.add(item.idempotency_key)
        if item.kind == "growing_zone_create" and result in {
            ActionResult.REJECTED,
            ActionResult.FAILED_VERIFIED,
        }:
            self.unavailable.add("growing_zone")
            self.completed.add("growing_zone")

    def _work_policy_intents(self, pawn: dict[str, Any], tick: int, state: ColonyState) -> list[ActionIntent]:
        raw_id = pawn.get("id") or pawn.get("pawn_id") or 0
        pawn_id = int(raw_id) if isinstance(raw_id, int) else int(str(raw_id))
        live_names = work_type_def_names(getattr(state, "defs", None))
        if live_names is None and isinstance(state.raw_strategic, dict):
            live_names = work_type_def_names(state.raw_strategic.get("/api/v1/def/all"))
        mapping = day0_work_priorities(pawn, live_names)
        intents: list[ActionIntent] = []
        for work, priority in mapping.items():
            key = f"work:{pawn_id}:{work}"
            if key in self.unavailable:
                continue
            intents.append(
                intent(
                    source="day0",
                    priority=Priority.P6_DAY0,
                    kind="set_work_priority",
                    semantic="set_work_priority",
                    args={"body": {"id": pawn_id, "work": work, "priority": priority}},
                    created_game_tick=tick,
                    target_pawn_ids=[pawn_id],
                    idempotency_key=f"day0:work:{pawn_id}:{work}:{priority}",
                )
            )
        return intents

    def _has_stockpile(self, state: ColonyState) -> bool:
        return any(
            "stockpile" in str(z.get("label") or z.get("name") or z.get("base_label") or "").lower()
            or str(z.get("type") or "") == "Zone_Stockpile"
            for z in state.zones
        )

    def _has_growing(self, state: ColonyState) -> bool:
        return any(
            "grow" in str(z.get("label") or z.get("name") or z.get("base_label") or "").lower()
            or str(z.get("type") or "") == "Zone_Growing"
            for z in state.zones
        )

    def _has_beds(self, state: ColonyState, needed: int) -> bool:
        return state.derived.bed_capacity >= needed and needed > 0


def _stored_thing_rows(state: ColonyState) -> list[dict[str, Any]]:
    stored = state.resources.get("stored")
    rows: list[dict[str, Any]] = []
    if isinstance(stored, list):
        rows.extend(item for item in stored if isinstance(item, dict))
    elif isinstance(stored, dict):
        for key in ("resources_raw", "plants", "items"):
            value = stored.get(key)
            if isinstance(value, list):
                rows.extend(item for item in value if isinstance(item, dict))
    raw = state.resources.get("resources_raw")
    if isinstance(raw, list):
        rows.extend(item for item in raw if isinstance(item, dict))
    return rows


def nearest_weapon_id(state: ColonyState, pawn: dict[str, object]) -> int | None:
    """Prefer a nearby non-forbidden weapon from stored rows or live /map/things."""
    rows: list[dict[str, Any]] = list(_stored_thing_rows(state))
    for item in state.things or []:
        if isinstance(item, dict):
            rows.append(item)
    pawn_pos_raw = pawn.get("position")
    pawn_pos: dict[str, Any] = pawn_pos_raw if isinstance(pawn_pos_raw, dict) else {}
    try:
        px = int(pawn_pos.get("x") or 0)
        z_raw = pawn_pos.get("z")
        if z_raw is None:
            z_raw = pawn_pos.get("y")
        pz = int(z_raw if z_raw is not None else 0)
    except (TypeError, ValueError):
        px, pz = 0, 0
    ranked: list[tuple[int, int]] = []
    seen: set[int] = set()
    for item in rows:
        name = str(item.get("def_name") or item.get("def") or "")
        if not any(
            token in name.lower()
            for token in ("pistol", "rifle", "bow", "revolver", "gladius", "knife", "club")
        ):
            continue
        if item.get("is_forbidden") is True:
            continue
        ident = item.get("id") or item.get("thing_id")
        if ident is None:
            continue
        try:
            wid = int(ident)
        except (TypeError, ValueError):
            continue
        if wid <= 0 or wid in seen:
            continue
        seen.add(wid)
        pos_raw = item.get("position")
        pos: dict[str, Any] = pos_raw if isinstance(pos_raw, dict) else {}
        try:
            wx = int(pos.get("x") or 0)
            wz_raw = pos.get("z") if pos.get("z") is not None else pos.get("y")
            wz = int(wz_raw if wz_raw is not None else 0)
        except (TypeError, ValueError):
            wx, wz = px, pz
        ranked.append((abs(wx - px) + abs(wz - pz), wid))
    if not ranked:
        return None
    ranked.sort(key=lambda row: (row[0], row[1]))
    return ranked[0][1]


def _shelter_blueprint() -> dict[str, object]:
    buildings = []
    for x in range(7):
        for z in range(7):
            if x in {0, 6} or z in {0, 6}:
                if (x, z) != (3, 0):
                    buildings.append(
                        {
                            "def_name": "Wall",
                            "stuff_def_name": "WoodLog",
                            "rel_x": x,
                            "rel_z": z,
                            "rotation": 0,
                        }
                    )
    buildings.append({"def_name": "Door", "stuff_def_name": "WoodLog", "rel_x": 3, "rel_z": 0, "rotation": 0})
    # Beds are 1x2 and rotation 0 extends +z. Anchors on z=1 and z=3 stay inside the
    # walls (z=0 and z=6) and do not share a cell. The old third bed at z=5 covered z=6.
    buildings.append({"def_name": "Bed", "stuff_def_name": "WoodLog", "rel_x": 2, "rel_z": 1, "rotation": 0})
    buildings.append({"def_name": "Bed", "stuff_def_name": "WoodLog", "rel_x": 4, "rel_z": 1, "rotation": 0})
    buildings.append({"def_name": "Bed", "stuff_def_name": "WoodLog", "rel_x": 2, "rel_z": 3, "rotation": 0})
    return {"width": 7, "height": 7, "floors": [], "buildings": buildings}


def blueprint_footprint(building: dict[str, Any]) -> list[tuple[int, int]]:
    """Cells a blueprint building occupies. Bed rotation 0 is the anchor plus +z."""
    x = int(building["rel_x"])
    z = int(building["rel_z"])
    if str(building.get("def_name")) == "Bed" and int(building.get("rotation") or 0) == 0:
        return [(x, z), (x, z + 1)]
    return [(x, z)]


def _thing_not_found_ids(message: str) -> list[int]:
    return [int(match) for match in _THING_NOT_FOUND.findall(message)]


def already_satisfied_ratio(results: Iterable[ActionResult]) -> float:
    items = list(results)
    if not items:
        return 1.0
    ok = sum(1 for item in items if item in {ActionResult.ALREADY_SATISFIED, ActionResult.SUCCESS})
    return ok / len(items)
