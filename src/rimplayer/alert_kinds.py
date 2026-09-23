"""Backward-compatible re-exports. Prefer `rimplayer.alerts`."""

from __future__ import annotations

from rimplayer.alerts.models import LETHAL_NEEDS_KINDS, THREAT_KINDS, AlertKind
from rimplayer.alerts.normalizer import alert_label, classify_label, int_targets

__all__ = [
    "LETHAL_NEEDS_KINDS",
    "THREAT_KINDS",
    "AlertKind",
    "alert_label",
    "classify_label",
    "int_targets",
]
