"""OpenRouter client for qwen/qwen3.7-flash. Emits CouncilDirectiveProposal only."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from rimplayer.cloud.failures import failure_details
from rimplayer.config import Settings
from rimplayer.council.compiler import CompilerError, compile_directive
from rimplayer.council.models import (
    COMMITMENTS_REQUIRED,
    MAX_COMMITMENT_PROPOSALS,
    ArbiterDecision,
    CommitmentProposal,
    CommitmentProposalRejection,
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
    ModelOrderStatus,
    ObjectiveCandidate,
)
from rimplayer.council.validate import DirectiveValidationError, validate_directive_semantics
from rimplayer.failures import redact_secrets
from rimplayer.logging import get_logger
from rimplayer.planner.cloud import CLOUD_TIMEOUT_SECONDS, has_cloud_credentials
from rimplayer.planner.openrouter_client import (
    openrouter_cache_key,
    persistent_openrouter_client,
    timeout_profile,
)

log = get_logger(__name__)

COUNCIL_MODEL = "qwen/qwen3.7-flash"
FORBIDDEN_COUNCIL_MODELS = frozenset(
    {
        "qwen/qwen3-235b-a22b",
        "qwen/qwen3.7-plus",
        "qwen/qwen3.8-flash",
    }
)
COUNCIL_CONNECT_TIMEOUT_SECONDS = 30.0
COUNCIL_READ_TIMEOUT_SECONDS = 90.0
COUNCIL_PROVIDER_BUDGET_SECONDS = COUNCIL_CONNECT_TIMEOUT_SECONDS + COUNCIL_READ_TIMEOUT_SECONDS
COUNCIL_MAX_OUTPUT_TOKENS = 4096
# Reasoning tokens count against max_completion_tokens (OpenRouter reasoning docs); without a cap the
# model can spend the whole budget thinking and return a truncated reply (finish_reason=length).
COUNCIL_REASONING_MAX_TOKENS = 2048
MODEL_OUTPUT_TRUNCATED = "MODEL_OUTPUT_TRUNCATED"
# Inline SQLite / call_record cap; larger bodies go to artifacts/provider_calls/.
PROVIDER_REQUEST_INLINE_CAP = 128 * 1024
STORED_FULL = "STORED_FULL"
STORED_EXTERNAL_FULL = "STORED_EXTERNAL_FULL"
OBSERVABILITY_FAILURE = "OBSERVABILITY_FAILURE"


class CouncilTimeoutProfileError(RuntimeError):
    """Effective Council client timeouts are not the intended connect/read profile."""


class CouncilOutputTruncatedError(ValueError):
    """Provider stopped at the output budget (finish_reason=length) before emitting any content."""


def assert_council_timeout_profile(settings: Settings) -> dict[str, Any]:
    """Assert Council OpenRouter client is connect 30s / read 90s before a live send.

    Also records that ``CLOUD_TIMEOUT_SECONDS`` (legacy cloud brain) must not truncate
    Council — Council uses ``persistent_openrouter_client``, not CloudPlanner.
    """
    client, timeout = persistent_openrouter_client(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    profile = timeout_profile(timeout)
    cache_key = openrouter_cache_key(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    client_timeout = getattr(client, "timeout", None)
    client_profile = (
        timeout_profile(client_timeout)
        if client_timeout is not None and hasattr(client_timeout, "connect")
        else None
    )
    ok = (
        profile.get("connect") == COUNCIL_CONNECT_TIMEOUT_SECONDS
        and profile.get("read") == COUNCIL_READ_TIMEOUT_SECONDS
        and (
            client_profile is None
            or (
                client_profile.get("connect") == COUNCIL_CONNECT_TIMEOUT_SECONDS
                and client_profile.get("read") == COUNCIL_READ_TIMEOUT_SECONDS
            )
        )
        and float(CLOUD_TIMEOUT_SECONDS) < COUNCIL_READ_TIMEOUT_SECONDS
    )
    evidence = {
        "ok": ok,
        "intended_connect": COUNCIL_CONNECT_TIMEOUT_SECONDS,
        "intended_read": COUNCIL_READ_TIMEOUT_SECONDS,
        "effective_timeout": profile,
        "client_timeout": client_profile,
        "cache_key": {
            "base_url": cache_key[0],
            "key_hash": cache_key[1],
            "connect_timeout": cache_key[2],
            "read_timeout": cache_key[3],
        },
        "cloud_timeout_seconds": CLOUD_TIMEOUT_SECONDS,
        "cloud_timeout_must_not_truncate_council": True,
        "council_uses_persistent_openrouter_client": True,
        "council_provider_budget_seconds": COUNCIL_PROVIDER_BUDGET_SECONDS,
    }
    if not ok:
        raise CouncilTimeoutProfileError(
            f"Council timeout profile mismatch: {evidence}"
        )
    return evidence

COUNCIL_PROVIDER_ROUTING = {
    "sort": "latency",
    "allow_fallbacks": True,
}

COUNCIL_SYSTEM = """You are the Guardian Council orchestrator for a RimWorld colony.
Return one JSON object with exactly these fields:
- snapshot_id: must equal the packet snapshot_id exactly
- objective_plan: array of 3 to 7 objects, each with objective_id, priority_order (1..n), phase
  (IMMEDIATE|NEAR|WINDOW|DISCRETIONARY). objective_id MUST be chosen from the packet candidates
  list only. Never invent free-text objectives. Never return DirectiveObjective objects.
