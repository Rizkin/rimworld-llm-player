"""Canonical alert models. Controllers consume these; they must not parse raw alert text."""

from __future__ import annotations

from datetime import datetime
from enum import IntEnum, StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AlertSeverity(IntEnum):
    INFO = 10
    NOTICE = 20
    WATCH = 30
    WARNING = 40
    DANGER = 50
    CRITICAL = 60


class AlertCategory(StrEnum):
    SURVIVAL = "SURVIVAL"
    MEDICAL = "MEDICAL"
    FOOD = "FOOD"
    COMBAT = "COMBAT"
    FIRE = "FIRE"
    TEMPERATURE = "TEMPERATURE"
    MOOD = "MOOD"
    POWER = "POWER"
    RESOURCE = "RESOURCE"
    PRODUCTION = "PRODUCTION"
    CONSTRUCTION = "CONSTRUCTION"
    RESEARCH = "RESEARCH"
    PAWN = "PAWN"
    PRISONER = "PRISONER"
    ANIMAL = "ANIMAL"
    ENVIRONMENT = "ENVIRONMENT"
    QUEST = "QUEST"
    DIPLOMACY = "DIPLOMACY"
    IDEOLOGY = "IDEOLOGY"
    ROYALTY = "ROYALTY"
    BIOTECH = "BIOTECH"
    ANOMALY = "ANOMALY"
    SYSTEM = "SYSTEM"
    UI_BLOCKER = "UI_BLOCKER"
    UNKNOWN = "UNKNOWN"


class AlertKind(StrEnum):
    STARVATION = "STARVATION"
    FOOD_LOW = "FOOD_LOW"
    NO_FOOD_SOURCE = "NO_FOOD_SOURCE"
    EXHAUSTION = "EXHAUSTION"
    BLEEDING = "BLEEDING"
    NEEDS_TREATMENT = "NEEDS_TREATMENT"
    INFECTION = "INFECTION"
    MEDICAL_EMERGENCY = "MEDICAL_EMERGENCY"
    NO_DOCTOR = "NO_DOCTOR"
    HOSTILE_PRESENT = "HOSTILE_PRESENT"
    RAID = "RAID"
    MANHUNTER = "MANHUNTER"
    COLONIST_DOWNED = "COLONIST_DOWNED"
    COLONIST_KIDNAPPED = "COLONIST_KIDNAPPED"
    FIRE_ACTIVE = "FIRE_ACTIVE"
    LETHAL_HEAT = "LETHAL_HEAT"
    LETHAL_COLD = "LETHAL_COLD"
    MENTAL_BREAK_RISK = "MENTAL_BREAK_RISK"
    EXTREME_BREAK_RISK = "EXTREME_BREAK_RISK"
    MAJOR_BREAK_RISK = "MAJOR_BREAK_RISK"
    POWER_SHORTAGE = "POWER_SHORTAGE"
    POWER_FAILURE = "POWER_FAILURE"
    PRISON_BREAK_RISK = "PRISON_BREAK_RISK"
    QUEST_AVAILABLE = "QUEST_AVAILABLE"
    RESEARCH_FINISHED = "RESEARCH_FINISHED"
    SOLAR_FLARE = "SOLAR_FLARE"
    TOXIC_FALLOUT = "TOXIC_FALLOUT"
    ECLIPSE = "ECLIPSE"
    ANOMALY_THREAT = "ANOMALY_THREAT"
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
    IDLE = "IDLE"
    UNBURIED = "UNBURIED"
    # Legacy aliases kept so older ledger rows and tests remain readable.
    MEDICAL_REQUIRED = "MEDICAL_REQUIRED"
    RESCUE_REQUIRED = "RESCUE_REQUIRED"
    ACTIVE_EXTERNAL_THREAT = "ACTIVE_EXTERNAL_THREAT"
    ACTIVE_LOCAL_THREAT = "ACTIVE_LOCAL_THREAT"
    FIRE = "FIRE"
    LOW_FOOD = "LOW_FOOD"
    TEMPERATURE = "TEMPERATURE"
    BREAK_RISK = "BREAK_RISK"
    OTHER = "OTHER"
    UNKNOWN_RIMWORLD_ALERT = "UNKNOWN_RIMWORLD_ALERT"
    # Controller / system kinds (source_type distinguishes them from gameplay).
    NEEDLE_FALLBACK_ACTIVE = "NEEDLE_FALLBACK_ACTIVE"
    COMMANDER_UNAVAILABLE = "COMMANDER_UNAVAILABLE"
    GRAND_STRATEGIST_UNAVAILABLE = "GRAND_STRATEGIST_UNAVAILABLE"
    RIMAPI_DISCONNECTED = "RIMAPI_DISCONNECTED"
    SAVE_FAILED = "SAVE_FAILED"
    STALE_OBSERVATION = "STALE_OBSERVATION"
    BLOCKING_DIALOG_UNKNOWN = "BLOCKING_DIALOG_UNKNOWN"


