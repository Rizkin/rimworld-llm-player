"""Dynamic T0–T6 fixtures + fake-loop helper (P50-01 Track F/G).

Offline only — no RIMAPI / Transport / ActionExecutor.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from rimplayer.intelligence.collectors.world import WorldRawInputs
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance
from rimplayer.intelligence.models.persistence import RefreshTrigger
from rimplayer.intelligence.models.world import (
    FactionDossier,
    GameContext,
    QuestDossier,
    SettlementRef,
    WorldDossier,
)
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState, DerivedMetrics

T0_EMPTY = "T0_EMPTY"
T1_STARTUP = "T1_STARTUP"
T2_STRATEGIC = "T2_STRATEGIC"
T3_NEW_PAWN = "T3_NEW_PAWN"
T4_COMMANDER = "T4_COMMANDER"
T5_GRAND = "T5_GRAND"
T6_MAP_CHANGE = "T6_MAP_CHANGE"

ALL_SCENARIOS: tuple[str, ...] = (
    T0_EMPTY,
    T1_STARTUP,
    T2_STRATEGIC,
    T3_NEW_PAWN,
    T4_COMMANDER,
    T5_GRAND,
    T6_MAP_CHANGE,
)


def _pawn(pawn_id: int, name: str, *, downed: bool = False) -> dict[str, Any]:
    return {
        "id": pawn_id,
        "name": name,
        "is_downed": downed,
        "health": {"is_downed": downed},
        "needs": {"food": 0.55, "rest": 0.6},  # hunger noise — must not create deltas alone
    }


def _base_state(
    *,
    tick: int,
    pawns: list[dict[str, Any]],
    buildings: int = 3,
        food_band: FoodBand = FoodBand.STABLE,
    food_days: float = 5.0,
    research: dict[str, Any] | None = None,
    map_id: int = 0,
    starting_tile: str = "112216",
) -> ColonyState:
    return ColonyState(
        game_tick=tick,
        day=max(1, tick // 60_000),
        map_id=map_id,
        starting_tile=starting_tile,
        world_seed="p50-01-fixture",
        storyteller="Cassandra",
        difficulty="Rough",
        pawns=pawns,
        buildings=[{"id": i, "def": "Wall"} for i in range(buildings)],
        research=research or {"current": "ComplexFurniture"},
        resources={"steel": 80.0, "Steel": 80.0},
        raw_fast={"colony_wealth": 1200.0},
        derived=DerivedMetrics(
            living_colonists=len(pawns),
            food_band=food_band,
            food_days=food_days,
            medicine=4.0,
            bleeding_count=0,
        ),
    )


def _startup_raw() -> WorldRawInputs:
    return WorldRawInputs(
        version={"rimworld_version": "1.5.4063", "rimapi_version": "1.10.0", "api_version": "v1"},
        mods=[
            {"package_id": "ludeon.rimworld"},
            {"package_id": "ludeon.rimworld.biotech"},
            {"package_id": "redeyedev.rimapi"},
        ],
        world_grid={
            "tiles": [
                {"id": "112216", "biome": "TemperateForest", "temperature": 18.0, "rainfall": 1.0},
                {"id": "112217", "biome": "TemperateForest", "temperature": 17.0},
            ]
        },
        world_tile={"id": "112216", "biome": "TemperateForest", "temperature": 18.0},
        player_settlements=[
            {"id": "home", "name": "Home", "tile": "112216", "is_player": True}
        ],
        world_settlements=[
            {
                "id": "outpost",
                "name": "Outpost",
                "tile": "120000",
                "is_player": False,
                "faction_id": "pirate",
            }
        ],
        factions=[
            {"id": "player", "name": "Colony", "relation": "ally", "goodwill": 100},
            {"id": "pirate", "name": "Pirates", "relation": "hostile", "goodwill": -80},
        ],
        sites=[{"id": "site1", "tile": "130000"}],
        quests={
            "active_quests": [{"id": "q1", "title": "Trade request", "status": "Active"}],
            "historical_quests": [],
        },
        caravans=[{"id": "c1"}],
        traders_defs=[{"defName": "Orbital"}],
        datetime_payload={"day": 2},
        # Unsupported — collector must drop / ignore as available:
        faction_relations={"should": "be_dropped"},
        caravan_path={"should": "be_dropped"},
    )


def _minimal_bundle(state: ColonyState, raw: WorldRawInputs | None = None) -> IntelligenceBundle:
    from rimplayer.intelligence.collectors.world import collect_world_dossier

    dossier = collect_world_dossier(state, raw=raw) if raw is not None else None
    if dossier is None:
        dossier = WorldDossier(
            game=GameContext(
                current_day=state.day,
                storyteller=state.storyteller,
                observation_tick=int(state.game_tick or 0),
            ),
            factions=[
                FactionDossier(faction_id="player", name="Colony"),
            ],
            factions_status=AvailabilityStatus.UNKNOWN,
            settlements=[
                SettlementRef(tile_id=str(state.starting_tile), is_player=True)
            ]
            if state.starting_tile
            else [],
            quests_active=[QuestDossier(quest_id="q1", title="Trade request")],
            observation_tick=int(state.game_tick or 0),
            field_provenance={"game": FieldProvenance.PARTIAL},
        )
    return IntelligenceBundle(
        observation_tick=int(state.game_tick or 0),
        world=dossier,
        notes=[f"fixture tick={state.game_tick}"],
    )


def build_scenario(name: str) -> dict[str, Any]:
    """Return state/raw/map_fingerprint/bundle for a named T0–T6 scenario."""
    if name == T0_EMPTY:
        state = ColonyState(game_tick=0, pawns=[], derived=DerivedMetrics())
        return {
            "name": name,
            "state": state,
            "raw": WorldRawInputs(),
            "map_fingerprint": None,
            "bundle": IntelligenceBundle(observation_tick=0, notes=["T0 empty"]),
        }

    if name == T1_STARTUP:
        pawns = [_pawn(1, "Alice"), _pawn(2, "Bob"), _pawn(3, "Cara")]
        state = _base_state(tick=60_000, pawns=pawns)
        raw = _startup_raw()
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-A",
            "bundle": _minimal_bundle(state, raw),
        }

    if name == T2_STRATEGIC:
        pawns = [_pawn(1, "Alice"), _pawn(2, "Bob"), _pawn(3, "Cara")]
        state = _base_state(tick=120_000, pawns=pawns, food_days=4.5)
        # Hunger ticks changed — must NOT alone create deltas.
        for p in state.pawns:
            p["needs"] = {"food": 0.1, "rest": 0.2}
        raw = _startup_raw()
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-A",
            "bundle": _minimal_bundle(state, raw),
        }

    if name == T3_NEW_PAWN:
        pawns = [
            _pawn(1, "Alice"),
            _pawn(2, "Bob"),
            _pawn(3, "Cara"),
            _pawn(4, "Dana"),
        ]
        state = _base_state(tick=180_000, pawns=pawns, buildings=4)
        raw = _startup_raw()
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-A",
            "bundle": _minimal_bundle(state, raw),
        }

    if name == T4_COMMANDER:
        pawns = [
            _pawn(1, "Alice"),
            _pawn(2, "Bob"),
            _pawn(3, "Cara"),
            _pawn(4, "Dana"),
        ]
        state = _base_state(
            tick=240_000,
            pawns=pawns,
            food_band=FoodBand.LOW,
            food_days=1.5,
            research={"current": "Gunsmithing"},
        )
        raw = _startup_raw()
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-A",
            "bundle": _minimal_bundle(state, raw),
        }

    if name == T5_GRAND:
        pawns = [
            _pawn(1, "Alice"),
            _pawn(2, "Bob"),
            _pawn(3, "Cara"),
            _pawn(4, "Dana"),
        ]
        state = _base_state(tick=300_000, pawns=pawns, buildings=6)
        raw = _startup_raw()
        raw.quests = {
            "active_quests": [
                {"id": "q1", "title": "Trade request", "status": "Active"},
                {"id": "q2", "title": "Refugee", "status": "Active"},
            ],
            "historical_quests": [],
        }
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-A",
            "bundle": _minimal_bundle(state, raw),
        }

    if name == T6_MAP_CHANGE:
        pawns = [
            _pawn(1, "Alice"),
            _pawn(2, "Bob"),
            _pawn(3, "Cara"),
            _pawn(4, "Dana"),
        ]
        state = _base_state(
            tick=360_000, pawns=pawns, map_id=1, starting_tile="999001"
        )
        raw = _startup_raw()
        raw.world_grid = {
            "tiles": [
                {"id": "999001", "biome": "BorealForest", "temperature": -5.0},
                {"id": "999002", "biome": "BorealForest", "temperature": -6.0},
            ]
        }
        raw.world_tile = {"id": "999001", "biome": "BorealForest", "temperature": -5.0}
        raw.player_settlements = [
            {"id": "home2", "name": "NewHome", "tile": "999001", "is_player": True}
        ]
        return {
            "name": name,
            "state": state,
            "raw": raw,
            "map_fingerprint": "fp-map-B",
            "bundle": _minimal_bundle(state, raw),
        }

    raise ValueError(f"unknown scenario: {name}")


def run_fake_loop_cycles(
    runtime: Any,
    *,
    cycles: int = 12,
) -> dict[str, Any]:
    """Drive many fake loop cycles through IntelligenceRuntime hooks."""
    t1 = build_scenario(T1_STARTUP)
    runtime.on_startup_playing(
        t1["state"],
        raw=t1["raw"],
        map_fingerprint=t1["map_fingerprint"],
        bundle=t1["bundle"],
    )
    runtime.mark_epoch(int(t1["state"].game_tick or 0))

    rows = 0
    delta_total = 0
    state = deepcopy(t1["state"])
    raw = t1["raw"]
    fp = t1["map_fingerprint"]
    next_pawn = 10

    for i in range(cycles):
        state.game_tick = int(state.game_tick or 0) + 777
        # Alternate strategic / event / hunger-only noise.
        if i % 5 == 0:
            # Hunger-only noise — should not alone enqueue meaningful domains beyond poll.
            for p in state.pawns:
                needs = dict(p.get("needs") or {})
                needs["food"] = max(0.05, float(needs.get("food") or 0.5) - 0.02)
                p["needs"] = needs
            result = runtime.on_strategic_poll(
                state, raw=raw, map_fingerprint=fp, bundle=_minimal_bundle(state, raw)
            )
        elif i % 5 == 1:
            state.pawns = list(state.pawns) + [_pawn(next_pawn, f"Pawn{next_pawn}")]
            next_pawn += 1
            state.derived.living_colonists = len(state.pawns)
            result = runtime.on_event(
                state,
                [RefreshTrigger.NEW_PAWN],
                raw=raw,
                map_fingerprint=fp,
                bundle=_minimal_bundle(state, raw),
            )
        elif i % 5 == 2:
            result = runtime.before_commander(
                state, raw=raw, map_fingerprint=fp, bundle=_minimal_bundle(state, raw)
            )
        elif i % 5 == 3:
            result = runtime.before_grand(
                state, raw=raw, map_fingerprint=fp, bundle=_minimal_bundle(state, raw)
            )
        else:
            result = runtime.on_strategic_poll(
                state, raw=raw, map_fingerprint=fp, bundle=_minimal_bundle(state, raw)
            )
        rows += result.rows_written
        delta_total += len(result.deltas.deltas)

    since = runtime.deltas_since_last_epoch()
    # Hunger-only cycles must not invent PAWN/hunger delta kinds from need bars.
    hunger_noise = [
        d
        for d in since
        if "hunger" in str(d.get("summary", "")).lower()
        or str(d.get("kind", "")).lower() == "hunger"
    ]
    return {
        "ok": cycles >= 1 and runtime.last_snapshot_id is not None and not hunger_noise,
        "cycles": cycles,
        "rows_written": rows,
        "delta_count": delta_total,
        "deltas_since_epoch": len(since),
        "hunger_noise_deltas": len(hunger_noise),
        "perf": runtime.perf.snapshot(),
    }
