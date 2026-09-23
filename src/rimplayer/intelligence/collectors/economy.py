"""Read-only economy collectors (G001–G019, G101–G109).

Ingests already-observed ColonyState only. Never calls RIMAPI or ActionExecutor.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.common import (
    BottleneckKind,
    FieldProvenance,
    ProvenancedFloat,
    ProvenancedInt,
    ProvenancedStr,
    ReserveBand,
    SeverityBand,
    WealthDefensePosture,
)
from rimplayer.intelligence.models.economy import (
    Bottleneck,
    EconomyDossier,
    FoodSystemSlice,
    LogisticsSlice,
    MedicalSystemSlice,
    PowerSystemSlice,
    ProductionBillRow,
    ProductionChainState,
    ProductionSystemSlice,
    ResourceReserveLine,
    StorageSlice,
    WealthDefenseBalance,
    WealthDossier,
)
from rimplayer.models import FoodBand
from rimplayer.power import (
    current_power_from_payload,
    margin_from_power_payload,
    produce_building_ids,
)
from rimplayer.state import ColonyState

# Stable anti-spam keys (G019) — same pressure → same bottleneck_id across ticks.
_BN_FOOD = "bn.food.buffer"
_BN_MED = "bn.medical.stores"
_BN_POWER = "bn.power.margin"
_BN_HOUSING = "bn.infra.beds"
_BN_COOK_LABOR = "bn.labor.cook"
_BN_RESEARCH = "bn.research.idle"

# Recipe family tokens observed on live bills — group only when recipe_def_name matches.
_CHAIN_FAMILIES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("cook_meals", "Cook meals", ("cookmeal", "makemeal", "preparemeal", "nutrientpaste")),
    ("butcher", "Butcher", ("butcher",)),
    ("smelt", "Smelt", ("smelt",)),
    ("craft_apparel", "Craft apparel", ("makeapparel", "make_parka", "makepants", "makeshirt")),
    ("craft_weapon", "Craft weapon", ("makeweapon", "makegun", "makebow")),
    ("machining", "Machining", ("makecomponent", "fabricate", "assemble")),
)


def _pf(
    value: float | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedFloat:
    return ProvenancedFloat(value=value, provenance=provenance, source_path=source_path)


def _pi(
    value: int | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedInt:
    return ProvenancedInt(value=value, provenance=provenance, source_path=source_path)


def _as_float(raw: object) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def _as_int(raw: object) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str) and raw.lstrip("-").isdigit():
        return int(raw)
    return None


def _food_alert_pressure(state: ColonyState) -> bool:
    for alert in state.alerts or []:
        if not isinstance(alert, dict):
            continue
        label = str(alert.get("label") or "").lower()
        if "food" in label or "meal" in label or "hunger" in label or "starv" in label:
            return True
    return False


def _food_reserve_band(band: FoodBand | None) -> ReserveBand:
    if band is None:
        return ReserveBand.UNKNOWN
    mapping = {
        FoodBand.CRITICAL: ReserveBand.CRITICAL,
        FoodBand.LOW: ReserveBand.SCARCE,
        FoodBand.BUILD_BUFFER: ReserveBand.ADEQUATE,
        FoodBand.STABLE: ReserveBand.ABUNDANT,
    }
    return mapping.get(band, ReserveBand.UNKNOWN)


def _medicine_reserve_band(medicine: float | None, living: int) -> ReserveBand:
    """Relative heuristic vs living colonists — not a universal threshold claim."""
    if medicine is None:
        return ReserveBand.UNKNOWN
    if living <= 0:
        return ReserveBand.UNKNOWN
    per = medicine / max(living, 1)
    if medicine <= 0:
        return ReserveBand.CRITICAL
    if per < 1.0:
        return ReserveBand.SCARCE
    if per < 3.0:
        return ReserveBand.ADEQUATE
    return ReserveBand.ABUNDANT


def _resource_amount(resources: dict[str, Any], *keys: str) -> tuple[float | None, str | None]:
    bags: list[tuple[dict[str, Any], str]] = [(resources, "resources")]
    critical = resources.get("critical_resources")
    if isinstance(critical, dict):
        bags.append((critical, "resources.critical_resources"))
    for bag, prefix in bags:
        for key in keys:
            if key not in bag:
                continue
            value = _as_float(bag.get(key))
            if value is not None:
                return value, f"{prefix}.{key}"
    return None, None


def _consumption_from_power(power: dict[str, Any]) -> float | None:
    for key in ("total_consumption", "needed", "consumption", "demand"):
        value = _as_float(power.get(key))
        if value is not None:
            return value
    return None


def _consume_building_count(power: dict[str, Any]) -> int | None:
    rows = power.get("consume_power_buildings")
    if isinstance(rows, list):
        return len(rows)
    direct = _as_int(power.get("consume_power_buildings"))
    return direct


def _collect_wealth(state: ColonyState) -> ProvenancedFloat:
    game = state.raw_fast.get("/api/v1/game/state")
    if isinstance(game, dict) and "colony_wealth" in game:
        value = _as_float(game.get("colony_wealth"))
        if value is not None:
            return _pf(value, FieldProvenance.OBSERVED, "game/state.colony_wealth")
    if isinstance(state.resources, dict) and "wealth" in state.resources:
        value = _as_float(state.resources.get("wealth"))
        if value is not None:
            return _pf(value, FieldProvenance.OBSERVED, "resources.wealth")
    return _pf(None, FieldProvenance.UNKNOWN, "colony_wealth not on ColonyState fields")


def _collect_silver(state: ColonyState) -> ProvenancedFloat:
    value, path = _resource_amount(state.resources if isinstance(state.resources, dict) else {}, "silver")
    if value is not None and path is not None:
        return _pf(value, FieldProvenance.OBSERVED, path)
    return _pf(None, FieldProvenance.UNKNOWN, "resources.silver")


def _chain_family(recipe: str) -> tuple[str, str] | None:
    token = recipe.lower().replace(" ", "").replace("_", "")
    for chain_id, label, needles in _CHAIN_FAMILIES:
        if any(n in token for n in needles):
            return chain_id, label
    return None


def _build_production(state: ColonyState) -> ProductionSystemSlice:
    tables_raw = state.raw_strategic.get("/api/v1/map/work-tables")
    table_count: int | None = None
    table_prov = FieldProvenance.UNKNOWN
    table_path = "/api/v1/map/work-tables"
    if isinstance(tables_raw, list):
        table_count = sum(1 for row in tables_raw if isinstance(row, dict))
        table_prov = FieldProvenance.OBSERVED
    elif state.bills:
        # Bills imply tables were polled; count unique building_ids.
        ids = {
            int(b["building_id"])
            for b in state.bills
            if isinstance(b, dict) and b.get("building_id") is not None
        }
        table_count = len(ids) if ids else None
        table_prov = FieldProvenance.DERIVED if table_count is not None else FieldProvenance.UNKNOWN
        table_path = "bills[].building_id (derived)"

    bill_rows: list[ProductionBillRow] = []
    for bill in state.bills or []:
        if not isinstance(bill, dict):
            continue
        building_id = _as_int(bill.get("building_id"))
        recipe = bill.get("recipe_def_name") or bill.get("recipeDefName") or bill.get("recipe")
        recipe_s = str(recipe) if isinstance(recipe, str) and recipe.strip() else None
        suspended = bill.get("suspended")
        if suspended is None:
            suspended = bill.get("paused")
        suspended_b = bool(suspended) if suspended is not None else None
        bill_rows.append(
            ProductionBillRow(
                building_id=building_id,
                recipe_def_name=recipe_s,
                suspended=suspended_b,
            )
        )

    bill_count = len(bill_rows)
    bill_prov = FieldProvenance.OBSERVED if state.bills is not None else FieldProvenance.UNKNOWN

    chains_map: dict[str, ProductionChainState] = {}
    unknown_recipes: list[str] = []
    for row in bill_rows:
        if not row.recipe_def_name:
            continue
        family = _chain_family(row.recipe_def_name)
        if family is None:
            unknown_recipes.append(row.recipe_def_name)
            chain_id = f"recipe.{row.recipe_def_name}"
            label = row.recipe_def_name
        else:
            chain_id, label = family
        chain = chains_map.get(chain_id)
        if chain is None:
            chain = ProductionChainState(
                chain_id=chain_id,
                label=label,
                provenance=FieldProvenance.DERIVED,
                work_table_count=0,
                status="UNKNOWN",
            )
            chains_map[chain_id] = chain
        if row.recipe_def_name not in chain.recipe_def_names:
            chain.recipe_def_names.append(row.recipe_def_name)
        if row.suspended is True:
            chain.suspended_bill_count += 1
        else:
            chain.active_bill_count += 1
        if row.building_id is not None:
            # approximate distinct tables later
            pass

    for chain in chains_map.values():
        total = chain.active_bill_count + chain.suspended_bill_count
        if total == 0:
            chain.status = "NO_BILLS"
        elif chain.active_bill_count > 0:
            chain.status = "ACTIVE"
        elif chain.suspended_bill_count > 0:
            chain.status = "IDLE"
        else:
            chain.status = "UNKNOWN"
        # Unique buildings for this chain from bill rows
        bids = {
            row.building_id
            for row in bill_rows
            if row.building_id is not None
            and row.recipe_def_name in chain.recipe_def_names
        }
        chain.work_table_count = len(bids)

    notes: list[str] = []
    if table_count is None and not bill_rows:
        notes.append("work-tables/bills not present on snapshot — production UNKNOWN.")
    if unknown_recipes:
        notes.append(
            f"Ungrouped recipe_def_names kept as per-recipe chains: {sorted(set(unknown_recipes))[:8]}"
        )

    return ProductionSystemSlice(
        work_table_count=_pi(table_count, table_prov, table_path),
        bill_count=_pi(bill_count if bill_prov == FieldProvenance.OBSERVED else None, bill_prov, "state.bills"),
        bills=bill_rows,
        chains=sorted(chains_map.values(), key=lambda c: c.chain_id),
        notes=notes,
    )


def _build_storage(state: ColonyState) -> StorageSlice:
    stored = None
    if isinstance(state.resources, dict):
        stored = state.resources.get("stored")
    stockpile = 0
    for zone in state.zones or []:
        if not isinstance(zone, dict):
            continue
        label = str(zone.get("label") or zone.get("name") or "").lower()
        ztype = str(zone.get("zone_type") or zone.get("type") or zone.get("def") or "").lower()
        if "stockpile" in label or "stockpile" in ztype or zone.get("is_stockpile") is True:
            stockpile += 1
    notes = [
        "resources/storages/summary not polled by Observer — capacity UNKNOWN (matrix #88).",
    ]
    return StorageSlice(
        stored_present=stored is not None,
        stored_provenance=FieldProvenance.OBSERVED if stored is not None else FieldProvenance.UNKNOWN,
        stockpile_zone_count=_pi(
            stockpile if state.zones else None,
            FieldProvenance.DERIVED if state.zones else FieldProvenance.UNKNOWN,
            "zones[stockpile]",
        ),
        capacity_summary=ProvenancedStr(
            value=None,
            provenance=FieldProvenance.UNKNOWN,
            source_path="GET /api/v1/resources/storages/summary (not polled)",
        ),
        notes=notes,
    )


def _build_bottlenecks(
    state: ColonyState,
    *,
    food: FoodSystemSlice,
    medical: MedicalSystemSlice,
    power: PowerSystemSlice,
    tick: int,
) -> list[Bottleneck]:
    out: list[Bottleneck] = []
    band = food.food_band
    if band in {FoodBand.CRITICAL, FoodBand.LOW} or food.food_alert_pressure:
        sev = SeverityBand.CRITICAL if band == FoodBand.CRITICAL else SeverityBand.HIGH
        if food.starving_colonists.value and food.starving_colonists.value > 0:
            sev = SeverityBand.CRITICAL
        out.append(
            Bottleneck(
                bottleneck_id=_BN_FOOD,
                kind=BottleneckKind.RESOURCE,
                severity=sev,
                title="Food buffer thin",
                evidence=[
                    f"food_band={band.value if band else 'UNKNOWN'}",
                    f"food_days={food.food_days.value}",
                    f"alert_pressure={food.food_alert_pressure}",
                ],
                affected_systems=["food", "production"],
                observation_tick=tick,
                anti_spam_key=_BN_FOOD,
            )
        )
        if (state.derived.cook_candidates or 0) == 0 and band in {
            FoodBand.CRITICAL,
            FoodBand.LOW,
        }:
            out.append(
                Bottleneck(
                    bottleneck_id=_BN_COOK_LABOR,
                    kind=BottleneckKind.LABOR,
                    severity=SeverityBand.HIGH,
                    title="No cook candidate under food pressure",
                    evidence=["cook_candidates=0", f"food_band={band.value}"],
                    affected_systems=["food", "labor", "production"],
                    observation_tick=tick,
                    anti_spam_key=_BN_COOK_LABOR,
                )
            )

    if medical.reserve_band in {ReserveBand.CRITICAL, ReserveBand.SCARCE}:
        out.append(
            Bottleneck(
                bottleneck_id=_BN_MED,
                kind=BottleneckKind.RESOURCE,
                severity=(
                    SeverityBand.CRITICAL
                    if medical.reserve_band == ReserveBand.CRITICAL
                    else SeverityBand.MEDIUM
                ),
                title="Medicine stores scarce",
                evidence=[
                    f"medicine={medical.medicine.value}",
                    f"reserve_band={medical.reserve_band.value}",
                ],
                affected_systems=["medical"],
                observation_tick=tick,
                anti_spam_key=_BN_MED,
            )
        )

    margin = power.margin.value
    if margin is not None and margin < 0:
        out.append(
            Bottleneck(
                bottleneck_id=_BN_POWER,
                kind=BottleneckKind.POWER,
                severity=SeverityBand.HIGH if margin < -100 else SeverityBand.MEDIUM,
                title="Power margin negative",
                evidence=[f"power_margin={margin}"],
                affected_systems=["power"],
                observation_tick=tick,
                anti_spam_key=_BN_POWER,
            )
        )

    beds = state.derived.bed_capacity
    living = state.derived.living_colonists
    if living > 0 and beds < living:
        out.append(
            Bottleneck(
                bottleneck_id=_BN_HOUSING,
                kind=BottleneckKind.INFRASTRUCTURE,
                severity=SeverityBand.MEDIUM,
                title="Beds below living colonists",
                evidence=[f"beds={beds}", f"living={living}"],
                affected_systems=["housing"],
                observation_tick=tick,
                anti_spam_key=_BN_HOUSING,
            )
        )

    research = state.research if isinstance(state.research, dict) else {}
    current = research.get("current") or research.get("project")
    progress = research.get("progress")
    has_project = False
    if isinstance(current, str) and current.strip():
        has_project = True
    elif isinstance(current, dict) and any(current.get(k) for k in ("name", "def_name", "label")):
        has_project = True
    elif isinstance(progress, dict) and any(progress.get(k) for k in ("name", "def_name", "project")):
        has_project = True
    if isinstance(research, dict) and research and not has_project and state.day >= 1:
        out.append(
            Bottleneck(
                bottleneck_id=_BN_RESEARCH,
                kind=BottleneckKind.RESEARCH,
                severity=SeverityBand.LOW,
                title="No active research project",
                evidence=["research.current missing/empty on snapshot"],
                affected_systems=["research"],
                observation_tick=tick,
                anti_spam_key=_BN_RESEARCH,
            )
        )

    # Deterministic order for planners / anti-spam consumers.
    out.sort(key=lambda b: b.bottleneck_id)
    return out


def _wealth_defense(state: ColonyState, wealth: ProvenancedFloat) -> WealthDefenseBalance:
    combat = state.derived.combat_capable_colonists
    living = state.derived.living_colonists
    combat_p = _pi(combat, FieldProvenance.DERIVED, "derived.combat_capable_colonists")
    living_p = _pi(living, FieldProvenance.DERIVED, "derived.living_colonists")
    evidence: list[str] = []
    posture = WealthDefensePosture.UNKNOWN
    if wealth.value is None or living <= 0:
        return WealthDefenseBalance(
            posture=WealthDefensePosture.UNKNOWN,
            wealth=wealth,
            combat_capable=combat_p,
            living_colonists=living_p,
            evidence=["insufficient wealth or population evidence"],
        )
    evidence.append(f"wealth={wealth.value}")
    evidence.append(f"combat_capable={combat}")
    evidence.append(f"living={living}")
    # Qualitative only: fraction of living that are combat-capable, not raid points.
    ratio = combat / max(living, 1)
    if ratio < 0.34 and wealth.value >= 10_000:
        posture = WealthDefensePosture.WEALTH_AHEAD
        evidence.append("low combat fraction with non-trivial observed wealth")
    elif ratio >= 0.66:
        posture = WealthDefensePosture.BALANCED
        evidence.append("majority combat-capable among living")
    elif ratio < 0.5:
        posture = WealthDefensePosture.DEFENSE_THIN
        evidence.append("under half of living combat-capable")
    else:
        posture = WealthDefensePosture.BALANCED
    return WealthDefenseBalance(
        posture=posture,
        wealth=wealth,
        combat_capable=combat_p,
        living_colonists=living_p,
        evidence=evidence,
    )


def _build_reserves(
    state: ColonyState,
    food: FoodSystemSlice,
    medical: MedicalSystemSlice,
) -> list[ResourceReserveLine]:
    resources = state.resources if isinstance(state.resources, dict) else {}
    lines: list[ResourceReserveLine] = [
        ResourceReserveLine(
            name="food",
            amount=food.edible_nutrition,
            reserve_band=food.reserve_band,
            notes=["mapped from derived food_band / food_days"],
        ),
        ResourceReserveLine(
            name="medicine",
            amount=medical.medicine,
            reserve_band=medical.reserve_band,
            notes=["relative heuristic vs living_colonists; not universal"],
        ),
    ]
    for name, keys in (
        ("steel", ("steel",)),
        ("wood", ("wood", "wood_count")),
        ("components", ("components", "component")),
        ("silver", ("silver",)),
    ):
        value, path = _resource_amount(resources, *keys)
        if value is None:
            lines.append(
                ResourceReserveLine(
                    name=name,
                    amount=_pf(None, FieldProvenance.UNKNOWN, path or f"resources.{name}"),
                    reserve_band=ReserveBand.UNKNOWN,
                )
            )
        else:
            lines.append(
                ResourceReserveLine(
                    name=name,
                    amount=_pf(value, FieldProvenance.OBSERVED, path),
                    reserve_band=ReserveBand.UNKNOWN,
                    notes=["amount observed; reserve band left UNKNOWN (no universal thresholds)"],
                )
            )
    return lines


def collect_economy(
    state: ColonyState,
    *,
    previous_wealth: float | None = None,
) -> EconomyDossier:
    """Build EconomyDossier from an already-observed ColonyState snapshot."""
    tick = int(state.game_tick or 0)
    degraded: list[str] = []
    derived = state.derived

    food_band = derived.food_band
    food = FoodSystemSlice(
        food_days=_pf(float(derived.food_days), FieldProvenance.DERIVED, "derived.food_days"),
        edible_nutrition=_pf(
            float(derived.edible_nutrition), FieldProvenance.DERIVED, "derived.edible_nutrition"
        ),
        food_band=food_band,
        food_band_provenance=FieldProvenance.DERIVED,
        accessible_food_stacks=_pi(
            int(derived.accessible_food_stacks),
            FieldProvenance.DERIVED,
            "derived.accessible_food_stacks",
        ),
        forbidden_food_stacks=_pi(
            int(derived.forbidden_food_stacks),
            FieldProvenance.DERIVED,
            "derived.forbidden_food_stacks",
        ),
        starving_colonists=_pi(
            int(derived.starving_colonists),
            FieldProvenance.DERIVED,
            "derived.starving_colonists",
        ),
        crop_food_projection=_pf(
            float(derived.crop_food_projection),
            FieldProvenance.DERIVED,
            "derived.crop_food_projection",
        ),
        reserve_band=_food_reserve_band(food_band),
        food_alert_pressure=_food_alert_pressure(state),
        notes=["FoodBand thresholds from state.food_band (existing controller heuristic)."],
    )

    living = int(derived.living_colonists)
    med_amount = float(derived.medicine)
    medical = MedicalSystemSlice(
        medicine=_pf(med_amount, FieldProvenance.DERIVED, "derived.medicine"),
        bleeding_count=_pi(int(derived.bleeding_count), FieldProvenance.DERIVED, "derived.bleeding_count"),
        doctor_candidates=_pi(
            int(derived.doctor_candidates), FieldProvenance.DERIVED, "derived.doctor_candidates"
        ),
        reserve_band=_medicine_reserve_band(med_amount, living),
        notes=["Medicine reserve_band is relative to living_colonists."],
    )

    power_payload = state.power if isinstance(state.power, dict) else {}
    margin = margin_from_power_payload(power_payload)
    generation = current_power_from_payload(power_payload)
    consumption = _consumption_from_power(power_payload)
    if not power_payload:
        degraded.append("POWER_PAYLOAD_ABSENT")
    # Prefer derived.power_margin when compute_derived already ran.
    if derived.power_margin is not None:
        margin = derived.power_margin
        margin_prov = FieldProvenance.DERIVED
        margin_path = "derived.power_margin"
    elif margin is not None:
        margin_prov = FieldProvenance.OBSERVED
        margin_path = "power/info margin keys"
    else:
        margin_prov = FieldProvenance.UNKNOWN
        margin_path = "power/info"
    produce_ids = produce_building_ids(power_payload)
    power = PowerSystemSlice(
        margin=_pf(margin, margin_prov, margin_path),
        generation=_pf(
            generation,
            FieldProvenance.OBSERVED if generation is not None else FieldProvenance.UNKNOWN,
            "power.current_power",
        ),
        consumption=_pf(
            consumption,
            FieldProvenance.OBSERVED if consumption is not None else FieldProvenance.UNKNOWN,
            "power.total_consumption",
        ),
        produce_building_count=_pi(
            len(produce_ids) if power_payload else None,
            FieldProvenance.OBSERVED if power_payload else FieldProvenance.UNKNOWN,
            "power.produce_power_buildings",
        ),
        consume_building_count=_pi(
            _consume_building_count(power_payload) if power_payload else None,
            FieldProvenance.OBSERVED if power_payload else FieldProvenance.UNKNOWN,
            "power.consume_power_buildings",
        ),
    )

    production = _build_production(state)
    storage = _build_storage(state)
    logistics = LogisticsSlice()  # DEFERRED per matrix

    wealth = _collect_wealth(state)
    if wealth.value is None:
        degraded.append("WEALTH_UNKNOWN")
    prev_pf = (
        _pf(previous_wealth, FieldProvenance.OBSERVED, "caller previous_wealth")
        if previous_wealth is not None
        else _pf(None, FieldProvenance.UNKNOWN, "requires WAVE 2 snapshot history")
    )
    delta_pf: ProvenancedFloat
    if wealth.value is not None and previous_wealth is not None:
        delta_pf = _pf(
            wealth.value - previous_wealth,
            FieldProvenance.DERIVED,
            "current_wealth - previous_wealth",
        )
    else:
        delta_pf = _pf(None, FieldProvenance.UNKNOWN, "requires WAVE 2 snapshot history")

    wealth_dossier = WealthDossier(
        current=wealth,
        previous=prev_pf,
        delta=delta_pf,
        category_breakdown=None,
        category_breakdown_provenance=FieldProvenance.UNKNOWN,
        allocation_band=ReserveBand.UNKNOWN,
        notes=[
            "Category breakdown UNKNOWN until live probe confirms exposed fields (matrix #124).",
            "Wealth growth delta UNKNOWN without persisted snapshots (matrix #123).",
        ],
    )

    bottlenecks = _build_bottlenecks(
        state, food=food, medical=medical, power=power, tick=tick
    )
    reserves = _build_reserves(state, food, medical)
    wealth_defense = _wealth_defense(state, wealth)

    return EconomyDossier(
        observation_tick=tick,
        food=food,
        medical=medical,
        power=power,
        production=production,
        storage=storage,
        logistics=logistics,
        reserves=reserves,
        bottlenecks=bottlenecks,
        wealth=wealth_dossier,
        wealth_defense=wealth_defense,
        silver=_collect_silver(state),
        degraded=degraded,
        notes=[
            "Read-only collector; no RIMAPI writes.",
            "Bottleneck IDs are stable for food anti-spam (G019).",
        ],
    )


def collect_colony_economy_bundle(
    state: ColonyState,
    *,
    previous_wealth: float | None = None,
) -> tuple[Any, EconomyDossier]:
    """COLONY_SYSTEMS + ECONOMY pair from one snapshot (Agent G entrypoint)."""
    from rimplayer.intelligence.collectors.colony_systems import collect_colony_systems

    return (
        collect_colony_systems(state),
        collect_economy(state, previous_wealth=previous_wealth),
    )
