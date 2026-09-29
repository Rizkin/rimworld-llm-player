"""Guardian Council cycle: snapshot → analysts → digest → arbiter → one Qwen proposal → compile."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from rimplayer.config import Settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate
from rimplayer.council.baseline import baseline_survival_directive, extend_previous_directive
from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.client import request_council_directive
from rimplayer.council.compiler import COMPILER_POLICY_VERSION
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.emergency import (
    build_emergency_amendment,
    evaluate_level_c,
    needle_failure_escalates,
    should_expire_amendment,
    within_council_proximity,
)
from rimplayer.council.models import (
    CouncilCallRecord,
    CouncilCommitmentContext,
    CouncilDirectiveProposal,
    CouncilSnapshot,
    DirectiveCompileResult,
    EmergencyLevel,
    EmergencySurvivalAmendment,
    FiveDayDirective,
    GuardianReport,
    InstallSource,
    Severity,
    StrategyOverride,
)
from rimplayer.council.needle import record_strategy_override
from rimplayer.council.scheduler import CouncilScheduler
from rimplayer.council.snapshot import (
    assert_snapshot_identity_stable,
    build_council_snapshot,
    project_council_snapshot,
)
from rimplayer.council.status import publish_council_status, register_council_store
from rimplayer.council.store import (
    ARBITER_POLICY_VERSION,
    COUNCIL_SCHEMA_VERSION,
    LedgerCouncilStore,
    MemoryCouncilStore,
)
from rimplayer.council.strategic_digest_adapter import digest_source_for
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.council.typed_client import request_council_directive_typed
from rimplayer.grand_strategy.dossier import GrandStrategyDossier, personality_version
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.logging import get_logger
from rimplayer.state import ColonyState

log = get_logger(__name__)

Pause = Callable[[], Awaitable[bool]]
Resume = Callable[[int], Awaitable[bool]]
# Receives the guardian ids active this cycle; returns the optional Phase 2 packet additions.
CommitmentContextFactory = Callable[[list[str]], CouncilCommitmentContext | None]


def typed_domains_effective(settings: Settings, context: CouncilCommitmentContext | None) -> bool:
    """HIERARCHY-THAW-07: typed reply only with its flag, council_enabled and a commitment context."""
    return (
        bool(getattr(settings, "council_typed_domains_enabled", False))
        and bool(getattr(settings, "council_enabled", False))
        and bool(getattr(settings, "commitments_enabled", False))
        and context is not None
        and context.allows_commitments
    )


@dataclass
class CouncilStats:
    cycles: int = 0
    provider_installs: int = 0
    extend_previous: int = 0
    baseline_installs: int = 0
    provider_failures: int = 0
    pause_failures: int = 0
    resume_failures: int = 0
    emergency_bridges: int = 0
    emergency_calls: int = 0
    snapshot_invalid: int = 0
    status_label: str = "UNINITIALIZED"


@dataclass
class CouncilManager:
    """Owns the 5-day council rail. Does not call RIMAPI mutations."""

    settings: Settings
    scheduler: CouncilScheduler = field(default_factory=CouncilScheduler)
    store: MemoryCouncilStore = field(default_factory=MemoryCouncilStore)
    ledger: Any | None = None
    directive: FiveDayDirective | None = None
    amendment: EmergencySurvivalAmendment | None = None
    last_snapshot: CouncilSnapshot | None = None
    last_record: CouncilCallRecord | None = None
    last_proposal: CouncilDirectiveProposal | None = None
    stats: CouncilStats = field(default_factory=CouncilStats)
    pause_owner: PauseOwner = PauseOwner.NONE
    intended_speed: int = 1
    _extended_once: bool = False
    _emergency_calls_today: int = 0
    _emergency_day: int = -1
    events: list[str] = field(default_factory=list)
    run_id: str = "council-run"
    last_compile_result: DirectiveCompileResult | None = None
    last_cycle_id: str | None = None

    def __post_init__(self) -> None:
        if self.ledger is not None:
            self.store = LedgerCouncilStore(self.ledger)
        register_council_store(self.store)

    def needs_review(self, tick: int) -> bool:
        if self.directive is None:
            self.scheduler.prepare(tick)
            return True
        return self.scheduler.due(tick)

    def can_extend_previous(self, reports: list[GuardianReport]) -> bool:
        if self.directive is None:
            return False
        if self._extended_once or self.directive.install_source != InstallSource.PROVIDER:
            return False
        text = " ".join(
            [self.directive.needle_operating_brief, *self.directive.hard_constraints]
        ).lower()
        for report in reports:
            if report.severity != Severity.CRITICAL:
                continue
            token = report.guardian_id.value.split("_")[0].lower()
            if token not in text and report.guardian_id.value.lower() not in text:
                return False
        return True

    def record_override(
        self,
        *,
        tick: int,
        reflex: str,
        constraint: str,
        statement: str,
    ) -> StrategyOverride:
        override = record_strategy_override(
            tick=tick,
            reflex=reflex,
            constraint=constraint,
            statement=statement,
            directive_id=None if self.directive is None else self.directive.directive_id,
        )
        self.store.record_override(override)
        return override

    def maybe_expire_amendment(self, *, tick: int, state: ColonyState, council_fired: bool = False) -> None:
        if self.amendment is None:
            return
        if should_expire_amendment(
            self.amendment, current_tick=tick, state=state, council_fired=council_fired
        ):
            self.amendment = self.amendment.model_copy(update={"expired": True})
            self.store.save_emergency(self.amendment)
            self.amendment = None

    def consider_emergency(
        self,
        *,
        tick: int,
        state: ColonyState,
        snapshot: CouncilSnapshot | None = None,
        reason_hint: str | None = None,
        sole_critical_role_lost: bool = False,
        population_shock: bool = False,
        map_invalidated: bool = False,
        blocked_high_objectives: int = 0,
    ) -> EmergencySurvivalAmendment | None:
        """Level C only. Needle failure does not escalate. Proximity → deterministic bridge."""
        if reason_hint in {"NEEDLE_MODEL_FAILURE", "NEEDLE_PROCESS_FAILURE"}:
            assert needle_failure_escalates() is False
            return None
        if self.directive is None:
            return None
        level, reason = evaluate_level_c(
            state=state,
            snapshot=snapshot or self.last_snapshot,
            directive=self.directive,
            blocked_high_objectives=blocked_high_objectives,
            map_invalidated=map_invalidated,
            sole_critical_role_lost=sole_critical_role_lost,
            population_shock=population_shock,
            reason_hint=reason_hint,
        )
        if level != EmergencyLevel.C:
            return None
        day = tick // 60_000
        if day != self._emergency_day:
            self._emergency_day = day
            self._emergency_calls_today = 0
        snap = snapshot or self.last_snapshot
        if snap is None:
            return None
        # Proximity bridge: no second Qwen when within one Needle interval of next council.
        if within_council_proximity(current_tick=tick, next_council_due_tick=self.scheduler.next_due_tick):
            amendment = build_emergency_amendment(
                base=self.directive,
                snapshot=snap,
                incident_id=f"bridge-{tick}-{reason.value}",
                installed_tick=tick,
                reason=reason,
                source=InstallSource.EMERGENCY_BRIDGE,
                next_council_due_tick=self.scheduler.next_due_tick,
            )
            self.amendment = amendment
            self.store.save_emergency(amendment)
            self.stats.emergency_bridges += 1
            # Regular clock does NOT move.
            return amendment
        if self._emergency_calls_today >= 1:
            amendment = build_emergency_amendment(
                base=self.directive,
                snapshot=snap,
                incident_id=f"cap-{tick}-{reason.value}",
                installed_tick=tick,
                reason=reason,
                source=InstallSource.EMERGENCY_BRIDGE,
                next_council_due_tick=self.scheduler.next_due_tick,
            )
            self.amendment = amendment
            self.store.save_emergency(amendment)
            self.stats.emergency_bridges += 1
            return amendment
        # Emergency Qwen path is unit-tested with fake provider; live emergency smoke is out of scope.
        # Install deterministic amendment (failed emergency call policy) without a second model.
        amendment = build_emergency_amendment(
            base=self.directive,
            snapshot=snap,
            incident_id=f"em-{tick}-{reason.value}",
            installed_tick=tick,
            reason=reason,
            source=InstallSource.EMERGENCY_AMENDMENT,
            next_council_due_tick=self.scheduler.next_due_tick,
        )
        self.amendment = amendment
        self.store.save_emergency(amendment)
        self.stats.emergency_bridges += 1
        self._emergency_calls_today += 1
        return amendment

    async def review(
        self,
        *,
        tick: int,
        dossier: GrandStrategyDossier,
        pause: Pause,
        resume: Resume,
        p0_p1_constraints: list[str] | None = None,
        state: ColonyState | None = None,
        run_id: str | None = None,
        cycle_id: str | None = None,
        commitment_context: CommitmentContextFactory | None = None,
    ) -> FiveDayDirective:
        self.events.clear()
        self.scheduler.prepare(tick)
        if run_id:
            self.run_id = run_id
        cycle = cycle_id or f"c{self.scheduler.cycles_completed}"
        paused = await pause()
        self.events.append("pause")
        if not paused:
            self.stats.pause_failures += 1
        self.pause_owner = PauseOwner.GRAND_STRATEGY_REVIEW
        try:
            if state is None:
                snapshot = project_council_snapshot(
                    dossier,
                    run_id=self.run_id,
                    cycle_id=cycle,
                )
            else:
                snapshot = build_council_snapshot(
                    state=state,
                    run_id=self.run_id,
                    cycle_id=cycle,
                    timeline_id=dossier.timeline_id,
                    personality_version_value=personality_version(dossier.user_personality),
                    dossier=dossier,
                )
            self.last_snapshot = snapshot
            if not snapshot.snapshot_valid:
                self.stats.snapshot_invalid += 1
                self.events.append("snapshot_invalid")
                baseline = baseline_survival_directive(
                    snapshot_id=snapshot.snapshot_id,
                    start_tick=tick,
                    hard_constraints=list(p0_p1_constraints or []),
                )
                self._install(baseline, InstallSource.BASELINE_SURVIVAL)
                self.scheduler.mark_completed(tick)
                self.stats.cycles += 1
                self.maybe_expire_amendment(tick=tick, state=state or ColonyState(), council_fired=True)
                assert self.directive is not None
                return self.directive

            reports = run_guardian_analysts(snapshot)
            if state is not None:
                again = build_council_snapshot(
                    state=state,
                    run_id=self.run_id,
                    cycle_id=cycle,
                    timeline_id=dossier.timeline_id,
                    personality_version_value=personality_version(dossier.user_personality),
                    dossier=dossier,
                )
                assert_snapshot_identity_stable(snapshot, again)
            digest = build_execution_digest(
                previous=self.directive,
                major_events=list(snapshot.major_event_summaries),
                material_changes=list(snapshot.risk_summaries),
            )
            arbiter = arbitrate(reports, p0_p1_constraints=p0_p1_constraints)
            pruned = collect_report_candidates([list(r.candidates) for r in reports])
            synthesis = build_synthesis_packet(
                snapshot=snapshot,
                reports=reports,
                pruned_candidates=pruned,
                arbiter=arbiter,
                digest=digest,
                previous=self.directive,
                run_id=self.run_id,
                cycle_id=cycle,
            )
            # Persist packet before provider call (hash + logical id).
            self.last_cycle_id = cycle
            self.store.save_cycle(
                run_id=self.run_id,
                cycle_id=cycle,
                snapshot_id=snapshot.snapshot_id,
                material_hash=snapshot.material_hash,
                synthesis=synthesis,
                reports=reports,
                arbiter=arbiter,
                proposal=None,
                directive=None,
                call_record=None,
                candidates=pruned,
                timeline_id=snapshot.timeline_id,
                observation_hash=snapshot.observation_hash,
                game_tick=snapshot.current_tick,
                game_day=snapshot.colony_day,
            )
            self.events.append("analysts")
            self.events.append("arbiter")
            context = None
            if commitment_context is not None:
                guardians = {c.guardian_id.value for c in pruned}
                if self.directive is not None:
                    guardians |= {
                        o.guardian_id.value for o in self.directive.objectives if o.guardian_id is not None
                    }
                context = commitment_context(sorted(guardians))
            if typed_domains_effective(self.settings, context):
                assert context is not None
                directive, record, proposal, compile_result = await request_council_directive_typed(
                    self.settings,
                    snapshot=snapshot,
                    reports=reports,
                    arbiter=arbiter,
                    digest=digest,
                    pruned_candidates=pruned,
                    synthesis=synthesis,
                    commitment_context=context,
                    pull_detail=bool(getattr(self.settings, "council_pull_detail_enabled", False)),
                    digest_source=digest_source_for(state),
                    previous=self.directive,
                    response_store=self.store,
                    run_id=self.run_id,
                )
            else:
                directive, record, proposal, compile_result = await request_council_directive(
                    self.settings,
                    snapshot=snapshot,
                    reports=reports,
                    arbiter=arbiter,
                    digest=digest,
                    pruned_candidates=pruned,
                    synthesis=synthesis,
                    previous=self.directive,
                    response_store=self.store,
                    run_id=self.run_id,
                    commitment_context=context,
                )
            self.events.append("qwen")
            self.last_record = record
            self.last_proposal = proposal
            self.last_compile_result = compile_result
            if directive is not None:
                self._install(directive, InstallSource.PROVIDER)
            elif self.can_extend_previous(reports):
                extended = extend_previous_directive(self.directive, start_tick=tick)  # type: ignore[arg-type]
                self._install(extended, InstallSource.EXTEND_PREVIOUS)
                self._extended_once = True
            else:
                baseline = baseline_survival_directive(
                    snapshot_id=snapshot.snapshot_id,
                    start_tick=tick,
                    hard_constraints=list(arbiter.hard_constraints),
                )
                self._install(baseline, InstallSource.BASELINE_SURVIVAL)
                self._extended_once = False
            self.store.save_cycle(
                run_id=self.run_id,
                cycle_id=cycle,
                snapshot_id=snapshot.snapshot_id,
                material_hash=snapshot.material_hash,
                synthesis=synthesis,
                reports=reports,
                arbiter=arbiter,
                proposal=proposal,
                directive=self.directive,
                call_record=record,
                candidates=pruned,
                compile_result=compile_result,
                timeline_id=snapshot.timeline_id,
                observation_hash=snapshot.observation_hash,
                game_tick=snapshot.current_tick,
                game_day=snapshot.colony_day,
            )
            self.scheduler.mark_completed(tick)
            self.stats.cycles += 1
            self.maybe_expire_amendment(
                tick=tick,
                state=state or ColonyState(game_tick=tick),
                council_fired=True,
            )
            assert self.directive is not None
            return self.directive
        finally:
            resumed = await resume(self.intended_speed)
            self.events.append("resume")
            if not resumed:
                self.stats.resume_failures += 1
            self.pause_owner = PauseOwner.NONE

    def _install(self, directive: FiveDayDirective, source: InstallSource) -> None:
        installed = directive.model_copy(update={"install_source": source})
        self.directive = installed
        if source == InstallSource.PROVIDER:
            self.stats.provider_installs += 1
            self.stats.status_label = "ACTIVE"
            self._extended_once = False
        elif source == InstallSource.EXTEND_PREVIOUS:
            self.stats.extend_previous += 1
            self.stats.status_label = "EXTENDED"
            self.stats.provider_failures += 1
        else:
            self.stats.baseline_installs += 1
            self.stats.status_label = "BASELINE"
            self.stats.provider_failures += 1
        log.info(
            "council installed source=%s directive=%s snapshot=%s",
            source.value,
            installed.directive_id,
            installed.snapshot_id,
        )
        publish_council_status(self.status_block())

    def status_block(self) -> dict[str, object]:
        from rimplayer.council.client import COUNCIL_MODEL
        from rimplayer.council.dashboard_view import (
            arbiter_conflict_rows,
            enrich_council_dashboard_block,
            guardians_from_reports,
        )

        snap = self.last_snapshot
        arbiter: dict[str, object] | None = None
        reports: list[dict[str, object]] = []
        call: dict[str, object] | None = None
        latest_for_story = self.store.latest_cycle(self.run_id)
        if latest_for_story is not None:
            import json

            try:
                arbiter = json.loads(latest_for_story.arbiter_json)
            except json.JSONDecodeError:
                arbiter = None
            try:
                reports = json.loads(latest_for_story.reports_json)
            except json.JSONDecodeError:
                reports = []
            if latest_for_story.call_record_json:
                try:
                    call = json.loads(latest_for_story.call_record_json)
                except json.JSONDecodeError:
                    call = None
        if snap is not None and snap.risk_summaries:
            top_risk = snap.risk_summaries[0]
        else:
            top_risk = None
        coverage = []
        if snap is not None:
            coverage = [
                {
                    "domain": c.domain,
                    "coverage": c.coverage.value,
                    "missing": c.missing,
                }
                for c in snap.coverage
            ]
        install = None if self.directive is None else self.directive.install_source.value
        failure = None if self.last_record is None else self.last_record.failure_class
        latest_cycle = latest_for_story
        cycle_id = self.last_cycle_id or (None if latest_cycle is None else latest_cycle.cycle_id)
        order_status = None if latest_cycle is None else latest_cycle.model_order_status
        requested_order: list[str] | None = None
        compiled_order: list[str] | None = None
        corrections: list[dict[str, object]] = []
        candidates: list[dict[str, object]] = []
        if latest_cycle is not None:
            import json as _json

            if latest_cycle.model_requested_order_json:
                try:
                    parsed = _json.loads(latest_cycle.model_requested_order_json)
                    if isinstance(parsed, list):
                        requested_order = [str(x) for x in parsed]
                except _json.JSONDecodeError:
                    requested_order = None
            if latest_cycle.effective_compiled_order_json:
                try:
                    parsed = _json.loads(latest_cycle.effective_compiled_order_json)
                    if isinstance(parsed, list):
                        compiled_order = [str(x) for x in parsed]
                except _json.JSONDecodeError:
                    compiled_order = None
            if latest_cycle.corrections_json:
                try:
                    parsed = _json.loads(latest_cycle.corrections_json)
                    if isinstance(parsed, list):
                        corrections = [item for item in parsed if isinstance(item, dict)]
                except _json.JSONDecodeError:
                    corrections = []
            if latest_cycle.candidates_json:
                try:
                    parsed = _json.loads(latest_cycle.candidates_json)
                    if isinstance(parsed, list):
                        candidates = [item for item in parsed if isinstance(item, dict)]
                except _json.JSONDecodeError:
                    candidates = []
        top_candidate = None
        if compiled_order:
            top_candidate = compiled_order[0]
        elif self.directive is not None and self.directive.objectives:
            top_candidate = self.directive.objectives[0].objective_id
        arbiter_summary: dict[str, object] = {
            "conflicts": None if arbiter is None else arbiter.get("deferred_conflicts"),
            "tiers": None if arbiter is None else arbiter.get("priority_tiers"),
            "must_precede": None if arbiter is None else arbiter.get("must_precede"),
            "locked_objective_ids": None if arbiter is None else arbiter.get("locked_objective_ids"),
            "priority_tiers": None if arbiter is None else arbiter.get("priority_tiers"),
            "deferred_conflicts": None if arbiter is None else arbiter.get("deferred_conflicts"),
            "locked_allocations": None if arbiter is None else arbiter.get("locked_allocations"),
        }
        if isinstance(arbiter, dict):
            arbiter_summary = {**arbiter_summary, **arbiter}
        block: dict[str, object] = {
            "enabled_setting": bool(getattr(self.settings, "council_enabled", False)),
            "status_label": self.stats.status_label,
            "cycles": self.stats.cycles,
            "run_id": self.run_id,
            "cycle_id": cycle_id,
            "model": COUNCIL_MODEL,
            "snapshot_id": None if snap is None else snap.snapshot_id,
            "colony_day": None if snap is None else snap.colony_day,
            "current_tick": None if snap is None else snap.current_tick,
            "coverage": coverage,
            "top_risk": top_risk,
            "top_candidate": top_candidate,
            "arbiter": arbiter_summary,
            "arbiter_conflicts": arbiter_conflict_rows(arbiter),
            "reports": reports if isinstance(reports, list) else [],
            "candidates": candidates,
            "guardians": guardians_from_reports(reports if isinstance(reports, list) else []),
            "directive_id": None if self.directive is None else self.directive.directive_id,
            "directive": None if self.directive is None else self.directive.model_dump(mode="json"),
            "install_source": install,
            "failure_class": failure,
            "strategic_intent": None
            if self.last_proposal is None
            else self.last_proposal.strategic_intent,
            "valid_until_tick": None if self.directive is None else self.directive.window_end_tick,
            "amendment_id": None if self.amendment is None else self.amendment.amendment_id,
            "next_council_tick": self.scheduler.next_due_tick,
            "input_tokens": None if call is None else call.get("input_tokens"),
            "output_tokens": None if call is None else call.get("output_tokens"),
            "total_tokens": None if call is None else call.get("total_tokens"),
            "reported_cost_usd": None if call is None else call.get("reported_cost_usd"),
            "latency_ms": None if self.last_record is None else self.last_record.latency_ms,
            "grand_state": "DISABLED",
            "commander_state": "DISABLED",
            "council_schema_version": (
                None if latest_cycle is None else latest_cycle.council_schema_version
            )
            or COUNCIL_SCHEMA_VERSION,
            "arbiter_policy_version": (
                None if latest_cycle is None else latest_cycle.arbiter_policy_version
            )
            or ARBITER_POLICY_VERSION,
            "compiler_policy_version": (
                None if latest_cycle is None else latest_cycle.compiler_policy_version
            )
            or COMPILER_POLICY_VERSION,
            "model_order_status": order_status,
            "model_requested_order": requested_order,
            "effective_compiled_order": compiled_order,
            "corrections": corrections,
            "view_label": "CURRENT",
            "store": self.store.status_block(),
        }
        return enrich_council_dashboard_block(block)
