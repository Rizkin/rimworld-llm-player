"""Deterministic read-only domain views for pull-based Council detail (ADR-V2_1-HIERARCHY-THAW-07 §3.5).

A view is a bounded projection of one strategic domain from the Council packet the controller already
built: the guardian summaries, catalog candidates, commitment candidates, active commitments and
monitoring signals mapped to that domain. Views never read RimWorld, SQLite or HTTP and never carry
anything the flag-OFF packet did not already expose. The Council names views by ``StrategicDomain``
value only; there is no free-form query.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from rimplayer.council.models import CouncilPacket, GuardianId
from rimplayer.council.strategic_digest_adapter import guardian_domain
from rimplayer.council.typed_output import (
    GUARDIAN_TO_STRATEGIC,
    STRATEGIC_DOMAINS,
    StrategicDomain,
    TypedProposalError,
    strategic_domain_of_row,
)

VIEW_BYTE_BUDGET = 1536
MAX_DETAIL_REQUESTS = 2
DETAIL_REQUEST_FIELDS = frozenset({"snapshot_id", "detail_requests"})

# monitoring_signals name commitment objective ids ("STALE food.days age=7.5h").
_SIGNAL_PREFIX_DOMAIN: dict[str, StrategicDomain] = {
    "food": StrategicDomain.SURVIVAL,
    "medical": StrategicDomain.MEDICAL,
    "population": StrategicDomain.POPULATION,
    "workforce": StrategicDomain.POPULATION,
    "logistics": StrategicDomain.ECONOMY,
    "research": StrategicDomain.RESEARCH,
}


def _size(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _signal_domain(signal: str) -> StrategicDomain | None:
    for token in signal.split():
        head = token.split(".", 1)[0].split(":", 1)[0].lower()
        if head in _SIGNAL_PREFIX_DOMAIN and "." in token:
            return _SIGNAL_PREFIX_DOMAIN[head]
    return None


def _candidate_domain(candidate: Mapping[str, Any]) -> str | None:
    try:
        return GUARDIAN_TO_STRATEGIC[GuardianId(str(candidate.get("guardian_id")))].value
    except (KeyError, ValueError):
        return None


def build_domain_view(packet: CouncilPacket, domain: StrategicDomain) -> dict[str, Any]:
    name = domain.value
    guardians = [
        {
            "guardian_id": s.get("guardian_id"),
            "severity": s.get("severity"),
            "risks": list(s.get("risks") or [])[:4],
            "objectives": list(s.get("objectives") or [])[:3],
            "evidence": list(s.get("evidence") or [])[:4],
            "claims": [
                str(c.get("statement"))
                for c in (s.get("claims") or [])[:3]
                if isinstance(c, Mapping)
            ],
            "deferred_note": list(s.get("deferred_note") or [])[:2],
        }
        for s in packet.guardian_summaries
        if guardian_domain(s) == name
    ]
    view: dict[str, Any] = {
        "view": name,
        "guardians": guardians,
        "catalog_candidates": [c for c in packet.candidates if _candidate_domain(c) == name],
        "commitment_candidates": [
            row for row in packet.commitment_candidates or [] if strategic_domain_of_row(row) == domain
        ],
        "active_commitments": [
            row for row in packet.active_commitments or [] if _signal_domain(str(row.get("objective_id"))) == domain
        ],
        "signals": [s for s in packet.monitoring_signals or [] if _signal_domain(s) == domain],
        "truncated": False,
    }
    # Trim least decision-relevant rows first (catalog rows repeat guardian evidence); commitment
    # candidates are dropped last.
    for key in ("catalog_candidates", "active_commitments", "signals", "guardians", "commitment_candidates"):
        while _size(view) > VIEW_BYTE_BUDGET and view[key]:
            view[key] = view[key][:-1]
            view["truncated"] = True
    return view


def build_domain_views(packet: CouncilPacket, domains: Sequence[StrategicDomain]) -> dict[str, dict[str, Any]]:
    return {domain.value: build_domain_view(packet, domain) for domain in domains}


def parse_detail_request(payload: Mapping[str, Any], *, snapshot_id: str) -> list[StrategicDomain]:
    """Exactly ``{snapshot_id, detail_requests: [1..2 domain names]}``; anything else is invalid."""
    keys = set(payload)
    if keys != DETAIL_REQUEST_FIELDS:
        raise TypedProposalError(
            f"MODEL_RESULT_INVALID:detail request fields must be exactly {sorted(DETAIL_REQUEST_FIELDS)}"
        )
    if payload.get("snapshot_id") != snapshot_id:
        raise TypedProposalError("MODEL_RESULT_INVALID:detail request snapshot_id mismatch")
    names = payload.get("detail_requests")
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_DETAIL_REQUESTS:
        raise TypedProposalError(
            f"MODEL_RESULT_INVALID:detail_requests must list 1..{MAX_DETAIL_REQUESTS} view names"
        )
    valid = {d.value: d for d in STRATEGIC_DOMAINS}
    chosen: list[StrategicDomain] = []
    for name in names:
        domain = valid.get(str(name))
        if domain is None:
            raise TypedProposalError(f"MODEL_RESULT_INVALID:unknown view {str(name)[:40]!r}")
        if domain in chosen:
            raise TypedProposalError("MODEL_RESULT_INVALID:duplicate view name")
        chosen.append(domain)
    return chosen
