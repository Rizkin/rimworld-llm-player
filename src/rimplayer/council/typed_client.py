"""Typed domain-sectioned Council request (ADR-V2_1-HIERARCHY-THAW-07).

Used only while ``council_typed_domains_enabled`` is effective (with ``council_enabled`` and a
commitment context). The flag-OFF path stays in ``client.request_council_directive`` untouched.

Push mode (``council_pull_detail_enabled`` OFF): one provider call over the existing packet content
with commitment candidates grouped into the eight strategic domain sections.

Pull mode: the packet is digest-first (no guardian summaries). The first reply may ask for at most two
read-only domain views; the controller answers once and the second reply must be final. At most two
provider calls per cycle, each budget-admitted and persisted before send; never a retry.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from rimplayer.cloud.failures import failure_details
from rimplayer.config import Settings
from rimplayer.council.client import (
    COUNCIL_MAX_OUTPUT_TOKENS,
    COUNCIL_PROVIDER_ROUTING,
    COUNCIL_REASONING_MAX_TOKENS,
    MODEL_OUTPUT_TRUNCATED,
    OBSERVABILITY_FAILURE,
    CouncilCompleter,
    CouncilCompletion,
    CouncilModelGateError,
    CouncilResponseStore,
    _openrouter_complete,
    _persist_compile_audit,
    assert_council_model,
    build_council_packet,
    commit_sanitized_request,
    sanitize_provider_payload,
)
from rimplayer.council.compiler import CompilerError, compile_directive
from rimplayer.council.domain_views import (
    MAX_DETAIL_REQUESTS,
    build_domain_views,
    parse_detail_request,
)
from rimplayer.council.models import (
    COMMITMENTS_REQUIRED,
    ArbiterDecision,
    CouncilCallRecord,
    CouncilCommitmentContext,
    CouncilDirectiveProposal,
    CouncilPacket,
    CouncilSnapshot,
    CouncilSynthesisPacket,
    DirectiveCompileResult,
    ExecutionDigest,
    FiveDayDirective,
    GuardianReport,
    InstallSource,
    ObjectiveCandidate,
)
from rimplayer.council.strategic_digest_adapter import DEFAULT_DIGEST_SOURCE, StrategicDigestSource
from rimplayer.council.typed_output import (
    STRATEGIC_DOMAINS,
    TYPED_CONTRACT_VERSION,
    TypedDecision,
    TypedProposalError,
    group_candidate_rows,
    parse_typed_proposal,
)
from rimplayer.council.validate import DirectiveValidationError, validate_directive_semantics
from rimplayer.failures import redact_secrets
from rimplayer.logging import get_logger

log = get_logger(__name__)

PULL_CALL_SUFFIX = "::pull1"
MAX_PROVIDER_CALLS_PER_CYCLE = 2

COUNCIL_TYPED_SYSTEM = """You are the Guardian Council orchestrator for a RimWorld colony.
Return one JSON object with exactly these fields and no others:
- snapshot_id: must equal the packet snapshot_id exactly
- objective_plan: array of 3 to 7 objects, each with objective_id, priority_order (1..n), phase
  (IMMEDIATE|NEAR|WINDOW|DISCRETIONARY). objective_id MUST be chosen from the packet candidates
  list only. Never invent free-text objectives.
- domains: an object with exactly these eight keys: survival, security, medical, economy,
  infrastructure, research, population, world. Each value is an object with exactly two fields:
  assessment (STABLE|WATCH|AT_RISK|CRITICAL) and commitments (array, at most 2 items).

