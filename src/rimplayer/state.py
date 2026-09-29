from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.alerts.models import LETHAL_NEEDS_KINDS, THREAT_KINDS, AlertKind
from rimplayer.alerts.normalizer import alert_label, classify_label, int_targets
from rimplayer.models import CombatPhase, EnvironmentClass, FoodBand, LifecyclePhase


class DerivedMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    living_colonists: int = 0
    combat_capable_colonists: int = 0
    doctor_candidates: int = 0
    builder_candidates: int = 0
    grower_candidates: int = 0
    cook_candidates: int = 0
    edible_nutrition: float = 0.0
    food_days: float = 0.0
    medicine: float = 0.0
    bed_capacity: int = 0
    shelter_capacity: int = 0
    hostile_presence: bool = False
    hostile_count: int = 0
    insectoid_count: int = 0
    threat_alerts: int = 0
    under_attack: bool = False
    lethal_needs_pawns: int = 0
    fresh_wounds: int = 0
    bleeding_count: int = 0
    starving_colonists: int = 0
    forbidden_food_stacks: int = 0
    accessible_food_stacks: int = 0
    fire_emergency: bool = False
    temperature_emergency: bool = False
    power_margin: float | None = None
    critical_unpowered_count: int | None = None
    crop_food_projection: float = 0.0
    unfinished_critical_construction: int = 0
    colony_phase: str = "unknown"
    food_band: FoodBand = FoodBand.CRITICAL


class ObservationProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    process_pid: int | None = None
    observed_wall_time: float = 0.0
    observed_game_tick: int = 0
    fresh: bool = False

    def bound_to(self, pid: int | None, *, min_tick: int = 0) -> bool:
        if not self.fresh or pid is None or self.process_pid != pid:
            return False
        return self.observed_game_tick >= min_tick


class SpatialCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    cells: list[dict[str, int]] = Field(default_factory=list)
    valid: bool = False
    score: float = 0.0
    reasons: list[str] = Field(default_factory=list)


class ColonyState(BaseModel):
    model_config = ConfigDict(extra="allow")

    game_tick: int = 0
    day: int = 0
    speed: int = 1
    paused: bool = False
    map_id: int | None = None
    world_seed: str | None = None
    world_seed_source: str | None = None
    starting_tile: str | None = None
    storyteller: str | None = None
    difficulty: str | None = None
    difficulty_source: str | None = None
    map_seed: int | None = None
    pawns: list[dict[str, Any]] = Field(default_factory=list)
    hostiles: list[dict[str, Any]] = Field(default_factory=list)
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    windows: list[dict[str, Any]] = Field(default_factory=list)
    fires: list[dict[str, Any]] = Field(default_factory=list)
    resources: dict[str, Any] = Field(default_factory=dict)
    things: list[dict[str, Any]] | None = None
    buildings: list[dict[str, Any]] = Field(default_factory=list)
    zones: list[dict[str, Any]] = Field(default_factory=list)
    # FOOD-THAW-02: the last /map/zones read failed, so ``zones == []`` does not mean "no zones".
    zones_read_failed: bool = False
    bills: list[dict[str, Any]] = Field(default_factory=list)
    research: dict[str, Any] = Field(default_factory=dict)
    weather: dict[str, Any] = Field(default_factory=dict)
    power: dict[str, Any] = Field(default_factory=dict)
    # P50 reserved bags (SCR). world holds WorldObservation when Observer/runtime attach it.
    world: Any | None = None
    food: dict[str, Any] = Field(default_factory=dict)
    temperature: dict[str, Any] = Field(default_factory=dict)
    rooms: list[dict[str, Any]] = Field(default_factory=list)
    farms: dict[str, Any] = Field(default_factory=dict)
    derived: DerivedMetrics = Field(default_factory=DerivedMetrics)
    environment: list[EnvironmentClass] = Field(default_factory=list)
    combat_phase: CombatPhase = CombatPhase.NO_THREAT
    lifecycle_phase: LifecyclePhase = LifecyclePhase.PROCESS_ABSENT
    candidates: list[SpatialCandidate] = Field(default_factory=list)
    raw_fast: dict[str, Any] = Field(default_factory=dict)
    raw_strategic: dict[str, Any] = Field(default_factory=dict)
    observation: ObservationProvenance = Field(default_factory=ObservationProvenance)
    defs: Any | None = None

    def pawn(self, pawn_id: int) -> dict[str, Any] | None:
        for item in self.pawns:
            if int(item.get("id") or item.get("pawn_id") or -1) == pawn_id:
                return item
        return None

    def living(self) -> list[dict[str, Any]]:
        return [
            pawn
            for pawn in self.pawns
            if pawn.get("dead") is not True and pawn.get("is_dead") is not True
        ]


