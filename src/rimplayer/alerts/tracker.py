"""Alert lifecycle tracker: normalize once, persist transitions, feed AI layers.

100 identical polls → one active row. Events only on meaningful transitions.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from rimplayer.alerts.models import (
    LETHAL_NEEDS_KINDS,
    THREAT_KINDS,
    AlertEventType,
    AlertKind,
    AlertLifecycleState,
    AlertPanelProjection,
    AlertSeverity,
    CanonicalAlert,
)
from rimplayer.alerts.normalizer import AlertNormalizer, classify_label, int_targets
from rimplayer.alerts.routing import route_alert
from rimplayer.alerts.severity import severity_name
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState

PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def normalize_alert(row: object) -> dict[str, Any] | None:
    """Legacy dict shape used by planner/reflex helpers."""
    if not isinstance(row, dict):
        return None
    label = str(row.get("label") or "").strip()
    if not label:
        return None
    targets = row.get("targets")
    return {
        "label": label,
        "kind": classify_label(label).value,
        "priority": str(row.get("priority") or "").strip() or None,
        "explanation": str(row.get("explanation") or "").strip() or None,
        "targets": list(targets) if isinstance(targets, list) else [],
        "target_pawn_ids": int_targets(targets),
    }


def active_alerts(state: ColonyState) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for row in state.alerts:
        item = normalize_alert(row)
        if item is None or item["label"] in seen:
            continue
        seen[item["label"]] = item
    return sorted(
        seen.values(),
        key=lambda a: (PRIORITY_ORDER.get(str(a["priority"] or "").lower(), 9), a["label"]),
    )


def alerts_of_kind(state: ColonyState, kinds: frozenset[AlertKind] | set[AlertKind]) -> list[dict[str, Any]]:
    wanted = {k.value for k in kinds}
    return [a for a in active_alerts(state) if a["kind"] in wanted]


def lethal_needs_targets(state: ColonyState) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    living_ids = [int(p.get("id") or p.get("pawn_id") or 0) for p in state.living()]
    living_ids = [pid for pid in living_ids if pid]
    for alert in alerts_of_kind(state, LETHAL_NEEDS_KINDS):
        ids = alert["target_pawn_ids"] or living_ids
        for pid in ids:
            result.setdefault(pid, [])
            if alert["kind"] not in result[pid]:
                result[pid].append(alert["kind"])
    return result


def threat_alert_labels(state: ColonyState) -> list[str]:
    return [a["label"] for a in alerts_of_kind(state, THREAT_KINDS)]


def planner_alerts(state: ColonyState) -> list[dict[str, Any]]:
    return [
        {
            "kind": a["kind"],
            "label": a["label"],
            "priority": a["priority"],
            "targets": len(a["targets"]),
        }
        for a in active_alerts(state)
    ]


class AlertTracker:
    """Diff live alerts between polls; persist open/escalate/resolve/reopen only."""

    def __init__(
        self,
        ledger: Ledger | None,
        *,
        run_id: str | None = None,
        timeline_id: str | None = None,
        recent_window_ticks: int = 15000,
        normalizer: AlertNormalizer | None = None,
    ) -> None:
        self.ledger = ledger
        self.run_id = run_id
        self.timeline_id = timeline_id
        self.recent_window_ticks = recent_window_ticks
        self.normalizer = normalizer or AlertNormalizer()
        self._by_fingerprint: dict[str, CanonicalAlert] = {}
        self._recent: list[dict[str, Any]] = []
        self._wake_needle: list[CanonicalAlert] = []
        self.opened_count: dict[str, int] = {}
        self.active_ticks: dict[str, int] = {}
        self._kinds: dict[str, str] = {}
        self._opened_ticks: dict[str, int] = {}
        self._last_tick: int | None = None
        self.transitions: list[dict[str, Any]] = []

    @property
    def active_canonical(self) -> list[CanonicalAlert]:
        return [a for a in self._by_fingerprint.values() if a.active]

    def observe(self, state: ColonyState) -> list[dict[str, Any]]:
        tick = int(state.game_tick)
        day = int(state.day)
        food_days = float(state.derived.food_days) if state.derived else None
        starving = int(state.derived.starving_colonists) if state.derived else 0
        current = self.normalizer.normalize_many(
            list(state.alerts),
            map_id=state.map_id if isinstance(state.map_id, int) else None,
            game_tick=tick,
            food_days=food_days,
            starving_colonists=starving,
        )
        by_fp = {a.fingerprint: a for a in current}
        self._wake_needle = []
        if self._last_tick is not None and tick > self._last_tick:
            delta = tick - self._last_tick
            for alert in self._by_fingerprint.values():
                if alert.active:
                    key = alert.label
                    self.active_ticks[key] = self.active_ticks.get(key, 0) + delta

        for fp, incoming in by_fp.items():
            existing = self._by_fingerprint.get(fp)
            if existing is None or not existing.active:
                self._open(incoming, state, tick, day, reopen=existing is not None)
                continue
            # Same fingerprint still present: touch last_seen; escalate if severity rose.
            old_sev = existing.severity
            existing.last_seen_tick = tick
            existing.last_seen_wall_time = datetime.now(UTC)
            existing.occurrence_count += 1
            existing.affected_pawn_ids = incoming.affected_pawn_ids
            if incoming.severity > old_sev:
                existing.severity = incoming.severity
                existing.lifecycle_state = AlertLifecycleState.ESCALATED
                self._record_event(
                    existing,
                    AlertEventType.ESCALATED,
                    tick,
                    old_severity=old_sev,
                    new_severity=incoming.severity,
                )
                routing = route_alert(existing)
                if routing.wake_needle:
                    self._wake_needle.append(existing)
            elif incoming.severity < old_sev:
                existing.severity = incoming.severity
                existing.lifecycle_state = AlertLifecycleState.DEESCALATED
                self._record_event(
                    existing,
                    AlertEventType.DEESCALATED,
                    tick,
                    old_severity=old_sev,
                    new_severity=incoming.severity,
                )
            elif incoming.affected_pawn_ids != existing.affected_pawn_ids:
                if self.ledger is not None:
                    self.ledger.touch_alert(
                        existing.alert_instance_id,
                        game_tick=tick,
                        targets=incoming.affected_pawn_ids,
                        severity=int(existing.severity),
                    )
            else:
                if self.ledger is not None:
                    self.ledger.touch_alert(existing.alert_instance_id, game_tick=tick)

        for fp, existing in list(self._by_fingerprint.items()):
            if not existing.active or fp in by_fp:
                continue
            self._resolve(existing, tick)

        self._last_tick = tick
        self._trim_recent(tick)
        return active_alerts(state)

    def _open(
        self,
        incoming: CanonicalAlert,
        state: ColonyState,
        tick: int,
        day: int,
        *,
        reopen: bool,
    ) -> None:
        now = datetime.now(UTC)
        incoming.first_seen_tick = tick
        incoming.last_seen_tick = tick
        incoming.first_seen_wall_time = now
        incoming.last_seen_wall_time = now
        incoming.active = True
        incoming.lifecycle_state = AlertLifecycleState.REOPENED if reopen else AlertLifecycleState.NEW
        self.opened_count[incoming.label] = self.opened_count.get(incoming.label, 0) + 1
        self._opened_ticks[incoming.label] = tick
        self._kinds[incoming.label] = incoming.kind.value
        event = AlertEventType.REOPENED if reopen else AlertEventType.NEW
        if self.ledger is not None:
            alert_id = self.ledger.open_alert(
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                map_id=incoming.map_id if incoming.map_id is not None else state.map_id,
                label=incoming.label,
                kind=incoming.kind.value,
                priority=severity_name(incoming.severity),
                explanation=incoming.summary,
                targets=incoming.affected_pawn_ids,
                game_tick=tick,
                day=day,
                raw_payload=_raw_row(state, incoming.label),
                category=incoming.category.value,
                severity=int(incoming.severity),
                source_key=incoming.source_key,
                source_type=incoming.source_type,
                summary=incoming.summary,
                fingerprint=incoming.fingerprint,
                lifecycle_state=incoming.lifecycle_state.value,
                affected_entities=incoming.affected_entity_ids,
                metadata=incoming.metadata,
                actionable=incoming.actionable,
                lethal_risk=incoming.lethal_risk,
                source_confidence=incoming.source_confidence,
                alert_id=incoming.alert_instance_id,
            )
            incoming.alert_instance_id = alert_id
        self._by_fingerprint[incoming.fingerprint] = incoming
        if incoming.lifecycle_state is AlertLifecycleState.NEW:
            incoming.lifecycle_state = AlertLifecycleState.ACTIVE
        self._record_event(incoming, event, tick, new_severity=incoming.severity)
        if event is AlertEventType.NEW:
            self._record_event(incoming, AlertEventType.ACTIVE, tick, new_severity=incoming.severity)
        routing = route_alert(incoming)
        if routing.wake_needle:
            self._wake_needle.append(incoming)
        self._recent.append(
            {
                "kind": incoming.kind.value,
                "label": incoming.label,
                "event": event.value,
                "tick": tick,
            }
        )

    def _resolve(self, alert: CanonicalAlert, tick: int) -> None:
        alert.active = False
        alert.resolved_tick = tick
        alert.last_seen_tick = tick
        alert.lifecycle_state = AlertLifecycleState.RESOLVED
        if self.ledger is not None:
            self.ledger.clear_alert(alert.alert_instance_id, game_tick=tick)
        self._record_event(alert, AlertEventType.RESOLVED, tick, old_severity=alert.severity)
        routing = route_alert(alert)
        if routing.wake_needle or alert.severity >= AlertSeverity.WARNING:
            self._wake_needle.append(alert)
        self._recent.append(
            {
                "kind": alert.kind.value,
                "label": alert.label,
                "event": "CLEARED",
                "tick": tick,
            }
        )

    def _record_event(
        self,
        alert: CanonicalAlert,
        event_type: AlertEventType,
        tick: int,
        *,
        old_severity: AlertSeverity | None = None,
        new_severity: AlertSeverity | None = None,
    ) -> None:
        row = {
            "alert_instance_id": alert.alert_instance_id,
            "kind": alert.kind.value,
            "event_type": event_type.value,
            "tick": tick,
            "old_severity": None if old_severity is None else int(old_severity),
            "new_severity": None if new_severity is None else int(new_severity),
        }
        self.transitions.append(row)
        if self.ledger is not None:
            self.ledger.record_alert_event(
                alert_instance_id=alert.alert_instance_id,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                game_tick=tick,
                event_type=event_type.value,
                old_severity=None if old_severity is None else int(old_severity),
                new_severity=None if new_severity is None else int(new_severity),
                handler=None,
                result=None,
            )

    def needle_wakeups(self) -> list[CanonicalAlert]:
        """Alerts that should wake Needle this poll (NEW / severity ↑ / relevant resolve)."""
        return list(self._wake_needle)

    def consume_needle_wakeups(self) -> list[CanonicalAlert]:
        items = list(self._wake_needle)
        self._wake_needle.clear()
        return items

    def panel_projection(self) -> AlertPanelProjection:
        active = self.active_canonical
        critical = sum(1 for a in active if a.severity >= AlertSeverity.CRITICAL)
        warning = sum(1 for a in active if AlertSeverity.WARNING <= a.severity < AlertSeverity.CRITICAL)
        watch = sum(1 for a in active if AlertSeverity.WATCH <= a.severity < AlertSeverity.WARNING)
        unknown = sum(1 for a in active if a.kind is AlertKind.UNKNOWN_RIMWORLD_ALERT)
        compact = [
            {
                "alert_instance_id": a.alert_instance_id,
                "kind": a.kind.value,
                "category": a.category.value,
                "label": a.label,
                "severity": severity_name(a.severity),
                "severity_value": int(a.severity),
                "age_ticks": max(0, a.last_seen_tick - a.first_seen_tick),
            }
            for a in sorted(active, key=lambda x: (-int(x.severity), x.first_seen_tick))
        ][:20]
        return AlertPanelProjection(
            active=compact,
            critical_count=critical,
            warning_count=warning,
            watch_count=watch,
            unknown_count=unknown,
            clear=not active,
        )

    def _trim_recent(self, tick: int) -> None:
        floor = tick - self.recent_window_ticks
        self._recent = [r for r in self._recent if int(r["tick"]) >= floor][-50:]

    def close(self, game_tick: int) -> None:
        for alert in list(self._by_fingerprint.values()):
            if alert.active:
                self._resolve(alert, game_tick)

    def age_ticks(self, label: str, now_tick: int) -> int | None:
        opened = self._opened_ticks.get(label)
        if opened is None:
            return None
        active = any(a.active and a.label == label for a in self._by_fingerprint.values())
        if not active:
            return None
        return max(0, now_tick - opened)

    def planner_view(self, state: ColonyState) -> dict[str, Any]:
        tick = int(state.game_tick)
        active = [
            {
                "kind": a.kind.value,
                "priority": severity_name(a.severity),
                "targets": a.affected_pawn_ids,
                "age_ticks": max(0, tick - a.first_seen_tick),
                "severity": severity_name(a.severity),
                "category": a.category.value,
            }
            for a in sorted(self.active_canonical, key=lambda x: (-int(x.severity), x.first_seen_tick))
            if a.kind is not AlertKind.UNKNOWN_RIMWORLD_ALERT
            or a.severity >= AlertSeverity.WARNING
        ][:12]
        recent = [
            {
                "kind": r["kind"],
                "event": r["event"],
                "ticks_ago": max(0, tick - int(r["tick"])),
            }
            for r in self._recent
            if r["event"] in {"CLEARED", "RESOLVED"}
            or not any(a.active and a.label == r["label"] for a in self._by_fingerprint.values())
        ][-8:]
        return {"active_alerts": active, "recent_alert_transitions": recent}

    def summary(self) -> dict[str, Any]:
        labels = sorted(set(self.opened_count) | set(self.active_ticks))
        return {
            label: {
                "kind": self._kinds.get(label, AlertKind.UNKNOWN_RIMWORLD_ALERT.value),
                "opened": self.opened_count.get(label, 0),
                "active_ticks": self.active_ticks.get(label, 0),
            }
            for label in labels
        }


def _raw_row(state: ColonyState, label: str) -> str | None:
    for row in state.alerts:
        if isinstance(row, dict) and str(row.get("label") or "").strip() == label:
            try:
                return json.dumps(row, ensure_ascii=False, default=str)[:4000]
            except (TypeError, ValueError):
                return None
    return None
