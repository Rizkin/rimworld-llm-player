"""Deterministic severity escalation from underlying colony state.

Personality may change wake/attention thresholds elsewhere; lethal severity here
is objective — STARVATION is never reduced for Aggressive personalities.
"""

from __future__ import annotations

from rimplayer.alerts.models import AlertKind, AlertSeverity


def escalate_severity(
    kind: AlertKind,
    base: AlertSeverity,
    *,
    food_days: float | None = None,
    starving_colonists: int = 0,
    label: str = "",
) -> AlertSeverity:
    severity = base
    if kind in {AlertKind.FOOD_LOW, AlertKind.LOW_FOOD, AlertKind.NO_FOOD_SOURCE}:
        if starving_colonists > 0 or "starvation" in label.lower():
            return AlertSeverity.CRITICAL
        if food_days is not None:
            if food_days < 0.5:
                severity = max(severity, AlertSeverity.DANGER)
            elif food_days < 1.5:
                severity = max(severity, AlertSeverity.WARNING)
            elif food_days < 3.0:
                severity = max(severity, AlertSeverity.WATCH)
    if kind is AlertKind.STARVATION:
        return AlertSeverity.CRITICAL
    if kind in {AlertKind.FIRE_ACTIVE, AlertKind.FIRE, AlertKind.RAID, AlertKind.MANHUNTER}:
        return max(severity, AlertSeverity.CRITICAL)
    if kind in {AlertKind.RIMAPI_DISCONNECTED, AlertKind.SAVE_FAILED, AlertKind.BLOCKING_DIALOG_UNKNOWN}:
        return AlertSeverity.CRITICAL
    return severity


def severity_name(value: AlertSeverity | int | str) -> str:
    if isinstance(value, AlertSeverity):
        return value.name
    if isinstance(value, int):
        try:
            return AlertSeverity(value).name
        except ValueError:
            return "WATCH"
    text = str(value).strip().upper()
    aliases = {
        "CRITICAL": "CRITICAL",
        "HIGH": "DANGER",
        "DANGER": "DANGER",
        "MEDIUM": "WARNING",
        "WARNING": "WARNING",
        "LOW": "WATCH",
        "WATCH": "WATCH",
        "NOTICE": "NOTICE",
        "INFO": "INFO",
    }
    return aliases.get(text, text if text in AlertSeverity.__members__ else "WATCH")


def never_suppress(kind: AlertKind, severity: AlertSeverity) -> bool:
    if severity >= AlertSeverity.CRITICAL:
        return True
    if kind in {
        AlertKind.STARVATION,
        AlertKind.BLEEDING,
        AlertKind.RIMAPI_DISCONNECTED,
        AlertKind.SAVE_FAILED,
        AlertKind.BLOCKING_DIALOG_UNKNOWN,
        AlertKind.UNKNOWN_RIMWORLD_ALERT,
        AlertKind.BLOCKING_DIALOG,
    }:
        return True
    return False