A commitment may only be filed in the section whose domain_candidates list offers it. Each commitment
has exactly: objective_id and domain (copied exactly from that domain_candidates entry), priority_order
(1..16, 1 = most urgent), phase (IMMEDIATE|NEAR|WINDOW|DISCRETIONARY), due_in_game_hours (a number inside
that entry's horizon_h [min, max], or null), review_in_game_hours (0.5..120), strategic_reason (one short
sentence). Optionally add supersedes_objective_id (an active_commitments objective_id) with
supersession_reason.
Commitments are REQUIRED whenever any domain_candidates list is non-empty: select 1 to 3 in total, most
urgent first. Sections whose domain_candidates list is empty must have commitments [].
A commitment creates no work and no action: it names a measurable outcome the controller already tracks
and verifies deterministically. Never invent ids, predicates, targets or numbers outside the bounds.
active_commitments stay in force unless you supersede them explicitly. monitoring_signals are
deterministic colony alerts: they raise urgency and are never a reason to skip commitments.
There are no prose fields: no intent, rationale, risk or note fields anywhere.
Respect arbiter locked_objective_ids and must_precede / priority_tiers.
Do not emit ActionIntents, RIMAPI routes, coordinates, pawn ids, or gameplay tools.
Do not include chain-of-thought. Keep reasoning brief: decide once; do not draft or re-check the JSON
inside your reasoning.
"""

COUNCIL_PULL_ADDENDUM = """
This packet is digest-first: digest carries a deterministic status and short summary per domain (and,
when available, safety flags, threats, trends and execution totals). Digest levels are evidence only;
every domains.*.assessment you return must still be one of STABLE|WATCH|AT_RISK|CRITICAL.
views_available names read-only domain views with the detailed guardian evidence. If you need detail
before deciding, your FIRST reply may instead be exactly {"snapshot_id": <same>, "detail_requests":
[1 or 2 names from views_available]} and nothing else. The controller answers once with those views and
your next reply must be the final object above; a second detail request is invalid. If the digest is
enough, reply with the final object directly.
"""


def _compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def build_typed_packet(
    packet: CouncilPacket,
    *,
    pull_detail: bool,
    digest_source: StrategicDigestSource = DEFAULT_DIGEST_SOURCE,
) -> dict[str, Any]:
    """Typed packet over the product ``CouncilPacket``.

    Push mode never adds a field the base packet lacks. Pull mode replaces the bulky sections with the
    bounded digest from ``digest_source`` (Phase 4 ``StrategicDigest`` on live cycles).
    """
    domain_candidates = group_candidate_rows(packet.commitment_candidates)
    head: dict[str, Any] = {
        "contract": TYPED_CONTRACT_VERSION,
        "snapshot_id": packet.snapshot_id,
        "material_hash": packet.material_hash,
        "timeline_id": packet.timeline_id,
        "map_id": packet.map_id,
        "current_tick": packet.current_tick,
        "colony_day": packet.colony_day,
    }
    tail: dict[str, Any] = {
        "domain_candidates": domain_candidates,
        "active_commitments": list(packet.active_commitments or []),
        "monitoring_signals": list(packet.monitoring_signals or []),
    }
    if not pull_detail:
        return {
            **head,
            "global_summary": packet.global_summary,
            "guardian_summaries": packet.guardian_summaries,
            "candidates": packet.candidates,
            "arbiter": packet.arbiter,
            "previous_directive": packet.previous_directive,
            "execution_digest": packet.execution_digest,
            "synthesis_packet_hash": packet.synthesis_packet_hash,
            "logical_call_id": packet.logical_call_id,
            **tail,
        }
    return {
        **head,
        "digest": digest_source.digest(packet),
        "candidates": [
            {
                key: candidate.get(key)
                for key in ("objective_id", "guardian_id", "severity", "locked", "deadline_day")
                if key in candidate
            }
            for candidate in packet.candidates
        ],
        "arbiter": packet.arbiter,
        "previous_directive": packet.previous_directive,
        "synthesis_packet_hash": packet.synthesis_packet_hash,
        "logical_call_id": packet.logical_call_id,
        **tail,
        "views_available": [domain.value for domain in STRATEGIC_DOMAINS],
    }


def typed_system_prompt(*, pull_detail: bool) -> str:
    return COUNCIL_TYPED_SYSTEM + (COUNCIL_PULL_ADDENDUM if pull_detail else "")


def typed_request_body(
    *,
    model: str,
    system: str,
    user_json: str,
    history: Sequence[Mapping[str, str]] = (),
) -> dict[str, Any]:
    """Same transport envelope as the Phase 2 Council request (json_object, output + reasoning caps)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_json},
            *[dict(message) for message in history],
        ],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": COUNCIL_MAX_OUTPUT_TOKENS,
        "extra_body": {
            "provider": dict(COUNCIL_PROVIDER_ROUTING),
            "reasoning": {"max_tokens": COUNCIL_REASONING_MAX_TOKENS},
        },
    }
    return body


