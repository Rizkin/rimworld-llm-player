"""WORLD analyzers — derived nearby settlements, faction posture, quest eval, caravan.

Read-only. No ActionIntent. No goodwill mutation. No invented travel math (B013).
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance, PressureBand, ProvenanceMap
from rimplayer.intelligence.models.world import (
    CaravanReadiness,
    CaravanReadinessStatus,
    FactionDossier,
    FactionPosture,
    NearbySettlementSummary,
    QuestDossier,
    QuestEvaluation,
    QuestOpportunityBand,
    SettlementRef,
)


def faction_posture_from_observed(
    *,
    relation: str | None,
    goodwill: int | None,
) -> FactionPosture:
    """B101–B105 posture from observed relation/goodwill only — never mutate."""
    if relation is None and goodwill is None:
        return FactionPosture.NEEDS_PROBE
    text = (relation or "").strip().lower()
    if text in {"ally", "allied", "alliance", "friendly", "friend"}:
        if text.startswith("ally"):
            return FactionPosture.ALLIED
        return FactionPosture.FRIENDLY
    if text in {"hostile", "enemy", "war", "hostilefaction"}:
        return FactionPosture.HOSTILE
    if text in {"neutral", "none"}:
        return FactionPosture.NEUTRAL
    if goodwill is not None:
        # Only band goodwill when the integer was observed — thresholds are labels, not commands.
        if goodwill >= 75:
            return FactionPosture.ALLIED
        if goodwill >= 20:
            return FactionPosture.FRIENDLY
        if goodwill <= -75:
            return FactionPosture.HOSTILE
        if goodwill <= -20:
            return FactionPosture.HOSTILE
        return FactionPosture.NEUTRAL
    if text:
        return FactionPosture.UNKNOWN
    return FactionPosture.NEEDS_PROBE


def derive_nearby_settlements(
    *,
    origin_tile_id: str | None,
    settlements: list[SettlementRef],
    factions: list[FactionDossier] | None = None,
    travel_costs: dict[str, float] | None = None,
) -> NearbySettlementSummary:
    """B015–B019. Rank nearest_* only when travel costs are exposed (B013/B019)."""
    prov = ProvenanceMap()
    others = [s for s in settlements if s.is_player is not True]
    nearby = list(others)
    prov.set("nearby", FieldProvenance.OBSERVED if nearby else FieldProvenance.UNKNOWN)

    posture_by_faction: dict[str, FactionPosture] = {}
    for faction in factions or []:
        if faction.faction_id:
            posture_by_faction[faction.faction_id] = faction.posture

    if travel_costs is None:
        # Listing without distance ranking is still useful; nearest_* stay None.
        return NearbySettlementSummary(
            nearby=nearby,
            nearest_friendly=None,
            nearest_hostile=None,
            nearest_trade=None,
            travel_accessibility_status=AvailabilityStatus.NEEDS_PROBE,
            ranking_basis="unavailable_without_travel_cost",
            provenance=ProvenanceMap(
                fields={
                    "nearby": FieldProvenance.OBSERVED if nearby else FieldProvenance.UNKNOWN,
                    "nearest_friendly": FieldProvenance.NEEDS_PROBE,
                    "nearest_hostile": FieldProvenance.NEEDS_PROBE,
                    "nearest_trade": FieldProvenance.NEEDS_PROBE,
                    "travel_accessibility": FieldProvenance.NEEDS_PROBE,
                }
            ),
        )

    def _cost(settlement: SettlementRef) -> float | None:
        if settlement.tile_id and settlement.tile_id in travel_costs:
            return travel_costs[settlement.tile_id]
        if settlement.settlement_id and settlement.settlement_id in travel_costs:
            return travel_costs[settlement.settlement_id]
        return None

    ranked = [(s, _cost(s)) for s in nearby]
    known: list[tuple[SettlementRef, float]] = [
        (s, c) for s, c in ranked if c is not None
    ]
    known.sort(key=lambda item: item[1])

    def _first(predicate: Any) -> SettlementRef | None:
        for settlement, _cost_v in known:
            if predicate(settlement):
                return settlement
        return None

    def _is_friendly(settlement: SettlementRef) -> bool:
        if settlement.faction_id and settlement.faction_id in posture_by_faction:
            return posture_by_faction[settlement.faction_id] in {
                FactionPosture.ALLIED,
                FactionPosture.FRIENDLY,
            }
        text = (settlement.relation or "").lower()
        return text in {"ally", "allied", "friendly", "friend"}

    def _is_hostile(settlement: SettlementRef) -> bool:
        if settlement.faction_id and settlement.faction_id in posture_by_faction:
            return posture_by_faction[settlement.faction_id] == FactionPosture.HOSTILE
        text = (settlement.relation or "").lower()
        return text in {"hostile", "enemy", "war"}

    def _is_trade(settlement: SettlementRef) -> bool:
        if settlement.tradeable is True:
            return True
        return _is_friendly(settlement)

    nearest_friendly = _first(_is_friendly)
    nearest_hostile = _first(_is_hostile)
    nearest_trade = _first(_is_trade)

    return NearbySettlementSummary(
        nearby=nearby,
        nearest_friendly=nearest_friendly,
        nearest_hostile=nearest_hostile,
        nearest_trade=nearest_trade,
        travel_accessibility_status=AvailabilityStatus.PARTIAL,
        ranking_basis="observed_travel_cost",
        provenance=ProvenanceMap(
            fields={
                "nearby": FieldProvenance.OBSERVED,
                "nearest_friendly": (
                    FieldProvenance.DERIVED if nearest_friendly else FieldProvenance.UNKNOWN
                ),
                "nearest_hostile": (
                    FieldProvenance.DERIVED if nearest_hostile else FieldProvenance.UNKNOWN
                ),
                "nearest_trade": FieldProvenance.DERIVED if nearest_trade else FieldProvenance.UNKNOWN,
                "travel_accessibility": FieldProvenance.OBSERVED,
            }
        ),
    )


def evaluate_quest(
    quest: QuestDossier,
    *,
    food_band: object | None = None,
    caravan_status: CaravanReadinessStatus | str | None = None,
    colony_stable: bool | None = None,
) -> QuestEvaluation:
    """B023 / B201–B208 qualitative bands. Never auto-accept (B024).

    Optional colony context (food / caravan / stability) refines ATTRACTIVE vs
    NOT_FEASIBLE without inventing rewards or combat math (M301–M303).
    """
    reasons: list[str] = []
    if quest.quest_id is None and quest.title is None:
        reasons.append("quest identity unknown")
        return QuestEvaluation(
            quest_id=None,
            band=QuestOpportunityBand.UNKNOWN,
            reasons=reasons,
            auto_accept_forbidden=True,
        )

    # Without verified rewards/requirements/expiry, stay UNKNOWN or CONDITIONAL.
    has_rewards = bool(quest.rewards_observed)
    has_requirements = bool(quest.requirements_observed)
    has_expiry = quest.expiry is not None
    has_title = quest.title is not None
    req_blob = " ".join(str(r) for r in quest.requirements_observed).lower()
    travel_blob = f"{quest.travel_notes or ''} {req_blob}".lower()

    resource = PressureBand.UNKNOWN
    labor = PressureBand.UNKNOWN
    combat = PressureBand.UNKNOWN
    travel = PressureBand.UNKNOWN
    timing = PressureBand.UNKNOWN
    fit = PressureBand.UNKNOWN

    if not has_title and not has_rewards and not has_requirements:
        reasons.append("nested quest schema incomplete; container-only observation")
        band = QuestOpportunityBand.UNKNOWN
    elif has_requirements and not has_rewards:
        reasons.append("requirements observed without verified rewards")
        band = QuestOpportunityBand.CONDITIONAL
        labor = PressureBand.MODERATE
        fit = PressureBand.LOW
    elif has_rewards and has_requirements:
        reasons.append("rewards and requirements both observed — still no auto-accept")
        band = QuestOpportunityBand.CONDITIONAL
        fit = PressureBand.MODERATE
        resource = PressureBand.LOW
    elif has_rewards:
        reasons.append("rewards observed; feasibility not fully known")
        band = QuestOpportunityBand.CONDITIONAL
        fit = PressureBand.MODERATE
    else:
        reasons.append("active quest listed; evaluate after richer probe")
        band = QuestOpportunityBand.LOW_PRIORITY if has_title else QuestOpportunityBand.UNKNOWN

    food_text = str(getattr(food_band, "value", food_band) or "").upper()
    food_demands = any(tok in req_blob for tok in ("food", "meal", "nutrition", "starvation"))
    if food_demands and food_text in {"CRITICAL", "LOW"}:
        band = (
            QuestOpportunityBand.NOT_FEASIBLE
            if food_text == "CRITICAL"
            else QuestOpportunityBand.LOW_PRIORITY
        )
        resource = PressureBand.HIGH if food_text == "CRITICAL" else PressureBand.MODERATE
        fit = PressureBand.LOW
        reasons.append(f"food requirement vs colony food_band={food_text}")

    caravan_text = str(getattr(caravan_status, "value", caravan_status) or "").upper()
    needs_caravan = any(
        tok in travel_blob for tok in ("caravan", "travel", "deliver", "transport", "far")
    )
    extreme_season = any(tok in travel_blob for tok in ("winter", "extreme", "toxic", "volcanic"))
    if needs_caravan and caravan_text in {"NOT_READY", "NEEDS_PROBE"} and (
        extreme_season or caravan_text == "NOT_READY"
    ):
        band = QuestOpportunityBand.NOT_FEASIBLE
        travel = PressureBand.HIGH
        fit = PressureBand.LOW
        reasons.append(f"caravan travel required but readiness={caravan_text or 'unknown'}")

    if has_expiry:
        timing = PressureBand.MODERATE
        reasons.append("expiry field present")
    else:
        timing = PressureBand.UNKNOWN
        reasons.append("expiry not verified")

    if quest.travel_notes:
        travel = PressureBand.MODERATE if travel == PressureBand.UNKNOWN else travel
    elif travel == PressureBand.UNKNOWN:
        travel = PressureBand.UNKNOWN

    # Stable colony + verified rewards and no hard blocker → ATTRACTIVE (still never auto-accept).
    if (
        band
        in {
            QuestOpportunityBand.CONDITIONAL,
            QuestOpportunityBand.LOW_PRIORITY,
        }
        and has_rewards
        and colony_stable is True
        and not food_demands
        and not (needs_caravan and caravan_text in {"NOT_READY", "NEEDS_PROBE"} and extreme_season)
    ):
        band = QuestOpportunityBand.ATTRACTIVE
        fit = PressureBand.HIGH
        reasons.append("high-value rewards with stable colony context — review only, never auto-accept")

    # Combat frozen — never claim combat pressure from invented raid math.
    combat = PressureBand.UNKNOWN
    reasons.append("combat pressure left UNKNOWN (combat FROZEN; no invented threat math)")

    return QuestEvaluation(
        quest_id=quest.quest_id,
        band=band,
        strategic_fit=fit,
        resource_pressure=resource,
        labor_pressure=labor,
        combat_pressure=combat,
        travel_pressure=travel,
        timing_pressure=timing,
        reasons=reasons,
        auto_accept_forbidden=True,
    )


def evaluate_quests(
    quests: list[QuestDossier],
    *,
    food_band: object | None = None,
    caravan_status: CaravanReadinessStatus | str | None = None,
    colony_stable: bool | None = None,
) -> list[QuestEvaluation]:
    return [
        evaluate_quest(
            quest,
            food_band=food_band,
            caravan_status=caravan_status,
            colony_stable=colony_stable,
        )
        for quest in quests
    ]


def grand_quest_posture(evaluations: list[QuestEvaluation], *, active_count: int) -> str:
    """B025 compact Grand posture string — not an accept command."""
    if active_count == 0 and not evaluations:
        return "NO_ACTIVE_QUESTS_OR_UNOBSERVED"
    bands = {item.band for item in evaluations}
    if QuestOpportunityBand.ATTRACTIVE in bands:
        return "OPPORTUNISTIC_REVIEW"
    if QuestOpportunityBand.CONDITIONAL in bands:
        return "CONDITIONAL_REVIEW"
    if QuestOpportunityBand.NOT_FEASIBLE in bands and len(bands) == 1:
        return "DEFER_QUESTS"
    if QuestOpportunityBand.UNKNOWN in bands:
        return "UNKNOWN_PENDING_PROBE"
    return "LOW_PRIORITY_MONITOR"


def approximate_world_distance(
    *,
    origin_tile_id: str | None,
    target_tile_id: str | None,
    origin_coords: tuple[float, float] | None = None,
    target_coords: tuple[float, float] | None = None,
) -> dict[str, object]:
    """APPROXIMATE_WORLD_DISTANCE — never invents path cost (B013).

    When tile axial/cartesian coords are observed, returns chebyshev/manhattan
    approximations. Without coords, status=NEEDS_PROBE.
    """
    if origin_coords is not None and target_coords is not None:
        dx = abs(origin_coords[0] - target_coords[0])
        dz = abs(origin_coords[1] - target_coords[1])
        return {
            "kind": "APPROXIMATE_WORLD_DISTANCE",
            "origin_tile_id": origin_tile_id,
            "target_tile_id": target_tile_id,
            "manhattan": dx + dz,
            "chebyshev": max(dx, dz),
            "euclidean": (dx * dx + dz * dz) ** 0.5,
            "path_cost_exposed": False,
            "status": "APPROXIMATE",
            "notes": ["tile-coordinate approximation only — not caravan path cost"],
        }
    return {
        "kind": "APPROXIMATE_WORLD_DISTANCE",
        "origin_tile_id": origin_tile_id,
        "target_tile_id": target_tile_id,
        "manhattan": None,
        "chebyshev": None,
        "euclidean": None,
        "path_cost_exposed": False,
        "status": "NEEDS_PROBE",
        "notes": ["tile coordinates unavailable; /world/caravan/path unsupported"],
    }


def faction_summary_from_goodwill(
    factions: list[FactionDossier],
) -> dict[str, object]:
    """Compact faction summary from /factions goodwill rows — no relations route."""
    buckets: dict[str, list[str]] = {
        FactionPosture.ALLIED.value: [],
        FactionPosture.FRIENDLY.value: [],
        FactionPosture.NEUTRAL.value: [],
        FactionPosture.HOSTILE.value: [],
        FactionPosture.UNKNOWN.value: [],
        FactionPosture.NEEDS_PROBE.value: [],
    }
    goodwill_observed = 0
    for faction in factions:
        label = faction.name or faction.faction_id or "unknown"
        posture = faction.posture
        if faction.goodwill is not None:
            goodwill_observed += 1
            if posture in {FactionPosture.UNKNOWN, FactionPosture.NEEDS_PROBE}:
                posture = faction_posture_from_observed(
                    relation=faction.relation,
                    goodwill=faction.goodwill,
                )
        buckets.setdefault(posture.value, []).append(str(label))
    return {
        "faction_count": len(factions),
        "goodwill_observed_count": goodwill_observed,
        "by_posture": {k: v for k, v in buckets.items() if v},
        "relations_route": "unsupported",
        "source": "/factions goodwill rows",
        "notes": [
            "No /faction/relations dependency — goodwill on faction rows only",
        ],
    }


def derive_world_summaries(
    *,
    origin_tile_id: str | None,
    settlements: list[SettlementRef],
    factions: list[FactionDossier],
    travel_costs: dict[str, float] | None = None,
    tile_coords: dict[str, tuple[float, float]] | None = None,
) -> dict[str, object]:
    """Bundle nearby settlements + faction summary + approximate distances."""
    nearby = derive_nearby_settlements(
        origin_tile_id=origin_tile_id,
        settlements=settlements,
        factions=factions,
        travel_costs=travel_costs,
    )
    distances: list[dict[str, object]] = []
    origin_xy = tile_coords.get(origin_tile_id) if tile_coords and origin_tile_id else None
    for settlement in nearby.nearby[:12]:
        tid = settlement.tile_id
        target_xy = tile_coords.get(tid) if tile_coords and tid else None
        distances.append(
            approximate_world_distance(
                origin_tile_id=origin_tile_id,
                target_tile_id=tid,
                origin_coords=origin_xy,
                target_coords=target_xy,
            )
        )
    return {
        "nearby": nearby.model_dump(mode="json"),
        "faction_summary": faction_summary_from_goodwill(factions),
        "approximate_distances": distances,
    }


def assess_caravan_readiness(
    *,
    caravans_payload: object = None,
    caravan_path_payload: object = None,
) -> CaravanReadiness:
    """B012 / B301–B306. No path-cost invention when path payload absent/opaque."""
    prov = ProvenanceMap()
    if caravans_payload is None and caravan_path_payload is None:
        return CaravanReadiness(
            status=CaravanReadinessStatus.NEEDS_PROBE,
            blockers=["caravan endpoints unprobed"],
            travel_cost_exposed=False,
            notes=["B013: no guessed travel math"],
            provenance=ProvenanceMap(
                fields={
                    "status": FieldProvenance.NEEDS_PROBE,
                    "travel_cost_exposed": FieldProvenance.NEEDS_PROBE,
                }
            ),
        )

    count: int | None = None
    if isinstance(caravans_payload, list):
        count = len(caravans_payload)
    elif isinstance(caravans_payload, dict):
        rows = caravans_payload.get("caravans") or caravans_payload.get("data")
        if isinstance(rows, list):
            count = len(rows)
        else:
            count = 0 if caravans_payload is not None else None

    # Path cost only when a numeric cost field is present — never invent.
    travel_cost_exposed = False
    if isinstance(caravan_path_payload, dict):
        for key in ("cost", "travel_cost", "ticks", "distance", "path_cost"):
            if key in caravan_path_payload and caravan_path_payload[key] is not None:
                try:
                    float(caravan_path_payload[key])
                    travel_cost_exposed = True
                    break
                except (TypeError, ValueError):
                    continue

    blockers: list[str] = []
    notes = ["survival reserves must not be sold for caravan value alone"]
    if not travel_cost_exposed:
        blockers.append("travel_cost_not_exposed")
        notes.append("B013: path present but cost fields unverified or absent")

    if count is None:
        status = CaravanReadinessStatus.NEEDS_PROBE
    elif blockers:
        status = CaravanReadinessStatus.NOT_READY
    else:
        status = CaravanReadinessStatus.READY

    prov.set("status", FieldProvenance.DERIVED)
    prov.set(
        "travel_cost_exposed",
        FieldProvenance.OBSERVED if travel_cost_exposed else FieldProvenance.UNKNOWN,
    )
    return CaravanReadiness(
        status=status,
        blockers=blockers,
        travel_cost_exposed=travel_cost_exposed,
        caravans_observed=count,
        notes=notes,
        provenance=prov,
    )
