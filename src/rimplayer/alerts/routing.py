"""Map CanonicalAlert → controller / AI wake decisions.

Alerts are high-priority signals. Reflexes still verify structured state.
"""

from __future__ import annotations

from rimplayer.alerts.models import (
    CRITICAL_REFLEX_KINDS,
    AlertCategory,
    AlertKind,
    AlertRoutingDecision,
    AlertSeverity,
    CanonicalAlert,
)

# String domains match strategy.needle_context.OperationalDomain values.
_KIND_DOMAIN: dict[AlertKind, str] = {
    AlertKind.STARVATION: "FOOD",
    AlertKind.FOOD_LOW: "FOOD",
    AlertKind.NO_FOOD_SOURCE: "FOOD",
    AlertKind.LOW_FOOD: "FOOD",
    AlertKind.EXHAUSTION: "MOOD",
    AlertKind.BLEEDING: "MEDICAL",
    AlertKind.NEEDS_TREATMENT: "MEDICAL",
    AlertKind.MEDICAL_REQUIRED: "MEDICAL",
    AlertKind.INFECTION: "MEDICAL",
    AlertKind.MEDICAL_EMERGENCY: "MEDICAL",
    AlertKind.NO_DOCTOR: "MEDICAL",
    AlertKind.COLONIST_DOWNED: "MEDICAL",
    AlertKind.RESCUE_REQUIRED: "MEDICAL",
    AlertKind.HOSTILE_PRESENT: "DEFENSE",
    AlertKind.RAID: "DEFENSE",
    AlertKind.MANHUNTER: "DEFENSE",
    AlertKind.ACTIVE_EXTERNAL_THREAT: "DEFENSE",
    AlertKind.ACTIVE_LOCAL_THREAT: "DEFENSE",
    AlertKind.FIRE_ACTIVE: "SHELTER",
    AlertKind.FIRE: "SHELTER",
    AlertKind.LETHAL_HEAT: "SHELTER",
    AlertKind.LETHAL_COLD: "SHELTER",
    AlertKind.TEMPERATURE: "SHELTER",
    AlertKind.POWER_SHORTAGE: "POWER",
    AlertKind.POWER_FAILURE: "POWER",
    AlertKind.RESEARCH_FINISHED: "RESEARCH",
    AlertKind.MENTAL_BREAK_RISK: "MOOD",
    AlertKind.EXTREME_BREAK_RISK: "MOOD",
    AlertKind.MAJOR_BREAK_RISK: "MOOD",
    AlertKind.BREAK_RISK: "MOOD",
    AlertKind.ANOMALY_THREAT: "ANOMALY",
    AlertKind.QUEST_AVAILABLE: "GENERAL",
}

_CATEGORY_DOMAIN: dict[AlertCategory, str] = {
    AlertCategory.FOOD: "FOOD",
    AlertCategory.SURVIVAL: "FOOD",
    AlertCategory.MEDICAL: "MEDICAL",
    AlertCategory.COMBAT: "DEFENSE",
    AlertCategory.FIRE: "SHELTER",
    AlertCategory.TEMPERATURE: "SHELTER",
    AlertCategory.POWER: "POWER",
    AlertCategory.RESEARCH: "RESEARCH",
    AlertCategory.MOOD: "MOOD",
    AlertCategory.PRODUCTION: "PRODUCTION",
    AlertCategory.CONSTRUCTION: "SHELTER",
    AlertCategory.ANOMALY: "ANOMALY",
    AlertCategory.ROYALTY: "ROYALTY",
    AlertCategory.IDEOLOGY: "IDEOLOGY",
    AlertCategory.BIOTECH: "BIOTECH",
}


def route_alert(alert: CanonicalAlert) -> AlertRoutingDecision:
    domain = _KIND_DOMAIN.get(alert.kind) or _CATEGORY_DOMAIN.get(alert.category)
    wake_reflex = alert.kind in CRITICAL_REFLEX_KINDS or (
        alert.lethal_risk and alert.severity >= AlertSeverity.DANGER
    )
    wake_needle = False
    if alert.severity >= AlertSeverity.WARNING and alert.category not in {
        AlertCategory.UI_BLOCKER,
        AlertCategory.SYSTEM,
    }:
        wake_needle = True
    if alert.kind is AlertKind.RESEARCH_FINISHED:
        wake_needle = True
        wake_reflex = False
    commander = False
    if alert.kind in {AlertKind.COLONIST_KIDNAPPED, AlertKind.RAID} and alert.severity >= AlertSeverity.CRITICAL:
        commander = True
    if alert.category is AlertCategory.SYSTEM and alert.severity >= AlertSeverity.CRITICAL:
        commander = True
    return AlertRoutingDecision(
        alert_instance_id=alert.alert_instance_id,
        controller_priority=_priority(alert),
        wake_reflex=wake_reflex,
        wake_needle=wake_needle,
        request_commander_review=commander,
        request_grand_review=False,
        operational_domain=domain,
    )


def domain_for_alert(alert: CanonicalAlert) -> str | None:
    return _KIND_DOMAIN.get(alert.kind) or _CATEGORY_DOMAIN.get(alert.category)


def _priority(alert: CanonicalAlert) -> int:
    """Lower number = higher urgency (matches ActionIntent Priority bands)."""
    if alert.severity >= AlertSeverity.CRITICAL or alert.lethal_risk:
        return 1
    if alert.severity >= AlertSeverity.DANGER:
        return 2
    if alert.severity >= AlertSeverity.WARNING:
        return 3
    if alert.kind is AlertKind.FOOD_LOW:
        return 4
    if alert.severity >= AlertSeverity.WATCH:
        return 5
    return 6