def pawn_draft_flag(pawn: dict[str, Any] | None) -> bool | None:
    """Draft from a pawn row. Live GET /colonists and detailed wraps omit it.

    Missing is unknown, not False. Do not coerce an omitted field.
    """
    if not isinstance(pawn, dict):
        return None
    if "is_drafted" not in pawn or pawn["is_drafted"] is None:
        return None
    return bool(pawn["is_drafted"])


def food_band(food_days: float) -> FoodBand:
    if food_days < 0.5:
        return FoodBand.CRITICAL
    if food_days < 1.5:
        return FoodBand.LOW
    if food_days < 3:
        return FoodBand.BUILD_BUFFER
    return FoodBand.STABLE


def _nutrition_from_resources(resources: dict[str, Any]) -> float:
    direct = resources.get("edible_nutrition") or resources.get("nutrition") or resources.get("total_nutrition")
    if direct not in {None, ""}:
        try:
            return float(direct)
        except (TypeError, ValueError):
            pass
    critical = resources.get("critical_resources")
    if isinstance(critical, dict):
        food = critical.get("food_summary")
        if isinstance(food, dict):
            for key in ("total_nutrition",):
                if food.get(key) is None:
                    continue
                try:
                    return float(food[key])
                except (TypeError, ValueError):
                    continue
    return 0.0


FOOD_CATEGORY_PREFIX = "Food"
STARVATION_ALERT_LABEL = "starvation"
# Live hediff age_ticks; one in-game hour. A Bite/Scratch this fresh means an animal is on us
# even though live creatures/summary enemies_count stays 0 for factionless manhunters.
FRESH_WOUND_TICKS = 2500
ATTACK_WOUND_DEFS = frozenset({"Bite", "Scratch", "Gunshot", "Stab", "Cut", "Crush", "Bruise"})

# Vanilla Food nutrition when /map/things rows omit a nutrition field (E-3: MealSurvivalPack).
# Prefer row["nutrition"] when present. Values match Core ThingDefs / FoodType.
VANILLA_FOOD_NUTRITION: dict[str, float] = {
    "MealSurvivalPack": 0.9,
    "MealSimple": 0.9,
    "MealFine": 0.9,
    "MealLavish": 1.0,
    "Pemmican": 0.05,
    "Kibble": 0.05,
    "RawBerries": 0.05,
    "RawPotatoes": 0.05,
    "RawRice": 0.05,
    "RawCorn": 0.05,
    "RawFungus": 0.05,
    "Meat_Human": 0.05,
    "InsectJelly": 0.05,
    "Milk": 0.05,
    "EggsChickenUnfertilized": 0.05,
}


def is_food_thing(row: dict[str, Any]) -> bool:
    cats = row.get("categories")
    if isinstance(cats, list) and any(str(c).startswith(FOOD_CATEGORY_PREFIX) for c in cats):
        return True
    return False


def food_stack_counts(things: list[dict[str, Any]] | None) -> tuple[int, int]:
    """(forbidden, accessible) food stacks from live GET /map/things rows."""
    if not things:
        return 0, 0
    forbidden = 0
    accessible = 0
    for row in things:
        if not isinstance(row, dict) or not is_food_thing(row):
            continue
        if row.get("is_forbidden") is True:
            forbidden += 1
        else:
            accessible += 1
    return forbidden, accessible


def _stack_count(row: dict[str, Any]) -> int:
    for key in ("stack_count", "stackCount", "count", "quantity"):
        raw = row.get(key)
        if raw is None:
            continue
        try:
            return max(int(raw), 0)
        except (TypeError, ValueError):
            continue
    return 1


def _nutrition_per_unit(row: dict[str, Any]) -> float:
    direct = row.get("nutrition")
    if direct not in {None, ""}:
        try:
            return float(direct)
        except (TypeError, ValueError):
            pass
    def_name = str(row.get("def_name") or row.get("defName") or "")
    if def_name in VANILLA_FOOD_NUTRITION:
        return VANILLA_FOOD_NUTRITION[def_name]
    # Conservative default for unknown Food* defs so survival packs are never zeroed.
    return 0.05


