"""Wildlife / ecology collector (COLONY-INTELLIGENCE-01 Agent D).

Reads Observer-cached ``/api/v1/map/animals`` and ``/api/v1/map/creatures/summary``
from ``ColonyState`` only. Never calls RIMAPI, never designates, never imports
ActionExecutor.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.kb.animal_entities import (
    AnimalEntityIndex,
    AnimalEntityRecord,
    default_animal_entity_index,
)
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.wildlife import (
    AnimalEconomyDossier,
    AnimalEconomyEntry,
    AnimalKbFact,
    HuntClass,
    LivestockClass,
    OpportunityKind,
    PredatorProximityRisk,
    PredatorRiskBand,
    TamingClass,
    WildlifeAnimalRecord,
    WildlifeDossier,
    WildlifeOpportunity,
)
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState

_ANIMALS_ROUTE = "/api/v1/map/animals"
_CREATURES_ROUTE = "/api/v1/map/creatures/summary"

_PACK_FUNCTIONS = frozenset({"pack_caravan", "pack", "ride_speed"})
_PRODUCTION_FUNCTIONS = frozenset({"eggs", "milk", "wool", "meat", "chemfuel", "horn"})
_COMBAT_FUNCTIONS = frozenset({"attack_trainable"})
_DANGER_FUNCTIONS = frozenset({"explosive_corpse_risk"})


def animal_rows(payload: object) -> list[dict[str, Any]]:
    """Normalize animals list from live list-or-wrap payloads."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        rows = payload.get("animals") or payload.get("items") or []
        if isinstance(rows, list):
            return [item for item in rows if isinstance(item, dict)]
    return []


