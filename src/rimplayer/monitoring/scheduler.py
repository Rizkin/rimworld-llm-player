"""MonitoringScheduler: evaluates each obligation once per cadence slot from cached observer data.

Freshness comes from the tick at which the Observer last fetched the source (fast poll = current
tick, strategic poll = ``Observer.last_strategic_tick``). Zero RIMAPI requests are made here.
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
) -> int | None:
    kind, key = SOURCE_ROUTES[obligation.source_query]
    now = int(state.game_tick)
    if kind == "fast":
        return now if state.raw_fast.get(key) is not None else None
    if kind == "strategic":
        if strategic_tick is None or state.raw_strategic.get(key) is None:
            return None
        return strategic_tick
    return now if commitments_available else None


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
        self.latest: dict[str, Evaluation] = {}

    def due(self, tick: int) -> bool:
        return any(
            tick // ob.cadence_game_ticks > self.last_slot.get(ob.obligation_id, -1) for ob, _ in self.obligations
        )

    def run(
        self,
        state: ColonyState,
        *,
        strategic_tick: int | None,
        commitments: list[Any] | None = None,
    ) -> SchedulerPass:
        now = int(state.game_tick)
        report = SchedulerPass(tick=now)
        ctx = MonitorContext(state, commitments)
        for obligation, rule in self.obligations:
            slot = now // obligation.cadence_game_ticks
            if slot <= self.last_slot.get(obligation.obligation_id, -1):
                continue
            self.last_slot[obligation.obligation_id] = slot
            self.first_slot.setdefault(obligation.obligation_id, slot)
            evaluation = self._evaluate(obligation, rule, ctx, now, slot, strategic_tick, commitments is not None)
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
            obligation, ctx.state, strategic_tick=strategic_tick, commitments_available=commitments_available
        )
        reading = rule(ctx) if src is not None else None

        def build(
            status: Status,
            severity: Severity | None,
            age: int | None,
            value: dict[str, Any] | None,
            signal: str | None,
        ) -> Evaluation:
            return Evaluation(
                obligation_id=obligation.obligation_id,
                domain=obligation.domain.value,
                tick=now,
                slot=slot,
                status=status,
                severity=severity,
                source_tick=src,
                staleness_ticks=age,
                value=value,
                signal=signal,
            )

        if src is None or reading is None:
            missing = f"UNAVAILABLE {obligation.obligation_id}"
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