def accessible_nutrition_from_things(things: list[dict[str, Any]] | None) -> float | None:
    """Sum nutrition on non-forbidden food things. None when no food rows were observed."""
    if not things:
        return None
    total = 0.0
    found = False
    for row in things:
        if not isinstance(row, dict) or not is_food_thing(row):
            continue
        found = True
        if row.get("is_forbidden") is True:
            continue
        total += _stack_count(row) * _nutrition_per_unit(row)
    return total if found else None


def research_project_allowlist(state: ColonyState) -> frozenset[str]:
    """Live ResearchProjectDef names from research/tree (or projects embedded in research)."""
    names: set[str] = set()

    def _ingest(payload: Any) -> None:
        if isinstance(payload, dict):
            rows = payload.get("projects")
            if isinstance(rows, list):
                for row in rows:
                    _ingest(row)
            name = payload.get("name") or payload.get("defName") or payload.get("def_name")
            if isinstance(name, str) and name:
                names.add(name)
        elif isinstance(payload, list):
            for row in payload:
                _ingest(row)
        elif isinstance(payload, str) and payload:
            names.add(payload)

    research = state.research if isinstance(state.research, dict) else {}
    for key in ("projects", "tree", "available", "all", "research_defs"):
        if key in research:
            _ingest(research.get(key))
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    tree = raw.get("/api/v1/research/tree")
    if tree is not None:
        _ingest(tree)
    defs = raw.get("/api/v1/def/all")
    if isinstance(defs, dict):
        _ingest(defs.get("research_defs"))
    return frozenset(names)


BILLS_READ_ROUTE = "/api/v1/buildings/bills"


def bills_read_for(state: ColonyState, building_id: int) -> list[dict[str, Any]] | None:
    """Rows of the last successful GET /buildings/bills for one building; None when never read.

    The observer keeps ``raw_strategic[BILLS_READ_ROUTE]`` as ``{building_id: rows}``, so an empty
    list means "read, no bills" while a missing key means "unknown".
    """
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    by_building = raw.get(BILLS_READ_ROUTE)
    if not isinstance(by_building, dict):
        return None
    rows = by_building.get(building_id)
    if not isinstance(rows, list):
        return None
    return [row for row in rows if isinstance(row, dict)]


def starving_from_alerts(alerts: list[Any], living_count: int) -> int:
    """Live GET /ui/alerts row {label: "Starvation", targets: [pawn ids]}."""
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        label = str(alert.get("label") or "").strip().lower()
        if label != STARVATION_ALERT_LABEL:
            continue
        targets = alert.get("targets")
        if isinstance(targets, list) and targets:
            return len(targets)
        return max(living_count, 1)
    return 0


def alert_kinds_present(alerts: list[Any]) -> dict[AlertKind, list[int]]:
    """kind -> union of target pawn ids across live alert rows of that kind."""
    result: dict[AlertKind, list[int]] = {}
    for row in alerts:
        label = alert_label(row)
        if label is None:
            continue
        kind = classify_label(label)
        ids = result.setdefault(kind, [])
        for pid in int_targets(row.get("targets") if isinstance(row, dict) else None):
            if pid not in ids:
                ids.append(pid)
    return result


def lethal_needs_pawn_ids(alerts: list[Any], living_ids: list[int]) -> set[int]:
    """Pawns named by Starvation / Exhaustion / Medical treatment needed / Colonist needs rescue.

    A lethal-needs alert without targets applies to every living colonist.
    """
    pawns: set[int] = set()
    for kind, ids in alert_kinds_present(alerts).items():
        if kind not in LETHAL_NEEDS_KINDS:
            continue
        pawns.update(ids or living_ids)
    return pawns


def lethal_needs_ids(state: ColonyState) -> set[int]:
    living_ids = [int(p.get("id") or p.get("pawn_id") or 0) for p in state.living()]
    return lethal_needs_pawn_ids(state.alerts, [pid for pid in living_ids if pid])


def threat_alert_count(alerts: list[Any]) -> int:
    return sum(1 for kind in alert_kinds_present(alerts) if kind in THREAT_KINDS)


def insectoids_from_creatures(creatures: object) -> int:
    """Live creatures/summary insectoids_count counts insects anywhere on the map (hives)."""
    if not isinstance(creatures, dict):
        return 0
    try:
        return int(creatures.get("insectoids_count") or 0)
    except (TypeError, ValueError):
        return 0


