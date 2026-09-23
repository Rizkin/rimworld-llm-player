"""Tick-based strategic epochs. This module does not call RIMAPI."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from enum import StrEnum
from uuid import uuid4

from pydantic import Field

from rimplayer.grand_strategy.cadence import advance_due_tick, strategic_epoch_ticks
from rimplayer.strategy.commander import FALLBACK_NAME, conservative_continuity
from rimplayer.strategy.models import (
    EpochAssessment,
    EpochDossier,
    ObjectiveScore,
    StrategicEpochPlan,
    StrategyModel,
)

TICKS_PER_DAY = 60_000


class EpochPhase(StrEnum):
    UNINITIALIZED = "UNINITIALIZED"
    INITIAL_REVIEW_REQUIRED = "INITIAL_REVIEW_REQUIRED"
    PAUSING = "PAUSING"
    BUILDING_DOSSIER = "BUILDING_DOSSIER"
    COMMANDER_REVIEW = "COMMANDER_REVIEW"
    VALIDATING = "VALIDATING"
    PERSISTING = "PERSISTING"
    ACTIVE = "ACTIVE"
    BOUNDARY_DUE = "BOUNDARY_DUE"
    RESUMING = "RESUMING"
    DEGRADED = "DEGRADED"


class ColonySnapshot(StrategyModel):
    game_tick: int
    day: float
    population: int
    food_days: float
    speed: int = 1
    paused: bool = False


class ActiveStrategicPolicy(StrategyModel):
    epoch_id: str
    profile_name: str
    plan: StrategicEpochPlan


class EpochStats(StrategyModel):
    epochs_started: int = 0
    epochs_completed: int = 0
    commander_calls: int = 0
    commander_scheduled: int = 0
    commander_event: int = 0
    commander_failures: int = 0
    pause_failures: int = 0
    resume_failures: int = 0
    duplicate_reviews: int = 0
    real_needle_calls: int = 0
    heuristic_fallback_calls: int = 0
    needle_empty_calls: int = 0
    needle_escalations: int = 0
    policy_rejections: int = 0
    reflex_overrides: int = 0
    needle_runtime: str = ""
    commander_status: str = "PENDING"
    missed_boundary_count: int = 0
    requested_model: str = ""
    resolved_model: str = ""
    commander_provider: str = ""
    cloud_failure_class: str | None = None
    schema_repair_attempted: int = 0
    schema_repair_failed: int = 0
    last_response_hash: str | None = None
    last_error_paths: list[str] = Field(default_factory=list)
    last_commander_latency_ms: float = 0.0


def planned_end_tick(start_tick: int, epoch_days: float) -> int:
    return start_tick + int(epoch_days * TICKS_PER_DAY)


def score_objective(
    *,
    objective_id: str,
    title: str,
    metric: str,
    target: float,
    start_value: float,
    end_value: float,
) -> ObjectiveScore:
    if end_value >= target:
        assessment = EpochAssessment.SUCCESS
        why = f"{metric} reached {end_value}."
    elif end_value > start_value:
        assessment = EpochAssessment.PARTIAL
        why = f"{metric} moved from {start_value} to {end_value}, short of {target}."
    else:
        assessment = EpochAssessment.FAILED
        why = f"{metric} ended at {end_value}, target {target}."
    return ObjectiveScore(
        objective_id=objective_id,
        title=title,
        target=str(target),
        result=str(end_value),
        assessment=assessment,
        short_rationale=why,
    )


def score_plan(plan: StrategicEpochPlan, start: ColonySnapshot, end: ColonySnapshot) -> list[ObjectiveScore]:
    scores: list[ObjectiveScore] = []
    for objective in plan.objectives:
        name = objective.success_metric.name
        if name == "food_days":
            start_value, end_value = start.food_days, end.food_days
        elif name in {"population", "beds"}:
            start_value, end_value = float(start.population), float(end.population)
        else:
            scores.append(
                ObjectiveScore(
                    objective_id=objective.objective_id,
                    title=objective.title,
                    target=str(objective.success_metric.target_value),
                    result="unobserved",
                    assessment=EpochAssessment.PARTIAL,
                    short_rationale=f"{name} is not on the compact snapshot.",
                )
            )
            continue
        scores.append(
            score_objective(
                objective_id=objective.objective_id,
                title=objective.title,
                metric=name,
                target=objective.success_metric.target_value,
                start_value=start_value,
                end_value=end_value,
            )
        )
    return scores


class StrategicEpochManager:
    """One manager per GameLoop. Reviews are serialized."""

    def __init__(self, epoch_days: float, *, profile_name: str = "Moderate") -> None:
        if epoch_days < 0.5 or epoch_days > 60:
            raise ValueError("epoch length must be 0.5 to 60 days")
        self.epoch_days = float(epoch_days)
        self.profile_name = profile_name
        self.phase = EpochPhase.UNINITIALIZED
        self.policy: ActiveStrategicPolicy | None = None
        self.planned_end_tick: int | None = None
        self.strategist_next_due_tick: int | None = None
        self.intended_speed = 1
        self.stats = EpochStats()
        self.escalation_pending = False
        self.emergency_reviews = True
        self._reviewing = False
        self._lock = asyncio.Lock()
        self._last_review_tick = -10**9
        self._force_kind: str | None = None
        self._latched: tuple[str, str] | None = None
        self.pending_close: tuple[str, str, str] | None = None
        self._epoch_start: ColonySnapshot | None = None
        self.opening: ColonySnapshot | None = None
        self._grand_doctrine_json = ""

    def set_epoch_days(self, tick: int, epoch_days: float) -> None:
        """Mid-run cadence change: next strategist boundary is T + new interval."""
        if epoch_days < 0.5 or epoch_days > 60:
            raise ValueError("epoch length must be 0.5 to 60 days")
        self.epoch_days = float(epoch_days)
        self.strategist_next_due_tick = planned_end_tick(tick, self.epoch_days)
        self.planned_end_tick = self.strategist_next_due_tick

    def note_speed(self, speed: int) -> None:
        if speed > 0:
            self.intended_speed = speed

    def baseline_population(self) -> int | None:
        if self._epoch_start is None:
            return None
        return self._epoch_start.population

    def days_since_review(self, tick: int) -> float:
        if self._last_review_tick < 0:
            return 99.0
        return max(0.0, (tick - self._last_review_tick) / TICKS_PER_DAY)

    def request_review(self, kind: str) -> bool:
        """Ask for a Commander review before the scheduled boundary."""
        if self.policy is None or self._reviewing:
            return False
        if self._latched == (self.policy.epoch_id, kind):
            return False
        self._force_kind = kind
        return True

    def needs_review(self, tick: int) -> bool:
        if self._reviewing:
            return False
        if self.policy is None:
            return True
        if self._force_kind is not None:
            return True
        if self.strategist_next_due_tick is not None and tick >= self.strategist_next_due_tick:
            return True
        if self.escalation_pending and tick - self._last_review_tick >= TICKS_PER_DAY:
            return True
        return False

    def note_needle(self, *, runtime: str, empty: bool, escalated: bool) -> None:
        from rimplayer.strategy.needle_runtime import HEURISTIC_FALLBACK, counts_as_real_local

        self.stats.needle_runtime = runtime
        if counts_as_real_local(runtime):
            self.stats.real_needle_calls += 1
        elif runtime in {"HEURISTIC", HEURISTIC_FALLBACK}:
            self.stats.heuristic_fallback_calls += 1
        if empty:
            self.stats.needle_empty_calls += 1
        if escalated:
            self.stats.needle_escalations += 1
            self.escalation_pending = True

    def note_commander_record(self, record: dict[str, object] | None) -> None:
        if not record:
            return
        self.stats.requested_model = str(record.get("requested_model") or "")
        self.stats.resolved_model = str(record.get("resolved_model") or "")
        self.stats.commander_provider = str(record.get("provider") or "")
        failure = record.get("failure_class")
        self.stats.cloud_failure_class = str(failure) if failure else None
        self.stats.schema_repair_attempted += int(bool(record.get("schema_repair_attempted")))
        self.stats.schema_repair_failed += int(bool(record.get("schema_repair_failed")))
        response_hash = record.get("response_hash")
        self.stats.last_response_hash = str(response_hash) if response_hash else None
        paths = record.get("error_paths")
        self.stats.last_error_paths = [str(item) for item in paths] if isinstance(paths, list) else []
        latency = record.get("latency_ms")
        if isinstance(latency, int | float):
            self.stats.last_commander_latency_ms = float(latency)

    async def review(
        self,
        *,
        tick: int,
        snapshot: ColonySnapshot,
        pause: Callable[[], Awaitable[bool]],
        resume: Callable[[int], Awaitable[bool]],
        commander: Callable[[EpochDossier], Awaitable[tuple[StrategicEpochPlan, bool]]],
        persist: Callable[[StrategicEpochPlan, list[ObjectiveScore]], None],
        manage_pause: bool = True,
        grand_doctrine_json: str = "",
    ) -> StrategicEpochPlan | None:
        if self._reviewing:
            self.stats.duplicate_reviews += 1
            return None
        async with self._lock:
            if self._reviewing:
                self.stats.duplicate_reviews += 1
                return None
            self._reviewing = True
            try:
                if grand_doctrine_json:
                    self._grand_doctrine_json = grand_doctrine_json
                return await self._review_locked(
                    tick=tick,
                    snapshot=snapshot,
                    pause=pause,
                    resume=resume,
                    commander=commander,
                    persist=persist,
                    manage_pause=manage_pause,
                )
            finally:
                self._reviewing = False

    async def _review_locked(
        self,
        *,
        tick: int,
        snapshot: ColonySnapshot,
        pause: Callable[[], Awaitable[bool]],
        resume: Callable[[int], Awaitable[bool]],
        commander: Callable[[EpochDossier], Awaitable[tuple[StrategicEpochPlan, bool]]],
        persist: Callable[[StrategicEpochPlan, list[ObjectiveScore]], None],
        manage_pause: bool = True,
    ) -> StrategicEpochPlan:
        scheduled_due = self.strategist_next_due_tick
        closing = self.policy is not None and scheduled_due is not None and tick >= scheduled_due
        if manage_pause:
            self.phase = EpochPhase.PAUSING
            paused = await pause()
        else:
            paused = True
        if manage_pause and not paused:
            self.stats.pause_failures += 1
            self.phase = EpochPhase.DEGRADED if self.policy is None else EpochPhase.ACTIVE
            if self.policy is None:
                plan = self._fallback(snapshot)
                self._install(plan, snapshot)
                persist(plan, [])
            return self.policy.plan if self.policy is not None else self._fallback(snapshot)
        scores: list[ObjectiveScore] = []
        try:
            self.phase = EpochPhase.BUILDING_DOSSIER
            start = self._epoch_start or snapshot
            forced = self._force_kind
            if self.policy is not None and (closing or forced):
                scores = score_plan(self.policy.plan, start, snapshot)
                if forced:
                    scores = [
                        item.model_copy(
                            update={
                                "assessment": EpochAssessment.INVALIDATED_BY_REGIME_CHANGE,
                                "short_rationale": forced,
                            }
                        )
                        for item in scores
                    ]
                self.stats.epochs_completed += 1
                status = "INVALIDATED_BY_REGIME_CHANGE" if forced else "CLOSED"
                self.pending_close = (
                    self.policy.epoch_id,
                    status,
                    self.policy.plan.model_dump_json(),
                )
                self._latched = (self.policy.epoch_id, forced or "SCHEDULED")
            self._force_kind = None
            dossier = self._dossier(snapshot, scores, forced)
            self.phase = EpochPhase.COMMANDER_REVIEW
            self.stats.commander_calls += 1
            if forced:
                self.stats.commander_event += 1
            else:
                self.stats.commander_scheduled += 1
            try:
                plan, degraded = await commander(dossier)
            except Exception:
                plan, degraded = self._fallback(snapshot), True
            if degraded or plan.fallback == FALLBACK_NAME:
                self.stats.commander_failures += 1
                self.stats.commander_status = "DEGRADED"
                self.phase = EpochPhase.DEGRADED
            else:
                self.stats.commander_status = "OK"
            self.phase = EpochPhase.PERSISTING
            self._install(plan, snapshot, scheduled_boundary=scheduled_due if closing else None)
            persist(plan, scores)
            self.escalation_pending = False
            self._last_review_tick = tick
            return plan
        finally:
            if manage_pause:
                self.phase = EpochPhase.RESUMING
                restored = await resume(self.intended_speed)
                if not restored:
                    self.stats.resume_failures += 1
            self.phase = EpochPhase.ACTIVE if self.policy is not None else EpochPhase.DEGRADED

    def _fallback(self, snapshot: ColonySnapshot) -> StrategicEpochPlan:
        return conservative_continuity(
            start_day=snapshot.day,
            epoch_length_days=self.epoch_days,
            epoch_id=f"epoch-{uuid4().hex[:12]}",
            previous=self.policy.plan if self.policy else None,
        )

    def _install(
        self,
        plan: StrategicEpochPlan,
        snapshot: ColonySnapshot,
        *,
        scheduled_boundary: int | None = None,
    ) -> None:
        self.policy = ActiveStrategicPolicy(
            epoch_id=plan.epoch_id,
            profile_name=plan.personality_name or self.profile_name,
            plan=plan,
        )
        if scheduled_boundary is None:
            next_due = planned_end_tick(snapshot.game_tick, self.epoch_days)
        else:
            next_due, missed = advance_due_tick(
                scheduled_boundary,
                snapshot.game_tick,
                strategic_epoch_ticks(self.epoch_days),
            )
            self.stats.missed_boundary_count += missed
        self.strategist_next_due_tick = next_due
        self.planned_end_tick = next_due
        self._epoch_start = snapshot
        if self.opening is None:
            self.opening = snapshot
        self.stats.epochs_started += 1
        self.phase = EpochPhase.ACTIVE

    def _dossier(
        self,
        snapshot: ColonySnapshot,
        scores: list[ObjectiveScore],
        close_kind: str | None = None,
        *,
        alert_rows: list[dict[str, object]] | None = None,
    ) -> EpochDossier:
        from rimplayer.alerts.summaries import build_epoch_alert_summary

        start = self._epoch_start or snapshot
        plan = self.policy.plan if self.policy else None
        start_tick = start.game_tick
        end_tick = snapshot.game_tick
        alert_summary = build_epoch_alert_summary(
            list(alert_rows or []),
            epoch_start_tick=start_tick,
            epoch_end_tick=end_tick,
        )
        return EpochDossier(
            epoch_id=plan.epoch_id if plan else "epoch-0",
            start_day=start.day,
            end_day=snapshot.day,
            personality_name=plan.personality_name if plan else self.profile_name,
            population_before=start.population,
            population_after=snapshot.population,
            food_days_before=start.food_days,
            food_days_after=snapshot.food_days,
            deaths=max(0, start.population - snapshot.population),
            objective_scores=scores,
            alert_counts=alert_summary.counts_by_kind,
            alert_counts_by_category=alert_summary.counts_by_category,
            alert_max_severity=alert_summary.max_severity,
            alert_critical_durations_ticks=alert_summary.critical_durations_ticks,
            alert_repeated_kinds=alert_summary.repeated_kinds,
            alert_unresolved=alert_summary.unresolved_at_end,
            alert_strategic_lessons=alert_summary.strategic_lessons,
            alert_summary_lines=alert_summary.summary_lines,
            needle_plan_count=self.stats.real_needle_calls + self.stats.heuristic_fallback_calls,
            commander_calls=self.stats.commander_calls,
            policy_rejections=self.stats.policy_rejections,
            grand_doctrine_json=self._grand_doctrine_json,
            summary=(
                f"Compact strategist dossier ({self.epoch_days}d): previous plan + scorecard; "
                f"tick {start.game_tick} to {snapshot.game_tick}; "
                f"population {start.population} to {snapshot.population}; "
                f"food days {start.food_days} to {snapshot.food_days}; "
                f"needle + alert summary; grand doctrine attached separately."
                + (f" Early close {close_kind}." if close_kind else "")
            ),
        )