class AlertLifecycleState(StrEnum):
    NEW = "NEW"
    ACTIVE = "ACTIVE"
    ESCALATED = "ESCALATED"
    DEESCALATED = "DEESCALATED"
    RESOLVED = "RESOLVED"
    REOPENED = "REOPENED"


class AlertEventType(StrEnum):
    NEW = "NEW"
    ACTIVE = "ACTIVE"
    ESCALATED = "ESCALATED"
    DEESCALATED = "DEESCALATED"
    RESOLVED = "RESOLVED"
    REOPENED = "REOPENED"
    TOUCHED = "TOUCHED"


class CanonicalAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_instance_id: str
    source_key: str | None = None
    source_type: str | None = None
    kind: AlertKind
    category: AlertCategory
    label: str
    summary: str | None = None
    severity: AlertSeverity
    active: bool = True
    first_seen_tick: int
    last_seen_tick: int
    first_seen_wall_time: datetime
    last_seen_wall_time: datetime
    resolved_tick: int | None = None
    affected_pawn_ids: list[int] = Field(default_factory=list)
    affected_entity_ids: list[int] = Field(default_factory=list)
    map_id: int | None = None
    actionable: bool = False
    lethal_risk: bool = False
    source_confidence: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    fingerprint: str = ""
    lifecycle_state: AlertLifecycleState = AlertLifecycleState.NEW
    occurrence_count: int = 1

    @field_validator("affected_pawn_ids", "affected_entity_ids")
    @classmethod
    def _int_ids(cls, value: list[int]) -> list[int]:
        out: list[int] = []
        for item in value:
            if isinstance(item, bool):
                continue
            if isinstance(item, int):
                out.append(item)
        return out


class AlertRoutingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_instance_id: str
    controller_priority: int
    wake_reflex: bool = False
    wake_needle: bool = False
    request_commander_review: bool = False
    request_grand_review: bool = False
    operational_domain: str | None = None


class AlertPanelProjection(BaseModel):
    """Compact dashboard / live snapshot block."""

    model_config = ConfigDict(extra="forbid")

    active: list[dict[str, Any]] = Field(default_factory=list)
    critical_count: int = 0
    warning_count: int = 0
    watch_count: int = 0
    unknown_count: int = 0
    clear: bool = True


class EpochAlertSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counts_by_kind: dict[str, int] = Field(default_factory=dict)
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    max_severity: int = 0
    critical_durations_ticks: dict[str, int] = Field(default_factory=dict)
    repeated_kinds: list[str] = Field(default_factory=list)
    unresolved_at_end: list[str] = Field(default_factory=list)
    strategic_lessons: list[str] = Field(default_factory=list)
    summary_lines: list[str] = Field(default_factory=list)


class GrandAlertSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_days: int = 120
    top_repeated_families: list[tuple[str, int]] = Field(default_factory=list)
    critical_incident_counts: dict[str, int] = Field(default_factory=dict)
    average_duration_ticks: float = 0.0
    longest_duration_ticks: int = 0
    chronic_problems: list[str] = Field(default_factory=list)
    phase_trends: dict[str, dict[str, int]] = Field(default_factory=dict)
    summary_lines: list[str] = Field(default_factory=list)


class AlertAnalytics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alerts_per_day: float = 0.0
    alerts_per_20_day_epoch: float = 0.0
    critical_alert_ticks: int = 0
    mean_alert_duration_ticks: float = 0.0
    reopen_count: int = 0
    severity_escalation_count: int = 0
    category_counts: dict[str, int] = Field(default_factory=dict)


# Alerts whose targets are dying pawns. A drafted target with no attacker must stand down.
LETHAL_NEEDS_KINDS = frozenset(
    {
        AlertKind.STARVATION,
        AlertKind.EXHAUSTION,
        AlertKind.NEEDS_TREATMENT,
        AlertKind.MEDICAL_REQUIRED,
        AlertKind.COLONIST_DOWNED,
        AlertKind.RESCUE_REQUIRED,
        AlertKind.MEDICAL_EMERGENCY,
        AlertKind.BLEEDING,
    }
)
THREAT_KINDS = frozenset(
    {
        AlertKind.RAID,
        AlertKind.MANHUNTER,
        AlertKind.HOSTILE_PRESENT,
        AlertKind.ACTIVE_EXTERNAL_THREAT,
        AlertKind.ACTIVE_LOCAL_THREAT,
        AlertKind.ANOMALY_THREAT,
    }
)
CRITICAL_REFLEX_KINDS = frozenset(
    {
        AlertKind.STARVATION,
        AlertKind.BLEEDING,
        AlertKind.FIRE_ACTIVE,
        AlertKind.FIRE,
        AlertKind.LETHAL_HEAT,
        AlertKind.LETHAL_COLD,
        AlertKind.COLONIST_DOWNED,
        AlertKind.RESCUE_REQUIRED,
        AlertKind.RAID,
        AlertKind.MANHUNTER,
        AlertKind.HOSTILE_PRESENT,
        AlertKind.ACTIVE_EXTERNAL_THREAT,
        AlertKind.MEDICAL_EMERGENCY,
    }
)