- strategic_intent, rationale_summary, risk_notes, discretionary_notes: short prose for humans only

Respect arbiter locked_objective_ids and must_precede / priority_tiers.
Do not emit ActionIntents, RIMAPI routes, coordinates as actions, pawn ids, or gameplay tools.
Do not include chain-of-thought.
"""

COUNCIL_COMMITMENT_ADDENDUM = """
In addition to the fields above, return the field commitments. It is REQUIRED whenever the packet
commitment_candidates list is non-empty: select 1 to 3 candidates, most urgent first. Never omit it and
never return [] while commitment_candidates is non-empty; return [] only when that list is empty.
A commitment creates no work and no action: it names a measurable outcome the controller already
tracks and verifies deterministically. Each object has exactly:
objective_id and domain (copied exactly from one commitment_candidates entry), priority_order (1..16),
phase (IMMEDIATE|NEAR|WINDOW|DISCRETIONARY), due_in_game_hours (a number inside that candidate's
horizon_h [min, max], or null), review_in_game_hours (0.5..120), strategic_reason (one short sentence).
Optionally add supersedes_objective_id (an active_commitments objective_id) with supersession_reason.
Never invent ids, predicates, targets or numbers outside the bounds. active_commitments stay in force
unless you supersede them explicitly. monitoring_signals are deterministic colony alerts: they raise
urgency and are never a reason to skip commitments.
Keep reasoning brief: decide once; do not draft or re-check the JSON inside your reasoning.
"""

COUNCIL_CONTEXT_ADDENDUM = """
strategic_digest (when present) is a bounded deterministic colony summary: safety flags, domain levels,
major threats, active alerts, commitment status, trends and recent execution outcomes. scene_relations
(when present) are deterministic spatial facts. Both are read-only evidence for urgency and ordering;
they are never actions and never a source of ids, coordinates or DefNames.
"""


class CouncilCompletion(Protocol):
    content: str
    latency_ms: float
    resolved_model: str | None
    provider: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    reported_cost_usd: float | None


class CouncilCompleter(Protocol):
    async def __call__(self, request: dict[str, Any]) -> CouncilCompletion: ...


class CouncilModelGateError(RuntimeError):
    """settings.council_model is not the hard-gated Qwen flash model."""


class CouncilResponseStore(Protocol):
    def get_raw_response(self, logical_call_id: str) -> str | None: ...

    def save_raw_response(
        self,
        logical_call_id: str,
        *,
        raw: str,
        usage: dict[str, Any] | None = None,
    ) -> None: ...

    def save_compile_audit(
        self,
        logical_call_id: str,
        *,
        compile_result: DirectiveCompileResult | None = None,
        model_order_status: str | None = None,
    ) -> None: ...

    def commit_provider_request(
        self,
        logical_call_id: str,
        *,
        provider_call_id: str,
        sanitized_request: dict[str, Any],
        run_id: str | None = None,
    ) -> str:
        """Persist sanitized request before network send. Returns STORED_FULL|STORED_EXTERNAL_FULL."""
        ...

    def get_provider_request(self, logical_call_id: str) -> dict[str, Any] | None: ...


def assert_council_model(settings: Settings) -> str:
    model = (getattr(settings, "council_model", None) or COUNCIL_MODEL).strip()
    if model != COUNCIL_MODEL:
        raise CouncilModelGateError(
            f"council_model hard gate failed: expected {COUNCIL_MODEL!r}, got {model!r}"
        )
    if model in FORBIDDEN_COUNCIL_MODELS:
        raise CouncilModelGateError(f"forbidden council model: {model}")
    return model


def build_council_packet(
    *,
    snapshot: CouncilSnapshot,
    reports: list[GuardianReport],
    arbiter: ArbiterDecision,
    digest: ExecutionDigest,
    previous: FiveDayDirective | None,
    pruned_candidates: list[ObjectiveCandidate],
    synthesis: CouncilSynthesisPacket,
    commitment_context: CouncilCommitmentContext | None = None,
) -> CouncilPacket:
    context = (commitment_context or CouncilCommitmentContext()).bounded()
    summaries = [
        {
            "guardian_id": report.guardian_id.value,
            "severity": report.severity.value,
            "risks": report.risks,
            "objectives": report.objectives,
            "evidence": report.evidence,
            "claims": [claim.model_dump() for claim in report.claims],
            "candidate_ids": [c.objective_id for c in report.candidates],
            "deferred_note": report.constraints,
        }
        for report in reports
    ]
    return CouncilPacket(
        snapshot_id=snapshot.snapshot_id,
        material_hash=snapshot.material_hash,
        timeline_id=snapshot.timeline_id,
        map_id=snapshot.map_id,
        current_tick=snapshot.current_tick,
        colony_day=snapshot.colony_day,
        global_summary=snapshot.global_summary,
        guardian_summaries=summaries,
        candidates=[c.model_dump(mode="json") for c in pruned_candidates],
        arbiter=arbiter.model_dump(mode="json"),
        previous_directive=None if previous is None else {
            "directive_id": previous.directive_id,
            "objective_ids": [o.objective_id for o in previous.objectives],
            "hard_constraints": previous.hard_constraints,
        },
        execution_digest=digest.model_dump(mode="json"),
        synthesis_packet_hash=synthesis.synthesis_packet_hash,
        logical_call_id=synthesis.logical_call_id,
        commitment_candidates=context.commitment_candidates,
        active_commitments=context.active_commitments,
        monitoring_signals=context.monitoring_signals,
        strategic_digest=context.strategic_digest,
        scene_relations=context.scene_relations,
    )


def council_request_body(*, model: str, packet: CouncilPacket) -> dict[str, Any]:
    """JSON object mode. Never send require_parameters or a json_schema response_format."""
    provider_routing: dict[str, Any] = dict(COUNCIL_PROVIDER_ROUTING)
    response_format: dict[str, Any] = {"type": "json_object"}
    system = COUNCIL_SYSTEM
    if packet.commitment_candidates is not None:
        system = COUNCIL_SYSTEM + COUNCIL_COMMITMENT_ADDENDUM
    if packet.strategic_digest is not None or packet.scene_relations is not None:
        system = system + COUNCIL_CONTEXT_ADDENDUM
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": packet.request_json()},
        ],
        "response_format": response_format,
        "max_completion_tokens": COUNCIL_MAX_OUTPUT_TOKENS,
        "extra_body": {"provider": provider_routing},
    }
    if packet.commitment_candidates is not None:
        body["extra_body"]["reasoning"] = {"max_tokens": COUNCIL_REASONING_MAX_TOKENS}
    if provider_routing.get("require_parameters"):
        raise RuntimeError("council must not set require_parameters=true")
    if response_format.get("type") != "json_object":
        raise RuntimeError("council must use json_object mode only")
    return body


def parse_proposal(
    content: str,
    *,
    allow_commitments: bool = False,
    commitment_candidates: Sequence[Mapping[str, Any]] | None = None,
) -> CouncilDirectiveProposal:
    """``commitment_candidates`` (the packet rows) enables the selection constraint: ids, domains and
    horizons are checked against the rows, and a reply without any valid commitment while rows exist
    records a ``COMMITMENTS_REQUIRED`` rejection. The directive itself is never invalidated by this."""
    payload = json.loads(content)
    if not isinstance(payload, dict):
        raise ValueError("council response was not an object")
    # Reject legacy FiveDayDirective-shaped payloads that put string objectives.
    if "objectives" in payload and "objective_plan" not in payload:
        raise ValueError("MODEL_RESULT_INVALID:legacy objectives field; expect objective_plan")
    if not allow_commitments:
        # An empty list is what a serialized flag-OFF proposal carries; anything else is rejected.
        if payload.get("commitments", []) != []:
            raise ValueError("MODEL_RESULT_INVALID:commitments field while commitments are disabled")
        payload.pop("commitments", None)
        return CouncilDirectiveProposal.model_validate(payload)
    raw = payload.pop("commitments", None)
    proposal = CouncilDirectiveProposal.model_validate(payload)
    accepted, rejected = _parse_commitments(raw)
    if commitment_candidates is not None:
        accepted, rejected = _check_selection(accepted, rejected, raw, commitment_candidates)
    proposal.commitments = accepted
    proposal._commitment_rejections = rejected
    return proposal


def _candidate_horizon(row: Mapping[str, Any]) -> tuple[float, float] | None:
    bounds = row.get("horizon_h", row.get("allowed_horizon_hours"))
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return None
    try:
        return float(bounds[0]), float(bounds[1])
    except (TypeError, ValueError):
        return None


def _check_selection(
    accepted: list[CommitmentProposal],
    rejected: list[CommitmentProposalRejection],
    raw: object,
    candidates: Sequence[Mapping[str, Any]],
) -> tuple[list[CommitmentProposal], list[CommitmentProposalRejection]]:
    rows = {str(row.get("objective_id")): row for row in candidates if isinstance(row, Mapping)}
    raw_items = raw if isinstance(raw, list) else []
    kept: list[CommitmentProposal] = []
    rejected = list(rejected)
    for item in accepted:
        index = next(
            (i for i, r in enumerate(raw_items) if isinstance(r, dict) and r.get("objective_id") == item.objective_id),
            0,
        )
        row = rows.get(item.objective_id)
        error: str | None = None
        if row is None:
            error = "UNKNOWN_OBJECTIVE: objective_id not in commitment_candidates"
        elif str(row.get("domain")) != item.domain.value:
            error = f"DOMAIN_MISMATCH: {item.domain.value} != {row.get('domain')}"
        else:
            bounds = _candidate_horizon(row)
            due = item.due_in_game_hours
            if bounds is not None and due is not None and not bounds[0] <= due <= bounds[1]:
                error = f"DUE_OUT_OF_BOUNDS: {due:g}h not in [{bounds[0]:g}, {bounds[1]:g}]"
        if error is None:
            kept.append(item)
        else:
            rejected.append(CommitmentProposalRejection(index=index, objective_id=item.objective_id, error=error))
    if rows and not kept:
        rejected.append(
            CommitmentProposalRejection(
                index=len(raw_items),
                error=(
                    f"{COMMITMENTS_REQUIRED}: 0 valid commitments with {len(rows)} eligible candidates "
                    f"({'key missing' if raw is None else f'{len(raw_items)} proposed'})"
                ),
            )
        )
    return kept, rejected


def _parse_commitments(
    raw: object,
) -> tuple[list[CommitmentProposal], list[CommitmentProposalRejection]]:
    """Validate each item alone: a bad commitment is recorded, not fatal to the directive."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [CommitmentProposalRejection(index=0, error="commitments must be an array")]
    accepted: list[CommitmentProposal] = []
    rejected: list[CommitmentProposalRejection] = []
    for index, item in enumerate(raw):
        objective_id = item.get("objective_id") if isinstance(item, dict) else None
        label = str(objective_id)[:80] if objective_id is not None else None
        if index >= MAX_COMMITMENT_PROPOSALS:
            rejected.append(
                CommitmentProposalRejection(index=index, objective_id=label, error="over proposal cap")
            )
            continue
        try:
            accepted.append(CommitmentProposal.model_validate(item))
        except ValidationError as exc:
            error = "; ".join(str(err.get("msg")) for err in exc.errors())[:300]
            rejected.append(CommitmentProposalRejection(index=index, objective_id=label, error=error))
    return accepted, rejected


