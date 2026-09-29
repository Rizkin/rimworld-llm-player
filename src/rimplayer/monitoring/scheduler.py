"""MonitoringScheduler: evaluates each obligation once per cadence slot from cached observer data.

The evaluation tick may run ahead of the cached data (SSE heartbeat tick while polls are blocked).
Freshness comes from the tick at which the Observer last fetched the source (fast poll =
``state.game_tick``, strategic poll = ``Observer.last_strategic_tick``). A slot whose evaluation was
not FRESH is re-evaluated once newer source data arrives in the same slot. Zero RIMAPI requests are
made here.

Between full polls an evaluation carries forward the last observed reading together with its data
age (``now - observed tick``). The status is STALE only when that age exceeds the obligation's
``max_staleness_ticks``; a source that is momentarily missing after a good reading is carried forward
the same way instead of turning UNAVAILABLE.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from rimplayer.council.models import SEVERITY_RANK, Severity
from rimplayer.monitoring.obligations import (
    OBLIGATIONS,
    SOURCE_ROUTES,
    MonitorContext,
    MonitoringObligation,
    Reading,
    Rule,
)
from rimplayer.state import ColonyState

Status = Literal["FRESH", "STALE", "UNAVAILABLE"]
SURFACE_SEVERITIES = frozenset({Severity.CRITICAL, Severity.HIGH})
MAX_SIGNALS = 6


@dataclass
class Evaluation:
    obligation_id: str
    domain: str
    tick: int
    slot: int
    status: Status
    severity: Severity | None
    source_tick: int | None
    staleness_ticks: int | None
    value: dict[str, Any] | None
    signal: str | None
    carried_forward: bool = False

    def row(self, run_id: str) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "tick": self.tick,
            "slot": self.slot,
            "obligation_id": self.obligation_id,
            "domain": self.domain,
            "status": self.status,
            "severity": None if self.severity is None else self.severity.value,
            "source_tick": self.source_tick,
            "staleness_ticks": self.staleness_ticks,
            "value": self.value,
            "signal": self.signal,
            "carried_forward": self.carried_forward,
        }


@dataclass
class SchedulerPass:
    tick: int
    evaluations: list[Evaluation] = field(default_factory=list)


def source_tick(
    obligation: MonitoringObligation,
    state: ColonyState,
    *,
    strategic_tick: int | None,
    commitments_available: bool,
    now_tick: int | None = None,
) -> int | None:
    """``now_tick`` is the evaluation tick; ledger-backed sources are always current at that tick."""
    kind, key = SOURCE_ROUTES[obligation.source_query]
    if kind == "fast":
        return int(state.game_tick) if state.raw_fast.get(key) is not None else None
    if kind == "strategic":
        if strategic_tick is None or state.raw_strategic.get(key) is None:
            return None
        return strategic_tick
    if not commitments_available:
        return None
    return int(state.game_tick) if now_tick is None else max(int(now_tick), int(state.game_tick))


class MonitoringScheduler:
    def __init__(
        self,
        obligations: tuple[tuple[MonitoringObligation, Rule], ...] = OBLIGATIONS,
        *,
        include_ledger_sources: bool = True,
    ) -> None:
        self.obligations = tuple(
            (ob, rule)
            for ob, rule in obligations
            if include_ledger_sources or SOURCE_ROUTES[ob.source_query][0] != "ledger"
        )
        self.last_slot: dict[str, int] = {}
        self.first_slot: dict[str, int] = {}
        # At most one same-slot refresh per obligation, so a source that never recovers cannot churn.
        self.refreshed_slot: dict[str, int] = {}
        self.latest: dict[str, Evaluation] = {}
        self.last_observed: dict[str, tuple[int, Reading]] = {}

    def due(
        self,
        tick: int,
        *,
        state: ColonyState | None = None,
        strategic_tick: int | None = None,
        commitments_available: bool = False,
    ) -> bool:
        """A new slot is open, or (given ``state``) a non-FRESH slot can be refreshed from newer data."""
        for ob, _ in self.obligations:
            slot = tick // ob.cadence_game_ticks
            last = self.last_slot.get(ob.obligation_id, -1)
            if slot > last:
                return True
            if state is not None and slot == last and self._refreshable(
                ob, state, strategic_tick, commitments_available, tick
            ):
                return True
        return False

    def _refreshable(
        self,
        obligation: MonitoringObligation,
        state: ColonyState,
        strategic_tick: int | None,
        commitments_available: bool,
        now: int,
    ) -> bool:
        latest = self.latest.get(obligation.obligation_id)
        if latest is None or latest.status == "FRESH":
            return False
        if self.refreshed_slot.get(obligation.obligation_id) == latest.slot:
            return False
        src = source_tick(
            obligation,
            state,
            strategic_tick=strategic_tick,
            commitments_available=commitments_available,
            now_tick=now,
        )
        return src is not None and src > (latest.source_tick if latest.source_tick is not None else -1)

    def run(
        self,
        state: ColonyState,
        *,
        strategic_tick: int | None,
        commitments: list[Any] | None = None,
        now_tick: int | None = None,
    ) -> SchedulerPass:
        now = int(state.game_tick) if now_tick is None else max(int(now_tick), int(state.game_tick))
        report = SchedulerPass(tick=now)
        ctx = MonitorContext(state, commitments)
        available = commitments is not None
        for obligation, rule in self.obligations:
            slot = now // obligation.cadence_game_ticks
            last = self.last_slot.get(obligation.obligation_id, -1)
            if slot < last:
                continue
            if slot == last:
                if not self._refreshable(obligation, state, strategic_tick, available, now):
                    continue
                self.refreshed_slot[obligation.obligation_id] = slot
            self.last_slot[obligation.obligation_id] = slot
            self.first_slot.setdefault(obligation.obligation_id, slot)
            evaluation = self._evaluate(obligation, rule, ctx, now, slot, strategic_tick, available)
            self.latest[obligation.obligation_id] = evaluation
            report.evaluations.append(evaluation)
        return report

    def _evaluate(
        self,
        obligation: MonitoringObligation,
        rule: Rule,
        ctx: MonitorContext,
        now: int,
        slot: int,
        strategic_tick: int | None,
        commitments_available: bool,
    ) -> Evaluation:
        src = source_tick(
            obligation,
            ctx.state,
            strategic_tick=strategic_tick,
            commitments_available=commitments_available,
            now_tick=now,
        )
        reading = rule(ctx) if src is not None else None
        oid = obligation.obligation_id
        if src is not None and reading is not None:
            prior = self.last_observed.get(oid)
            if prior is None or src >= prior[0]:
                self.last_observed[oid] = (src, reading)
        elif oid in self.last_observed:
            src, reading = self.last_observed[oid]

        def build(
            status: Status,
            severity: Severity | None,
            age: int | None,
            value: dict[str, Any] | None,
            signal: str | None,
        ) -> Evaluation:
            return Evaluation(
                obligation_id=oid,
                domain=obligation.domain.value,
                tick=now,
                slot=slot,
                status=status,
                severity=severity,
                source_tick=src,
                staleness_ticks=age,
                value=value,
                signal=signal,
                carried_forward=src is not None and now > src,
            )

        if src is None or reading is None:
            missing = f"UNAVAILABLE {oid}"
            return build("UNAVAILABLE", obligation.severity_if_stale, None, None, missing)
        age = max(now - src, 0)
        if age > obligation.max_staleness_ticks:
            hours = round(age / 2500, 1)
            signal = f"STALE {obligation.obligation_id} age={hours}h"
            return build("STALE", obligation.severity_if_stale, age, reading.value, signal)
        fresh = f"{reading.severity.value} {reading.digest}" if reading.severity is not None else None
        return build("FRESH", reading.severity, age, reading.value, fresh)

    def signals(self, max_items: int = MAX_SIGNALS) -> list[str]:
        """Current CRITICAL/HIGH signals (fresh findings, stale or unavailable critical sources)."""
        order = {ob.obligation_id: index for index, (ob, _) in enumerate(self.obligations)}
        rows = [
            ev
            for ev in self.latest.values()
            if ev.signal and ev.severity is not None and ev.severity in SURFACE_SEVERITIES
        ]
        rows.sort(key=lambda ev: (SEVERITY_RANK[ev.severity or Severity.LOW], order[ev.obligation_id]))
        return [str(ev.signal) for ev in rows[:max_items]]

    def critical_signals(self) -> list[str]:
        return [
            str(ev.signal)
            for ev in self.latest.values()
            if ev.signal and ev.severity == Severity.CRITICAL
        ]
