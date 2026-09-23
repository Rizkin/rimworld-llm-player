from __future__ import annotations

from rimplayer.combat import CombatDirector
from rimplayer.executor import _benign_api_refusal
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, CombatPhase, Priority
from rimplayer.playbooks.crashlanded import CrashlandedDay0, _shelter_blueprint, blueprint_footprint
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, SpatialCandidate, compute_derived
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache


def test_day0_idempotent_stockpile() -> None:
    transport = Transport("http://127.0.0.1:8765")
    cache = WorldCache(transport)
    cache.dimensions = {"width": 250, "height": 250}
    analyst = MapAnalyst()
    state = ColonyState(
        game_tick=1,
        pawns=[{"id": 1, "position": {"x": 120, "z": 120}}],
        zones=[{"name": "stockpile_A", "label": "stockpile"}],
        buildings=[{"def_name": "Bed"}, {"def_name": "Bed"}, {"def_name": "Bed"}],
    )
    state.derived = compute_derived(state)
    analyst.analyze(state, cache)
    playbook = CrashlandedDay0(analyst)
    first = playbook.plan(state)
    kinds = {i.kind for i in first}
    assert "stockpile_create" not in kinds


_LIVE_FRESH_START_THINGS = [
    {"thing_id": 700, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": True},
    {"thing_id": 701, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": True},
    {"thing_id": 702, "def_name": "MedicineIndustrial", "categories": ["Medicine"], "is_forbidden": True},
    {"thing_id": 703, "def_name": "Gun_BoltActionRifle", "categories": ["WeaponsRanged"], "is_forbidden": True},
    {"thing_id": 704, "def_name": "Steel", "categories": ["ResourcesRaw"], "is_forbidden": True},
    {"thing_id": 705, "def_name": "Corpse_Deer", "categories": ["CorpsesAnimal"], "is_forbidden": True},
    {"thing_id": 706, "def_name": "ChunkGranite", "categories": ["StoneChunks"], "is_forbidden": True},
    {"thing_id": 707, "def_name": "WoodLog", "categories": ["ResourcesRaw"], "is_forbidden": False},
]


def test_day0_unforbids_starting_supplies_but_not_corpses_or_chunks() -> None:
    """Live fresh start: every pod supply is_forbidden=true and colonists starve beside meals."""
    analyst = MapAnalyst()
    state = ColonyState(
        game_tick=5,
        map_id=0,
        pawns=[{"id": 1, "position": {"x": 120, "z": 120}}],
        things=list(_LIVE_FRESH_START_THINGS),
    )
    state.derived = compute_derived(state)
    playbook = CrashlandedDay0(analyst)
    intents = [i for i in playbook.plan(state) if i.kind == "set_forbidden"]
    assert len(intents) == 1
    body = intents[0].args["body"]
    assert body == {"thing_ids": [700, 701, 702, 703, 704], "map_id": 0, "forbidden": False}
    assert intents[0].semantic == "set_forbidden"
    assert intents[0].priority_band == Priority.P4_FIRE_STARVE_TEMP
    assert "supplies_accessible" not in playbook.completed
    again = [i for i in playbook.plan(state) if i.kind == "set_forbidden"]
    assert again[0].idempotency_key == intents[0].idempotency_key
    for row in state.things or []:
        if row["thing_id"] in body["thing_ids"]:
            row["is_forbidden"] = False
    state.derived = compute_derived(state)
    assert not [i for i in playbook.plan(state) if i.kind == "set_forbidden"]
    assert "supplies_accessible" in playbook.completed


def test_shelter_footprint_keeps_beds_off_the_walls() -> None:
    buildings = _shelter_blueprint()["buildings"]
    assert isinstance(buildings, list)
    occupied: list[tuple[int, int]] = []
    for building in buildings:
        assert isinstance(building, dict)
        occupied.extend(blueprint_footprint(building))
    assert len(occupied) == len(set(occupied))
    beds = [
        cell
        for building in buildings
        if isinstance(building, dict) and building.get("def_name") == "Bed"
        for cell in blueprint_footprint(building)
    ]
    assert beds
    assert all(1 <= x <= 5 and 1 <= z <= 5 for x, z in beds)


class _MovingAnalyst:
    def __init__(self) -> None:
        self.cell = {"x": 10, "y": 0, "z": 20}

    def candidate(self, state: ColonyState, name: str) -> SpatialCandidate | None:
        if name != "starter_shelter_A":
            return None
        return SpatialCandidate(name=name, cells=[dict(self.cell)], valid=True, score=1.0)

    def rect_points(self, candidate: SpatialCandidate) -> tuple[dict[str, int], dict[str, int]]:
        cell = candidate.cells[0]
        return cell, cell


def test_shelter_stays_on_the_first_anchor_and_is_not_repeated() -> None:
    analyst = _MovingAnalyst()
    playbook = CrashlandedDay0(analyst)  # type: ignore[arg-type]
    state = ColonyState(game_tick=1, map_id=0, pawns=[{"id": 1}], things=[])
    state.derived = compute_derived(state)
    first = [item for item in playbook.plan(state) if item.kind == "blueprint_place"]
    assert first[0].args["body"]["position"] == {"x": 10, "y": 0, "z": 20}
    analyst.cell = {"x": 40, "y": 0, "z": 80}
    second = [item for item in playbook.plan(state) if item.kind == "blueprint_place"]
    assert second[0].args["body"]["position"] == {"x": 10, "y": 0, "z": 20}
    playbook.note_result(first[0], ActionResult.ACCEPTED_PENDING)
    assert not [item for item in playbook.plan(state) if item.kind == "blueprint_place"]
    assert "enclosed_shelter" in playbook.completed


def test_vanished_forbidden_thing_is_dropped_so_supplies_can_complete() -> None:
    analyst = MapAnalyst()
    state = ColonyState(
        game_tick=5,
        map_id=0,
        pawns=[{"id": 1}],
        things=[{"thing_id": 46095, "def_name": "Steel", "categories": ["ResourcesRaw"], "is_forbidden": True}],
    )
    state.derived = compute_derived(state)
    playbook = CrashlandedDay0(analyst)
    posted = [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert posted[0].args["body"]["thing_ids"] == [46095]
    playbook.note_result(posted[0], ActionResult.REJECTED, "No things were updated: Thing 46095 not found")
    assert 46095 in playbook.vanished_things
    assert not [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert "supplies_accessible" in playbook.completed


def test_food_reflex_does_not_retry_a_disabled_work_type() -> None:
    state = ColonyState(
        game_tick=20,
        pawns=[{"id": 1}],
        alerts=[{"label": "Starvation", "priority": "High", "targets": [1]}],
    )
    state.derived = compute_derived(state)
    intents = reflex_intents(state, None, {"work:1:Cooking", "work:1:Hauling"})
    works = [item.args["body"]["work"] for item in intents if item.kind == "set_work_priority"]
    assert "Cooking" not in works
    assert "Hauling" not in works
    # cook(+haul) refused → hunt (no meal-source/weapon alerts); grow only if hunt blocked.
    assert "Hunting" in works


def test_forbidden_thing_that_stays_forbidden_is_retried_then_ignored() -> None:
    """Live InsectJelly stayed is_forbidden after set-forbidden SUCCESS, and the stable key never retried."""
    analyst = MapAnalyst()
    thing = {"thing_id": 46052, "def_name": "InsectJelly", "categories": ["AnimalProductRaw"], "is_forbidden": True}
    state = ColonyState(game_tick=1000, map_id=0, pawns=[{"id": 1}], things=[thing])
    state.derived = compute_derived(state)
    playbook = CrashlandedDay0(analyst)
    first = [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert first[0].idempotency_key.endswith(":n0")
    playbook.note_result(first[0], ActionResult.SUCCESS)
    state.game_tick = 2000
    assert not [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert "supplies_accessible" in playbook.completed
    state.game_tick = 5000
    second = [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert second[0].idempotency_key.endswith(":n1")
    assert "supplies_accessible" not in playbook.completed
    playbook.note_result(second[0], ActionResult.SUCCESS)
    state.game_tick = 9000
    assert not [item for item in playbook.plan(state) if item.kind == "set_forbidden"]
    assert 46052 in playbook.stuck_forbidden
    assert "supplies_accessible" in playbook.completed


def test_disabled_work_and_missing_thing_do_not_count_as_breaker_failures() -> None:
    assert _benign_api_refusal("Cannot set priority for disabled work type Cooking on pawn Jenni")
    assert _benign_api_refusal("No things were updated: Thing 46095 not found")
    assert not _benign_api_refusal("Object reference not set to an instance of an object")


def test_day0_without_things_snapshot_emits_nothing_and_stays_open() -> None:
    analyst = MapAnalyst()
    state = ColonyState(game_tick=5, pawns=[{"id": 1, "position": {"x": 120, "z": 120}}])
    state.derived = compute_derived(state)
    playbook = CrashlandedDay0(analyst)
    assert not [i for i in playbook.plan(state) if i.kind == "set_forbidden"]
    assert "supplies_accessible" not in playbook.completed


def test_combat_ownership_and_clear() -> None:
    analyst = MapAnalyst()
    director = CombatDirector(analyst)
    threatened = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "is_drafted": False, "position": {"x": 40, "z": 40}}],
        hostiles=[{"id": 99}],
        resources={"stored": [{"id": 501, "def_name": "Gun_BoltActionRifle"}]},
    )
    threatened.derived = compute_derived(threatened)
    director.plan(threatened)
    assert director.phase == CombatPhase.THREAT_DETECTED
    prepare = director.plan(threatened)
    assert director.phase == CombatPhase.PREPARE
    assert any(item.kind == "equip" for item in prepare)
    draft = director.plan(threatened)
    assert director.phase == CombatPhase.DRAFT
    assert any(item.kind == "set_draft" and item.args["body"]["is_drafted"] is True for item in draft)
    director.plan(threatened)
    director.plan(threatened)
    assert director.phase == CombatPhase.ENGAGE
    clear = ColonyState(
        game_tick=20,
        pawns=[{"id": 1, "is_drafted": True, "position": {"x": 40, "z": 40}}],
        hostiles=[],
    )
    clear.derived = compute_derived(clear)
    director.plan(clear)
    director.plan(clear)
    undraft = director.plan(clear)
    assert director.phase == CombatPhase.THREAT_CLEAR
    assert any(item.kind == "set_draft" and item.args["body"]["is_drafted"] is False for item in undraft)
