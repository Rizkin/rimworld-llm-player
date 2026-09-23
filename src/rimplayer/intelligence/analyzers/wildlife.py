"""Wildlife strategy analyzer (P50-02).

Splits observed wildlife into hunt / tame / avoid / monitor strategy bands.
Read-only — never emits designations or ActionIntents.
"""

from __future__ import annotations

from rimplayer.intelligence.models.wildlife import (
    HuntClass,
    OpportunityKind,
    PredatorRiskBand,
    WildlifeDossier,
    WildlifeOpportunity,
)


def analyze_wildlife_strategy(dossier: WildlifeDossier) -> dict[str, object]:
    """Derive planner-facing wildlife strategy split from a collected dossier."""
    hunt_safe = list(dossier.safe_hunt_ids)
    hunt_caution = list(dossier.caution_hunt_ids)
    hunt_dangerous = list(dossier.dangerous_hunt_ids)
    hunt_unknown = list(dossier.unknown_hunt_ids)

    tame_ids: list[int] = []
    avoid_ids: list[int] = []
    monitor_ids: list[int] = []
    for opp in dossier.opportunities:
        if opp.animal_id is None:
            continue
        if opp.kind == OpportunityKind.TAME:
            tame_ids.append(opp.animal_id)
        elif opp.kind == OpportunityKind.AVOID:
            avoid_ids.append(opp.animal_id)
        elif opp.kind == OpportunityKind.MONITOR:
            monitor_ids.append(opp.animal_id)
        elif opp.kind == OpportunityKind.HUNT and opp.animal_id not in hunt_safe:
            if opp.hunt_class == HuntClass.CAUTION:
                hunt_caution.append(opp.animal_id)
            elif opp.hunt_class == HuntClass.SAFE:
                hunt_safe.append(opp.animal_id)

    predator = dossier.predator_risk
    posture = "MONITOR"
    if predator.band in {PredatorRiskBand.NEAR, PredatorRiskBand.PRESENT}:
        posture = "AVOID_COMBAT_UNTIL_SECURE"
    elif hunt_safe and predator.band in {PredatorRiskBand.NONE, PredatorRiskBand.UNKNOWN}:
        posture = "OPPORTUNISTIC_SAFE_HUNT"
    elif tame_ids:
        posture = "TAME_CANDIDATES_REVIEW"

    return {
        "posture": posture,
        "hunt": {
            "safe": sorted(set(hunt_safe)),
            "caution": sorted(set(hunt_caution)),
            "dangerous": sorted(set(hunt_dangerous)),
            "unknown": sorted(set(hunt_unknown)),
        },
        "tame": sorted(set(tame_ids)),
        "avoid": sorted(set(avoid_ids + hunt_dangerous)),
        "monitor": sorted(set(monitor_ids + hunt_unknown)),
        "predator_risk": {
            "band": predator.band.value,
            "count": predator.predator_or_manhunter_count,
            "notes": list(predator.notes),
        },
        "opportunity_count": len(dossier.opportunities),
        "auto_designate_forbidden": True,
    }


def wildlife_opportunities_by_kind(
    opportunities: list[WildlifeOpportunity],
) -> dict[str, list[WildlifeOpportunity]]:
    """Group opportunities by kind for strategy briefs."""
    out: dict[str, list[WildlifeOpportunity]] = {
        kind.value: [] for kind in OpportunityKind
    }
    for opp in opportunities:
        out.setdefault(opp.kind.value, []).append(opp)
    return out