KIND_CATEGORY: dict[AlertKind, AlertCategory] = {
    AlertKind.STARVATION: AlertCategory.SURVIVAL,
    AlertKind.FOOD_LOW: AlertCategory.FOOD,
    AlertKind.NO_FOOD_SOURCE: AlertCategory.FOOD,
    AlertKind.LOW_FOOD: AlertCategory.FOOD,
    AlertKind.EXHAUSTION: AlertCategory.SURVIVAL,
    AlertKind.BLEEDING: AlertCategory.MEDICAL,
    AlertKind.NEEDS_TREATMENT: AlertCategory.MEDICAL,
    AlertKind.MEDICAL_REQUIRED: AlertCategory.MEDICAL,
    AlertKind.INFECTION: AlertCategory.MEDICAL,
    AlertKind.MEDICAL_EMERGENCY: AlertCategory.MEDICAL,
    AlertKind.NO_DOCTOR: AlertCategory.MEDICAL,
    AlertKind.HOSTILE_PRESENT: AlertCategory.COMBAT,
    AlertKind.RAID: AlertCategory.COMBAT,
    AlertKind.MANHUNTER: AlertCategory.COMBAT,
    AlertKind.ACTIVE_EXTERNAL_THREAT: AlertCategory.COMBAT,
    AlertKind.ACTIVE_LOCAL_THREAT: AlertCategory.COMBAT,
    AlertKind.COLONIST_DOWNED: AlertCategory.MEDICAL,
    AlertKind.RESCUE_REQUIRED: AlertCategory.MEDICAL,
    AlertKind.COLONIST_KIDNAPPED: AlertCategory.COMBAT,
    AlertKind.FIRE_ACTIVE: AlertCategory.FIRE,
    AlertKind.FIRE: AlertCategory.FIRE,
    AlertKind.LETHAL_HEAT: AlertCategory.TEMPERATURE,
    AlertKind.LETHAL_COLD: AlertCategory.TEMPERATURE,
    AlertKind.TEMPERATURE: AlertCategory.TEMPERATURE,
    AlertKind.MENTAL_BREAK_RISK: AlertCategory.MOOD,
    AlertKind.EXTREME_BREAK_RISK: AlertCategory.MOOD,
    AlertKind.MAJOR_BREAK_RISK: AlertCategory.MOOD,
    AlertKind.BREAK_RISK: AlertCategory.MOOD,
    AlertKind.POWER_SHORTAGE: AlertCategory.POWER,
    AlertKind.POWER_FAILURE: AlertCategory.POWER,
    AlertKind.PRISON_BREAK_RISK: AlertCategory.PRISONER,
    AlertKind.QUEST_AVAILABLE: AlertCategory.QUEST,
    AlertKind.RESEARCH_FINISHED: AlertCategory.RESEARCH,
    AlertKind.SOLAR_FLARE: AlertCategory.ENVIRONMENT,
    AlertKind.TOXIC_FALLOUT: AlertCategory.ENVIRONMENT,
    AlertKind.ECLIPSE: AlertCategory.ENVIRONMENT,
    AlertKind.ANOMALY_THREAT: AlertCategory.ANOMALY,
    AlertKind.BLOCKING_DIALOG: AlertCategory.UI_BLOCKER,
    AlertKind.BLOCKING_DIALOG_UNKNOWN: AlertCategory.UI_BLOCKER,
    AlertKind.IDLE: AlertCategory.PAWN,
    AlertKind.UNBURIED: AlertCategory.PAWN,
    AlertKind.OTHER: AlertCategory.UNKNOWN,
    AlertKind.UNKNOWN_RIMWORLD_ALERT: AlertCategory.UNKNOWN,
    AlertKind.NEEDLE_FALLBACK_ACTIVE: AlertCategory.SYSTEM,
    AlertKind.COMMANDER_UNAVAILABLE: AlertCategory.SYSTEM,
    AlertKind.GRAND_STRATEGIST_UNAVAILABLE: AlertCategory.SYSTEM,
    AlertKind.RIMAPI_DISCONNECTED: AlertCategory.SYSTEM,
    AlertKind.SAVE_FAILED: AlertCategory.SYSTEM,
    AlertKind.STALE_OBSERVATION: AlertCategory.SYSTEM,
}

