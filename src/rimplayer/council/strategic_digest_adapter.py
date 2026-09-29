"""Strategic digest sources for the digest-first Council packet (ADR-V2_1-HIERARCHY-THAW-07 §3.4).

Live cycles with a ``ColonyState`` push the Phase 4 ``StrategicDigest``
(ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01 §4: bounded, semantic-only, read-only). Without a state (dossier
projection) and for offline frozen packets, ``AdapterStrategicDigest`` derives a digest from fields the
flag-OFF ``CouncilPacket`` already carries. The Council side only depends on ``StrategicDigestSource``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Protocol

from rimplayer.council.models import CouncilPacket, GuardianId
from rimplayer.council.typed_output import (
    GUARDIAN_TO_STRATEGIC,
    STRATEGIC_DOMAINS,
    deterministic_assessment,
)
from rimplayer.digest import DIGEST_SCHEMA, build_strategic_digest

if TYPE_CHECKING:
    from rimplayer.state import ColonyState

ADAPTER_PENDING_PHASE4 = "ADAPTER_PENDING_PHASE4"
PHASE4_DIGEST_SOURCE = DIGEST_SCHEMA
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


class Phase4StrategicDigest:
    """Phase 4 ``build_strategic_digest`` over the live state the Council snapshot was built from."""

    source = PHASE4_DIGEST_SOURCE

    def __init__(self, state: ColonyState) -> None:
        self._state = state

    def digest(self, packet: CouncilPacket) -> dict[str, Any]:
        # Deferred: rimplayer.digest.live pulls in alerts/commitments modules (see rimplayer.digest docstring).
        from rimplayer.digest.live import digest_inputs_from_state

        built = build_strategic_digest(digest_inputs_from_state(self._state))
        return {"source": self.source, **built.packet_dict()}


def _size(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


DEFAULT_DIGEST_SOURCE: StrategicDigestSource = AdapterStrategicDigest()


def digest_source_for(state: ColonyState | None) -> StrategicDigestSource:
    return DEFAULT_DIGEST_SOURCE if state is None else Phase4StrategicDigest(state)