def hostile_count(hostiles: list[dict[str, Any]]) -> int:
    total = 0
    for row in hostiles:
        if "count" in row:
            try:
                total += int(row.get("count") or 0)
            except (TypeError, ValueError):
                continue
        else:
            total += 1
    return total


def pawn_need(pawn: dict[str, Any], name: str) -> float | None:
    """Need level 0..1 from a detailed row; None when the row does not carry needs."""
    needs = pawn.get("needs")
    if isinstance(needs, dict):
        value = needs.get(name) or needs.get(name.lower())
        if isinstance(value, dict):
            value = value.get("level") or value.get("cur_level") or value.get("value")
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    if isinstance(needs, list):
        for item in needs:
            if not isinstance(item, dict):
                continue
            label = str(item.get("def_name") or item.get("name") or item.get("label") or "")
            if label.lower() == name.lower():
                try:
                    return float(item.get("level") or item.get("cur_level") or item.get("value") or 0)
                except (TypeError, ValueError):
                    return None
    direct = pawn.get(name.lower())
    if isinstance(direct, int | float) and not isinstance(direct, bool):
        return float(direct)
    return None


def pawn_hediffs(pawn: dict[str, Any]) -> list[dict[str, Any]]:
    """Live detailed rows keep hediffs under medical_info / colonist_medical_info / health."""
    for holder in (
        pawn.get("colonist_medical_info"),
        pawn.get("medical_info"),
        pawn.get("health"),
        pawn,
    ):
        if isinstance(holder, dict):
            rows = holder.get("hediffs")
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    return []


def fresh_wound_count(pawn: dict[str, Any]) -> int:
    count = 0
    for hediff in pawn_hediffs(pawn):
        if str(hediff.get("def_name") or "") not in ATTACK_WOUND_DEFS:
            continue
        try:
            age = int(hediff.get("age_ticks") or 0)
        except (TypeError, ValueError):
            continue
        if age <= FRESH_WOUND_TICKS:
            count += 1
    return count


