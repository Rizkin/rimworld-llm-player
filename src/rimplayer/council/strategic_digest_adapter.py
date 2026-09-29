"""Bounded strategic digest for the digest-first Council packet (ADR-V2_1-HIERARCHY-THAW-07 §3.4).

ADAPTER_PENDING_PHASE4: Phase 4 owns ``StrategicDigest``. Until its typed interface is merged, this
adapter derives a digest from fields the flag-OFF ``CouncilPacket`` already carries (global summary,
guardian severities, execution digest), so the digest never exposes anything the Council did not
already see. Replace ``AdapterStrategicDigest`` with the Phase 4 source once it lands; the Council side
only depends on ``StrategicDigestSource``.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from rimplayer.council.models import CouncilPacket, GuardianId
from rimplayer.council.typed_output import (
    GUARDIAN_TO_STRATEGIC,
    STRATEGIC_DOMAINS,
    deterministic_assessment,
)

ADAPTER_PENDING_PHASE4 = "ADAPTER_PENDING_PHASE4"
DIGEST_BYTE_BUDGET = 1536
_SUMMARY_CHARS = 400
_RISK_CHARS = 60
_EXECUTION_KEYS = (
    "previous_directive_id",
    "completed_objectives",
    "partial_objectives",
    "blocked_objectives",
    "major_events",
    "material_changes",
    "safety_overrides",
)


class StrategicDigestSource(Protocol):
    source: str

    def digest(self, packet: CouncilPacket) -> dict[str, Any]: ...


def guardian_domain(summary: dict[str, Any]) -> str | None:
    try:
        return GUARDIAN_TO_STRATEGIC[GuardianId(str(summary.get("guardian_id")))].value
    except (KeyError, ValueError):
        return None


class AdapterStrategicDigest:
    source = ADAPTER_PENDING_PHASE4

    def digest(self, packet: CouncilPacket) -> dict[str, Any]:
        domains: dict[str, dict[str, Any]] = {}
        for domain in STRATEGIC_DOMAINS:
            mine = [s for s in packet.guardian_summaries if guardian_domain(s) == domain.value]
            risks = [str(r) for s in mine for r in s.get("risks") or []]
            domains[domain.value] = {
                "assessment": deterministic_assessment([str(s.get("severity")) for s in mine]).value,
                "top_risk": risks[0][:_RISK_CHARS] if risks else None,
            }
        execution = packet.execution_digest or {}
        digest: dict[str, Any] = {
            "source": self.source,
            "summary": packet.global_summary[:_SUMMARY_CHARS],
            "domains": domains,
            "execution": {
                key: execution[key]
                for key in _EXECUTION_KEYS
                if execution.get(key)
            },
        }
        while _size(digest) > DIGEST_BYTE_BUDGET and digest["execution"]:
            digest["execution"].popitem()
        return digest


def _size(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


DEFAULT_DIGEST_SOURCE: StrategicDigestSource = AdapterStrategicDigest()
