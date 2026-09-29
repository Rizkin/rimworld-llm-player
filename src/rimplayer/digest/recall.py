"""Critical-information recall oracle for the digest ablation (offline evaluation only).

``critical_facts`` derives the safety-critical facts from DigestInputs (ground truth). ``digest_recall`` checks
them structurally on a StrategicDigest; ``packet_recall`` checks them by text search on a recorded Council
request (the pre-Phase-4 packet), so both are measured against the same snapshot.
"""

from __future__ import annotations

import re

from rimplayer.digest.builder import (
    DIALOG_KINDS,
    FIRE_KINDS,
    HOSTILE_KINDS,
    MEDICAL_CRITICAL_KINDS,
    STARVATION_KINDS,
    TEMPERATURE_KINDS,
)
from rimplayer.digest.models import DigestInputs, StrategicDigest

CRITICAL_SEVERITY = 60
HIGH_SEVERITY = 50

SAFETY_FACTS: tuple[str, ...] = (
    "FIRE",
    "HOSTILES",
    "STARVATION",
    "FOOD_CRITICAL",
    "DOWNED",
    "MEDICAL",
    "DIALOG",
    "TEMPERATURE",
    "COMMITMENTS_OPEN",
)

_ALERT_FLAG = {
    **{kind: "FIRE" for kind in FIRE_KINDS},
    **{kind: "HOSTILES" for kind in HOSTILE_KINDS},
    **{kind: "STARVATION" for kind in STARVATION_KINDS},
    **{kind: "MEDICAL" for kind in MEDICAL_CRITICAL_KINDS},
    **{kind: "DIALOG" for kind in DIALOG_KINDS},
    **{kind: "TEMPERATURE" for kind in TEMPERATURE_KINDS},
}


def critical_facts(inputs: DigestInputs, *, min_alert_severity: int = CRITICAL_SEVERITY) -> set[str]:
    s = inputs.scalars
    kinds = {a.kind for a in inputs.alerts}
    facts: set[str] = set()
    if s.fire_emergency or kinds & FIRE_KINDS:
        facts.add("FIRE")
    if (s.hostile_count or 0) > 0 or s.under_attack or kinds & HOSTILE_KINDS:
        facts.add("HOSTILES")
    if (s.starving or 0) > 0 or kinds & STARVATION_KINDS:
        facts.add("STARVATION")
    if s.food_days is not None and s.food_days < 1.0:
        facts.add("FOOD_CRITICAL")
    if (s.downed or 0) > 0 or "COLONIST_DOWNED" in kinds:
        facts.add("DOWNED")
    if (s.bleeding or 0) > 0 or kinds & {"MEDICAL_EMERGENCY", "BLEEDING"}:
        facts.add("MEDICAL")
    open_dialogs = [d for d in inputs.dialogs if d.status.upper() not in _DIALOG_CLOSED]
    if inputs.blocking_windows > 0 or kinds & DIALOG_KINDS or open_dialogs:
        facts.add("DIALOG")
    if s.temperature_emergency or kinds & TEMPERATURE_KINDS:
        facts.add("TEMPERATURE")
    if any(c.status.upper() in ("PLANNED", "ACTIVE", "BLOCKED") for c in inputs.commitments):
        facts.add("COMMITMENTS_OPEN")
    for alert in inputs.alerts:
        if alert.severity >= min_alert_severity:
            facts.add(f"ALERT:{alert.kind}")
    return facts


_DIALOG_CLOSED = frozenset({"RESOLVED", "CLOSED", "DISMISSED", "AUTO_RESOLVED"})


def digest_recall(digest: StrategicDigest, facts: set[str]) -> dict[str, bool]:
    s = digest.safety
    alert_keys = {a.key for a in digest.alerts}
    population = digest.domains[[d.domain.value for d in digest.domains].index("population")].summary
    flags = {
        "FIRE": s.fire,
        "HOSTILES": s.hostiles > 0 or s.under_attack,
        "STARVATION": s.starvation,
        "FOOD_CRITICAL": s.food_critical,
        "DOWNED": s.downed > 0 or s.medical_emergency,
        "MEDICAL": s.medical_emergency,
        "DIALOG": s.blocking_dialog,
        "TEMPERATURE": s.temperature_emergency,
        "COMMITMENTS_OPEN": digest.commitment_counts.open > 0,
    }
    out: dict[str, bool] = {}
    for fact in sorted(facts):
        if fact in flags:
            out[fact] = flags[fact]
            continue
        kind = fact.split(":", 1)[1]
        mapped = _ALERT_FLAG.get(kind)
        covered = kind in alert_keys or (mapped is not None and flags[mapped])
        if not covered and kind.endswith("BREAK_RISK"):
            covered = kind.split("_")[0].lower() in population
        out[fact] = covered
    return out


def _any_number(pattern: str, text: str, predicate: object) -> bool:
    for match in re.finditer(pattern, text):
        try:
            value = float(match.group(1))
        except (TypeError, ValueError):
            continue
        if callable(predicate) and predicate(value):
            return True
    return False


_PACKET_PATTERNS = {
    "FIRE": r"\bfires?\b|fire_active|fire!",
    "HOSTILES": r"hostile_count=[1-9]|\b[1-9]\d* hostiles|hostiles present: true|under attack|\braid\b|manhunter",
    "STARVATION": r"starv",
    "DOWNED": r"downed[^0-9a-z]{0,3}[1-9]|\b[1-9]\d* downed|colonist_downed|incapacitated",
    "MEDICAL": r"medical[ _]emergency|bleeding[=: ]+[1-9]|\bbleeding\b(?![=: ]*0)",
    "DIALOG": r"dialog",
    "TEMPERATURE": r"lethal[ _](cold|heat)|heatstroke|hypothermia|temperature[ _]emergency",
    "COMMITMENTS_OPEN": r"commitment",
}


def packet_recall(text: str, facts: set[str], inputs: DigestInputs) -> dict[str, bool]:
    """Text-search recall on a recorded Council request user message (case-insensitive)."""
    low = text.lower()
    labels: dict[str, set[str]] = {}
    for alert in inputs.alerts:
        labels.setdefault(alert.kind, set()).add(alert.label.lower())
    out: dict[str, bool] = {}
    for fact in sorted(facts):
        if fact == "FOOD_CRITICAL":
            out[fact] = (
                _any_number(r"food_days=(-?\d+(?:\.\d+)?)", low, lambda v: v < 1.0)
                or _any_number(r"(-?\d+(?:\.\d+)?) days of food", low, lambda v: v < 1.0)
                or "starv" in low
            )
        elif fact in _PACKET_PATTERNS:
            out[fact] = re.search(_PACKET_PATTERNS[fact], low) is not None
        else:
            kind = fact.split(":", 1)[1]
            hit = kind.lower() in low or any(lbl and lbl in low for lbl in labels.get(kind, set()))
            mapped = _ALERT_FLAG.get(kind)
            if not hit and mapped is not None:
                hit = re.search(_PACKET_PATTERNS[mapped], low) is not None
            out[fact] = hit
    return out


def recall_ratio(result: dict[str, bool]) -> float:
    return 1.0 if not result else sum(result.values()) / len(result)