def parse_and_compile_directive(
    content: str,
    *,
    snapshot: CouncilSnapshot,
    arbiter: ArbiterDecision,
    reports: list[GuardianReport],
    candidates: list[ObjectiveCandidate],
    allow_commitments: bool = False,
    commitment_candidates: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[CouncilDirectiveProposal, FiveDayDirective, DirectiveCompileResult]:
    proposal = parse_proposal(
        content, allow_commitments=allow_commitments, commitment_candidates=commitment_candidates
    )
    compiled = compile_directive(
        proposal,
        snapshot=snapshot,
        arbiter=arbiter,
        candidates=candidates,
    )
    directive = compiled.directive
    validate_directive_semantics(directive, snapshot=snapshot, arbiter=arbiter, reports=reports)
    return proposal, directive, compiled


# Back-compat name used by older tests — compiles via proposal path only.
def parse_and_validate_directive(
    content: str,
    *,
    snapshot: CouncilSnapshot,
    arbiter: ArbiterDecision,
    reports: list[GuardianReport],
    candidates: list[ObjectiveCandidate] | None = None,
) -> FiveDayDirective:
    cand = candidates if candidates is not None else [
        c for report in reports for c in report.candidates
    ]
    _, directive, _ = parse_and_compile_directive(
        content,
        snapshot=snapshot,
        arbiter=arbiter,
        reports=reports,
        candidates=cand,
    )
    return directive


def _persist_compile_audit(
    response_store: CouncilResponseStore | None,
    logical_call_id: str,
    *,
    compiled: DirectiveCompileResult | None = None,
    invalid: bool = False,
) -> None:
    if response_store is None:
        return
    saver = getattr(response_store, "save_compile_audit", None)
    if not callable(saver):
        return
    if compiled is not None:
        saver(logical_call_id, compile_result=compiled)
    elif invalid:
        saver(logical_call_id, model_order_status=ModelOrderStatus.INVALID.value)


def sanitize_provider_payload(raw: object) -> dict[str, Any]:
    """Redact secrets; return Feed-compatible sanitized blob with size/sha256."""
    cleaned = redact_secrets(raw)
    if isinstance(cleaned, (dict, list)):
        text = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"), default=str)
    else:
        text = str(cleaned)
    encoded = text.encode("utf-8")
    return {
        "text": text,
        "size": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "truncated": False,
    }


def persist_external_provider_payload(
    *,
    run_id: str | None,
    provider_call_id: str,
    kind: str,
    sanitized: dict[str, Any],
    artifacts_dir: Path,
) -> dict[str, Any]:
    """Write oversized sanitized payload to artifacts/provider_calls/<run_id>/."""
    run_key = run_id or "unknown_run"
    out_dir = Path(artifacts_dir) / "provider_calls" / run_key
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{provider_call_id}_{kind}.json"
    body = json.dumps(sanitized, ensure_ascii=False, indent=2)
    encoded = body.encode("utf-8")
    path.write_bytes(encoded)
    return {
        "text": None,
        "size": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "truncated": False,
        "content_external": True,
        "external_path": str(path),
    }


def commit_sanitized_request(
    response_store: CouncilResponseStore | None,
    *,
    logical_call_id: str,
    provider_call_id: str,
    request: dict[str, Any],
    run_id: str | None,
    artifacts_dir: Path,
) -> tuple[str, dict[str, Any]]:
    """Sanitize + commit request. Raises RuntimeError on OBSERVABILITY_FAILURE."""
    sanitized = sanitize_provider_payload(request)
    blob = sanitized
    if int(sanitized.get("size") or 0) > PROVIDER_REQUEST_INLINE_CAP:
        blob = persist_external_provider_payload(
            run_id=run_id,
            provider_call_id=provider_call_id,
            kind="request",
            sanitized=sanitized,
            artifacts_dir=artifacts_dir,
        )
    if response_store is None:
        raise RuntimeError(OBSERVABILITY_FAILURE)
    commit = getattr(response_store, "commit_provider_request", None)
    if not callable(commit):
        raise RuntimeError(OBSERVABILITY_FAILURE)
    status = commit(
        logical_call_id,
        provider_call_id=provider_call_id,
        sanitized_request=blob,
        run_id=run_id,
    )
    if status not in {STORED_FULL, STORED_EXTERNAL_FULL}:
        raise RuntimeError(OBSERVABILITY_FAILURE)
    verified = None
    getter = getattr(response_store, "get_provider_request", None)
    if callable(getter):
        verified = getter(logical_call_id)
    if not isinstance(verified, dict) or not verified.get("sanitized_request"):
        raise RuntimeError(OBSERVABILITY_FAILURE)
    return status, blob


async def request_council_directive(
    settings: Settings,
    *,
    snapshot: CouncilSnapshot,
    reports: list[GuardianReport],
    arbiter: ArbiterDecision,
    digest: ExecutionDigest,
    pruned_candidates: list[ObjectiveCandidate],
    synthesis: CouncilSynthesisPacket,
    previous: FiveDayDirective | None = None,
    completer: CouncilCompleter | None = None,
    response_store: CouncilResponseStore | None = None,
    run_id: str | None = None,
    commitment_context: CouncilCommitmentContext | None = None,
) -> tuple[
    FiveDayDirective | None,
    CouncilCallRecord,
    CouncilDirectiveProposal | None,
    DirectiveCompileResult | None,
]:
    """Exactly one paid call attempt (or reuse persisted raw). No retry on failure."""
    allow_commitments = commitment_context is not None and commitment_context.allows_commitments
    selection_rows = (
        commitment_context.bounded().commitment_candidates
        if commitment_context is not None and allow_commitments
        else None
    )
    try:
        model = assert_council_model(settings)
    except CouncilModelGateError as exc:
        return None, CouncilCallRecord(
            model=str(getattr(settings, "council_model", "")),
            requested_model=str(getattr(settings, "council_model", "")),
            provider_success=False,
            failure_class="MODEL_GATE",
            outcome=str(exc)[:500],
            logical_call_id=synthesis.logical_call_id,
        ), None, None

    # Idempotency: reuse successful persisted raw response.
    if response_store is not None:
        cached = response_store.get_raw_response(synthesis.logical_call_id)
        if cached is not None:
            try:
                proposal, directive, compiled = parse_and_compile_directive(
                    cached,
                    snapshot=snapshot,
                    arbiter=arbiter,
                    reports=reports,
                    candidates=pruned_candidates,
                    allow_commitments=allow_commitments,
                    commitment_candidates=selection_rows,
                )
            except (json.JSONDecodeError, ValueError, DirectiveValidationError, CompilerError) as exc:
                _persist_compile_audit(
                    response_store,
                    synthesis.logical_call_id,
                    invalid=isinstance(exc, CompilerError),
                )
                return None, CouncilCallRecord(
                    model=model,
                    requested_model=model,
                    provider_success=True,
                    schema_valid=False,
                    semantic_valid=False,
                    failure_class="VALIDATION_REJECTED",
                    outcome=f"cached_invalid:{type(exc).__name__}: {exc}"[:500],
                    logical_call_id=synthesis.logical_call_id,
                    reused_persisted_response=True,
                ), None, None
            _persist_compile_audit(
                response_store,
                synthesis.logical_call_id,
                compiled=compiled,
            )
            return directive, CouncilCallRecord(
                model=model,
                requested_model=model,
                provider_success=True,
                schema_valid=True,
                semantic_valid=True,
                outcome="ok_reused",
                install_source=InstallSource.PROVIDER,
                logical_call_id=synthesis.logical_call_id,
                reused_persisted_response=True,
            ), proposal, compiled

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
    request = council_request_body(model=model, packet=packet)
    provider_call_id = str(uuid.uuid4())
    artifacts_dir = Path(getattr(settings, "artifacts_dir", None) or "artifacts")
    try:
        storage_status, sanitized_request = commit_sanitized_request(
            response_store,
            logical_call_id=synthesis.logical_call_id,
            provider_call_id=provider_call_id,
            request=request,
            run_id=run_id,
            artifacts_dir=artifacts_dir,
        )
    except RuntimeError as exc:
        if str(exc) != OBSERVABILITY_FAILURE and OBSERVABILITY_FAILURE not in str(exc):
            raise
        log.warning(
            "OBSERVABILITY_FAILURE provider_call_id=%s logical=%s; not sending",
            provider_call_id,
            synthesis.logical_call_id,
        )
        return None, CouncilCallRecord(
            model=model,
            requested_model=model,
            provider_success=False,
            failure_class=OBSERVABILITY_FAILURE,
            outcome=OBSERVABILITY_FAILURE,
            logical_call_id=synthesis.logical_call_id,
            provider_call_id=provider_call_id,
            observability_status=OBSERVABILITY_FAILURE,
        ), None, None

    if completer is None and (not settings.cloud_enabled or not has_cloud_credentials(settings)):
        log.info("Council orchestrator unavailable: no cloud credentials")
        return None, CouncilCallRecord(
            model=model,
            requested_model=model,
            outcome="no credentials",
            logical_call_id=synthesis.logical_call_id,
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            request_storage=storage_status,
            observability_status=storage_status,
        ), None, None

    # Durable overnight budget guard: admit BEFORE any paid network send.
    # Completer-injected unit tests still pass through unless they hit real OpenRouter.
    if completer is None:
        from rimplayer.openrouter_budget import admit_openrouter_call, budget_snapshot

        decision = admit_openrouter_call(
            db_path=settings.db_path(),
            model=model,
        )
        try:
            budget_snapshot(
                db_path=settings.db_path(),
                model=model,
                artifact_path=Path("artifacts/rimplayer_overnight_final_closeout_01")
                / "OPENROUTER_BUDGET_LATEST.json",
            )
        except OSError:
            log.debug("budget snapshot write skipped", exc_info=True)
        if not decision.allowed:
            log.warning(
                "OPENROUTER_BUDGET_BLOCKED spend=%.4f bound=%.4f remaining=%.4f state=%s",
                decision.current_spend_usd,
                decision.next_call_bound_usd,
                decision.remaining_usd,
                decision.state,
            )
            return None, CouncilCallRecord(
                model=model,
                requested_model=model,
                provider_success=False,
                failure_class="OPENROUTER_BUDGET_BLOCKED",
                outcome=f"OPENROUTER_BUDGET_BLOCKED:{decision.state}",
                logical_call_id=synthesis.logical_call_id,
                provider_call_id=provider_call_id,
                sanitized_request=sanitized_request,
                request_storage=storage_status,
                observability_status=storage_status,
            ), None, None

    started = time.perf_counter()
    completed: CouncilCompletion
    try:
        if completer is None:
            completed = await _openrouter_complete(settings, request)
        else:
            completed = await completer(request)
    except Exception as exc:
        latency = (time.perf_counter() - started) * 1000
        details = failure_details(exc)
        if allow_commitments and isinstance(exc, CouncilOutputTruncatedError):
            details["failure_class"] = MODEL_OUTPUT_TRUNCATED
        log.info(
            "Council orchestrator call failed: %s failure_class=%s",
            type(exc).__name__,
            details["failure_class"],
        )
        chain = details.get("timeout_chain") or []
        chain_note = ""
        if chain:
            chain_note = " chain=" + "->".join(str(item.get("type")) for item in chain)
        if response_store is not None:
            response_store.save_raw_response(
                synthesis.logical_call_id,
                raw=json.dumps(
                    {
                        "error": f"{type(exc).__name__}: {exc}"[:500],
                        "failure_class": details["failure_class"],
                        "provider_call_id": provider_call_id,
                    }
                ),
                usage={"latency_ms": latency, "provider_call_id": provider_call_id},
            )
        return None, CouncilCallRecord(
            model=model,
            requested_model=model,
            provider_success=False,
            failure_class=details["failure_class"],
            latency_ms=latency,
            outcome=f"{type(exc).__name__}: {exc}{chain_note}"[:500],
            logical_call_id=synthesis.logical_call_id,
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            request_storage=storage_status,
            observability_status=storage_status,
        ), None, None

    latency = getattr(completed, "latency_ms", None) or (time.perf_counter() - started) * 1000
    provider_request_id = getattr(completed, "provider_request_id", None)
    http_status = getattr(completed, "http_status", None)
    if http_status is None:
        http_status = 200
    raw_dump = getattr(completed, "raw_dump", None)
    if not isinstance(raw_dump, dict):
        raw_dump = {"content": completed.content}
    # Pre-parse HTTP envelope (redacted). Message content stays in `raw` for idempotent reuse.
    http_response_raw = {
        "http_status": http_status,
        "provider_request_id": provider_request_id,
        "model": getattr(completed, "resolved_model", None),
        "usage": {
            "input_tokens": getattr(completed, "input_tokens", None),
            "output_tokens": getattr(completed, "output_tokens", None),
            "total_tokens": getattr(completed, "total_tokens", None),
            "reported_cost_usd": getattr(completed, "reported_cost_usd", None),
        },
        "latency_ms": latency,
        "reported_cost_usd": getattr(completed, "reported_cost_usd", None),
        "raw": redact_secrets(raw_dump),
    }
    usage = {
        "input_tokens": getattr(completed, "input_tokens", None),
        "output_tokens": getattr(completed, "output_tokens", None),
        "total_tokens": getattr(completed, "total_tokens", None),
        "reported_cost_usd": getattr(completed, "reported_cost_usd", None),
        "latency_ms": latency,
        "requested_model": model,
        "response_model": getattr(completed, "resolved_model", None),
        "provider_call_id": provider_call_id,
        "provider_request_id": provider_request_id,
        "http_status": http_status,
        "http_response_raw": http_response_raw,
    }
    sanitized_response = sanitize_provider_payload(completed.content)
    # Persist raw BEFORE parse/install so a crash cannot cause a second paid call.
    if response_store is not None:
        response_store.save_raw_response(
            synthesis.logical_call_id,
            raw=completed.content,
            usage=usage,
        )

    finish_reason = getattr(completed, "finish_reason", None)
    if allow_commitments and finish_reason == "length":
        # Bounded handling: no retry and no repair call; the manager installs the prior directive.
        output_tokens = usage.get("output_tokens")
        outcome = (
            f"{MODEL_OUTPUT_TRUNCATED}: finish_reason=length output_tokens={output_tokens}"
            f"/{COUNCIL_MAX_OUTPUT_TOKENS}; no retry; fallback=prior directive"
        )
        log.warning("Council reply truncated: %s", outcome)
        return None, CouncilCallRecord(
            model=model,
            requested_model=model,
            response_model=getattr(completed, "resolved_model", None),
            provider_success=True,
            schema_valid=False,
            semantic_valid=False,
            failure_class=MODEL_OUTPUT_TRUNCATED,
            latency_ms=latency,
            outcome=outcome,
            logical_call_id=synthesis.logical_call_id,
            input_tokens=usage.get("input_tokens"),  # type: ignore[arg-type]
            output_tokens=output_tokens,  # type: ignore[arg-type]
            total_tokens=usage.get("total_tokens"),  # type: ignore[arg-type]
            reported_cost_usd=usage.get("reported_cost_usd"),  # type: ignore[arg-type]
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            request_storage=storage_status,
            sanitized_response=sanitized_response,
            parsed_result={"schema_valid": False, "semantic_valid": False, "error": outcome},
            observability_status=storage_status,
        ), None, None

    try:
        proposal, directive, compiled = parse_and_compile_directive(
            completed.content,
            snapshot=snapshot,
            arbiter=arbiter,
            reports=reports,
            candidates=pruned_candidates,
            allow_commitments=allow_commitments,
            commitment_candidates=selection_rows,
        )
    except (json.JSONDecodeError, ValueError, DirectiveValidationError, CompilerError) as exc:
        _persist_compile_audit(
            response_store,
            synthesis.logical_call_id,
            invalid=isinstance(exc, CompilerError),
        )
        parsed_fail = {
            "schema_valid": False,
            "semantic_valid": False,
            "error": f"{type(exc).__name__}: {exc}"[:500],
        }
        return None, CouncilCallRecord(
            model=model,
            requested_model=model,
            response_model=getattr(completed, "resolved_model", None),
            provider_success=True,
            schema_valid=False,
            semantic_valid=False,
            failure_class="MODEL_RESULT_INVALID",
            latency_ms=latency,
            outcome=f"{type(exc).__name__}: {exc}"[:500],
            logical_call_id=synthesis.logical_call_id,
            input_tokens=usage.get("input_tokens"),  # type: ignore[arg-type]
            output_tokens=usage.get("output_tokens"),  # type: ignore[arg-type]
            total_tokens=usage.get("total_tokens"),  # type: ignore[arg-type]
            reported_cost_usd=usage.get("reported_cost_usd"),  # type: ignore[arg-type]
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            request_storage=storage_status,
            sanitized_response=sanitized_response,
            parsed_result=parsed_fail,
            observability_status=storage_status,
        ), None, None

    _persist_compile_audit(
        response_store,
        synthesis.logical_call_id,
        compiled=compiled,
    )
    product: dict[str, Any] = {
        "install_source": InstallSource.PROVIDER.value,
        "directive_id": directive.directive_id,
        "objective_ids": [o.objective_id for o in directive.objectives],
    }
    if allow_commitments:
        product["commitment_objective_ids"] = [c.objective_id for c in proposal.commitments]
        product["commitment_rejections"] = len(proposal.commitment_rejections)
        product["commitment_candidates"] = len(selection_rows or [])
        product["commitments_required_missing"] = any(
            r.error.startswith(COMMITMENTS_REQUIRED) for r in proposal.commitment_rejections
        )
    parsed_ok = {
        "schema_valid": True,
        "semantic_valid": True,
        "model_order_status": compiled.model_order_status.value,
    }
    return directive, CouncilCallRecord(
        model=model,
        requested_model=model,
        response_model=getattr(completed, "resolved_model", None),
        provider_success=True,
        schema_valid=True,
        semantic_valid=True,
        latency_ms=latency,
        outcome="ok",
        install_source=InstallSource.PROVIDER,
        logical_call_id=synthesis.logical_call_id,
        input_tokens=usage.get("input_tokens"),  # type: ignore[arg-type]
        output_tokens=usage.get("output_tokens"),  # type: ignore[arg-type]
        total_tokens=usage.get("total_tokens"),  # type: ignore[arg-type]
        reported_cost_usd=usage.get("reported_cost_usd"),  # type: ignore[arg-type]
        provider_call_id=provider_call_id,
        sanitized_request=sanitized_request,
        request_storage=storage_status,
        sanitized_response=sanitized_response,
        parsed_result=parsed_ok,
        product_result=product,
        observability_status=storage_status,
    ), proposal, compiled


class _Completion:
    def __init__(
        self,
        *,
        content: str,
        latency_ms: float,
        resolved_model: str | None,
        provider: str | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        reported_cost_usd: float | None = None,
        raw_dump: dict[str, Any] | None = None,
        provider_request_id: str | None = None,
        http_status: int | None = 200,
        finish_reason: str | None = None,
    ) -> None:
        self.finish_reason = finish_reason
        self.content = content
        self.latency_ms = latency_ms
        self.resolved_model = resolved_model
        self.provider = provider
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = total_tokens
        self.reported_cost_usd = reported_cost_usd
        self.raw_dump = raw_dump
        self.provider_request_id = provider_request_id
        self.http_status = http_status


async def _openrouter_complete(settings: Settings, request: dict[str, Any]) -> _Completion:
    client, timeout = persistent_openrouter_client(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    started = time.perf_counter()
    response = await client.chat.completions.create(**request, timeout=timeout)
    # Capture full SDK dump BEFORE content parse / product compile.
    dumped = response.model_dump() if hasattr(response, "model_dump") else {}
    if not isinstance(dumped, dict):
        dumped = {}
    provider_request_id = (
        str(dumped.get("id") or getattr(response, "id", None) or "") or None
    )
    resolved = str(getattr(response, "model", None) or dumped.get("model") or "") or None
    provider = dumped.get("provider") if isinstance(dumped, dict) else None
    if provider is None:
        provider = getattr(response, "provider", None)
    choice = response.choices[0].message.content if response.choices else None
    finish_reason = getattr(response.choices[0], "finish_reason", None) if response.choices else None
    if not choice:
        if finish_reason == "length":
            raise CouncilOutputTruncatedError("EMPTY_RESPONSE finish_reason=length")
        raise ValueError("EMPTY_RESPONSE")
    usage = dumped.get("usage") if isinstance(dumped, dict) else None
    input_tokens = output_tokens = total_tokens = None
    cost = None
    if isinstance(usage, dict):
        input_tokens = usage.get("prompt_tokens") or usage.get("input_tokens")
        output_tokens = usage.get("completion_tokens") or usage.get("output_tokens")
        total_tokens = usage.get("total_tokens")
        cost = usage.get("cost")
        try:
            input_tokens = int(input_tokens) if input_tokens is not None else None
            output_tokens = int(output_tokens) if output_tokens is not None else None
            total_tokens = int(total_tokens) if total_tokens is not None else None
            cost = float(cost) if cost is not None else None
        except (TypeError, ValueError):
            pass
    return _Completion(
        content=str(choice),
        latency_ms=(time.perf_counter() - started) * 1000,
        resolved_model=resolved,
        provider=str(provider) if provider else "openrouter",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        reported_cost_usd=cost,
        raw_dump=dumped,
        provider_request_id=provider_request_id,
        http_status=200,
        finish_reason=str(finish_reason) if finish_reason else None,
    )
