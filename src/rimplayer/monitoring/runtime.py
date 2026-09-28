"""Loop-facing facade for MonitoringScheduler. Consumes cached state; persists to the ledger."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from rimplayer.council.models import CouncilCommitmentContext
from rimplayer.logging import get_logger
from rimplayer.monitoring.scheduler import MonitoringScheduler, SchedulerPass
from rimplayer.state import ColonyState
from rimplayer.strategy.needle_context import signal_lines

log = get_logger(__name__)

ContextFactory = Callable[[list[str]], CouncilCommitmentContext | None]


class MonitoringRuntime:
    def __init__(
        self,
        ledger: Any,
        run_id: str,
        scheduler: MonitoringScheduler | None = None,
        *,
        commitments_enabled: bool = False,
    ) -> None:
        self.ledger = ledger
        self.run_id = run_id
        self.scheduler = scheduler or MonitoringScheduler(include_ledger_sources=commitments_enabled)
        self.last_pass: SchedulerPass | None = None
        self.errors = 0

    def on_tick(
        self,
        state: ColonyState,
        *,
        strategic_tick: int | None,
        commitments: list[Any] | None = None,
        request_counts: dict[str, int] | None = None,
        now_tick: int | None = None,
        commitments_loader: Callable[[], list[Any]] | None = None,
    ) -> SchedulerPass | None:
        """``now_tick`` (e.g. the SSE heartbeat tick) may run ahead of ``state``; the loader runs only when due."""
        base = int(state.game_tick)
        tick = base if now_tick is None else max(int(now_tick), base)
        if base <= 0:
            return None
        available = commitments is not None or commitments_loader is not None
        if not self.scheduler.due(
            tick, state=state, strategic_tick=strategic_tick, commitments_available=available
        ):
            return None
        try:
            if commitments is None and commitments_loader is not None:
                commitments = commitments_loader()
            report = self.scheduler.run(
                state, strategic_tick=strategic_tick, commitments=commitments, now_tick=tick
            )
            if not report.evaluations:
                return None
            self.ledger.insert_monitoring_evaluations([ev.row(self.run_id) for ev in report.evaluations])
            if request_counts is not None:
                self.ledger.record_request_counters(
                    run_id=self.run_id,
                    tick=tick,
                    wall_time=time.time(),
                    total=int(sum(request_counts.values())),
                    by_route=dict(request_counts),
                )
            self.last_pass = report
            return report
        except Exception:
            self.errors += 1
            log.warning("monitoring pass failed", exc_info=True)
            return None

    def signals(self) -> list[str]:
        return self.scheduler.signals()

    def record_needle_surfacing(self, tick: int, signals: list[str]) -> None:
        """Critical signals available vs actually present in the rendered SIGNAL line."""
        rendered = " ".join(signal_lines(signals))
        available = self.scheduler.critical_signals()
        surfaced = [item for item in available if item in rendered]
        self._record("needle", tick, available, surfaced)

    def council_factory(self, inner: ContextFactory | None, tick: int) -> ContextFactory:
        """Attach current signals to the Council context; records surfacing only when a request is built."""

        def build(guardians: list[str]) -> CouncilCommitmentContext | None:
            base = inner(guardians) if inner is not None else None
            signals = self.signals() or None
            if base is None:
                context = CouncilCommitmentContext(monitoring_signals=signals) if signals else None
            else:
                context = base.model_copy(update={"monitoring_signals": signals})
            if context is not None:
                context = context.bounded()
            self.record_council_surfacing(tick, None if context is None else context.monitoring_signals)
            return context

        return build

    def record_council_surfacing(self, tick: int, signals: list[str] | None) -> None:
        available = self.scheduler.critical_signals()
        sent = set(signals or [])
        self._record("council", tick, available, [item for item in available if item in sent])

    def _record(self, consumer: str, tick: int, available: list[str], surfaced: list[str]) -> None:
        try:
            self.ledger.record_monitoring_surfacing(
                run_id=self.run_id, tick=tick, consumer=consumer, available=available, surfaced=surfaced
            )
        except Exception:
            self.errors += 1
            log.warning("monitoring surfacing record failed", exc_info=True)
