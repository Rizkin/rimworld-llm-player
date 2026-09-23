"""Deterministic raw-alert → CanonicalAlert normalization.

Prefer source keys when present. Fall back to versioned English label substrings
observed on RIMAPI 1.10.0 / RimWorld 1.5.4063. Unknown labels persist as
UNKNOWN_RIMWORLD_ALERT — never discarded.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from rimplayer.alerts.models import (
    DEFAULT_SEVERITY,
    KIND_CATEGORY,
    AlertCategory,
    AlertKind,
    AlertLifecycleState,
    AlertSeverity,
    CanonicalAlert,
)
from rimplayer.alerts.severity import escalate_severity

# First match wins against the lower-cased label (and optional source key).
_KIND_PATTERNS: tuple[tuple[AlertKind, tuple[str, ...]], ...] = (
    (AlertKind.STARVATION, ("starvation",)),
    (AlertKind.EXHAUSTION, ("exhaustion",)),
    (AlertKind.COLONIST_DOWNED, ("needs rescue", "colonist downed")),
    (AlertKind.NEEDS_TREATMENT, ("medical treatment needed", "need doctor", "needs treatment")),
    (AlertKind.BLEEDING, ("bleeding",)),
    (AlertKind.INFECTION, ("infection",)),
    (AlertKind.MEDICAL_EMERGENCY, ("medical emergency",)),
    (AlertKind.NO_DOCTOR, ("no doctor",)),
    (AlertKind.MANHUNTER, ("manhunter",)),
    (AlertKind.RAID, ("raid", "siege", "infestation")),
    (AlertKind.HOSTILE_PRESENT, ("predator", "being hunted", "hunting colonist")),
    (AlertKind.FIRE_ACTIVE, ("fire",)),
    (AlertKind.FOOD_LOW, ("low food",)),
    (AlertKind.NO_FOOD_SOURCE, ("need meal source",)),
    (AlertKind.LETHAL_COLD, ("hypothermia",)),
    (AlertKind.LETHAL_HEAT, ("heatstroke",)),
    (AlertKind.EXTREME_BREAK_RISK, ("extreme break",)),
    (AlertKind.MAJOR_BREAK_RISK, ("major break",)),
    (AlertKind.MENTAL_BREAK_RISK, ("break risk",)),
    (AlertKind.POWER_FAILURE, ("power failure", "no power")),
    (AlertKind.POWER_SHORTAGE, ("power shortage", "low power")),
    (AlertKind.PRISON_BREAK_RISK, ("prison break",)),
    (AlertKind.QUEST_AVAILABLE, ("quest",)),
    (AlertKind.RESEARCH_FINISHED, ("research finished", "research completed")),
    (AlertKind.SOLAR_FLARE, ("solar flare",)),
    (AlertKind.TOXIC_FALLOUT, ("toxic fallout",)),
    (AlertKind.ECLIPSE, ("eclipse",)),
    (AlertKind.ANOMALY_THREAT, ("anomaly", "entity", "metalhorror", "gorehulk")),
    (AlertKind.BLOCKING_DIALOG, ("blocking dialog",)),
    (AlertKind.IDLE, ("idle",)),
    (AlertKind.UNBURIED, ("unburied",)),
    (AlertKind.COLONIST_KIDNAPPED, ("kidnapped",)),
)

_SYSTEM_KEYS: dict[str, AlertKind] = {
    "NEEDLE_FALLBACK_ACTIVE": AlertKind.NEEDLE_FALLBACK_ACTIVE,
    "COMMANDER_UNAVAILABLE": AlertKind.COMMANDER_UNAVAILABLE,
    "GRAND_STRATEGIST_UNAVAILABLE": AlertKind.GRAND_STRATEGIST_UNAVAILABLE,
    "RIMAPI_DISCONNECTED": AlertKind.RIMAPI_DISCONNECTED,
    "SAVE_FAILED": AlertKind.SAVE_FAILED,
    "STALE_OBSERVATION": AlertKind.STALE_OBSERVATION,
    "BLOCKING_DIALOG_UNKNOWN": AlertKind.BLOCKING_DIALOG_UNKNOWN,
}


def int_targets(targets: object) -> list[int]:
    ids: list[int] = []
    if not isinstance(targets, list):
        return ids
    for item in targets:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            ids.append(item)
        elif isinstance(item, dict):
            raw = item.get("id") or item.get("pawn_id") or item.get("thing_id")
            if isinstance(raw, int) and not isinstance(raw, bool):
                ids.append(raw)
        elif isinstance(item, str) and item.isdigit():
            ids.append(int(item))
    return ids


def alert_label(row: object) -> str | None:
    if not isinstance(row, dict):
        return None
    label = str(row.get("label") or "").strip()
    return label or None


def classify_label(label: str) -> AlertKind:
    text = label.strip().lower()
    if not text:
        return AlertKind.UNKNOWN_RIMWORLD_ALERT
    for kind, needles in _KIND_PATTERNS:
        if any(needle in text for needle in needles):
            return kind
    return AlertKind.UNKNOWN_RIMWORLD_ALERT


def classify_source(source_key: str | None, label: str) -> AlertKind:
    if source_key:
        key = source_key.strip().upper()
        if key in _SYSTEM_KEYS:
            return _SYSTEM_KEYS[key]
        if key in AlertKind.__members__:
            return AlertKind[key]
        try:
            return AlertKind(source_key.strip())
        except ValueError:
            pass
    return classify_label(label)


def category_for(kind: AlertKind) -> AlertCategory:
    return KIND_CATEGORY.get(kind, AlertCategory.UNKNOWN)


def default_severity(kind: AlertKind) -> AlertSeverity:
    return DEFAULT_SEVERITY.get(kind, AlertSeverity.WATCH)


def fingerprint_for(
    *,
    kind: AlertKind,
    map_id: int | None,
    pawn_ids: list[int],
    entity_ids: list[int],
    source_key: str | None,
    params: str = "",
) -> str:
    """Stable identity. Poll timestamps and last_seen_tick are excluded."""
    parts = [
        kind.value,
        "" if map_id is None else str(map_id),
        ",".join(str(i) for i in sorted(set(pawn_ids))),
        ",".join(str(i) for i in sorted(set(entity_ids))),
        source_key or "",
        params,
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{kind.value}:{digest}"


def priority_to_severity(priority: str | None) -> AlertSeverity | None:
    if not priority:
        return None
    text = priority.strip().lower()
    mapping = {
        "critical": AlertSeverity.CRITICAL,
        "high": AlertSeverity.DANGER,
        "medium": AlertSeverity.WARNING,
        "low": AlertSeverity.WATCH,
        "info": AlertSeverity.INFO,
    }
    return mapping.get(text)


class AlertNormalizer:
    """Convert raw RIMAPI / Observer alert rows into CanonicalAlert instances."""

    def normalize_row(
        self,
        row: object,
        *,
        map_id: int | None = None,
        game_tick: int = 0,
        wall_time: datetime | None = None,
        food_days: float | None = None,
        starving_colonists: int = 0,
        source_type: str = "rimworld_ui",
        alert_instance_id: str | None = None,
    ) -> CanonicalAlert | None:
        if not isinstance(row, dict):
            return None
        label = str(row.get("label") or "").strip()
        source_key = _text(row.get("source_key") or row.get("type") or row.get("def_name"))
        if not label and not source_key:
            return None
        if not label:
            label = source_key or "unknown"
        kind = classify_source(source_key, label)
        if kind is AlertKind.BLOCKING_DIALOG or label.lower().startswith("blocking dialog"):
            kind = AlertKind.BLOCKING_DIALOG
            source_type = "blocking_dialog"
        category = category_for(kind)
        pawns = int_targets(row.get("targets") or row.get("affected_pawn_ids"))
        entities = int_targets(row.get("entity_ids") or row.get("affected_entity_ids") or row.get("cells"))
        base = default_severity(kind)
        from_ui = priority_to_severity(_text(row.get("priority")))
        if from_ui is not None and from_ui > base and kind is AlertKind.UNKNOWN_RIMWORLD_ALERT:
            base = from_ui
        severity = escalate_severity(
            kind,
            base,
            food_days=food_days,
            starving_colonists=starving_colonists,
            label=label,
        )
        now = wall_time or datetime.now(UTC)
        fp = fingerprint_for(
            kind=kind,
            map_id=map_id,
            pawn_ids=pawns,
            entity_ids=entities,
            source_key=source_key or label,
        )
        summary = _text(row.get("explanation") or row.get("summary"))
        if summary and len(summary) > 280:
            summary = summary[:279].rstrip() + "…"
        confidence = 0.95 if source_key else (0.85 if kind is not AlertKind.UNKNOWN_RIMWORLD_ALERT else 0.4)
        lethal = kind in {
            AlertKind.STARVATION,
            AlertKind.BLEEDING,
            AlertKind.MEDICAL_EMERGENCY,
            AlertKind.COLONIST_DOWNED,
            AlertKind.RESCUE_REQUIRED,
            AlertKind.FIRE_ACTIVE,
            AlertKind.FIRE,
            AlertKind.LETHAL_HEAT,
            AlertKind.LETHAL_COLD,
            AlertKind.RAID,
            AlertKind.MANHUNTER,
        }
        actionable = category not in {AlertCategory.UNKNOWN, AlertCategory.QUEST} or lethal
        return CanonicalAlert(
            alert_instance_id=alert_instance_id or str(uuid.uuid4()),
            source_key=source_key or label,
            source_type=source_type,
            kind=kind,
            category=category,
            label=label,
            summary=summary,
            severity=severity,
            active=True,
            first_seen_tick=game_tick,
            last_seen_tick=game_tick,
            first_seen_wall_time=now,
            last_seen_wall_time=now,
            affected_pawn_ids=pawns,
            affected_entity_ids=entities,
            map_id=map_id,
            actionable=actionable,
            lethal_risk=lethal,
            source_confidence=confidence,
            metadata={"raw_priority": _text(row.get("priority"))},
            fingerprint=fp,
            lifecycle_state=AlertLifecycleState.NEW,
        )

    def normalize_many(
        self,
        rows: list[Any],
        *,
        map_id: int | None = None,
        game_tick: int = 0,
        food_days: float | None = None,
        starving_colonists: int = 0,
    ) -> list[CanonicalAlert]:
        out: list[CanonicalAlert] = []
        seen: set[str] = set()
        for row in rows:
            alert = self.normalize_row(
                row,
                map_id=map_id,
                game_tick=game_tick,
                food_days=food_days,
                starving_colonists=starving_colonists,
            )
            if alert is None or alert.fingerprint in seen:
                continue
            seen.add(alert.fingerprint)
            out.append(alert)
        return out

    def system_alert(
        self,
        kind: AlertKind,
        *,
        label: str,
        game_tick: int = 0,
        summary: str | None = None,
        severity: AlertSeverity | None = None,
    ) -> CanonicalAlert:
        now = datetime.now(UTC)
        fp = fingerprint_for(
            kind=kind,
            map_id=None,
            pawn_ids=[],
            entity_ids=[],
            source_key=kind.value,
        )
        return CanonicalAlert(
            alert_instance_id=str(uuid.uuid4()),
            source_key=kind.value,
            source_type="controller_system",
            kind=kind,
            category=AlertCategory.SYSTEM,
            label=label,
            summary=summary,
            severity=severity or default_severity(kind),
            active=True,
            first_seen_tick=game_tick,
            last_seen_tick=game_tick,
            first_seen_wall_time=now,
            last_seen_wall_time=now,
            actionable=True,
            lethal_risk=kind in {AlertKind.RIMAPI_DISCONNECTED, AlertKind.SAVE_FAILED},
            source_confidence=1.0,
            fingerprint=fp,
            lifecycle_state=AlertLifecycleState.NEW,
        )


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
