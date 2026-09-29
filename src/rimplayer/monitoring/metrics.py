"""Monitoring metrics computed from ledger rows (monitoring_evaluations / monitoring_surfacing / request_counters)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from rimplayer.council.models import Severity
from rimplayer.monitoring.obligations import OBLIGATIONS, MonitoringObligation

UNHEALTHY = frozenset({"STALE", "UNAVAILABLE"})


def _rate(numerator: int, denominator: int) -> float | None:
    return None if denominator <= 0 else round(numerator / denominator, 4)


def monitoring_metrics(
    evaluations: Sequence[dict[str, Any]],
    surfacing: Sequence[dict[str, Any]],
    *,
    now_tick: int,
    obligations: Sequence[MonitoringObligation] | None = None,
) -> dict[str, Any]:
    """MonitoringCoverageRate = distinct evaluated slots / expected slots, per obligation from first slot to now.

    MonitoringFreshSlotRate = distinct slots with at least one FRESH evaluation / expected slots.

    CriticalSignalStaleRate = evaluated slots of CRITICAL-if-stale obligations whose final status is
    STALE|UNAVAILABLE / evaluated slots of those obligations (a same-slot refresh supersedes the
    earlier evaluation). The per-evaluation ratio is reported alongside.
    CriticalSignalSurfacedRate = critical signals surfaced / critical signals available, over consumer calls.
    """
    specs = {ob.obligation_id: ob for ob in (obligations or [ob for ob, _ in OBLIGATIONS])}
    slots: dict[str, set[int]] = {}
    fresh_slots: dict[str, set[int]] = {}
    for row in evaluations:
        slots.setdefault(str(row["obligation_id"]), set()).add(int(row["slot"]))
        if row["status"] == "FRESH":
            fresh_slots.setdefault(str(row["obligation_id"]), set()).add(int(row["slot"]))

    per_obligation: dict[str, dict[str, Any]] = {}
    evaluated_total = 0
    expected_total = 0
    fresh_total = 0
    for oid, seen in sorted(slots.items()):
        spec = specs.get(oid)
        if spec is None:
            continue
        last_slot = now_tick // spec.cadence_game_ticks
        expected = last_slot - min(seen) + 1
        evaluated = len({s for s in seen if s <= last_slot})
        fresh = len({s for s in fresh_slots.get(oid, set()) if s <= last_slot})
        evaluated_total += evaluated
        expected_total += max(expected, evaluated)
        fresh_total += fresh
        statuses: dict[str, int] = {}
        for row in evaluations:
            if row["obligation_id"] == oid:
                statuses[str(row["status"])] = statuses.get(str(row["status"]), 0) + 1
        per_obligation[oid] = {
            "evaluated_slots": evaluated,
            "expected_slots": max(expected, evaluated),
            "coverage": _rate(evaluated, max(expected, evaluated)),
            "fresh_slots": fresh,
            "statuses": dict(sorted(statuses.items())),
        }

    critical_ids = {oid for oid, spec in specs.items() if spec.severity_if_stale == Severity.CRITICAL}
    critical_evals = [row for row in evaluations if row["obligation_id"] in critical_ids]
    critical_unhealthy = [row for row in critical_evals if row["status"] in UNHEALTHY]
    final_status: dict[tuple[str, int], str] = {}
    for row in critical_evals:
        final_status[(str(row["obligation_id"]), int(row["slot"]))] = str(row["status"])
    critical_unhealthy_slots = sum(1 for status in final_status.values() if status in UNHEALTHY)
    carried = [
        row
        for row in evaluations
        if row.get("source_tick") is not None and int(row["tick"]) > int(row["source_tick"])
    ]
    carried_stale = sum(1 for row in carried if row["status"] == "STALE")

    available = 0
    surfaced = 0
    by_consumer: dict[str, dict[str, int]] = {}
    for row in surfacing:
        avail = len(row.get("available") or [])
        surf = len(row.get("surfaced") or [])
        available += avail
        surfaced += surf
        bucket = by_consumer.setdefault(str(row["consumer"]), {"calls": 0, "available": 0, "surfaced": 0})
        bucket["calls"] += 1
        bucket["available"] += avail
        bucket["surfaced"] += surf

    return {
        "now_tick": now_tick,
        "evaluations": len(evaluations),
        "monitoring_coverage_rate": _rate(evaluated_total, expected_total),
        "monitoring_fresh_slot_rate": _rate(fresh_total, expected_total),
        "critical_signal_stale_rate": _rate(critical_unhealthy_slots, len(final_status)),
        "critical_signal_stale_rate_per_evaluation": _rate(len(critical_unhealthy), len(critical_evals)),
        "critical_slots": len(final_status),
        "critical_unhealthy_slots": critical_unhealthy_slots,
        "carried_forward_evaluations": len(carried),
        "carried_forward_fresh": len(carried) - carried_stale,
        "carried_forward_stale": carried_stale,
        "critical_signal_surfaced_rate": _rate(surfaced, available),
        "available_not_surfaced_count": available - surfaced,
        "surfacing_by_consumer": dict(sorted(by_consumer.items())),
        "per_obligation": per_obligation,
        "never_evaluated": sorted(set(specs) - set(slots)),
    }


def request_rate(counters: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """RIMAPI requests per wall-minute from cumulative transport counters (first to last sample)."""
    if len(counters) < 2:
        return {"samples": len(counters), "requests_per_min": None}
    first, last = counters[0], counters[-1]
    minutes = (float(last["wall_time"]) - float(first["wall_time"])) / 60.0
    delta = int(last["total"]) - int(first["total"])
    return {
        "samples": len(counters),
        "wall_minutes": round(minutes, 2),
        "requests": delta,
        "requests_per_min": None if minutes <= 0 else round(delta / minutes, 2),
    }
