"""CouncilSynthesisPacket build + logical_call_id idempotency helpers."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from rimplayer.council.models import (
    ArbiterDecision,
    CouncilSnapshot,
    CouncilSynthesisPacket,
    ExecutionDigest,
    FiveDayDirective,
    GuardianReport,
    ObjectiveCandidate,
)


def _hash_payload(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def logical_call_id_regular(
    *,
    run_id: str,
    cycle_id: str,
    snapshot_id: str,
    packet_hash: str,
) -> str:
    return f"council::{run_id}::{cycle_id}::{snapshot_id}::{packet_hash}"


def logical_call_id_emergency(
    *,
    run_id: str,
    incident_id: str,
    snapshot_id: str,
    packet_hash: str,
) -> str:
    return f"emergency::{run_id}::{incident_id}::{snapshot_id}::{packet_hash}"


def previous_directive_summary(previous: FiveDayDirective | None) -> dict[str, Any] | None:
    if previous is None:
        return None
    return {
        "directive_id": previous.directive_id,
        "snapshot_id": previous.snapshot_id,
        "objective_ids": [item.objective_id for item in previous.objectives],
        "hard_constraints": list(previous.hard_constraints),
        "install_source": previous.install_source.value,
    }


def build_synthesis_packet(
    *,
    snapshot: CouncilSnapshot,
    reports: list[GuardianReport],
    pruned_candidates: list[ObjectiveCandidate],
    arbiter: ArbiterDecision,
    digest: ExecutionDigest,
    previous: FiveDayDirective | None,
    run_id: str,
    cycle_id: str,
    emergency_incident_id: str | None = None,
) -> CouncilSynthesisPacket:
    compact = snapshot.global_summary[:400]
    reports_payload = [
        {
            "guardian_id": report.guardian_id.value,
            "severity": report.severity.value,
            "risks": report.risks,
            "evidence": report.evidence,
            "claims": [claim.model_dump(mode="json") for claim in report.claims],
            "candidate_ids": [c.objective_id for c in report.candidates],
            "constraints": report.constraints,
        }
        for report in reports
    ]
    candidates_payload = [c.model_dump(mode="json") for c in pruned_candidates]
    arbiter_payload = arbiter.model_dump(mode="json")
    digest_payload = digest.model_dump(mode="json")
    prev = previous_directive_summary(previous)
    hash_body = {
        "snapshot_id": snapshot.snapshot_id,
        "material_hash": snapshot.material_hash,
        "compact_summary": compact,
        "guardian_reports": reports_payload,
        "pruned_candidates": candidates_payload,
        "arbiter": arbiter_payload,
        "previous_directive_summary": prev,
        "execution_digest": digest_payload,
    }
    packet_hash = _hash_payload(hash_body)
    if emergency_incident_id:
        call_id = logical_call_id_emergency(
            run_id=run_id,
            incident_id=emergency_incident_id,
            snapshot_id=snapshot.snapshot_id,
            packet_hash=packet_hash,
        )
    else:
        call_id = logical_call_id_regular(
            run_id=run_id,
            cycle_id=cycle_id,
            snapshot_id=snapshot.snapshot_id,
            packet_hash=packet_hash,
        )
    return CouncilSynthesisPacket(
        snapshot_id=snapshot.snapshot_id,
        material_hash=snapshot.material_hash,
        compact_summary=compact,
        guardian_reports=reports_payload,
        pruned_candidates=candidates_payload,
        arbiter=arbiter_payload,
        previous_directive_summary=prev,
        execution_digest=digest_payload,
        synthesis_packet_hash=packet_hash,
        logical_call_id=call_id,
    )
