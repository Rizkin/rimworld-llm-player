"""Alert summaries for Needle, Commander, Grand Strategy, and run reports."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from rimplayer.alerts.models import (
    AlertAnalytics,
    AlertCategory,
    AlertKind,
    AlertSeverity,
    CanonicalAlert,
    EpochAlertSummary,
    GrandAlertSummary,
)
from rimplayer.alerts.routing import domain_for_alert
from rimplayer.alerts.severity import severity_name

TICKS_PER_DAY = 60_000
MAX_NEEDLE_ALERT_LINES = 5


def compact_alert_line(alert: CanonicalAlert, *, now_tick: int | None = None) -> str:
    age = 0
    if now_tick is not None:
        age = max(0, now_tick - alert.first_seen_tick)
    elif alert.last_seen_tick >= alert.first_seen_tick:
        age = alert.last_seen_tick - alert.first_seen_tick
    age_days = age / TICKS_PER_DAY
    pawn = ""
    if alert.affected_pawn_ids:
        pawn = f" pawns={len(alert.affected_pawn_ids)}"
    status = "active" if alert.active else "resolved"
    return (
        f"ALERT {alert.kind.value.lower()} severity={severity_name(alert.severity)} "
        f"age={age_days:.2f}d{pawn} ({status})"
    )


def needle_alert_lines(
    alerts: list[CanonicalAlert],
    *,
    domain: str,
    now_tick: int | None = None,
    max_lines: int = MAX_NEEDLE_ALERT_LINES,
) -> list[str]:
    """Active critical + domain-relevant alerts only. Compact; budget-safe."""
    domain_name = domain if isinstance(domain, str) else str(getattr(domain, "value", domain))
    scored: list[tuple[int, CanonicalAlert]] = []
    for alert in alerts:
        if not alert.active and alert.lifecycle_state.value != "RESOLVED":
            continue
        alert_domain = domain_for_alert(alert)
        critical = alert.severity >= AlertSeverity.CRITICAL or alert.lethal_risk
        domain_ok = (
            alert_domain is None
            or alert_domain == domain_name
            or domain_name == "GENERAL"
        )
        if not critical and not domain_ok:
            continue
        if not alert.active and not critical:
            continue
        score = int(alert.severity) + (100 if critical else 0) + (50 if alert_domain == domain_name else 0)
        scored.append((score, alert))
    scored.sort(key=lambda item: (-item[0], item[1].first_seen_tick))
    lines: list[str] = []
    for _, alert in scored[:max_lines]:
        lines.append(compact_alert_line(alert, now_tick=now_tick))
    return lines


def build_epoch_alert_summary(
    rows: list[dict[str, Any]],
    *,
    epoch_start_tick: int,
    epoch_end_tick: int,
) -> EpochAlertSummary:
    in_window = [
        r
        for r in rows
        if _tick(r.get("first_seen_tick")) <= epoch_end_tick
        and (_tick(r.get("cleared_tick")) or epoch_end_tick) >= epoch_start_tick
    ]
    by_kind: Counter[str] = Counter()
    by_cat: Counter[str] = Counter()
    critical_durations: dict[str, int] = defaultdict(int)
    max_sev = 0
    unresolved: list[str] = []
    for row in in_window:
        kind = str(row.get("normalized_kind") or row.get("kind") or "UNKNOWN")
        cat = str(row.get("category") or _category_guess(kind))
        by_kind[kind] += 1
        by_cat[cat] += 1
        sev = int(row.get("severity") or 0)
        max_sev = max(max_sev, sev)
        start = max(_tick(row.get("first_seen_tick")), epoch_start_tick)
        end = _tick(row.get("cleared_tick")) or epoch_end_tick
        duration = max(0, end - start)
        if sev >= int(AlertSeverity.CRITICAL) or kind in {
            AlertKind.STARVATION.value,
            AlertKind.FIRE_ACTIVE.value,
            AlertKind.RAID.value,
        }:
            critical_durations[kind] += duration
        active = bool(row.get("active")) and row.get("cleared_tick") is None
        if active or (_tick(row.get("cleared_tick")) or 0) > epoch_end_tick:
            if kind not in unresolved:
                unresolved.append(kind)
    repeated = [kind for kind, count in by_kind.most_common() if count >= 2]
    lessons = _lessons(by_kind)
    lines = _epoch_lines(by_cat, by_kind, critical_durations)
    return EpochAlertSummary(
        counts_by_kind=dict(by_kind),
        counts_by_category=dict(by_cat),
        max_severity=max_sev,
        critical_durations_ticks=dict(critical_durations),
        repeated_kinds=repeated,
        unresolved_at_end=unresolved,
        strategic_lessons=lessons,
        summary_lines=lines,
    )


def build_grand_alert_summary(
    rows: list[dict[str, Any]],
    *,
    window_days: int = 120,
    end_tick: int | None = None,
) -> GrandAlertSummary:
    window_ticks = window_days * TICKS_PER_DAY
    end = end_tick if end_tick is not None else max((_tick(r.get("last_seen_tick")) for r in rows), default=0)
    start = max(0, end - window_ticks)
    in_window = [r for r in rows if _tick(r.get("first_seen_tick")) >= start]
    by_kind: Counter[str] = Counter()
    critical: Counter[str] = Counter()
    durations: list[int] = []
    phase: dict[str, Counter[str]] = defaultdict(Counter)
    for row in in_window:
        kind = str(row.get("normalized_kind") or row.get("kind") or "UNKNOWN")
        by_kind[kind] += 1
        sev = int(row.get("severity") or 0)
        if sev >= int(AlertSeverity.CRITICAL):
            critical[kind] += 1
        first = _tick(row.get("first_seen_tick"))
        cleared = _tick(row.get("cleared_tick")) or end
        durations.append(max(0, cleared - first))
        phase_idx = (first - start) // (20 * TICKS_PER_DAY)
        phase_key = f"d{phase_idx * 20}-{phase_idx * 20 + 20}"
        phase[phase_key][kind] += 1
    chronic = [
        kind
        for kind, count in by_kind.most_common()
        if count >= 3 or (kind in critical and critical[kind] >= 1 and count >= 2)
    ]
    avg = sum(durations) / len(durations) if durations else 0.0
    longest = max(durations) if durations else 0
    top = list(by_kind.most_common(8))
    lines = [f"{kind} {count} episodes" for kind, count in top[:6]]
    if chronic:
        lines.append("chronic: " + ", ".join(chronic[:5]))
    return GrandAlertSummary(
        window_days=window_days,
        top_repeated_families=top,
        critical_incident_counts=dict(critical),
        average_duration_ticks=avg,
        longest_duration_ticks=longest,
        chronic_problems=chronic,
        phase_trends={key: dict(val) for key, val in phase.items()},
        summary_lines=lines,
    )


def build_alert_analytics(rows: list[dict[str, Any]], *, span_ticks: int) -> AlertAnalytics:
    if span_ticks <= 0:
        span_ticks = 1
    days = span_ticks / TICKS_PER_DAY
    by_cat: Counter[str] = Counter()
    durations: list[int] = []
    critical_ticks = 0
    reopens = 0
    escalations = 0
    for row in rows:
        kind = str(row.get("normalized_kind") or "UNKNOWN")
        by_cat[str(row.get("category") or _category_guess(kind))] += 1
        first = _tick(row.get("first_seen_tick"))
        cleared = _tick(row.get("cleared_tick")) or first
        dur = max(0, cleared - first)
        durations.append(dur)
        if int(row.get("severity") or 0) >= int(AlertSeverity.CRITICAL):
            critical_ticks += dur
        if int(row.get("opened") or 0) > 1 or str(row.get("lifecycle_state") or "") == "REOPENED":
            reopens += 1
    return AlertAnalytics(
        alerts_per_day=len(rows) / max(days, 0.01),
        alerts_per_20_day_epoch=(len(rows) / max(days, 0.01)) * 20,
        critical_alert_ticks=critical_ticks,
        mean_alert_duration_ticks=(sum(durations) / len(durations)) if durations else 0.0,
        reopen_count=reopens,
        severity_escalation_count=escalations,
        category_counts=dict(by_cat),
    )


def report_alert_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    durations: list[tuple[str, int]] = []
    critical = 0
    for row in rows:
        kind = str(row.get("normalized_kind") or row.get("kind") or "UNKNOWN")
        cat = str(row.get("category") or _category_guess(kind))
        by_kind[kind] += 1
        by_cat[cat] += 1
        first = _tick(row.get("first_seen_tick"))
        cleared = _tick(row.get("cleared_tick")) or _tick(row.get("last_seen_tick"))
        durations.append((kind, max(0, cleared - first)))
        if int(row.get("severity") or 0) >= int(AlertSeverity.CRITICAL) or kind == AlertKind.STARVATION.value:
            critical += 1
    longest = max(durations, key=lambda item: item[1]) if durations else ("none", 0)
    most = by_kind.most_common(1)[0] if by_kind else ("none", 0)
    return {
        "critical_incidents": critical,
        "category_counts": dict(by_cat),
        "kind_counts": dict(by_kind),
        "longest_alert": {"kind": longest[0], "active_ticks": longest[1]},
        "most_repeated": {"kind": most[0], "count": most[1]},
        "total_alert_instances": len(rows),
    }


def _lessons(by_kind: Counter[str]) -> list[str]:
    lessons: list[str] = []
    if by_kind.get(AlertKind.FOOD_LOW.value, 0) + by_kind.get(AlertKind.LOW_FOOD.value, 0) >= 2:
        lessons.append("repeated FOOD_LOW → food system lacks buffer")
    if by_kind.get(AlertKind.NO_DOCTOR.value, 0) >= 2:
        lessons.append("repeated NO_DOCTOR → medical redundancy inadequate")
    if by_kind.get(AlertKind.POWER_SHORTAGE.value, 0) >= 2:
        lessons.append("repeated POWER_SHORTAGE → power capacity insufficient")
    if (
        by_kind.get(AlertKind.MENTAL_BREAK_RISK.value, 0)
        + by_kind.get(AlertKind.BREAK_RISK.value, 0)
        >= 2
    ):
        lessons.append("repeated BREAK_RISK → mood infrastructure weak")
    if by_kind.get(AlertKind.STARVATION.value, 0) >= 1:
        lessons.append("STARVATION occurred → survival buffer failed")
    return lessons


def _epoch_lines(
    by_cat: Counter[str],
    by_kind: Counter[str],
    critical_durations: dict[str, int],
) -> list[str]:
    lines: list[str] = []
    for cat in (
        AlertCategory.FOOD.value,
        AlertCategory.MEDICAL.value,
        AlertCategory.POWER.value,
        AlertCategory.COMBAT.value,
        AlertCategory.SURVIVAL.value,
    ):
        if by_cat.get(cat, 0) <= 0:
            continue
        kinds = [f"{k}×{c}" for k, c in by_kind.items() if _category_guess(k) == cat][:4]
        crit = sum(critical_durations.get(k, 0) for k in by_kind if _category_guess(k) == cat)
        lines.append(f"{cat}: {', '.join(kinds) or 'none'}; critical_ticks={crit}")
    return lines


def _category_guess(kind: str) -> str:
    mapping = {
        "STARVATION": "SURVIVAL",
        "EXHAUSTION": "SURVIVAL",
        "FOOD_LOW": "FOOD",
        "LOW_FOOD": "FOOD",
        "NO_FOOD_SOURCE": "FOOD",
        "NEEDS_TREATMENT": "MEDICAL",
        "MEDICAL_REQUIRED": "MEDICAL",
        "COLONIST_DOWNED": "MEDICAL",
        "RESCUE_REQUIRED": "MEDICAL",
        "BLEEDING": "MEDICAL",
        "RAID": "COMBAT",
        "MANHUNTER": "COMBAT",
        "FIRE_ACTIVE": "FIRE",
        "FIRE": "FIRE",
        "POWER_SHORTAGE": "POWER",
        "POWER_FAILURE": "POWER",
        "BLOCKING_DIALOG": "UI_BLOCKER",
        "UNKNOWN_RIMWORLD_ALERT": "UNKNOWN",
    }
    return mapping.get(kind, "UNKNOWN")


def _tick(value: object) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return 0
