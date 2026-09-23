"""Dialog manager enums. This module does not call RIMAPI."""

from __future__ import annotations

from enum import StrEnum


class DialogCategory(StrEnum):
    NON_BLOCKING = "NON_BLOCKING"
    LETTER = "LETTER"
    INFO = "INFO"
    CONFIRMATION = "CONFIRMATION"
    NAMING = "NAMING"
    TUTORIAL = "TUTORIAL"
    MOD_WARNING = "MOD_WARNING"
    QUEST = "QUEST"
    SAVE_LOAD = "SAVE_LOAD"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


class DialogSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class DialogState(StrEnum):
    NONE = "NONE"
    DETECTED = "DETECTED"
    CLASSIFIED = "CLASSIFIED"
    RESOLVING = "RESOLVING"
    RESOLVED = "RESOLVED"
    RESOLVED_EXTERNALLY = "RESOLVED_EXTERNALLY"
    ESCALATED = "ESCALATED"
    FAILED_SAFE = "FAILED_SAFE"


class ResolveStrategy(StrEnum):
    CLOSE = "CLOSE"
    DETERMINISTIC_NAME = "DETERMINISTIC_NAME"


# No in-repo DTO carries a colony/site/outpost name. See endpoints.json close route.
ROUTE_NOT_ALLOWLISTED = "route not allowlisted"

ALERT_DETECTED = "Blocking dialog detected"
ALERT_NAMED = "Naming dialog auto-resolved"
ALERT_ESCALATED = "Unknown dialog escalated"

DIALOG_ALERTS = frozenset({ALERT_DETECTED, ALERT_NAMED, ALERT_ESCALATED})

# One attempt per handle() call. Exhaustion is 1–3, then escalate.
MIN_ATTEMPTS = 1
MAX_ATTEMPTS = 3
DEFAULT_ATTEMPTS = 3
