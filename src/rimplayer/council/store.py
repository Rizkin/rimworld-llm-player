"""In-memory + ledger persistence for council cycles. Does not delete Grand history.

Historical cycle rows are read as stored. Never recompile or reinterpret under a newer
compiler/arbiter/schema policy version.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, replace
from typing import Any

from rimplayer.council.compiler import COMPILER_POLICY_VERSION
from rimplayer.council.models import (
    ArbiterDecision,
    CouncilCallRecord,
    CouncilDirectiveProposal,
    CouncilSynthesisPacket,
    DirectiveCompileResult,
    EmergencySurvivalAmendment,
    FiveDayDirective,
    GuardianReport,
    ModelOrderStatus,
    ObjectiveCandidate,
    OrderCorrection,
    StrategyOverride,
)

# Schema of the persisted cycle story document (this module). Bump only with additive fields.
COUNCIL_SCHEMA_VERSION = "council_cycle_story_v1"
# Matches severity→tier + rank-on-conflict arbiter behavior in arbiter.py.
ARBITER_POLICY_VERSION = "severity_rank_conflict_v1"

NOT_AVAILABLE = "NOT AVAILABLE"

# Nullable story / identity fields: later save NULL keeps prior non-NULL value.
_COALESCE_FIELDS = frozenset(
    {
        "proposal_json",
        "directive_json",
        "call_record_json",
        "raw_response",
        "usage_json",
        "council_schema_version",
        "arbiter_policy_version",
        "compiler_policy_version",
        "candidates_json",
        "model_order_status",
        "model_requested_order_json",
        "effective_compiled_order_json",
        "corrections_json",
        "install_source",
        "needle_strategy_source",
        "needle_strategy_source_id",
        "provider_metadata_json",
        "timeline_id",
        "observation_hash",
        "game_tick",
        "game_day",
    }
)


@dataclass
class PersistedCouncilResponse:
    logical_call_id: str
    raw: str
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class PersistedProviderRequest:
    logical_call_id: str
    provider_call_id: str
    sanitized_request: dict[str, Any]
    storage: str
    run_id: str | None = None


STORED_FULL = "STORED_FULL"
STORED_EXTERNAL_FULL = "STORED_EXTERNAL_FULL"


@dataclass
class CouncilCycleRecord:
    """One council cycle story. Fields missing on legacy rows stay None → NOT AVAILABLE at read."""

    run_id: str
    cycle_id: str
    snapshot_id: str
    material_hash: str
    packet_hash: str
    logical_call_id: str
    reports_json: str
    arbiter_json: str
    proposal_json: str | None
    directive_json: str | None
    call_record_json: str | None
    raw_response: str | None = None
    usage_json: str | None = None
    # Policy / schema stamps (stored at write time; never rewritten on read).
    council_schema_version: str | None = None
    arbiter_policy_version: str | None = None
    compiler_policy_version: str | None = None
    # Pruned candidate pool sent to the provider (not re-derived on read).
    candidates_json: str | None = None
    # Order audit from DirectiveCompileResult (or INVALID on compile failure).
    model_order_status: str | None = None
    model_requested_order_json: str | None = None
    effective_compiled_order_json: str | None = None
    corrections_json: str | None = None
    install_source: str | None = None
    # Needle link + provider metadata snapshots (no secrets).
    needle_strategy_source: str | None = None
    needle_strategy_source_id: str | None = None
    provider_metadata_json: str | None = None
    # Additive identity (copied from CouncilSnapshot at write time).
    timeline_id: str | None = None
    observation_hash: str | None = None
    game_tick: int | None = None
    game_day: float | None = None


def coalesce_cycle_record(
    existing: CouncilCycleRecord | None,
    incoming: CouncilCycleRecord,
) -> CouncilCycleRecord:
    """Full-snapshot merge: incoming None does not clear a previously populated field."""
    if existing is None:
        return incoming
    updates: dict[str, Any] = {}
    for fld in fields(CouncilCycleRecord):
        name = fld.name
        new_val = getattr(incoming, name)
        if name in _COALESCE_FIELDS and new_val is None:
            updates[name] = getattr(existing, name)
        else:
            updates[name] = new_val
    return replace(existing, **updates)


def _tick_sort_key(record: CouncilCycleRecord) -> tuple[int, str]:
    tick = -1 if record.game_tick is None else int(record.game_tick)
    return (tick, record.cycle_id)


def cycle_record_from_row(row: dict[str, Any]) -> CouncilCycleRecord:
    """Map a ledger council_cycles row (or compatible dict) to CouncilCycleRecord."""
    return CouncilCycleRecord(
        run_id=str(row["run_id"]),
        cycle_id=str(row["cycle_id"]),
        snapshot_id=str(row["snapshot_id"]),
        material_hash=str(row["material_hash"]),
        packet_hash=str(row["packet_hash"]),
        logical_call_id=str(row["logical_call_id"]),
        reports_json=str(row["reports_json"]),
        arbiter_json=str(row["arbiter_json"]),
        proposal_json=row.get("proposal_json"),
        directive_json=row.get("directive_json"),
        call_record_json=row.get("call_record_json"),
        raw_response=row.get("raw_response"),
        usage_json=row.get("usage_json"),
        council_schema_version=row.get("council_schema_version"),
        arbiter_policy_version=row.get("arbiter_policy_version"),
        compiler_policy_version=row.get("compiler_policy_version"),
        candidates_json=row.get("candidates_json"),
        model_order_status=row.get("model_order_status"),
        model_requested_order_json=row.get("model_requested_order_json"),
        effective_compiled_order_json=row.get("effective_compiled_order_json"),
        corrections_json=row.get("corrections_json"),
        install_source=row.get("install_source"),
        needle_strategy_source=row.get("needle_strategy_source"),
        needle_strategy_source_id=row.get("needle_strategy_source_id"),
        provider_metadata_json=row.get("provider_metadata_json"),
        timeline_id=row.get("timeline_id"),
        observation_hash=row.get("observation_hash"),
        game_tick=row.get("game_tick"),
        game_day=row.get("game_day"),
    )


@dataclass
class MemoryCouncilStore:
    """Process-local store. Ledger methods optional when a Ledger is wired."""

    responses: dict[str, PersistedCouncilResponse] = field(default_factory=dict)
    provider_requests: dict[str, PersistedProviderRequest] = field(default_factory=dict)
    cycles: list[CouncilCycleRecord] = field(default_factory=list)
    overrides: list[StrategyOverride] = field(default_factory=list)
    emergencies: list[EmergencySurvivalAmendment] = field(default_factory=list)
    # Latest compile audit keyed by logical_call_id (written by client, consumed by save_cycle).
    compile_audits: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get_raw_response(self, logical_call_id: str) -> str | None:
        item = self.responses.get(logical_call_id)
        return None if item is None else item.raw

    def save_raw_response(
        self,
        logical_call_id: str,
        *,
        raw: str,
        usage: dict[str, Any] | None = None,
    ) -> None:
        self.responses[logical_call_id] = PersistedCouncilResponse(
            logical_call_id=logical_call_id,
            raw=raw,
            usage=dict(usage or {}),
        )

    def commit_provider_request(
        self,
        logical_call_id: str,
        *,
        provider_call_id: str,
        sanitized_request: dict[str, Any],
        run_id: str | None = None,
    ) -> str:
        storage = (
            STORED_EXTERNAL_FULL
            if sanitized_request.get("content_external")
            else STORED_FULL
        )
        self.provider_requests[logical_call_id] = PersistedProviderRequest(
            logical_call_id=logical_call_id,
            provider_call_id=provider_call_id,
            sanitized_request=dict(sanitized_request),
            storage=storage,
            run_id=run_id,
        )
        # Durable mirror when ledger is wired (LedgerCouncilStore overrides for cycle row).
        self._mirror_provider_request_to_ledger(
            logical_call_id,
            provider_call_id=provider_call_id,
            sanitized_request=sanitized_request,
            storage=storage,
            run_id=run_id,
        )
        return storage

    def _mirror_provider_request_to_ledger(
        self,
        logical_call_id: str,
        *,
        provider_call_id: str,
        sanitized_request: dict[str, Any],
        storage: str,
        run_id: str | None,
    ) -> None:
        return

    def get_provider_request(self, logical_call_id: str) -> dict[str, Any] | None:
        item = self.provider_requests.get(logical_call_id)
        if item is None:
            return None
        return {
            "provider_call_id": item.provider_call_id,
            "sanitized_request": dict(item.sanitized_request),
            "storage": item.storage,
            "run_id": item.run_id,
        }

    def save_compile_audit(
        self,
        logical_call_id: str,
        *,
        compile_result: DirectiveCompileResult | None = None,
        model_order_status: str | None = None,
    ) -> None:
        """Persist order audit for the logical call. INVALID when compile raised."""
        if compile_result is not None:
            self.compile_audits[logical_call_id] = {
                "model_order_status": compile_result.model_order_status.value,
                "model_requested_order": list(compile_result.model_requested_order),
                "effective_compiled_order": list(compile_result.effective_compiled_order),
                "corrections": [c.model_dump(mode="json") for c in compile_result.corrections],
                "compiler_policy_version": COMPILER_POLICY_VERSION,
            }
            return
        status = model_order_status or ModelOrderStatus.INVALID.value
        self.compile_audits[logical_call_id] = {
            "model_order_status": status,
            "model_requested_order": [],
            "effective_compiled_order": [],
            "corrections": [],
            "compiler_policy_version": COMPILER_POLICY_VERSION,
        }

    def get_compile_audit(self, logical_call_id: str) -> dict[str, Any] | None:
        item = self.compile_audits.get(logical_call_id)
        return None if item is None else dict(item)

    def build_cycle_record(
        self,
        *,
        run_id: str,
        cycle_id: str,
        snapshot_id: str,
        material_hash: str,
        synthesis: CouncilSynthesisPacket,
        reports: list[GuardianReport],
        arbiter: ArbiterDecision,
        proposal: CouncilDirectiveProposal | None,
        directive: FiveDayDirective | None,
        call_record: CouncilCallRecord | None,
        candidates: list[ObjectiveCandidate] | None = None,
        compile_result: DirectiveCompileResult | None = None,
        model_order_status: str | None = None,
        timeline_id: str | None = None,
        observation_hash: str | None = None,
        game_tick: int | None = None,
        game_day: float | None = None,
    ) -> CouncilCycleRecord:
        usage = None
        raw = self.get_raw_response(synthesis.logical_call_id)
        persisted = self.responses.get(synthesis.logical_call_id)
        if persisted is not None:
            usage = json.dumps(persisted.usage)

        audit = self.get_compile_audit(synthesis.logical_call_id)
        if compile_result is not None:
            self.save_compile_audit(synthesis.logical_call_id, compile_result=compile_result)
            audit = self.get_compile_audit(synthesis.logical_call_id)
        elif model_order_status is not None and audit is None:
            self.save_compile_audit(
                synthesis.logical_call_id,
                model_order_status=model_order_status,
            )
            audit = self.get_compile_audit(synthesis.logical_call_id)

        install = None
        needle_source = None
        needle_id = None
        if directive is not None:
            install = (
                directive.install_source.value
                if hasattr(directive.install_source, "value")
                else str(directive.install_source)
            )
            needle_source = "GUARDIAN_COUNCIL"
            needle_id = directive.directive_id

        provider_meta: dict[str, Any] = {}
        if call_record is not None:
            provider_meta = {
                "model": call_record.model,
                "requested_model": call_record.requested_model,
                "response_model": call_record.response_model,
                "provider_success": call_record.provider_success,
                "failure_class": call_record.failure_class,
                "outcome": call_record.outcome,
                "latency_ms": call_record.latency_ms,
                "input_tokens": call_record.input_tokens,
                "output_tokens": call_record.output_tokens,
                "total_tokens": call_record.total_tokens,
                "reported_cost_usd": call_record.reported_cost_usd,
                "logical_call_id": call_record.logical_call_id,
                "reused_persisted_response": call_record.reused_persisted_response,
                "provider_call_id": call_record.provider_call_id,
                "sanitized_request": call_record.sanitized_request,
                "request_storage": call_record.request_storage,
                "sanitized_response": call_record.sanitized_response,
                "parsed_result": call_record.parsed_result,
                "product_result": call_record.product_result,
                "observability_status": call_record.observability_status,
            }
        elif persisted is not None and persisted.usage:
            provider_meta = dict(persisted.usage)
        # Merge pre-send request commit when call_record not yet written.
        pre = self.get_provider_request(synthesis.logical_call_id)
        if pre is not None:
            provider_meta.setdefault("provider_call_id", pre.get("provider_call_id"))
            provider_meta.setdefault("sanitized_request", pre.get("sanitized_request"))
            provider_meta.setdefault("request_storage", pre.get("storage"))
            provider_meta.setdefault("observability_status", pre.get("storage"))

        order_status = None if audit is None else audit.get("model_order_status")
        requested = None if audit is None else audit.get("model_requested_order")
        compiled = None if audit is None else audit.get("effective_compiled_order")
        corrections = None if audit is None else audit.get("corrections")
        compiler_ver = (
            None
            if audit is None
            else audit.get("compiler_policy_version") or COMPILER_POLICY_VERSION
        )
        # Pre-provider packet rows may not have an audit yet — still stamp current versions.
        if directive is not None or call_record is not None or audit is not None:
            compiler_ver = compiler_ver or COMPILER_POLICY_VERSION

        return CouncilCycleRecord(
            run_id=run_id,
            cycle_id=cycle_id,
            snapshot_id=snapshot_id,
            material_hash=material_hash,
            packet_hash=synthesis.synthesis_packet_hash,
            logical_call_id=synthesis.logical_call_id,
            reports_json=json.dumps([r.model_dump(mode="json") for r in reports]),
            arbiter_json=json.dumps(arbiter.model_dump(mode="json")),
            proposal_json=None if proposal is None else proposal.model_dump_json(),
            directive_json=None if directive is None else directive.model_dump_json(),
            call_record_json=None if call_record is None else call_record.model_dump_json(),
            raw_response=raw,
            usage_json=usage,
            council_schema_version=COUNCIL_SCHEMA_VERSION,
            arbiter_policy_version=ARBITER_POLICY_VERSION,
            compiler_policy_version=compiler_ver,
            candidates_json=(
                None
                if candidates is None
                else json.dumps([c.model_dump(mode="json") for c in candidates])
            ),
            model_order_status=order_status if isinstance(order_status, str) else None,
            model_requested_order_json=(
                None if requested is None else json.dumps(list(requested))
            ),
            effective_compiled_order_json=(
                None if compiled is None else json.dumps(list(compiled))
            ),
            corrections_json=(
                None if corrections is None else json.dumps(list(corrections))
            ),
            install_source=install,
            needle_strategy_source=needle_source,
            needle_strategy_source_id=needle_id,
            provider_metadata_json=(
                None if not provider_meta else json.dumps(provider_meta)
            ),
            timeline_id=timeline_id,
            observation_hash=observation_hash,
            game_tick=game_tick,
            game_day=game_day,
        )

    def save_cycle(
        self,
        *,
        run_id: str,
        cycle_id: str,
        snapshot_id: str,
        material_hash: str,
        synthesis: CouncilSynthesisPacket,
        reports: list[GuardianReport],
        arbiter: ArbiterDecision,
        proposal: CouncilDirectiveProposal | None,
        directive: FiveDayDirective | None,
        call_record: CouncilCallRecord | None,
        candidates: list[ObjectiveCandidate] | None = None,
        compile_result: DirectiveCompileResult | None = None,
        model_order_status: str | None = None,
        timeline_id: str | None = None,
        observation_hash: str | None = None,
        game_tick: int | None = None,
        game_day: float | None = None,
    ) -> CouncilCycleRecord:
        incoming = self.build_cycle_record(
            run_id=run_id,
            cycle_id=cycle_id,
            snapshot_id=snapshot_id,
            material_hash=material_hash,
            synthesis=synthesis,
            reports=reports,
            arbiter=arbiter,
            proposal=proposal,
            directive=directive,
            call_record=call_record,
            candidates=candidates,
            compile_result=compile_result,
            model_order_status=model_order_status,
            timeline_id=timeline_id,
            observation_hash=observation_hash,
            game_tick=game_tick,
            game_day=game_day,
        )
        # Upsert by (run_id, cycle_id); coalesce so later partial saves do not null prior fields.
        for index, existing in enumerate(self.cycles):
            if existing.run_id == run_id and existing.cycle_id == cycle_id:
                record = coalesce_cycle_record(existing, incoming)
                self.cycles[index] = record
                return record
        self.cycles.append(incoming)
        return incoming

    def get_cycle(self, run_id: str, cycle_id: str) -> CouncilCycleRecord | None:
        for record in reversed(self.cycles):
            if record.run_id == run_id and record.cycle_id == cycle_id:
                return record
        return None

    def latest_cycle(self, run_id: str | None = None) -> CouncilCycleRecord | None:
        pool = self.cycles if run_id is None else [c for c in self.cycles if c.run_id == run_id]
        if not pool:
            return None
        return max(pool, key=_tick_sort_key)

    def list_cycles(self, run_id: str | None = None) -> list[CouncilCycleRecord]:
        pool = self.cycles if run_id is None else [c for c in self.cycles if c.run_id == run_id]
        return sorted(pool, key=_tick_sort_key)

    def record_override(self, override: StrategyOverride) -> None:
        self.overrides.append(override)

    def save_emergency(self, amendment: EmergencySurvivalAmendment) -> None:
        self.emergencies.append(amendment)

    def status_block(self) -> dict[str, Any]:
        latest = self.latest_cycle()
        active_em = next((e for e in reversed(self.emergencies) if not e.expired), None)
        return {
            "cycles": len(self.cycles),
            "overrides": len(self.overrides),
            "emergencies": len(self.emergencies),
            "latest_snapshot_id": None if latest is None else latest.snapshot_id,
            "latest_cycle_id": None if latest is None else latest.cycle_id,
            "latest_directive": (
                None
                if latest is None or latest.directive_json is None
                else json.loads(latest.directive_json).get("directive_id")
            ),
            "active_amendment_id": None if active_em is None else active_em.amendment_id,
            "persisted_responses": len(self.responses),
            "council_schema_version": COUNCIL_SCHEMA_VERSION,
            "arbiter_policy_version": ARBITER_POLICY_VERSION,
            "compiler_policy_version": COMPILER_POLICY_VERSION,
        }


class LedgerCouncilStore(MemoryCouncilStore):
    """SQLite-backed cycle store. Responses/audits stay process-local; cycles are durable."""

    def __init__(self, ledger: Any) -> None:
        super().__init__()
        self._ledger = ledger

    def _mirror_provider_request_to_ledger(
        self,
        logical_call_id: str,
        *,
        provider_call_id: str,
        sanitized_request: dict[str, Any],
        storage: str,
        run_id: str | None,
    ) -> None:
        """Commit sanitized request onto the pre-send council_cycles row before network I/O."""
        if not run_id:
            return
        cycles = self._ledger.list_council_cycles(run_id)
        match = None
        for row in reversed(cycles):
            if str(row.get("logical_call_id") or "") == logical_call_id:
                match = row
                break
        if match is None:
            return
        prior_meta: dict[str, Any] = {}
        raw_meta = match.get("provider_metadata_json")
        if isinstance(raw_meta, str) and raw_meta.strip():
            try:
                loaded = json.loads(raw_meta)
                if isinstance(loaded, dict):
                    prior_meta = loaded
            except json.JSONDecodeError:
                prior_meta = {}
        prior_meta.update(
            {
                "provider_call_id": provider_call_id,
                "sanitized_request": sanitized_request,
                "request_storage": storage,
                "observability_status": storage,
                "logical_call_id": logical_call_id,
            }
        )
        prior_call: dict[str, Any] = {}
        raw_call = match.get("call_record_json")
        if isinstance(raw_call, str) and raw_call.strip():
            try:
                loaded_call = json.loads(raw_call)
                if isinstance(loaded_call, dict):
                    prior_call = loaded_call
            except json.JSONDecodeError:
                prior_call = {}
        prior_call.update(
            {
                "provider_call_id": provider_call_id,
                "sanitized_request": sanitized_request,
                "request_storage": storage,
                "observability_status": storage,
                "logical_call_id": logical_call_id,
            }
        )
        self._ledger.save_council_cycle(
            run_id=str(match["run_id"]),
            cycle_id=str(match["cycle_id"]),
            snapshot_id=str(match["snapshot_id"]),
            material_hash=str(match["material_hash"]),
            packet_hash=str(match["packet_hash"]),
            logical_call_id=logical_call_id,
            reports_json=str(match["reports_json"]),
            arbiter_json=str(match["arbiter_json"]),
            proposal_json=match.get("proposal_json"),
            directive_json=match.get("directive_json"),
            call_record_json=json.dumps(prior_call),
            raw_response=match.get("raw_response"),
            usage_json=match.get("usage_json"),
            council_schema_version=match.get("council_schema_version"),
            arbiter_policy_version=match.get("arbiter_policy_version"),
            compiler_policy_version=match.get("compiler_policy_version"),
            candidates_json=match.get("candidates_json"),
            model_order_status=match.get("model_order_status"),
            model_requested_order_json=match.get("model_requested_order_json"),
            effective_compiled_order_json=match.get("effective_compiled_order_json"),
            corrections_json=match.get("corrections_json"),
            install_source=match.get("install_source"),
            needle_strategy_source=match.get("needle_strategy_source"),
            needle_strategy_source_id=match.get("needle_strategy_source_id"),
            provider_metadata_json=json.dumps(prior_meta),
            timeline_id=match.get("timeline_id"),
            observation_hash=match.get("observation_hash"),
            game_tick=match.get("game_tick"),
            game_day=match.get("game_day"),
        )

    def save_cycle(
        self,
        *,
        run_id: str,
        cycle_id: str,
        snapshot_id: str,
        material_hash: str,
        synthesis: CouncilSynthesisPacket,
        reports: list[GuardianReport],
        arbiter: ArbiterDecision,
        proposal: CouncilDirectiveProposal | None,
        directive: FiveDayDirective | None,
        call_record: CouncilCallRecord | None,
        candidates: list[ObjectiveCandidate] | None = None,
        compile_result: DirectiveCompileResult | None = None,
        model_order_status: str | None = None,
        timeline_id: str | None = None,
        observation_hash: str | None = None,
        game_tick: int | None = None,
        game_day: float | None = None,
    ) -> CouncilCycleRecord:
        incoming = self.build_cycle_record(
            run_id=run_id,
            cycle_id=cycle_id,
            snapshot_id=snapshot_id,
            material_hash=material_hash,
            synthesis=synthesis,
            reports=reports,
            arbiter=arbiter,
            proposal=proposal,
            directive=directive,
            call_record=call_record,
            candidates=candidates,
            compile_result=compile_result,
            model_order_status=model_order_status,
            timeline_id=timeline_id,
            observation_hash=observation_hash,
            game_tick=game_tick,
            game_day=game_day,
        )
        # Single-transaction upsert; SQL COALESCE keeps prior non-NULL when incoming is NULL.
        self._ledger.save_council_cycle(
            run_id=incoming.run_id,
            cycle_id=incoming.cycle_id,
            snapshot_id=incoming.snapshot_id,
            material_hash=incoming.material_hash,
            packet_hash=incoming.packet_hash,
            logical_call_id=incoming.logical_call_id,
            reports_json=incoming.reports_json,
            arbiter_json=incoming.arbiter_json,
            proposal_json=incoming.proposal_json,
            directive_json=incoming.directive_json,
            call_record_json=incoming.call_record_json,
            raw_response=incoming.raw_response,
            usage_json=incoming.usage_json,
            council_schema_version=incoming.council_schema_version,
            arbiter_policy_version=incoming.arbiter_policy_version,
            compiler_policy_version=incoming.compiler_policy_version,
            candidates_json=incoming.candidates_json,
            model_order_status=incoming.model_order_status,
            model_requested_order_json=incoming.model_requested_order_json,
            effective_compiled_order_json=incoming.effective_compiled_order_json,
            corrections_json=incoming.corrections_json,
            install_source=incoming.install_source,
            needle_strategy_source=incoming.needle_strategy_source,
            needle_strategy_source_id=incoming.needle_strategy_source_id,
            provider_metadata_json=incoming.provider_metadata_json,
            timeline_id=incoming.timeline_id,
            observation_hash=incoming.observation_hash,
            game_tick=incoming.game_tick,
            game_day=incoming.game_day,
        )
        row = self._ledger.get_council_cycle(run_id, cycle_id)
        assert row is not None
        record = cycle_record_from_row(row)
        # Mirror into process list for status_block / same-process readers.
        for index, item in enumerate(self.cycles):
            if item.run_id == run_id and item.cycle_id == cycle_id:
                self.cycles[index] = record
                break
        else:
            self.cycles.append(record)
        return record

    def get_cycle(self, run_id: str, cycle_id: str) -> CouncilCycleRecord | None:
        row = self._ledger.get_council_cycle(run_id, cycle_id)
        return None if row is None else cycle_record_from_row(row)

    def latest_cycle(self, run_id: str | None = None) -> CouncilCycleRecord | None:
        if run_id is None:
            return super().latest_cycle(None)
        row = self._ledger.latest_council_cycle(run_id)
        return None if row is None else cycle_record_from_row(row)

    def list_cycles(self, run_id: str | None = None) -> list[CouncilCycleRecord]:
        if run_id is None:
            return super().list_cycles(None)
        return [cycle_record_from_row(row) for row in self._ledger.list_council_cycles(run_id)]

    def status_block(self) -> dict[str, Any]:
        block = super().status_block()
        # Prefer durable count when a run has been written (list all via memory mirror).
        block["durable"] = True
        return block


def order_corrections_from_json(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, OrderCorrection):
            out.append(item.model_dump(mode="json"))
    return out