def views_message(views: Mapping[str, Any]) -> str:
    return _compact({"views": dict(views)})


def parse_and_compile_typed(
    content: str,
    *,
    snapshot: CouncilSnapshot,
    arbiter: ArbiterDecision,
    reports: list[GuardianReport],
    candidates: list[ObjectiveCandidate],
    candidate_rows: Sequence[Mapping[str, Any]],
    active_rows: Sequence[Mapping[str, Any]] | None,
) -> tuple[CouncilDirectiveProposal, FiveDayDirective, DirectiveCompileResult, TypedDecision]:
    proposal, decision = parse_typed_proposal(content, candidate_rows=candidate_rows, active_rows=active_rows)
    compiled = compile_directive(proposal, snapshot=snapshot, arbiter=arbiter, candidates=candidates)
    validate_directive_semantics(compiled.directive, snapshot=snapshot, arbiter=arbiter, reports=reports)
    return proposal, compiled.directive, compiled, decision


_PARSE_ERRORS = (json.JSONDecodeError, ValueError, ValidationError, DirectiveValidationError, CompilerError)


@dataclass
class _CallLog:
    calls: list[dict[str, Any]] = field(default_factory=list)
    digest_source: str | None = None

    def add(self, *, kind: str, usage: Mapping[str, Any], provider_call_id: str | None) -> None:
        self.calls.append(
            {
                "kind": kind,
                "provider_call_id": provider_call_id,
                "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "reported_cost_usd": usage.get("reported_cost_usd"),
                "latency_ms": usage.get("latency_ms"),
            }
        )

    def total(self, key: str) -> Any:
        values = [c[key] for c in self.calls if c.get(key) is not None]
        if not values:
            return None
        return sum(values)