def _medicine_from_resources(resources: dict[str, Any]) -> float:
    if resources.get("medicine") is not None:
        try:
            return float(resources.get("medicine") or 0)
        except (TypeError, ValueError):
            pass
    critical = resources.get("critical_resources")
    if isinstance(critical, dict) and critical.get("medicine_total") is not None:
        try:
            return float(critical.get("medicine_total") or 0)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def compute_derived(state: ColonyState) -> DerivedMetrics:
    living = state.living()
    living_count = len(living)
    combat_capable = 0
    doctors = 0
    builders = 0
    growers = 0
    cooks = 0
    bleeding = 0
    fresh_wounds = 0
    for pawn in living:
        caps = set(pawn.get("incapabilities") or pawn.get("incapable_of") or [])
        if "Violence" not in caps and pawn.get("downed") is not True:
            combat_capable += 1
        fresh_wounds += fresh_wound_count(pawn)
        skills = pawn.get("skills") or {}
        if _skill(skills, "Medicine") >= 4:
            doctors += 1
        if _skill(skills, "Construction") >= 3:
            builders += 1
        if _skill(skills, "Plants") >= 3:
            growers += 1
        if _skill(skills, "Cooking") >= 3:
            cooks += 1
        if pawn.get("bleeding") or _has_bleed(pawn):
            bleeding += 1
    nutrition = _nutrition_from_resources(state.resources)
    forbidden_food, accessible_food = food_stack_counts(state.things)
    things_nutrition = accessible_nutrition_from_things(state.things)
    if things_nutrition is not None:
        # Prefer accessible thing stacks (includes MealSurvivalPack; excludes forbidden).
        nutrition = things_nutrition
    elif forbidden_food and not accessible_food:
        # Live resources/summary total_nutrition counts forbidden stacks colonists cannot eat.
        nutrition = 0.0
    starving = starving_from_alerts(state.alerts, living_count)
    daily_need = max(living_count, 1) * 1.6
    food_days = nutrition / daily_need if daily_need else 0.0
    band = food_band(food_days)
    if starving:
        band = FoodBand.CRITICAL
    medicine = _medicine_from_resources(state.resources)
    # Live RIMAPI buildings use "def" (docs); def_name-only under-counts beds.
    beds = sum(
        1
        for b in state.buildings
        if "bed" in str(b.get("def_name") or b.get("def") or "").lower()
    )
    shelter = sum(
        1
        for room in state.rooms
        if room.get("is_outdoors") is False
        or (
            room.get("is_outdoors") is None
            and int(room.get("cells_count") or 0) > 0
            and room.get("is_doorway") is not True
        )
    )
    # Sensor fusion for combat: faction/mechanoid enemies, someone freshly hit, or a threat alert.
    # insectoids_count alone is a warning (series 2 live: passive hive kept pawns drafted to death).
    enemies = hostile_count(state.hostiles)
    insectoids = insectoids_from_creatures(state.raw_fast.get("/api/v1/map/creatures/summary"))
    threat_alerts = threat_alert_count(state.alerts)
    under_attack = fresh_wounds > 0
    hostiles = enemies > 0 or under_attack or threat_alerts > 0
    living_ids = [int(p.get("id") or p.get("pawn_id") or 0) for p in living]
    lethal_needs = lethal_needs_pawn_ids(state.alerts, [pid for pid in living_ids if pid])
    # Labels only: explanation text such as "Build a stove, campfire, ..." must not trip fire.
    fire = bool(state.fires) or AlertKind.FIRE_ACTIVE in alert_kinds_present(state.alerts)
    outside_temp = float((state.weather.get("temperature") or state.weather.get("outdoor_temp") or 21) or 21)
    temp_emergency = outside_temp <= -10 or outside_temp >= 50
    from rimplayer.power import critical_unpowered_from_payload, margin_from_power_payload

    raw_margin = margin_from_power_payload(
        state.power if isinstance(state.power, dict) else {}
    )
    # Missing live keys → None (UNKNOWN). Never default missing to healthy 0.0.
    power_margin = raw_margin
    power_bag = state.power if isinstance(state.power, dict) else {}
    critical_unpowered_count = critical_unpowered_from_payload(
        power_bag,
        buildings=state.buildings,
        power_margin=power_margin,
    )
    crops = float(
        (state.farms.get("expected_yield") or state.farms.get("total_expected_yield") or 0) or 0
    )
    unfinished = sum(1 for b in state.buildings if b.get("is_blueprint") or b.get("unfinished"))
    phase = "day0" if state.day <= 0 else ("early" if state.day < 5 else "established")
    return DerivedMetrics(
        living_colonists=living_count,
        combat_capable_colonists=combat_capable,
        doctor_candidates=doctors,
        builder_candidates=builders,
        grower_candidates=growers,
        cook_candidates=cooks,
        edible_nutrition=nutrition,
        food_days=food_days,
        medicine=medicine,
        bed_capacity=beds,
        shelter_capacity=max(shelter, beds),
        hostile_presence=hostiles,
        hostile_count=enemies,
        insectoid_count=insectoids,
        threat_alerts=threat_alerts,
        under_attack=under_attack,
        lethal_needs_pawns=len(lethal_needs),
        fresh_wounds=fresh_wounds,
        bleeding_count=bleeding,
        starving_colonists=starving,
        forbidden_food_stacks=forbidden_food,
        accessible_food_stacks=accessible_food,
        fire_emergency=fire,
        temperature_emergency=temp_emergency,
        power_margin=power_margin,
        critical_unpowered_count=critical_unpowered_count,
        crop_food_projection=crops,
        unfinished_critical_construction=unfinished,
        colony_phase=phase,
        food_band=band,
    )


def _skill(skills: Any, name: str) -> int:
    if isinstance(skills, dict):
        value = skills.get(name) or skills.get(name.lower())
        if isinstance(value, dict):
            return int(value.get("level") or 0)
        if value is None:
            return 0
        return int(value)
    if isinstance(skills, list):
        for item in skills:
            if isinstance(item, dict) and item.get("def_name") == name:
                return int(item.get("level") or 0)
    return 0


def _has_bleed(pawn: dict[str, Any]) -> bool:
    for hediff in pawn_hediffs(pawn):
        if hediff.get("bleeding") is True:
            return True
        try:
            if float(hediff.get("bleed_rate") or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    health = pawn.get("health") or {}
    hediffs = health.get("hediffs") if isinstance(health, dict) else pawn.get("hediffs") or []
    if isinstance(hediffs, list):
        return any("bleed" in str(item).lower() for item in hediffs)
    return False