def animal_cell(pawn: dict[str, Any]) -> tuple[int, int] | None:
    """Map (x, z) from live position DTOs (animals may use y as north-south).

    Live ``/map/animals`` rows use ``{x, y:map, z:0}``; colonists use ``{x, y:0, z}``.
    Prefer the non-altitude axis. Duplicated here so intelligence does not import
    ``production`` (intent emitter).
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


def _optional_bool(row: dict[str, Any], *keys: str) -> bool | None:
    for key in keys:
        if key not in row:
            continue
        value = row.get(key)
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "yes", "1"}:
                return True
            if lowered in {"false", "no", "0"}:
                return False
        return None
    return None


def _optional_float(row: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        if key not in row:
            continue
        value = row.get(key)
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    return None


def _optional_str(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        if key not in row:
            continue
        value = row.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None
    return None


def _optional_int_id(row: dict[str, Any]) -> int | None:
    raw = row.get("id")
    if raw is None:
        raw = row.get("pawn_id")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def species_of(row: dict[str, Any]) -> str | None:
    return _optional_str(row, "kind", "def_name", "def", "label", "name")


def is_player_owned(faction: str | None) -> bool | None:
    if faction is None:
        return None
    text = faction.strip().lower()
    if text in {"", "null", "none"}:
        return False
    return "player" in text


def _colonist_centroid(state: ColonyState) -> tuple[int, int] | None:
    cells: list[tuple[int, int]] = []
    for pawn in state.living():
        cell = animal_cell(pawn)
        if cell is not None:
            cells.append(cell)
    if not cells:
        return None
    return (
        sum(cell[0] for cell in cells) // len(cells),
        sum(cell[1] for cell in cells) // len(cells),
    )


def _manhattan(a: tuple[int, int], b: tuple[int, int]) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _kb_fact(record: AnimalEntityRecord | None) -> AnimalKbFact | None:
    if record is None:
        return None
    return AnimalKbFact(
        entity_id=record.entity_id,
        canonical_name=record.canonical_name,
        category=record.category,
        functions=list(record.functions),
        provenance=FieldProvenance.KB,
    )


def classify_hunt(
    *,
    species: str | None,
    manhunter: bool | None,
    predator: bool | None,
    hostile: bool | None,
    dangerous_flag: bool | None,
    owned: bool | None,
    kb: AnimalEntityRecord | None,
) -> tuple[HuntClass, FieldProvenance, list[str]]:
    """SAFE / CAUTION / DANGEROUS / UNKNOWN — never invent danger ratings."""
    reasons: list[str] = []
    if owned is True:
        return HuntClass.UNKNOWN, FieldProvenance.DERIVED, ["owned_not_hunt_target"]
    observed_danger = any(flag is True for flag in (manhunter, predator, hostile, dangerous_flag))
    if observed_danger:
        if manhunter is True:
            reasons.append("manhunter")
        if predator is True:
            reasons.append("predator")
        if hostile is True:
            reasons.append("hostile")
        if dangerous_flag is True:
            reasons.append("dangerous_flag")
        return HuntClass.DANGEROUS, FieldProvenance.OBSERVED, reasons
    kind = (species or "").casefold()
    if "boom" in kind:
        return HuntClass.DANGEROUS, FieldProvenance.DERIVED, ["species_token_boom"]
    if kb is not None:
        funcs = set(kb.functions)
        if funcs & _DANGER_FUNCTIONS:
            return HuntClass.DANGEROUS, FieldProvenance.KB, ["kb_explosive_corpse_risk"]
        if kb.category == "combat" or (funcs & _COMBAT_FUNCTIONS):
            return HuntClass.CAUTION, FieldProvenance.KB, ["kb_combat_category"]
        if kb.category in {"livestock", "pack", "wildlife"}:
            # No observed danger flags; KB category is herbivore/utility — SAFE FACT path.
            return HuntClass.SAFE, FieldProvenance.KB, [f"kb_category_{kb.category}"]
        # KB hit without usable safety category → still unknown.
        return HuntClass.UNKNOWN, FieldProvenance.KB, ["kb_no_hunt_safety"]
    # No danger flags and no KB: do not claim SAFE.
    return HuntClass.UNKNOWN, FieldProvenance.UNKNOWN, ["no_kb_no_danger_flags"]


def classify_taming(
    *,
    owned: bool | None,
    hunt_class: HuntClass,
    kb: AnimalEntityRecord | None,
) -> TamingClass:
    if owned is True:
        return TamingClass.NOT_CANDIDATE
    if hunt_class == HuntClass.DANGEROUS:
        return TamingClass.NOT_CANDIDATE
    if kb is None:
        return TamingClass.UNKNOWN
    # Corpus has no taming-chance numbers — category/functions only.
    if kb.category in {"livestock", "pack"} or set(kb.functions) & (
        _PACK_FUNCTIONS | _PRODUCTION_FUNCTIONS | _COMBAT_FUNCTIONS
    ):
        return TamingClass.CANDIDATE
    if kb.category == "wildlife":
        return TamingClass.UNKNOWN
    if kb.category == "combat":
        return TamingClass.CANDIDATE
    return TamingClass.UNKNOWN


def classify_livestock(*, owned: bool | None, kb: AnimalEntityRecord | None) -> LivestockClass:
    if kb is None:
        return LivestockClass.UNKNOWN
    if kb.category == "livestock" or set(kb.functions) & _PRODUCTION_FUNCTIONS:
        return LivestockClass.OPPORTUNITY
    if kb.category in {"pack", "combat", "wildlife"} and not (set(kb.functions) & _PRODUCTION_FUNCTIONS):
        return LivestockClass.NOT_OPPORTUNITY
    return LivestockClass.UNKNOWN


def _opportunity_for(
    record: WildlifeAnimalRecord,
) -> WildlifeOpportunity | None:
    animal_id = record.animal_id
    species = record.species
    if record.owned_by_player is True:
        return WildlifeOpportunity(
            animal_id=animal_id,
            species=species,
            kind=OpportunityKind.MONITOR,
            hunt_class=record.hunt_class,
            reasons=["owned_animal"],
            knowledge_layer="STRATEGY",
            provenance=FieldProvenance.DERIVED,
        )
    if record.hunt_class == HuntClass.DANGEROUS:
        return WildlifeOpportunity(
            animal_id=animal_id,
            species=species,
            kind=OpportunityKind.AVOID,
            hunt_class=record.hunt_class,
            reasons=["dangerous_hunt_excluded"],
            knowledge_layer="STRATEGY",
            provenance=record.hunt_class_provenance,
        )
    if record.taming_class == TamingClass.CANDIDATE and record.hunt_class in {
        HuntClass.SAFE,
        HuntClass.CAUTION,
        HuntClass.UNKNOWN,
    }:
        # Prefer tame when KB marks pack/livestock utility; hunt remains alternate.
        kb_cat = record.kb_fact.category if record.kb_fact else None
        if kb_cat in {"livestock", "pack"} or (
            record.kb_fact and set(record.kb_fact.functions) & _PACK_FUNCTIONS
        ):
            return WildlifeOpportunity(
                animal_id=animal_id,
                species=species,
                kind=OpportunityKind.TAME,
                hunt_class=record.hunt_class,
                reasons=["kb_tame_utility"],
                knowledge_layer="STRATEGY",
                provenance=FieldProvenance.KB,
            )
    if record.hunt_class == HuntClass.SAFE:
        return WildlifeOpportunity(
            animal_id=animal_id,
            species=species,
            kind=OpportunityKind.HUNT,
            hunt_class=record.hunt_class,
            reasons=["safe_hunt_candidate"],
            knowledge_layer="STRATEGY",
            provenance=record.hunt_class_provenance,
        )
    if record.hunt_class == HuntClass.CAUTION:
        return WildlifeOpportunity(
            animal_id=animal_id,
            species=species,
            kind=OpportunityKind.MONITOR,
            hunt_class=record.hunt_class,
            reasons=["caution_hunt"],
            knowledge_layer="STRATEGY",
            provenance=record.hunt_class_provenance,
        )
    return WildlifeOpportunity(
        animal_id=animal_id,
        species=species,
        kind=OpportunityKind.MONITOR,
        hunt_class=record.hunt_class,
        reasons=["unknown_or_unclassified"],
        knowledge_layer="STRATEGY",
        provenance=FieldProvenance.UNKNOWN,
    )


def _creatures_counts(payload: object) -> tuple[int | None, int | None]:
    if not isinstance(payload, dict):
        return None, None
    enemies: int | None
    insectoids: int | None
    try:
        enemies = int(payload["enemies_count"]) if "enemies_count" in payload else None
    except (TypeError, ValueError):
        enemies = None
    try:
        insectoids = int(payload["insectoids_count"]) if "insectoids_count" in payload else None
    except (TypeError, ValueError):
        insectoids = None
    return enemies, insectoids


def _predator_risk(
    animals: list[WildlifeAnimalRecord],
    *,
    creatures_payload: object,
    home: tuple[int, int] | None,
) -> PredatorProximityRisk:
    notes: list[str] = []
    threats = [
        row
        for row in animals
        if row.manhunter is True or row.predator is True or row.hunt_class == HuntClass.DANGEROUS
    ]
    # Narrow to explicit predator/manhunter for proximity; boom/hostile still count as PRESENT.
    pred_rows = [row for row in animals if row.manhunter is True or row.predator is True]
    enemies, insectoids = _creatures_counts(creatures_payload)
    if enemies is not None:
        notes.append("creatures_enemies_count_observed")
    if insectoids is not None:
        notes.append("creatures_insectoids_count_observed_not_combat")
    notes.append("factionless_manhunters_may_show_enemies_count_0")

    nearest: int | None = None
    for row in pred_rows:
        if row.distance_to_colony is None:
            continue
        if nearest is None or row.distance_to_colony < nearest:
            nearest = row.distance_to_colony

    count = len(pred_rows)
    if count == 0 and not threats:
        band = PredatorRiskBand.NONE
        provenance = FieldProvenance.DERIVED
    elif count == 0 and threats:
        band = PredatorRiskBand.PRESENT
        provenance = FieldProvenance.DERIVED
        notes.append("dangerous_without_predator_flag")
    elif nearest is not None and nearest <= 25:
        band = PredatorRiskBand.NEAR
        provenance = FieldProvenance.DERIVED
    elif count > 0:
        band = PredatorRiskBand.PRESENT
        provenance = FieldProvenance.DERIVED
    else:
        band = PredatorRiskBand.UNKNOWN
        provenance = FieldProvenance.UNKNOWN

    if home is None:
        notes.append("colony_centroid_unknown")

    return PredatorProximityRisk(
        band=band,
        predator_or_manhunter_count=count,
        nearest_distance=nearest,
        creatures_enemies_count=enemies,
        creatures_insectoids_count=insectoids,
        notes=notes,
        provenance=provenance,
    )


def _pack_utility(kb: AnimalEntityRecord | None) -> bool | None:
    if kb is None:
        return None
    if kb.category == "pack" or set(kb.functions) & _PACK_FUNCTIONS:
        return True
    return False


def _combat_utility(kb: AnimalEntityRecord | None) -> bool | None:
    if kb is None:
        return None
    if kb.category == "combat" or set(kb.functions) & _COMBAT_FUNCTIONS:
        return True
    return False


def _production_utility(kb: AnimalEntityRecord | None) -> bool | None:
    if kb is None:
        return None
    if kb.category == "livestock" or set(kb.functions) & _PRODUCTION_FUNCTIONS:
        return True
    return False


def _food_burden(
    *,
    owned_count: int,
    colonist_count: int,
    food_band: FoodBand | None,
    food_days: float | None,
) -> tuple[str | None, bool, list[str]]:
    """Derive qualitative food-burden band; no invented universal nutrition constants.

    Overload warning (D016): owned animals present and colony food already CRITICAL/LOW
    while owned_count >= max(1, colonist_count). Relative to observed FoodBand only.
    """
    notes: list[str] = []
    if owned_count <= 0:
        return "NONE", False, notes
    if food_band is None and food_days is None:
        return None, False, ["food_metrics_unavailable"]
    if colonist_count <= 0:
        notes.append("no_living_colonists")
    ratio_note = f"owned={owned_count}:colonists={colonist_count}"
    notes.append(ratio_note)
    if owned_count >= max(3, colonist_count * 2):
        band = "HIGH"
    elif owned_count >= colonist_count:
        band = "ELEVATED"
    else:
        band = "MODERATE"
    warning = False
    if food_band in {FoodBand.CRITICAL, FoodBand.LOW} and owned_count >= max(1, colonist_count):
        warning = True
        notes.append("animal_food_overload_warning")
    return band, warning, notes


def _build_economy(
    owned_records: list[WildlifeAnimalRecord],
    *,
    state: ColonyState,
    index: AnimalEntityIndex,
) -> AnimalEconomyDossier:
    entries: list[AnimalEconomyEntry] = []
    pack_ids: list[int] = []
    for row in owned_records:
        kb = index.lookup(row.species) if row.species else None
        pack = _pack_utility(kb)
        entry = AnimalEconomyEntry(
            animal_id=row.animal_id,
            species=row.species,
            sex=row.sex,
            age=row.age,
            training=row.training,
            pregnancy=row.pregnancy,
            bond=row.bond,
            zone=row.zone,
            kb_category=kb.category if kb else None,
            kb_functions=list(kb.functions) if kb else [],
            pack_utility=pack,
            combat_utility=_combat_utility(kb),
            production_utility=_production_utility(kb),
            provenance=FieldProvenance.OBSERVED,
        )
        entries.append(entry)
        if pack is True and row.animal_id is not None:
            pack_ids.append(row.animal_id)

    derived = state.derived
    food_band = derived.food_band if derived is not None else None
    food_days = derived.food_days if derived is not None else None
    colonist_count = derived.living_colonists if derived is not None else len(state.living())
    band, warning, notes = _food_burden(
        owned_count=len(owned_records),
        colonist_count=colonist_count,
        food_band=food_band,
        food_days=food_days,
    )
    if any(e.sex is None and e.age is None and e.training is None for e in entries):
        notes.append("sex_age_training_pregnancy_unexposed_or_absent")
    return AnimalEconomyDossier(
        owned_count=len(owned_records),
        entries=entries,
        food_burden_band=band,
        animal_food_overload_warning=warning,
        useful_pack_animal_ids=pack_ids,
        notes=notes,
        provenance=FieldProvenance.DERIVED,
    )


def collect_wildlife_dossier(
    state: ColonyState,
    *,
    animal_index: AnimalEntityIndex | None = None,
) -> WildlifeDossier:
    """Build a read-only ``WildlifeDossier`` from cached strategic/fast payloads."""
    index = animal_index if animal_index is not None else default_animal_entity_index()
    animals_payload = state.raw_strategic.get(_ANIMALS_ROUTE)
    if animals_payload is None:
        animals_payload = state.raw_fast.get(_ANIMALS_ROUTE)
    creatures_payload = state.raw_strategic.get(_CREATURES_ROUTE)
    if creatures_payload is None:
        creatures_payload = state.raw_fast.get(_CREATURES_ROUTE)

    payload_present = animals_payload is not None
    rows = animal_rows(animals_payload) if payload_present else []
    home = _colonist_centroid(state)
    tick = int(state.game_tick or 0)
    notes: list[str] = []
    if not payload_present:
        notes.append("animals_payload_missing")

    records: list[WildlifeAnimalRecord] = []
    for row in rows:
        species = species_of(row)
        faction = _optional_str(row, "faction")
        owned = is_player_owned(faction)
        manhunter = _optional_bool(row, "manhunter")
        predator = _optional_bool(row, "predator")
        hostile = _optional_bool(row, "hostile")
        dangerous_flag = _optional_bool(row, "dangerous")
        kb = index.lookup(species)
        hunt_class, hunt_prov, _hunt_reasons = classify_hunt(
            species=species,
            manhunter=manhunter,
            predator=predator,
            hostile=hostile,
            dangerous_flag=dangerous_flag,
            owned=owned,
            kb=kb,
        )
        cell = animal_cell(row)
        distance = _manhattan(cell, home) if cell is not None and home is not None else None
        record = WildlifeAnimalRecord(
            animal_id=_optional_int_id(row),
            species=species,
            position_x=cell[0] if cell else None,
            position_z=cell[1] if cell else None,
            faction=faction,
            owned_by_player=owned,
            manhunter=manhunter,
            predator=predator,
            hostile=hostile,
            dangerous_flag=dangerous_flag,
            health=_optional_float(row, "health", "health_pct", "severity"),
            tamed=_optional_bool(row, "tamed", "is_tame", "is_tamed"),
            sex=_optional_str(row, "sex", "gender"),
            age=_optional_float(row, "age", "age_biological_years"),
            training=_optional_str(row, "training", "training_level"),
            pregnancy=_optional_bool(row, "pregnant", "pregnancy"),
            bond=_optional_bool(row, "bond", "bonded"),
            zone=_optional_str(row, "zone", "area", "allowed_area"),
            hunt_class=hunt_class,
            hunt_class_provenance=hunt_prov,
            taming_class=classify_taming(owned=owned, hunt_class=hunt_class, kb=kb),
            livestock_class=classify_livestock(owned=owned, kb=kb),
            kb_fact=_kb_fact(kb),
            distance_to_colony=distance,
            observation_tick=tick,
        )
        records.append(record)

    opportunities = [opp for opp in (_opportunity_for(r) for r in records) if opp is not None]
    safe_ids = [r.animal_id for r in records if r.animal_id is not None and r.hunt_class == HuntClass.SAFE]
    dangerous_ids = [
        r.animal_id for r in records if r.animal_id is not None and r.hunt_class == HuntClass.DANGEROUS
    ]
    caution_ids = [
        r.animal_id for r in records if r.animal_id is not None and r.hunt_class == HuntClass.CAUTION
    ]
    unknown_ids = [
        r.animal_id for r in records if r.animal_id is not None and r.hunt_class == HuntClass.UNKNOWN
    ]
    owned_records = [r for r in records if r.owned_by_player is True]
    wild_records = [r for r in records if r.owned_by_player is not True]

    economy = _build_economy(owned_records, state=state, index=index)
    predator_risk = _predator_risk(records, creatures_payload=creatures_payload, home=home)

    degraded = not payload_present
    if degraded:
        notes.append("WILDLIFE_DEGRADED")

    return WildlifeDossier(
        observation_tick=tick,
        animals_route=_ANIMALS_ROUTE,
        creatures_summary_route=_CREATURES_ROUTE,
        animals_payload_present=payload_present,
        animal_count=len(records),
        wild_count=len(wild_records),
        owned_count=len(owned_records),
        animals=records,
        opportunities=opportunities,
        safe_hunt_ids=safe_ids,
        dangerous_hunt_ids=dangerous_ids,
        caution_hunt_ids=caution_ids,
        unknown_hunt_ids=unknown_ids,
        predator_risk=predator_risk,
        animal_economy=economy,
        degraded=degraded,
        notes=notes,
    )