async def request_council_directive_typed(
    settings: Settings,
    *,
    snapshot: CouncilSnapshot,
    reports: list[GuardianReport],
    arbiter: ArbiterDecision,
    digest: ExecutionDigest,
    pruned_candidates: list[ObjectiveCandidate],
    synthesis: CouncilSynthesisPacket,
    commitment_context: CouncilCommitmentContext,
    pull_detail: bool = False,
    previous: FiveDayDirective | None = None,
    completer: CouncilCompleter | None = None,
    response_store: CouncilResponseStore | None = None,
    run_id: str | None = None,
    digest_source: StrategicDigestSource = DEFAULT_DIGEST_SOURCE,
) -> tuple[
    FiveDayDirective | None,
    CouncilCallRecord,
    CouncilDirectiveProposal | None,
    DirectiveCompileResult | None,
]:
    logical = synthesis.logical_call_id
    try:
        model = assert_council_model(settings)
    except CouncilModelGateError as exc:
        name = str(getattr(settings, "council_model", ""))
        return None, CouncilCallRecord(
            model=name,
            requested_model=name,
            failure_class="MODEL_GATE",
            outcome=str(exc)[:500],
            logical_call_id=logical,
        ), None, None

    packet = build_council_packet(
        snapshot=snapshot,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        previous=previous,
        pruned_candidates=pruned_candidates,
        synthesis=synthesis,
        commitment_context=commitment_context,
    )
    rows = list(packet.commitment_candidates or [])
    active = list(packet.active_commitments or [])
    mode = "pull" if pull_detail else "push"

    def parse(content: str) -> tuple[CouncilDirectiveProposal, FiveDayDirective, DirectiveCompileResult, TypedDecision]:
        return parse_and_compile_typed(
            content,
            snapshot=snapshot,
            arbiter=arbiter,
            reports=reports,
            candidates=pruned_candidates,
            candidate_rows=rows,
            active_rows=active,
        )

    def record(**fields: Any) -> CouncilCallRecord:
        base: dict[str, Any] = {"model": model, "requested_model": model, "logical_call_id": logical}
        base.update(fields)
        return CouncilCallRecord(**base)

    if response_store is not None:
        cached = response_store.get_raw_response(logical)
        if cached is not None:
            try:
                proposal, directive, compiled, decision = parse(cached)
            except _PARSE_ERRORS as exc:
                _persist_compile_audit(response_store, logical, invalid=isinstance(exc, CompilerError))
                return None, record(
                    provider_success=True,
                    failure_class="VALIDATION_REJECTED",
                    outcome=f"cached_invalid:{type(exc).__name__}: {exc}"[:500],
                    reused_persisted_response=True,
                ), None, None
            _persist_compile_audit(response_store, logical, compiled=compiled)
            return directive, record(
                provider_success=True,
                schema_valid=True,
                semantic_valid=True,
                outcome="ok_reused",
                install_source=InstallSource.PROVIDER,
                reused_persisted_response=True,
                product_result=_product(directive, proposal, decision, rows, mode, _CallLog(), []),
            ), proposal, compiled

    system = typed_system_prompt(pull_detail=pull_detail)
    user_json = _compact(build_typed_packet(packet, pull_detail=pull_detail, digest_source=digest_source))
    artifacts_dir = Path(getattr(settings, "artifacts_dir", None) or "artifacts")
    history: list[dict[str, str]] = []
    call_log = _CallLog(digest_source=digest_source.source if pull_detail else None)
    requested_views: list[str] = []
    last_request: dict[str, Any] | None = None
    last_storage: str | None = None
    last_provider_call_id: str | None = None
    content: str | None = None
    completed: CouncilCompletion | None = None

    for call_index in range(MAX_PROVIDER_CALLS_PER_CYCLE):
        is_pull_probe = pull_detail and call_index == 0
        raw_key = f"{logical}{PULL_CALL_SUFFIX}" if is_pull_probe else logical
        reused = response_store.get_raw_response(raw_key) if (response_store is not None and is_pull_probe) else None
        if reused is not None:
            content = reused
            call_log.calls.append({"kind": "pull_probe", "reused_persisted_response": True})
        else:
            request = typed_request_body(model=model, system=system, user_json=user_json, history=history)
            provider_call_id = str(uuid.uuid4())
            try:
                storage, sanitized = commit_sanitized_request(
                    response_store,
                    logical_call_id=logical,
                    provider_call_id=provider_call_id,
                    request=request,
                    run_id=run_id,
                    artifacts_dir=artifacts_dir,
                )
            except RuntimeError as exc:
                if OBSERVABILITY_FAILURE not in str(exc):
                    raise
                return None, record(
                    failure_class=OBSERVABILITY_FAILURE,
                    outcome=OBSERVABILITY_FAILURE,
                    provider_call_id=provider_call_id,
                    observability_status=OBSERVABILITY_FAILURE,
                    product_result=_partial(mode, call_log, requested_views),
                ), None, None
            last_request, last_storage, last_provider_call_id = sanitized, storage, provider_call_id
            blocked = _admit(settings, model, completer)
            if blocked is not None:
                return None, record(
                    failure_class=blocked[0],
                    outcome=blocked[1],
                    provider_call_id=provider_call_id,
                    sanitized_request=sanitized,
                    request_storage=storage,
                    observability_status=storage,
                    product_result=_partial(mode, call_log, requested_views),
                ), None, None
            started = time.perf_counter()
            try:
                completed = await (_openrouter_complete(settings, request) if completer is None else completer(request))
            except Exception as exc:
                latency = (time.perf_counter() - started) * 1000
                details = failure_details(exc)
                if response_store is not None:
                    response_store.save_raw_response(
                        raw_key,
                        raw=json.dumps(
                            {
                                "error": f"{type(exc).__name__}: {exc}"[:500],
                                "failure_class": details["failure_class"],
                                "provider_call_id": provider_call_id,
                            }
                        ),
                        usage={"latency_ms": latency, "provider_call_id": provider_call_id},
                    )
                return None, record(
                    failure_class=details["failure_class"],
                    latency_ms=latency,
                    outcome=f"{type(exc).__name__}: {exc}"[:500],
                    provider_call_id=provider_call_id,
                    sanitized_request=sanitized,
                    request_storage=storage,
                    observability_status=storage,
                    product_result=_partial(mode, call_log, requested_views),
                ), None, None
            latency = getattr(completed, "latency_ms", None) or (time.perf_counter() - started) * 1000
            usage = {
                "input_tokens": getattr(completed, "input_tokens", None),
                "output_tokens": getattr(completed, "output_tokens", None),
                "total_tokens": getattr(completed, "total_tokens", None),
                "reported_cost_usd": getattr(completed, "reported_cost_usd", None),
                "latency_ms": latency,
                "requested_model": model,
                "response_model": getattr(completed, "resolved_model", None),
                "provider_call_id": provider_call_id,
                "provider_request_id": getattr(completed, "provider_request_id", None),
                "call_kind": "pull_probe" if is_pull_probe else "final",
                "raw_dump": redact_secrets(getattr(completed, "raw_dump", None) or {}),
            }
            if response_store is not None:
                response_store.save_raw_response(raw_key, raw=completed.content, usage=usage)
            call_log.add(kind=str(usage["call_kind"]), usage=usage, provider_call_id=provider_call_id)
            content = completed.content
            if getattr(completed, "finish_reason", None) == "length":
                outcome = (
                    f"{MODEL_OUTPUT_TRUNCATED}: finish_reason=length output_tokens={usage['output_tokens']}"
                    f"/{COUNCIL_MAX_OUTPUT_TOKENS}; no retry; fallback=prior directive"
                )
                return None, _totals(
                    record(
                        response_model=usage["response_model"],
                        provider_success=True,
                        failure_class=MODEL_OUTPUT_TRUNCATED,
                        outcome=outcome,
                        provider_call_id=provider_call_id,
                        sanitized_request=sanitized,
                        request_storage=storage,
                        sanitized_response=sanitize_provider_payload(completed.content),
                        observability_status=storage,
                        product_result=_partial(mode, call_log, requested_views),
                    ),
                    call_log,
                ), None, None

        assert content is not None
        if not is_pull_probe:
            break
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            payload = None
        if not (isinstance(payload, dict) and "detail_requests" in payload):
            if response_store is not None and response_store.get_raw_response(logical) is None:
                response_store.save_raw_response(logical, raw=content, usage={"call_kind": "final_on_probe"})
            break
        try:
            domains = parse_detail_request(payload, snapshot_id=packet.snapshot_id)
        except TypedProposalError as exc:
            return None, _invalid(record, exc, response_store, logical, content, call_log, mode, requested_views,
                                  last_provider_call_id, last_request, last_storage), None, None
        requested_views = [d.value for d in domains]
        views = build_domain_views(packet, domains)
        history = [
            {"role": "assistant", "content": content},
            {"role": "user", "content": views_message(views)},
        ]

    assert content is not None
    try:
        proposal, directive, compiled, decision = parse(content)
    except _PARSE_ERRORS as exc:
        return None, _invalid(record, exc, response_store, logical, content, call_log, mode, requested_views,
                              last_provider_call_id, last_request, last_storage), None, None

    _persist_compile_audit(response_store, logical, compiled=compiled)
    return directive, _totals(
        record(
            response_model=None if completed is None else getattr(completed, "resolved_model", None),
            provider_success=True,
            schema_valid=True,
            semantic_valid=True,
            outcome="ok",
            install_source=InstallSource.PROVIDER,
            provider_call_id=last_provider_call_id,
            sanitized_request=last_request,
            request_storage=last_storage,
            sanitized_response=sanitize_provider_payload(content),
            parsed_result={
                "schema_valid": True,
                "semantic_valid": True,
                "model_order_status": compiled.model_order_status.value,
            },
            product_result=_product(directive, proposal, decision, rows, mode, call_log, requested_views),
            observability_status=last_storage,
        ),
        call_log,
    ), proposal, compiled