DEFAULT_SEVERITY: dict[AlertKind, AlertSeverity] = {
    AlertKind.STARVATION: AlertSeverity.CRITICAL,
    AlertKind.FOOD_LOW: AlertSeverity.WATCH,
    AlertKind.NO_FOOD_SOURCE: AlertSeverity.WARNING,
    AlertKind.LOW_FOOD: AlertSeverity.WATCH,
    AlertKind.EXHAUSTION: AlertSeverity.DANGER,
    AlertKind.BLEEDING: AlertSeverity.CRITICAL,
    AlertKind.NEEDS_TREATMENT: AlertSeverity.DANGER,
    AlertKind.MEDICAL_REQUIRED: AlertSeverity.DANGER,
    AlertKind.INFECTION: AlertSeverity.DANGER,
    AlertKind.MEDICAL_EMERGENCY: AlertSeverity.CRITICAL,
    AlertKind.NO_DOCTOR: AlertSeverity.WARNING,
    AlertKind.HOSTILE_PRESENT: AlertSeverity.DANGER,
    AlertKind.RAID: AlertSeverity.CRITICAL,
    AlertKind.MANHUNTER: AlertSeverity.CRITICAL,
    AlertKind.ACTIVE_EXTERNAL_THREAT: AlertSeverity.CRITICAL,
    AlertKind.ACTIVE_LOCAL_THREAT: AlertSeverity.DANGER,
    AlertKind.COLONIST_DOWNED: AlertSeverity.CRITICAL,
    AlertKind.RESCUE_REQUIRED: AlertSeverity.CRITICAL,
    AlertKind.COLONIST_KIDNAPPED: AlertSeverity.CRITICAL,
    AlertKind.FIRE_ACTIVE: AlertSeverity.CRITICAL,
    AlertKind.FIRE: AlertSeverity.CRITICAL,
    AlertKind.LETHAL_HEAT: AlertSeverity.CRITICAL,
    AlertKind.LETHAL_COLD: AlertSeverity.CRITICAL,
    AlertKind.TEMPERATURE: AlertSeverity.WARNING,
    AlertKind.MENTAL_BREAK_RISK: AlertSeverity.WARNING,
    AlertKind.EXTREME_BREAK_RISK: AlertSeverity.DANGER,
    AlertKind.MAJOR_BREAK_RISK: AlertSeverity.DANGER,
    AlertKind.BREAK_RISK: AlertSeverity.WARNING,
    AlertKind.POWER_SHORTAGE: AlertSeverity.WARNING,
    AlertKind.POWER_FAILURE: AlertSeverity.DANGER,
    AlertKind.PRISON_BREAK_RISK: AlertSeverity.WARNING,
    AlertKind.QUEST_AVAILABLE: AlertSeverity.NOTICE,
    AlertKind.RESEARCH_FINISHED: AlertSeverity.NOTICE,
    AlertKind.SOLAR_FLARE: AlertSeverity.WARNING,
    AlertKind.TOXIC_FALLOUT: AlertSeverity.DANGER,
    AlertKind.ECLIPSE: AlertSeverity.WATCH,
    AlertKind.ANOMALY_THREAT: AlertSeverity.DANGER,
    AlertKind.BLOCKING_DIALOG: AlertSeverity.WARNING,
    AlertKind.BLOCKING_DIALOG_UNKNOWN: AlertSeverity.CRITICAL,
    AlertKind.IDLE: AlertSeverity.INFO,
    AlertKind.UNBURIED: AlertSeverity.NOTICE,
    AlertKind.OTHER: AlertSeverity.WATCH,
    AlertKind.UNKNOWN_RIMWORLD_ALERT: AlertSeverity.WATCH,
    AlertKind.NEEDLE_FALLBACK_ACTIVE: AlertSeverity.WARNING,
    AlertKind.COMMANDER_UNAVAILABLE: AlertSeverity.WARNING,
    AlertKind.GRAND_STRATEGIST_UNAVAILABLE: AlertSeverity.WARNING,
    AlertKind.RIMAPI_DISCONNECTED: AlertSeverity.CRITICAL,
    AlertKind.SAVE_FAILED: AlertSeverity.CRITICAL,
    AlertKind.STALE_OBSERVATION: AlertSeverity.WARNING,
}
