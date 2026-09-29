"""Phase 5 typed, domain-sectioned Council output (ADR-V2_1-HIERARCHY-THAW-07 §3.1–3.3).

Behind ``council_typed_domains_enabled``. The Council reply carries no prose fields: only catalog
objective ids, one enum assessment per strategic domain and typed ``CommitmentProposal`` rows filed
under the domain section whose candidate list offered them. Everything else is rejected, item by item,
with a reason code. The parsed result flattens into the existing ``CouncilDirectiveProposal`` (prose
empty) so the compiler, store and ledger materializer are reused unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, ValidationError

from rimplayer.commitments.domain import Domain
from rimplayer.council.models import (
    COMMITMENTS_REQUIRED,
    MAX_COMMITMENT_PROPOSALS,
    SEVERITY_RANK,
    CommitmentProposal,
    CommitmentProposalRejection,
    CouncilDirectiveProposal,
    CouncilModel,
    GuardianId,
    Severity,
)

TYPED_CONTRACT_VERSION = "council_typed_domains_v1"
MAX_SECTION_COMMITMENTS = 2


class StrategicDomain(StrEnum):
    SURVIVAL = "survival"
    SECURITY = "security"
    MEDICAL = "medical"
    ECONOMY = "economy"
    INFRASTRUCTURE = "infrastructure"
    RESEARCH = "research"
    POPULATION = "population"
    WORLD = "world"


STRATEGIC_DOMAINS: tuple[StrategicDomain, ...] = tuple(StrategicDomain)

COMMITMENT_TO_STRATEGIC: dict[Domain, StrategicDomain] = {
    Domain.FOOD: StrategicDomain.SURVIVAL,
    Domain.TEMPERATURE: StrategicDomain.SURVIVAL,
    Domain.MEDICAL: StrategicDomain.MEDICAL,
    Domain.POPULATION: StrategicDomain.POPULATION,
    Domain.WORKFORCE: StrategicDomain.POPULATION,
    Domain.LOGISTICS: StrategicDomain.ECONOMY,
    Domain.RESEARCH: StrategicDomain.RESEARCH,
    Domain.HOSTILES: StrategicDomain.SECURITY,
    Domain.FIRE: StrategicDomain.SECURITY,
    Domain.POWER: StrategicDomain.INFRASTRUCTURE,
}

GUARDIAN_TO_STRATEGIC: dict[GuardianId, StrategicDomain] = {
    GuardianId.HOSTILE_DEFENSE: StrategicDomain.SECURITY,
    GuardianId.MEDICAL_HEALTH: StrategicDomain.MEDICAL,
    GuardianId.FOOD_AGRICULTURE: StrategicDomain.SURVIVAL,
    GuardianId.ENVIRONMENT_SHELTER: StrategicDomain.SURVIVAL,
    GuardianId.POPULATION_WORKFORCE: StrategicDomain.POPULATION,
    GuardianId.POWER_INFRASTRUCTURE: StrategicDomain.INFRASTRUCTURE,
    GuardianId.RESOURCES_LOGISTICS: StrategicDomain.ECONOMY,
    GuardianId.PROSPERITY_DEVELOPMENT: StrategicDomain.ECONOMY,
    GuardianId.TECHNOLOGY_RESEARCH: StrategicDomain.RESEARCH,
    GuardianId.WORLD_DIPLOMACY: StrategicDomain.WORLD,
}


class DomainAssessment(StrEnum):
    STABLE = "STABLE"
    WATCH = "WATCH"
    AT_RISK = "AT_RISK"
    CRITICAL = "CRITICAL"


SEVERITY_TO_ASSESSMENT: dict[Severity, DomainAssessment] = {
    Severity.CRITICAL: DomainAssessment.CRITICAL,
    Severity.HIGH: DomainAssessment.AT_RISK,
    Severity.MEDIUM: DomainAssessment.WATCH,
    Severity.LOW: DomainAssessment.STABLE,
    Severity.OPPORTUNISTIC: DomainAssessment.STABLE,
}

# Whole-reply failures (MODEL_RESULT_INVALID, no directive from this reply).
PROSE_FIELDS = frozenset({"strategic_intent", "rationale_summary", "risk_notes", "discretionary_notes"})
TOP_LEVEL_FIELDS = frozenset({"snapshot_id", "objective_plan", "domains"})
SECTION_FIELDS = frozenset({"assessment", "commitments"})

# Item-level rejection codes (recorded, never fatal to the directive).
UNKNOWN_OBJECTIVE = "UNKNOWN_OBJECTIVE"
DOMAIN_MISMATCH = "DOMAIN_MISMATCH"
DOMAIN_SECTION_MISMATCH = "DOMAIN_SECTION_MISMATCH"
DUE_OUT_OF_BOUNDS = "DUE_OUT_OF_BOUNDS"
DUPLICATE_OBJECTIVE = "DUPLICATE_OBJECTIVE"
SUPERSEDE_TARGET_UNKNOWN = "SUPERSEDE_TARGET_UNKNOWN"
OVER_SECTION_CAP = "OVER_SECTION_CAP"
OVER_PROPOSAL_CAP = "OVER_PROPOSAL_CAP"
SECTION_INVALID = "SECTION_INVALID"
SECTION_MISSING = "SECTION_MISSING"
UNKNOWN_SECTION = "UNKNOWN_SECTION"
SCHEMA_INVALID = "SCHEMA_INVALID"


def strategic_domain_of_row(row: Mapping[str, Any]) -> StrategicDomain | None:
    try:
        return COMMITMENT_TO_STRATEGIC.get(Domain(str(row.get("domain"))))
    except ValueError:
        return None


def group_candidate_rows(rows: Sequence[Mapping[str, Any]] | None) -> dict[str, list[dict[str, Any]]]:
    """All eight sections, packet order kept; rows with an unmapped domain are not offered."""
    grouped: dict[str, list[dict[str, Any]]] = {domain.value: [] for domain in STRATEGIC_DOMAINS}
    for row in rows or []:
        domain = strategic_domain_of_row(row)
        if domain is not None:
            grouped[domain.value].append(dict(row))
    return grouped


def deterministic_assessment(severities: Sequence[str]) -> DomainAssessment:
    """Worst guardian severity mapped onto the assessment scale; no report → STABLE."""
    worst: Severity | None = None
    for value in severities:
        try:
            severity = Severity(value)
        except ValueError:
            continue
        if worst is None or SEVERITY_RANK[severity] < SEVERITY_RANK[worst]:
            worst = severity
    return DomainAssessment.STABLE if worst is None else SEVERITY_TO_ASSESSMENT[worst]


class DomainDecision(CouncilModel):
    domain: StrategicDomain
    status: Literal["OK", "MISSING", "INVALID"]
    assessment: DomainAssessment | None = None
    candidate_count: int = Field(ge=0)
    accepted_objective_ids: list[str] = Field(default_factory=list)


class TypedDecision(CouncilModel):
    contract_version: str = TYPED_CONTRACT_VERSION
    domains: list[DomainDecision]
    accepted_objective_ids: list[str] = Field(default_factory=list)
    rejections: list[CommitmentProposalRejection] = Field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """Compact audit block for ``CouncilCallRecord.product_result``."""
        return {
            "contract_version": self.contract_version,
            "assessments": {
                d.domain.value: (None if d.assessment is None else d.assessment.value) for d in self.domains
            },
            "section_status": {d.domain.value: d.status for d in self.domains},
            "accepted_by_domain": {
                d.domain.value: list(d.accepted_objective_ids) for d in self.domains if d.accepted_objective_ids
            },
            "rejection_codes": [r.error.split(":", 1)[0] for r in self.rejections],
        }


class TypedProposalError(ValueError):
    """Whole reply outside the typed contract → MODEL_RESULT_INVALID."""


def _horizon(row: Mapping[str, Any]) -> tuple[float, float] | None:
    bounds = row.get("horizon_h")
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return None
    try:
        return float(bounds[0]), float(bounds[1])
    except (TypeError, ValueError):
        return None


def _label(item: object) -> str | None:
    objective_id = item.get("objective_id") if isinstance(item, dict) else None
    return None if objective_id is None else str(objective_id)[:80]


def parse_typed_proposal(
    content: str,
    *,
    candidate_rows: Sequence[Mapping[str, Any]],
    active_rows: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[CouncilDirectiveProposal, TypedDecision]:
    """Strict top-level shape; deny-by-default per section and per commitment."""
    payload = json.loads(content)
    if not isinstance(payload, dict):
        raise TypedProposalError("MODEL_RESULT_INVALID:council response was not an object")
    keys = set(payload)
    prose = sorted(keys & PROSE_FIELDS)
    if prose:
        raise TypedProposalError(f"MODEL_RESULT_INVALID:prose fields not in typed contract: {prose}")
    if "commitments" in keys:
        raise TypedProposalError("MODEL_RESULT_INVALID:flat commitments; expect domains sections")
    if "detail_requests" in keys:
        raise TypedProposalError("MODEL_RESULT_INVALID:detail_requests where a final answer is required")
    unknown = sorted(keys - TOP_LEVEL_FIELDS)
    if unknown:
        raise TypedProposalError(f"MODEL_RESULT_INVALID:unknown fields: {unknown[:4]}")
    sections = payload.get("domains")
    if not isinstance(sections, dict):
        raise TypedProposalError("MODEL_RESULT_INVALID:domains must be an object")
    proposal = CouncilDirectiveProposal.model_validate(
        {"snapshot_id": payload.get("snapshot_id"), "objective_plan": payload.get("objective_plan")}
    )

    offered = group_candidate_rows(candidate_rows)
    rows_by_id = {str(row.get("objective_id")): row for rows in offered.values() for row in rows}
    active_ids = {str(row.get("objective_id")) for row in active_rows or [] if isinstance(row, Mapping)}
    rejections: list[CommitmentProposalRejection] = []
    accepted: list[CommitmentProposal] = []
    seen: set[str] = set()
    decisions: list[DomainDecision] = []
    index = 0

    for key in sorted(k for k in sections if k not in {d.value for d in STRATEGIC_DOMAINS}):
        stray = sections[key].get("commitments") if isinstance(sections[key], dict) else None
        for item in stray if isinstance(stray, list) and stray else [None]:
            rejections.append(
                CommitmentProposalRejection(
                    index=index, objective_id=_label(item), error=f"{UNKNOWN_SECTION}: {str(key)[:40]}"
                )
            )
            index += 1

    for domain in STRATEGIC_DOMAINS:
        section = sections.get(domain.value)
        candidates = offered[domain.value]
        if section is None:
            decisions.append(DomainDecision(domain=domain, status="MISSING", candidate_count=len(candidates)))
            if candidates:
                rejections.append(
                    CommitmentProposalRejection(
                        index=index, error=f"{SECTION_MISSING}: {domain.value} has {len(candidates)} candidates"
                    )
                )
                index += 1
            continue
        section_error: str | None = None
        assessment: DomainAssessment | None = None
        raw_items: object = None
        if not isinstance(section, dict):
            section_error = "section must be an object"
        else:
            extra = sorted(set(section) - SECTION_FIELDS)
            raw_items = section.get("commitments", [])
            try:
                assessment = DomainAssessment(str(section.get("assessment")))
            except ValueError:
                allowed = [a.value for a in DomainAssessment]
                section_error = f"assessment {str(section.get('assessment'))[:20]!r} not in {allowed}"
            if extra:
                section_error = f"unknown section fields {extra[:3]}"
            elif not isinstance(raw_items, list):
                section_error = "commitments must be an array"
        if section_error is not None:
            decisions.append(DomainDecision(domain=domain, status="INVALID", candidate_count=len(candidates)))
            items = raw_items if isinstance(raw_items, list) and raw_items else [None]
            for item in items:
                rejections.append(
                    CommitmentProposalRejection(
                        index=index,
                        objective_id=_label(item),
                        error=f"{SECTION_INVALID} [{domain.value}]: {section_error}"[:300],
                    )
                )
                index += 1
            continue

        assert isinstance(raw_items, list)
        section_ids: list[str] = []
        for position, item in enumerate(raw_items):
            label = _label(item)
            error: str | None = None
            parsed: CommitmentProposal | None = None
            if position >= MAX_SECTION_COMMITMENTS:
                error = f"{OVER_SECTION_CAP}: at most {MAX_SECTION_COMMITMENTS} per section"
            elif len(accepted) >= MAX_COMMITMENT_PROPOSALS:
                error = f"{OVER_PROPOSAL_CAP}: at most {MAX_COMMITMENT_PROPOSALS} in total"
            else:
                try:
                    parsed = CommitmentProposal.model_validate(item)
                except ValidationError as exc:
                    detail = "; ".join(str(err.get("msg")) for err in exc.errors())
                    error = f"{SCHEMA_INVALID}: {detail}"
            if parsed is not None:
                row = rows_by_id.get(parsed.objective_id)
                if row is None:
                    error = f"{UNKNOWN_OBJECTIVE}: objective_id not in domain_candidates"
                elif str(row.get("domain")) != parsed.domain.value:
                    error = f"{DOMAIN_MISMATCH}: {parsed.domain.value} != {row.get('domain')}"
                elif strategic_domain_of_row(row) != domain:
                    offered_under = strategic_domain_of_row(row)
                    error = f"{DOMAIN_SECTION_MISMATCH}: offered under {offered_under}, filed under {domain.value}"
                elif parsed.objective_id in seen:
                    error = f"{DUPLICATE_OBJECTIVE}: {parsed.objective_id} already selected"
                elif parsed.supersedes_objective_id is not None and parsed.supersedes_objective_id not in active_ids:
                    error = f"{SUPERSEDE_TARGET_UNKNOWN}: {parsed.supersedes_objective_id} not in active_commitments"
                else:
                    bounds = _horizon(row)
                    due = parsed.due_in_game_hours
                    if bounds is not None and due is not None and not bounds[0] <= due <= bounds[1]:
                        error = f"{DUE_OUT_OF_BOUNDS}: {due:g}h not in [{bounds[0]:g}, {bounds[1]:g}]"
            if error is None and parsed is not None:
                accepted.append(parsed)
                seen.add(parsed.objective_id)
                section_ids.append(parsed.objective_id)
            else:
                rejections.append(
                    CommitmentProposalRejection(
                        index=index, objective_id=label, error=f"{error} [{domain.value}]"[:300]
                    )
                )
            index += 1
        decisions.append(
            DomainDecision(
                domain=domain,
                status="OK",
                assessment=assessment,
                candidate_count=len(candidates),
                accepted_objective_ids=section_ids,
            )
        )

    if rows_by_id and not accepted:
        rejections.append(
            CommitmentProposalRejection(
                index=index,
                error=f"{COMMITMENTS_REQUIRED}: 0 valid commitments with {len(rows_by_id)} eligible candidates",
            )
        )
    proposal.commitments = accepted
    proposal._commitment_rejections = rejections
    decision = TypedDecision(
        domains=decisions,
        accepted_objective_ids=[c.objective_id for c in accepted],
        rejections=rejections,
    )
    return proposal, decision