def _admit(settings: Settings, model: str, completer: CouncilCompleter | None) -> tuple[str, str] | None:
    """Durable OpenRouter budget admission before every paid send (injected completers skip it)."""
    if completer is not None:
        return None
    from rimplayer.openrouter_budget import admit_openrouter_call

    decision = admit_openrouter_call(db_path=settings.db_path(), model=model)
    if decision.allowed:
        return None
    return "OPENROUTER_BUDGET_BLOCKED", f"OPENROUTER_BUDGET_BLOCKED:{decision.state}"


def _partial(mode: str, call_log: _CallLog, requested_views: list[str]) -> dict[str, Any]:
    return {
        "typed_contract": TYPED_CONTRACT_VERSION,
        "mode": mode,
        "provider_calls": call_log.calls,
        "detail_requests": requested_views,
        "digest_source": call_log.digest_source,
    }


def _product(
    directive: FiveDayDirective,
    proposal: CouncilDirectiveProposal,
    decision: TypedDecision,
    rows: list[dict[str, Any]],
    mode: str,
    call_log: _CallLog,
    requested_views: list[str],
) -> dict[str, Any]:
    return {
        "install_source": InstallSource.PROVIDER.value,
        "directive_id": directive.directive_id,
        "objective_ids": [o.objective_id for o in directive.objectives],
        "commitment_objective_ids": [c.objective_id for c in proposal.commitments],
        "commitment_rejections": len(proposal.commitment_rejections),
        "commitment_candidates": len(rows),
        "commitments_required_missing": any(
            r.error.startswith(COMMITMENTS_REQUIRED) for r in proposal.commitment_rejections
        ),
        "typed": decision.summary(),
        **_partial(mode, call_log, requested_views),
    }


