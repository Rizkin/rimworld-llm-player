"""WAVE 5 offline fixture builders — canonical temperate startup (M001).

Intelligence-local doubles only. No RIMAPI / ActionExecutor / HTTP.
"""

from __future__ import annotations

from rimplayer.intelligence.analyzers.defense import analyze_defense
from rimplayer.intelligence.analyzers.human_capital import analyze_human_capital
from rimplayer.intelligence.analyzers.topology import analyze_topology, clear_topology_cache
from rimplayer.intelligence.analyzers.world import faction_posture_from_observed
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.calendar import (
    DeadlineKind,
    HorizonBand,
    StrategicCalendar,
    UpcomingDeadline,
)
from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    ProvenancedFloat,
    ProvenanceMap,
    ResourceBand,
    SeverityBand,
)
from rimplayer.intelligence.models.dlc import (
    DlcSurfaces,
    IdeologyConstraint,
    IdeologyDossier,
)
from rimplayer.intelligence.models.economy import EconomyDossier, FoodSystemSlice
from rimplayer.intelligence.models.human_capital import HumanCapitalDossier
from rimplayer.intelligence.models.local_map import LocalMapDossier
from rimplayer.intelligence.models.pawns import (
    HealthSnapshot,
    PawnDossier,
    PawnDossierBatch,
    SkillEntry,
)
from rimplayer.intelligence.models.resources import ResourceCategorySummary, ResourceDossier
from rimplayer.intelligence.models.world import (
    FactionDossier,
    GameContext,
    NearbySettlementSummary,
    QuestDossier,
    SettlementRef,
    WorldDossier,
)
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState, DerivedMetrics


def skills(**levels: tuple[int, int] | int) -> list[SkillEntry]:
    out: list[SkillEntry] = []
    for name, value in levels.items():
        if isinstance(value, tuple):
            level, passion = value
        else:
            level, passion = value, 0
        out.append(
            SkillEntry(
                name=name,
                level=level,
                passion=passion,
                permanently_disabled=False,
                totally_disabled=False,
            )
        )
    return out


def pawn(
    pawn_id: int,
    name: str,
    *,
    skill_map: dict[str, tuple[int, int] | int],
    disabled_work: list[str] | None = None,
    is_dead: bool = False,
    is_downed: bool = False,
    manipulation: float | None = None,
    mechanitor: bool | None = None,
    age: float | None = None,
    growth_stage: str | None = None,
) -> PawnDossier:
    return PawnDossier(
        pawn_id=pawn_id,
        name=name,
        age=age,
        skills=skills(**skill_map),
        disabled_work_types=disabled_work or [],
        health=HealthSnapshot(
            is_dead=is_dead,
            is_downed=is_downed,
            health=0.0 if is_dead else 1.0,
            manipulation=manipulation,
        ),
        mechanitor=mechanitor,
        growth_stage=growth_stage,
    )


def temperate_startup_pawns() -> list[PawnDossier]:
    """M001 three-pawn Crashlanded specialists."""
    return [
        pawn(
            1,
            "Alice",
            skill_map={
                "Medicine": (10, 2),
                "Intellectual": (8, 1),
                "Shooting": 9,
                "Cooking": 2,
                "Plants": 2,
                "Construction": 2,
                "Mining": 1,
                "Social": 0,
            },
        ),
        pawn(
            2,
            "Bob",
            skill_map={
                "Construction": (10, 2),
                "Mining": 8,
                "Medicine": 0,
                "Cooking": 2,
                "Plants": 2,
                "Shooting": 3,
                "Social": 0,
            },
        ),
        pawn(
            3,
            "Carla",
            skill_map={
                "Cooking": (9, 2),
                "Plants": (10, 2),
                "Medicine": 0,
                "Construction": 2,
                "Mining": 1,
                "Shooting": 2,
                "Social": 0,
            },
        ),
    ]


def temperate_choke_terrain() -> dict[str, object]:
    """Temperate pad with rich soil near origin + single choke (known topology fixture)."""
    # Two chambers linked by a corridor; west chamber has rich soil near landing.
    names = [["WaterDeep"] * 12 for _ in range(8)]
    for z in range(1, 7):
        for x in range(0, 5):
            names[z][x] = "Soil"
        for x in range(8, 12):
            names[z][x] = "Soil"
    names[3][5] = "Soil"
    names[3][6] = "Soil"
    names[3][7] = "Soil"
    names[4][5] = "Soil"
    for z in range(2, 6):
        for x in range(1, 4):
            names[z][x] = "SoilRich"
    return rle_terrain(names)


