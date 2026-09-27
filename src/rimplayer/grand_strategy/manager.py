"""Grand cycle state machine. Doctrine only: no ActionIntent and no RIMAPI."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from uuid import uuid4

from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY, advance_due_tick, grand_strategy_ticks
from rimplayer.grand_strategy.compact import compact_dossier
from rimplayer.grand_strategy.doctrine_view import (
    NeedleBrief,
    bind_commander_plan,
    compact_doctrine,
    grand_dossier_leaked,
    needle_brief_from_commander,
)
from rimplayer.grand_strategy.dossier import GrandStrategyDossier, stamp_from_dossier
from rimplayer.grand_strategy.invalidation import classify_emergency
from rimplayer.grand_strategy.models import (
    DossierStamp,
    GrandCallRecord,
    GrandDoctrineStatus,
    GrandModel,
    GrandPhase,
    GrandStrategyPlan,
    GrandStrategyReviewRequest,
)
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.grand_strategy.scorecard import score_grand_plan
from rimplayer.grand_strategy.store import GrandStore, StoredCycle
from rimplayer.grand_strategy.transaction import StrategicReviewPhase, StrategicReviewTransaction
from rimplayer.strategy.models import StrategicEpochPlan, StrategyProfile

Produce = Callable[[GrandStrategyDossier, str | None], Awaitable[GrandStrategyPlan]]
CommanderCall = Callable[[str], Awaitable[StrategicEpochPlan]]
NeedleCall = Callable[[NeedleBrief], Awaitable[None]]
Rebuild = Callable[[], Awaitable[GrandStrategyDossier]]
FreshStamp = Callable[[], Awaitable[DossierStamp]]


class GrandDoctrineRequired(RuntimeError):
    """The Commander asked to start with no usable grand doctrine."""


class GrandStats(GrandModel):
    pause_calls: int = 0
    resume_calls: int = 0
    grand_calls: int = 0
    grand_scheduled: int = 0
    grand_event: int = 0
    commander_calls: int = 0
    commander_scheduled: int = 0
    commander_event: int = 0
    needle_briefs: int = 0
    retries: int = 0
    failures: int = 0
    survival_overrides: int = 0
    status_label: str = "UNINITIALIZED"
    missed_boundary_count: int = 0


class SurvivalOverride(GrandModel):
    tick: int
    reflex: str
    statement: str


class GrandStrategyManager:
    """One manager per run. A shared boundary uses one pause owned here."""

    def __init__(
        self,
        grand_days: float,
        epoch_days: float,
        *,
        model: str,
        allow_emergency: bool = True,
        origin_tick: int | None = None,
        store: GrandStore | None = None,
    ) -> None:
        if grand_days <= 0 or epoch_days <= 0:
            raise ValueError("cadence days must be positive")
        self.grand_days = float(grand_days)
        self.epoch_days = float(epoch_days)
        self.model = model
        self.allow_emergency = allow_emergency
        self.store = store
        self.phase = GrandPhase.UNINITIALIZED
        self.plan: GrandStrategyPlan | None = None
        self.pause_owner = PauseOwner.NONE
        self.stats = GrandStats()
        self.events: list[str] = []
        self.records: list[GrandCallRecord] = []
        self.requests: list[GrandStrategyReviewRequest] = []
        self.overrides: list[SurvivalOverride] = []
        self.last_commander_plan: StrategicEpochPlan | None = None
        self.last_needle: NeedleBrief | None = None
        self.run_id = ""
        self.timeline_id = ""
        self.intended_speed = 1
        self._origin = origin_tick
        self._grand_ticks: set[int] = set()
        self._next_grand_tick: int | None = None
        self.grand_next_due_tick: int | None = None
        self._force_grand = False
        self._personality_dirty = False
        self._emergency_reason: str | None = None
        self._personality_version: str | None = None
        self._map_id: int | None = None
        self._population = 0
        self._calls_this_review = 0
        self._last_error: str | None = None
        self._persisted_records = 0
        self.transaction: StrategicReviewTransaction | None = None

    def set_cadence(self, tick: int, *, grand_days: float, epoch_days: float) -> None:
        """Mid-run cadence change: next grand boundary is T + new interval (no retro)."""
        if grand_days <= 0 or epoch_days <= 0:
            raise ValueError("cadence days must be positive")
        self.grand_days = float(grand_days)
        self.epoch_days = float(epoch_days)
        self._next_grand_tick = tick + grand_strategy_ticks(grand_days)
        self.grand_next_due_tick = self._next_grand_tick

    def prepare(self, tick: int) -> None:
        if self._origin is None:
            self._origin = tick
        if self._next_grand_tick is None:
            self._next_grand_tick = self._origin
            self.grand_next_due_tick = self._next_grand_tick
        if self.phase == GrandPhase.UNINITIALIZED:
            self.phase = GrandPhase.INITIAL_REVIEW_REQUIRED if self.plan is None else GrandPhase.ACTIVE
        elif (
            self.plan is not None
            and self._scheduled_grand(tick)
            and tick not in self._grand_ticks
            and self.phase == GrandPhase.ACTIVE
        ):
            self.phase = GrandPhase.BOUNDARY_DUE

    def needs_grand(self, tick: int) -> bool:
        self.prepare(tick)
        if self._force_grand or self._personality_dirty or self._emergency_reason:
            return True
        if self.plan is None or self.plan.status == GrandDoctrineStatus.INVALIDATED:
            return True
        return self._scheduled_grand(tick) and tick not in self._grand_ticks

    def assert_commander_allowed(self) -> None:
        allowed = self.plan is not None and self.plan.status in {
            GrandDoctrineStatus.ACTIVE,
            GrandDoctrineStatus.DEGRADED,
            GrandDoctrineStatus.AT_RISK,
        }
        if not allowed or self.phase in {GrandPhase.UNINITIALIZED, GrandPhase.INITIAL_REVIEW_REQUIRED}:
            raise GrandDoctrineRequired("commander cannot start without an active grand doctrine")

    def note_personality(self, profile: StrategyProfile) -> bool:
        from rimplayer.grand_strategy.dossier import personality_version

        version = personality_version(profile)
        if self._personality_version is None:
            self._personality_version = version
            return False
        if version == self._personality_version:
            return False
        self._personality_version = version
        self._personality_dirty = True
        if self.plan is not None:
            self.plan = self.plan.model_copy(update={"status": GrandDoctrineStatus.INVALIDATED})
        self.phase = GrandPhase.INITIAL_REVIEW_REQUIRED
        return True

    def consider_emergency(
        self,
        *,
        baseline_population: int,
        population: int,
        map_id: int | None,
        hostile: bool = False,
        research_changed: bool = False,
        dlc_changed: bool = False,
    ) -> str | None:
        map_changed = self._map_id is not None and map_id is not None and map_id != self._map_id
        self._map_id = map_id if map_id is not None else self._map_id
        self._population = population
        if not self.allow_emergency or self.plan is None:
            return None
        reason = classify_emergency(
            baseline_population=baseline_population,
            population=population,
            map_changed=map_changed,
            dlc_changed=dlc_changed,
            hostile=hostile,
            research_changed=research_changed,
        )
        if reason is None:
            return None
        self._emergency_reason = reason.value
        self.phase = GrandPhase.BOUNDARY_DUE
        return reason.value

    def invalidate_assumption(self, *, tick: int, evidence: str) -> GrandStrategyReviewRequest:
        return self.note_commander_disagreement(tick=tick, evidence=evidence, invalidate=True)

    def note_commander_disagreement(
        self,
        *,
        tick: int,
        evidence: str,
        invalidate: bool,
    ) -> GrandStrategyReviewRequest:
        if self.plan is None:
            raise GrandDoctrineRequired("commander cannot start without an active grand doctrine")
        thesis = self.plan.strategic_thesis
        status = GrandDoctrineStatus.INVALIDATED if invalidate else GrandDoctrineStatus.AT_RISK
        self.plan = self.plan.model_copy(update={"status": status})
        if self.plan.strategic_thesis != thesis:
            raise RuntimeError("commander disagreement must not rewrite the grand thesis")
        if invalidate:
            self._force_grand = True
            self.phase = GrandPhase.INITIAL_REVIEW_REQUIRED
        request = GrandStrategyReviewRequest(
            request_id=f"greq-{uuid4().hex[:12]}",
            grand_strategy_id=self.plan.grand_strategy_id,
            reason=status.value,
            evidence=evidence,
            created_tick=tick,
        )
        self.requests.append(request)
        self._save_request(request)
        return request

    def record_survival_override(self, *, tick: int, reflex: str, statement: str) -> None:
        self.overrides.append(SurvivalOverride(tick=tick, reflex=reflex, statement=statement))
        self.stats.survival_overrides += 1

    def reload(self, timeline_id: str, tick: int) -> bool:
        """Load the doctrine whose window contains this tick. Future cycles do not apply."""
        if self.store is None:
            self.plan = None
            self.phase = GrandPhase.INITIAL_REVIEW_REQUIRED
            self._force_grand = True
            return False
        found = self.store.governing(timeline_id, tick)
        self.timeline_id = timeline_id
        if found is None:
            self.plan = None
            self.phase = GrandPhase.INITIAL_REVIEW_REQUIRED
            self._force_grand = True
            return False
        self.plan = GrandStrategyPlan.model_validate_json(found.doctrine_json)
        self.phase = GrandPhase.ACTIVE if self.plan.status == GrandDoctrineStatus.ACTIVE else GrandPhase.DEGRADED
        self._force_grand = False
        return True

    async def review(
        self,
        *,
        tick: int,
        dossier: GrandStrategyDossier,
        pause: Callable[[], Awaitable[bool]],
        resume: Callable[[int], Awaitable[bool]],
        produce: Produce,
        commander: CommanderCall,
        needle: NeedleCall,
        commander_due: bool = False,
        run_id: str = "",
        timeline_id: str = "",
        fresh_stamp: FreshStamp | None = None,
        rebuild: Rebuild | None = None,
        transaction: StrategicReviewTransaction | None = None,
    ) -> GrandStrategyPlan | None:
        if run_id:
            self.run_id = run_id
        if timeline_id:
            self.timeline_id = timeline_id
        self.prepare(tick)
        grand_due = self.needs_grand(tick)
        do_commander = commander_due or grand_due
        if not grand_due and not do_commander:
            return self.plan
        self._calls_this_review = 0
        self.transaction = transaction or StrategicReviewTransaction(boundary_tick=tick)
        if self.plan is not None and grand_due:
            dossier = dossier.model_copy(
                update={
                    "previous_grand_strategy": score_grand_plan(
                        self.plan,
                        population=len(dossier.pawns),
                        food_days=dossier.food.food_days,
                        medicine=dossier.medicine.medicine,
                        wealth=dossier.economy.wealth,
                    )
                }
            )
        dossier = compact_dossier(dossier)
        self.pause_owner = PauseOwner.GRAND_STRATEGY_REVIEW if grand_due else PauseOwner.COMMANDER_REVIEW
        self.phase = GrandPhase.REVIEWING
        paused = False
        try:
            self.events.append("pause")
            paused = await pause()
            self.stats.pause_calls += 1
            if not paused:
                self._fallback(dossier)
                return self.plan
            if grand_due:
                self.events.append("grand")
                self.transaction.transition(StrategicReviewPhase.GRAND_REVIEW)
                produced = await self._call_grand(dossier, produce, fresh_stamp, rebuild)
                if produced is None:
                    self.events.append("grand_failed")
                    self._fallback(dossier)
                else:
                    self._install(produced, dossier)
                self.transaction.transition(StrategicReviewPhase.GRAND_PERSIST)
            elif self.plan is None:
                self._fallback(dossier)
            if do_commander and self.plan is not None and self.plan.status != GrandDoctrineStatus.INVALIDATED:
                active = self.plan
                elapsed_day = max(0, tick - (self._origin if self._origin is not None else tick)) // TICKS_PER_DAY
                compact = compact_doctrine(
                    active,
                    elapsed_day=elapsed_day,
                    grand_days=self.grand_days,
                    epoch_days=self.epoch_days,
                )
                self.events.append("commander")
                self.transaction.transition(StrategicReviewPhase.STRATEGIST_REVIEW)
                try:
                    commander_plan = bind_commander_plan(await commander(compact.model_dump_json()), active)
                except Exception:
                    self.events.append("commander_failed")
                else:
                    self.last_commander_plan = commander_plan
                    self.stats.commander_calls += 1
                    self.transaction.transition(StrategicReviewPhase.STRATEGIST_PERSIST)
                    brief = needle_brief_from_commander(commander_plan)
                    if grand_dossier_leaked(brief.model_dump()):
                        raise RuntimeError("needle brief included the grand dossier")
                    self.events.append("needle")
                    self.transaction.transition(StrategicReviewPhase.NEEDLE_REBRIEF)
                    await needle(brief)
                    self.last_needle = brief
                    self.stats.needle_briefs += 1
            if grand_due:
                due = self._next_grand_tick if self._next_grand_tick is not None else tick
                self._grand_ticks.add(due)
                self._next_grand_tick, missed = advance_due_tick(
                    due,
                    tick,
                    grand_strategy_ticks(self.grand_days),
                )
                self.grand_next_due_tick = self._next_grand_tick
                self.stats.missed_boundary_count += missed
                if self._personality_dirty or self._emergency_reason or self._force_grand:
                    self.stats.grand_event += 1
                else:
                    self.stats.grand_scheduled += 1
            self._force_grand = False
            self._personality_dirty = False
            self._emergency_reason = None
            self._persist_records()
            return self.plan
        finally:
            if paused:
                self.events.append("resume")
                self.transaction.transition(StrategicReviewPhase.RESUMING)
                await resume(self.intended_speed)
                self.stats.resume_calls += 1
            self.pause_owner = PauseOwner.NONE
            if self.stats.status_label == "GRAND_STRATEGY_DEGRADED":
                self.phase = GrandPhase.DEGRADED
            elif self.plan is not None:
                self.phase = GrandPhase.ACTIVE
            self.transaction.transition(StrategicReviewPhase.COMPLETE)

    def _scheduled_grand(self, tick: int) -> bool:
        return self._next_grand_tick is not None and tick >= self._next_grand_tick

    async def _call_grand(
        self,
        dossier: GrandStrategyDossier,
        produce: Produce,
        fresh_stamp: FreshStamp | None,
        rebuild: Rebuild | None,
    ) -> GrandStrategyPlan | None:
        plan = await self._attempt_pair(dossier, produce)
        if plan is None or fresh_stamp is None:
            return plan
        if same_stamp(dossier, await fresh_stamp(), map_id=self._map_id):
            return plan
        self.stats.retries += 1
        if rebuild is None:
            return None
        rebuilt = await rebuild()
        plan = await self._once(rebuilt, None, produce)
        if plan is None or not same_stamp(rebuilt, await fresh_stamp(), map_id=self._map_id):
            return None
        return plan

    async def _attempt_pair(self, dossier: GrandStrategyDossier, produce: Produce) -> GrandStrategyPlan | None:
        plan = await self._once(dossier, None, produce)
        if plan is not None:
            return plan
        if not self._last_error:
            return None
        self.stats.retries += 1
        return await self._once(dossier, self._last_error, produce)

    async def _once(
        self,
        dossier: GrandStrategyDossier,
        validation_error: str | None,
        produce: Produce,
    ) -> GrandStrategyPlan | None:
        if self._calls_this_review >= 3:
            return None
        self._calls_this_review += 1
        self.stats.grand_calls += 1
        try:
            plan = await produce(dossier, validation_error)
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"[:500]
            self.stats.failures += 1
            return None
        self._last_error = None
        return plan

    def _fallback(self, dossier: GrandStrategyDossier) -> None:
        from rimplayer.failures import record_exception

        active = self.plan
        previous = active is not None and active.status != GrandDoctrineStatus.INVALIDATED
        fallback_label = "previous" if previous else "baseline"
        ledger = None
        if self.store is not None:
            ledger = getattr(self.store, "_ledger", None) or getattr(self.store, "ledger", None)
        record_exception(
            ledger,
            component="grand_strategy",
            category="GRAND_FALLBACK",
            message=self._last_error or "grand strategy fallback",
            run_id=self.run_id or None,
            timeline_id=self.timeline_id or None,
            game_tick=dossier.current_tick,
            operation="fallback",
            model=self.model,
            provider="openrouter",
            grand_strategy_id=getattr(active, "grand_strategy_id", None) if active else None,
            recoverable=True,
            fallback_used=fallback_label,
            diagnostic={"status_label": "GRAND_STRATEGY_DEGRADED"},
        )
        self.stats.status_label = "GRAND_STRATEGY_DEGRADED"
        if previous and active is not None:
            self.plan = active.model_copy(
                update={"status": GrandDoctrineStatus.DEGRADED, "fallback": "GRAND_STRATEGY_DEGRADED"}
            )
            self._save_cycle(self.plan, dossier)
            return
        baseline = baseline_grand_doctrine(
            profile=dossier.user_personality,
            start_tick=dossier.current_tick,
            colony_day=dossier.colony_day,
            population=max(1, len(dossier.pawns)),
            food_days=dossier.food.food_days,
            grand_days=self.grand_days,
            epoch_days=self.epoch_days,
        )
        self.plan = baseline.model_copy(update={"status": GrandDoctrineStatus.DEGRADED})
        self._save_cycle(self.plan, dossier)

    def _install(self, plan: GrandStrategyPlan, dossier: GrandStrategyDossier) -> None:
        self.stats.status_label = "ACTIVE"
        self.plan = plan.model_copy(update={"status": GrandDoctrineStatus.ACTIVE, "fallback": None})
        self._save_cycle(self.plan, dossier)

    def _save_cycle(self, plan: GrandStrategyPlan, dossier: GrandStrategyDossier) -> None:
        if self.store is None or not self.run_id or not self.timeline_id:
            return
        self.store.save_cycle(
            StoredCycle(
                grand_strategy_id=plan.grand_strategy_id,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                start_tick=plan.start_tick,
                planned_end_tick=plan.target_end_tick,
                doctrine_json=plan.model_dump_json(),
                status=plan.status.value,
                personality=plan.personality,
                model=self.model,
                provider="openrouter",
                dossier_hash=hashlib.sha256(dossier.model_dump_json().encode()).hexdigest(),
                strategic_thesis=plan.strategic_thesis,
            )
        )
        self.store.save_objectives(
            plan.grand_strategy_id,
            self.run_id,
            self.timeline_id,
            plan.model_dump_json(),
        )

    def _save_request(self, request: GrandStrategyReviewRequest) -> None:
        if self.store is None or not self.run_id:
            return
        self.store.save_request(
            request_id=request.request_id,
            grand_strategy_id=request.grand_strategy_id,
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            reason=request.reason,
            evidence=request.evidence,
            created_tick=request.created_tick,
        )

    def _persist_records(self) -> None:
        if self.store is None or not self.run_id:
            return
        for record in self.records[self._persisted_records :]:
            self.store.save_review(
                review_id=f"grev-{uuid4().hex[:12]}",
                grand_strategy_id=None if self.plan is None else self.plan.grand_strategy_id,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                record_json=record.model_dump_json(),
            )
        self._persisted_records = len(self.records)


def same_stamp(dossier: GrandStrategyDossier, stamp: DossierStamp, *, map_id: int | None) -> bool:
    """Compare the paused colony to the dossier that was sent to the provider.

    Colony map identity is carried on the dossier from the observed state.
    ``map_id`` / manager._map_id is emergency-tracking only and may stay unset
    on Day-0 before a Commander policy exists — do not use it for stamps.
    """
    del map_id
    from rimplayer.grand_strategy.models import same_material

    return same_material(stamp_from_dossier(dossier), stamp)