def _totals(record: CouncilCallRecord, call_log: _CallLog) -> CouncilCallRecord:
    return record.model_copy(
        update={
            "input_tokens": call_log.total("input_tokens"),
            "output_tokens": call_log.total("output_tokens"),
            "total_tokens": (
                None
                if call_log.total("input_tokens") is None and call_log.total("output_tokens") is None
                else int(call_log.total("input_tokens") or 0) + int(call_log.total("output_tokens") or 0)
            ),
            "reported_cost_usd": call_log.total("reported_cost_usd"),
            "latency_ms": call_log.total("latency_ms"),
        }
    )


def _invalid(
    record: Any,
    exc: Exception,
    response_store: CouncilResponseStore | None,
    logical: str,
    content: str,
    call_log: _CallLog,
    mode: str,
    requested_views: list[str],
    provider_call_id: str | None,
    sanitized_request: dict[str, Any] | None,
    storage: str | None,
) -> CouncilCallRecord:
    _persist_compile_audit(response_store, logical, invalid=isinstance(exc, CompilerError))
    error = f"{type(exc).__name__}: {exc}"[:500]
    return _totals(
        record(
            provider_success=True,
            failure_class="MODEL_RESULT_INVALID",
            outcome=error,
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            request_storage=storage,
            sanitized_response=sanitize_provider_payload(content),
            parsed_result={"schema_valid": False, "semantic_valid": False, "error": error},
            product_result=_partial(mode, call_log, requested_views),
            observability_status=storage,
        ),
        call_log,
    )


__all__ = [
    "COUNCIL_PULL_ADDENDUM",
    "COUNCIL_TYPED_SYSTEM",
    "MAX_DETAIL_REQUESTS",
    "MAX_PROVIDER_CALLS_PER_CYCLE",
    "build_typed_packet",
    "parse_and_compile_typed",
    "request_council_directive_typed",
    "typed_request_body",
    "typed_system_prompt",
    "views_message",
]