def rle_terrain(names: list[list[str]]) -> dict[str, object]:
    """RLE-encode a 2D terrain name grid for topology fixtures."""
    height = len(names)
    width = len(names[0]) if names else 0
    flat = [names[z][x] for z in range(height) for x in range(width)]
    palette: list[str] = []
    index_of: dict[str, int] = {}
    grid: list[int] = []
    run_name: str | None = None
    run_len = 0
    for name in flat:
        if run_name is None:
            run_name = name
            run_len = 1
            continue
        if name == run_name:
            run_len += 1
            continue
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
        run_name = name
        run_len = 1
    if run_name is not None:
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
    return {"width": width, "height": height, "palette": palette, "grid": grid}


def temperate_resources() -> ResourceDossier:
    return ResourceDossier(
        map_id=0,
        observation_tick=1000,
        categories={
            "wood": ResourceCategorySummary(
                category="wood",
                band=ResourceBand.ABUNDANT,
                total_amount=800.0,
                accessible_amount=750.0,
                provenance=FieldProvenance.OBSERVED,
            ),
            "steel": ResourceCategorySummary(
                category="steel",
                band=ResourceBand.ADEQUATE,
                total_amount=120.0,
                accessible_amount=100.0,
                provenance=FieldProvenance.OBSERVED,
            ),
            "components": ResourceCategorySummary(
                category="components",
                band=ResourceBand.SCARCE,
                total_amount=3.0,
                accessible_amount=3.0,
                provenance=FieldProvenance.OBSERVED,
            ),
        },
        fertile_farmland_cells=40,
        fertile_farmland_provenance=FieldProvenance.OBSERVED,
        geothermal_count=2,
        geothermal_status="OBSERVED",
        geothermal_provenance=FieldProvenance.OBSERVED,
        plants_polled=False,
    )


def temperate_world() -> WorldDossier:
    friend = SettlementRef(
        settlement_id="outlander_camp",
        tile_id="50",
        faction_id="outlander",
        is_player=False,
        tradeable=True,
        relation="friendly",
    )
    factions = [
        FactionDossier(
            faction_id="outlander",
            name="Outlanders",
            relation="friendly",
            goodwill=40,
            posture=faction_posture_from_observed(relation="friendly", goodwill=40),
            trade_relevant=True,
            settlements=[friend],
        )
    ]
    return WorldDossier(
        observation_tick=1000,
        game=GameContext(
            current_day=5,
            season="Fall",
            current_tile_id="1",
            observation_tick=1000,
        ),
        factions=factions,
        settlements=[
            SettlementRef(settlement_id="home", tile_id="1", is_player=True),
            friend,
        ],
        nearby=NearbySettlementSummary(nearby=[friend], nearest_trade=friend),
        quests_active=[],
        quest_evaluations=[],
    )


def temperate_colony_state(*, power_margin: float | None = 5.0, lethal_needs: int = 0) -> ColonyState:
    state = ColonyState(
        game_tick=1000,
        day=5,
        storyteller="Cassandra",
        difficulty="Medium",
        starting_tile="1",
        colonists=[
            {"id": 1, "name": "Alice", "is_colonist": True, "is_dead": False},
            {"id": 2, "name": "Bob", "is_colonist": True, "is_dead": False},
            {"id": 3, "name": "Carla", "is_colonist": True, "is_dead": False},
        ],
        resources={"wood": 800, "steel": 120, "components": 3, "food": 80},
        buildings=[
            {"def_name": "Bed", "id": 10},
            {"def_name": "Bed", "id": 11},
            {"def_name": "Bed", "id": 12},
        ],
        weather={"temperature": 18.0},
        research={"current": "ComplexFurniture", "finished": []},
    )
    state.derived = DerivedMetrics(
        living_colonists=3,
        bed_capacity=3,
        food_days=8.0,
        food_band=FoodBand.STABLE,
        power_margin=power_margin,
        lethal_needs_pawns=lethal_needs,
        colony_phase="early",
        unfinished_critical_construction=0,
    )
    return state


