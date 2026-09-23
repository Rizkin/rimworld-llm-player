"""Canonical alert pipeline: normalize → persist → route → AI / dashboard / reports.

Heavy tracker helpers load lazily so `rimplayer.state` can import alert kinds without a cycle.
"""

from __future__ import annotations

from typing import Any

from rimplayer.alerts.models import (
    CRITICAL_REFLEX_KINDS,
    DEFAULT_SEVERITY,
    KIND_CATEGORY,
    LETHAL_NEEDS_KINDS,
    THREAT_KINDS,
    AlertAnalytics,
    AlertCategory,
    AlertEventType,
    AlertKind,
    AlertLifecycleState,
    AlertPanelProjection,
    AlertRoutingDecision,
    AlertSeverity,
    CanonicalAlert,
    EpochAlertSummary,
    GrandAlertSummary,
)
from rimplayer.alerts.normalizer import (
    AlertNormalizer,
    alert_label,
    classify_label,
    classify_source,
    fingerprint_for,
    int_targets,
)
from rimplayer.alerts.routing import domain_for_alert, route_alert
from rimplayer.alerts.severity import escalate_severity, never_suppress, severity_name
from rimplayer.alerts.summaries import (
    build_alert_analytics,
    build_epoch_alert_summary,
    build_grand_alert_summary,
    compact_alert_line,
    needle_alert_lines,
    report_alert_stats,
)

__all__ = [
    "CRITICAL_REFLEX_KINDS",
    "DEFAULT_SEVERITY",
    "KIND_CATEGORY",
    "LETHAL_NEEDS_KINDS",
    "THREAT_KINDS",
    "AlertAnalytics",
    "AlertCategory",
    "AlertEventType",
    "AlertKind",
    "AlertLifecycleState",
    "AlertNormalizer",
    "AlertPanelProjection",
    "AlertRoutingDecision",
    "AlertSeverity",
    "AlertTracker",
    "CanonicalAlert",
    "EpochAlertSummary",
    "GrandAlertSummary",
    "active_alerts",
    "alert_label",
    "alerts_of_kind",
    "build_alert_analytics",
    "build_epoch_alert_summary",
    "build_grand_alert_summary",
    "classify_label",
    "classify_source",
    "compact_alert_line",
    "domain_for_alert",
    "escalate_severity",
    "fingerprint_for",
    "int_targets",
    "lethal_needs_targets",
    "needle_alert_lines",
    "never_suppress",
    "normalize_alert",
    "planner_alerts",
    "report_alert_stats",
    "route_alert",
    "severity_name",
    "threat_alert_labels",
]

_LAZY = {
    "AlertTracker",
    "active_alerts",
    "alerts_of_kind",
    "lethal_needs_targets",
    "normalize_alert",
    "planner_alerts",
    "threat_alert_labels",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        from rimplayer.alerts import tracker as _tracker

        value = getattr(_tracker, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
