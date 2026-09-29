"""Commitment metrics computed from the commitment ledger (SQLite is the source of truth)."""

from __future__ import annotations

from typing import Any

from rimplayer.commitments.domain import GAME_TICKS_PER_DAY, GAME_TICKS_PER_HOUR
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.monitor import MONITOR_CADENCE_TICKS, silent_drop_audit

CER_HORIZONS: dict[str, int] = {"cer_6h": 6 * GAME_TICKS_PER_HOUR, "cer_1d": GAME_TICKS_PER_DAY}


def _rate(numerator: int, denominator: int) -> float | None:
    return None if denominator <= 0 else round(numerator / denominator, 4)


def commitment_metrics(
    ledger: CommitmentLedger,
    *,
    now_tick: int,
    cadence_ticks: int = MONITOR_CADENCE_TICKS,
    links: list[Any] | None = None,
) -> dict[str, Any]:
    """CER@H = commitments DONE within H ticks of creation / commitments whose H window has elapsed.

    Every eligible commitment counts in the denominator, including superseded/cancelled ones.
    ``None`` means not measurable (no eligible commitment).
    """
    rows = ledger.all()
    events = ledger.store.events(ledger.run_id)
    result: dict[str, Any] = {"now_tick": now_tick, "commitments": len(rows)}
    for name, horizon in CER_HORIZONS.items():
        eligible = [row for row in rows if row.created_tick + horizon <= now_tick]
        done = [
            row
            for row in eligible
            if row.status == CommitmentStatus.DONE
            and row.closed_tick is not None
            and row.closed_tick - row.created_tick <= horizon
        ]
        result[name] = _rate(len(done), len(eligible))
        result[f"{name}_eligible"] = len(eligible)
        result[f"{name}_done"] = len(done)

    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row.status.value] = by_status.get(row.status.value, 0) + 1
    result["by_status"] = dict(sorted(by_status.items()))

    kinds: dict[str, int] = {}
    for event in events:
        kinds[event.kind.value] = kinds.get(event.kind.value, 0) + 1
    result["events_by_kind"] = dict(sorted(kinds.items()))

    blocked_ever = {e.commitment_id for e in events if e.kind == CommitmentEventKind.BLOCKED}
    result["blocked_count"] = len(blocked_ever)
    result["blocked_open_count"] = sum(1 for row in rows if row.status == CommitmentStatus.BLOCKED)
    result["expired_count"] = sum(1 for row in rows if row.status == CommitmentStatus.EXPIRED)
    result["done_count"] = sum(1 for row in rows if row.status == CommitmentStatus.DONE)
    result["cancelled_count"] = sum(1 for row in rows if row.status == CommitmentStatus.CANCELLED)

    superseded = [e for e in events if e.kind == CommitmentEventKind.SUPERSEDED]
    with_reason = [e for e in superseded if (e.reason or "").strip()]
    result["superseded_count"] = len(superseded)
    result["supersession_with_reason_rate"] = _rate(len(with_reason), len(superseded))

    rejected = [e for e in events if e.kind == CommitmentEventKind.REJECTED]
    reasons: dict[str, int] = {}
    for event in rejected:
        key = (event.reason or "UNSPECIFIED").split(":", 1)[0]
        reasons[key] = reasons.get(key, 0) + 1
    result["rejected_count"] = len(rejected)
    result["rejected_by_reason"] = dict(sorted(reasons.items()))

    audit = silent_drop_audit(ledger, now_tick=now_tick, cadence_ticks=cadence_ticks)
    result["silent_drop_audit"] = audit
    result["silent_drop_count"] = len({cid for ids in audit.values() for cid in ids})

    blocked_events = [e for e in events if e.kind == CommitmentEventKind.BLOCKED]
    blocked_with_reason = [e for e in blocked_events if (e.reason or "").strip()]
    result["blocked_event_count"] = len(blocked_events)
    result["blocked_with_reason_rate"] = _rate(len(blocked_with_reason), len(blocked_events))
    block_reasons: dict[str, int] = {}
    for event in blocked_events:
        key = (event.reason or "UNSPECIFIED").split(":", 1)[0]
        block_reasons[key] = block_reasons.get(key, 0) + 1
    result["blocked_by_reason"] = dict(sorted(block_reasons.items()))
    result["needle_no_action_count"] = sum(1 for e in events if e.kind == CommitmentEventKind.NEEDLE_NO_ACTION)
    if links is not None:
        result.update(link_metrics(links, [row.commitment_id for row in rows]))
    return result


def link_metrics(links: list[Any], commitment_ids: list[str]) -> dict[str, Any]:
    """Needle→commitment linkage: actions / verified effects per commitment (THAW-03 item 3)."""
    per: dict[str, dict[str, int]] = {cid: {"linked_intents": 0, "actions": 0, "verified": 0} for cid in commitment_ids}
    verdicts: dict[str, int] = {}
    rejections: dict[str, int] = {}
    methods: dict[str, int] = {}
    outcomes: dict[str, int] = {}
    for link in links:
        verdicts[link.verdict] = verdicts.get(link.verdict, 0) + 1
        if link.verdict == "REJECTED":
            key = (link.reason or "UNSPECIFIED").split(":", 1)[0]
            rejections[key] = rejections.get(key, 0) + 1
        if link.verdict != "LINKED" or link.commitment_id is None or link.intent_id is None:
            continue
        methods[link.link_method] = methods.get(link.link_method, 0) + 1
        row = per.setdefault(link.commitment_id, {"linked_intents": 0, "actions": 0, "verified": 0})
        row["linked_intents"] += 1
        if link.outcome_class is not None:
            row["actions"] += 1
            outcomes[link.outcome_class] = outcomes.get(link.outcome_class, 0) + 1
        if link.outcome_class == "VERIFIED_EFFECT":
            row["verified"] += 1
    count = len(per)
    return {
        "link_verdicts": dict(sorted(verdicts.items())),
        "link_rejections_by_reason": dict(sorted(rejections.items())),
        "link_methods": dict(sorted(methods.items())),
        "linked_outcomes": dict(sorted(outcomes.items())),
        "linked_intents_total": sum(row["linked_intents"] for row in per.values()),
        "linked_verified_effects_total": sum(row["verified"] for row in per.values()),
        "actions_per_commitment": None if count == 0 else round(sum(r["actions"] for r in per.values()) / count, 4),
        "verified_effects_per_commitment": (
            None if count == 0 else round(sum(r["verified"] for r in per.values()) / count, 4)
        ),
        "per_commitment": {cid: dict(row) for cid, row in sorted(per.items())},
    }