def temperate_map() -> LocalMapDossier:
    clear_topology_cache()
    return analyze_topology(temperate_choke_terrain(), colony_origin=(2, 3), map_id=0)


def temperate_calendar() -> StrategicCalendar:
    return StrategicCalendar(
        observation_tick=1000,
        deadlines=[
            UpcomingDeadline(
                deadline_id="winter_prep",
                kind=DeadlineKind.WINTER,
                label="Winter in ~20 days",
                horizon=HorizonBand.NEAR_TERM,
                severity=SeverityBand.HIGH,
                days_estimate=20.0,
                days_estimate_provenance=FieldProvenance.DERIVED,
                evidence=["M001 winter horizon"],
                needle_near_term=True,
            )
        ],
        notes=["synthetic winter horizon"],
    )


def temperate_economy() -> EconomyDossier:
    return EconomyDossier(
        observation_tick=1000,
        food=FoodSystemSlice(
            food_days=ProvenancedFloat(value=8.0, provenance=FieldProvenance.OBSERVED),
            food_band=FoodBand.STABLE,
            food_band_provenance=FieldProvenance.OBSERVED,
        ),
    )


def build_temperate_bundle(
    *,
    pawns: list[PawnDossier] | None = None,
    power_margin: float | None = 5.0,
    lethal_needs: int = 0,
    ideology: IdeologyDossier | None = None,
    biotech_disabled: bool = False,
) -> tuple[IntelligenceBundle, HumanCapitalDossier, LocalMapDossier, ColonyState]:
    """Full Raw→… stack inputs for M001 / Phase 36."""
    dossiers = pawns if pawns is not None else temperate_startup_pawns()
    batch = PawnDossierBatch(observation_tick=1000, dossiers=dossiers)
    hc = analyze_human_capital(batch)
    local = temperate_map()
    resources = temperate_resources()
    world = temperate_world()
    state = temperate_colony_state(power_margin=power_margin, lethal_needs=lethal_needs)
    defense = analyze_defense(state, local_map=local)
    dlc: DlcSurfaces | None = DlcSurfaces(
        ideology=ideology or IdeologyDossier(availability=AvailabilityStatus.NOT_EXPOSED),
        observation_tick=1000,
    )
    if biotech_disabled:
        dlc = dlc.model_copy(
            update={
                "biotech": dlc.biotech.model_copy(
                    update={
                        "dlc_installed": False,
                        "availability": AvailabilityStatus.NOT_EXPOSED,
                    }
                )
            }
        )
    bundle = IntelligenceBundle(
        observation_tick=1000,
        world=world,
        local_map=local,
        resources=resources,
        human_capital=hc,
        economy=temperate_economy(),
        defense=defense,
        calendar=temperate_calendar(),
        dlc=dlc,
    )
    return bundle, hc, local, state


def ideology_food_meat() -> IdeologyDossier:
    return IdeologyDossier(
        dlc_installed=True,
        availability=AvailabilityStatus.PARTIAL,
        constraints=[
            IdeologyConstraint(
                constraint_id="meat_only",
                category="food",
                description="Must eat meat",
                provenance=FieldProvenance.OBSERVED,
            )
        ],
        notes=["synthetic observed food precept for M501"],
        provenance=ProvenanceMap(fields={"constraints": FieldProvenance.OBSERVED}),
    )


def high_value_quest() -> QuestDossier:
    return QuestDossier(
        quest_id="q_trade_rich",
        title="High-value trade caravan",
        rewards_observed=["silver:800", "components:5"],
        requirements_observed=["escort"],
        compact_label="rich trade",
    )


def food_demand_quest() -> QuestDossier:
    return QuestDossier(
        quest_id="q_feed_refugees",
        title="Feed refugees",
        rewards_observed=["goodwill"],
        requirements_observed=["food:50 meals"],
        compact_label="feed refugees",
    )


def caravan_winter_quest() -> QuestDossier:
    return QuestDossier(
        quest_id="q_winter_delivery",
        title="Winter delivery",
        rewards_observed=["silver:200"],
        requirements_observed=["caravan travel in extreme winter"],
        travel_notes="caravan across winter map",
        compact_label="winter caravan",
    )
