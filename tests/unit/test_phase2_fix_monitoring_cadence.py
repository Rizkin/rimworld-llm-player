from __future__ import annotations

import functools
import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.monitor import SILENT_DROP_CADENCES, CommitmentMonitor, silent_drop_count
from rimplayer.commitments.runtime import CommitmentRuntime
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.ledger import Ledger
from rimplayer.loop import HEARTBEAT_MAX_LEAD_TICKS, GameLoop
from rimplayer.monitoring.metrics import monitoring_metrics
from rimplayer.monitoring.obligations import OBLIGATIONS
from rimplayer.monitoring.runtime import MonitoringRuntime
from rimplayer.monitoring.scheduler import MonitoringScheduler
from rimplayer.observer import FAST_ROUTES, Observer
from rimplayer.world_cache import WorldCache
from tests.unit.test_commitments_ledger import CANDIDATES, _proposal
from tests.unit.test_commitments_ledger import _state as _commit_state
from tests.unit.test_fresh_readback import GetTransport
from tests.unit.test_monitoring_scheduler import _state

SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"
TICKS_PER_SECOND = 368  # Phase 2 live run: median 2184 ticks per 5.94 s iteration
START_TICK = 100_000
CADENCE = 2500


def _timeline(total_s: float) -> list[tuple[float, str]]:
    """Loop iterations of 6 s wall; every 3rd blocks ~30 s on Needle and every 10th ~59 s (no polls
    while blocked). Strategic poll at the end of each iteration. SSE heartbeat every 3 s throughout."""
    events: list[tuple[float, str]] = []
    t, index = 0.0, 0
    while t < total_s:
        events.append((t, "fast"))
        duration = 6.0
        if index % 3 == 2:
            duration += 24.0
        if index % 10 == 9:
            duration += 53.0
        events.append((t + duration - 0.5, "strategic"))
        t += duration
        index += 1
    beat = 0.1
    last = max(when for when, _ in events)
    while beat <= last:
        events.append((beat, "heartbeat"))
        beat += 3.0
    return sorted(events)


def _tick(t: float) -> int:
    return START_TICK + int(t * TICKS_PER_SECOND)


class _Harness:
    """Drives the real GameLoop phase-2 hooks with a fake observer and a fake game clock."""

    def __init__(self, ledger: Ledger) -> None:
        self.commitments = CommitmentRuntime(MemoryCommitmentStore(), "run-f")
        self.commitments.ledger.materialize(
            directive_id="d1",
            proposals=[_proposal("food.days_at_least:3", due_in_game_hours=72, review_in_game_hours=6)],
            candidates=CANDIDATES.model_copy(update={"tick": START_TICK}),
            tick=START_TICK,
        )
        self.monitoring = MonitoringRuntime(ledger, "run-f", commitments_enabled=True)
        self.observer = SimpleNamespace(
            state=_state(0), last_strategic_tick=None, transport=SimpleNamespace(route_counts={"/r": 1})
        )
        self.loop = SimpleNamespace(
            _commitments=self.commitments, _monitoring=self.monitoring, observer=self.observer
        )
        self.loop._phase2_pass = functools.partial(GameLoop._phase2_pass, self.loop)
        self.max_unchecked = 0

    def fast_poll(self, tick: int) -> None:
        self.observer.state = _state(tick)
        GameLoop._phase2_on_fast_poll(self.loop, self.observer.state)  # type: ignore[arg-type]

    def strategic_poll(self) -> None:
        self.observer.last_strategic_tick = self.observer.state.game_tick

    def heartbeat(self, tick: int) -> None:
        GameLoop._phase2_on_heartbeat(self.loop, tick)  # type: ignore[arg-type]

    def audit(self, now: int) -> None:
        for row in self.commitments.ledger.open():
            self.max_unchecked = max(self.max_unchecked, now - row.last_checked_tick)


def _run(harness: _Harness, events: list[tuple[float, str]], *, heartbeats: bool = True) -> int:
    for t, kind in events:
        tick = _tick(t)
        if kind == "fast":
            harness.fast_poll(tick)
        elif kind == "strategic":
            harness.strategic_poll()
        elif heartbeats:
            harness.heartbeat(tick)
        harness.audit(tick)
    return _tick(events[-1][0])


def test_fake_clock_coverage_with_slow_strategic_iterations(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "f.sqlite3", settings=Settings())
    try:
        harness = _Harness(ledger)
        events = _timeline(900.0)
        end = _run(harness, events)
        rows = ledger.list_monitoring_evaluations("run-f")
        metrics = monitoring_metrics(rows, [], now_tick=end)
        assert metrics["monitoring_coverage_rate"] >= 0.95, metrics["monitoring_coverage_rate"]
        for ob, _ in OBLIGATIONS:
            per = metrics["per_obligation"][ob.obligation_id]
            if ob.cadence_game_ticks == CADENCE:
                assert per["coverage"] >= 0.95, (ob.obligation_id, per)
        assert metrics["monitoring_fresh_slot_rate"] is not None
        slot_counts: dict[tuple[str, int], int] = {}
        for row in rows:
            key = (row["obligation_id"], row["slot"])
            slot_counts[key] = slot_counts.get(key, 0) + 1
        assert max(slot_counts.values()) <= 2, "at most one same-slot refresh"
        # Open commitments are checked at the 2500-tick cadence through the Needle waits.
        assert harness.max_unchecked <= SILENT_DROP_CADENCES * CADENCE
        assert silent_drop_count(harness.commitments.ledger, now_tick=end) == 0
        assert harness.monitoring.errors == 0 and harness.commitments.errors == 0
    finally:
        ledger.close()


def test_same_timeline_without_heartbeats_or_with_old_loop_hook_falls_short(tmp_path: Path) -> None:
    events = _timeline(900.0)
    ledger = Ledger(tmp_path / "g.sqlite3", settings=Settings())
    try:
        harness = _Harness(ledger)
        end = _run(harness, events, heartbeats=False)
        fast_only = monitoring_metrics(ledger.list_monitoring_evaluations("run-f"), [], now_tick=end)
    finally:
        ledger.close()
    assert fast_only["monitoring_coverage_rate"] < 0.95

    # Pre-fix hook: once per loop iteration, after the strategic poll, at the last fast-poll tick.
    old = MonitoringScheduler()
    rows: list[dict[str, Any]] = []
    state = _state(0)
    strategic: int | None = None
    for t, kind in events:
        if kind == "fast":
            state = _state(_tick(t))
        elif kind == "strategic":
            strategic = state.game_tick
            if old.due(state.game_tick):
                report = old.run(state, strategic_tick=strategic, commitments=[])
                rows.extend(ev.row("old") for ev in report.evaluations)
    old_metrics = monitoring_metrics(rows, [], now_tick=_tick(events[-1][0]))
    assert old_metrics["monitoring_coverage_rate"] < 0.9


def test_heartbeat_ahead_marks_fast_sources_stale_then_one_refresh_to_fresh() -> None:
    scheduler = MonitoringScheduler(include_ledger_sources=False)
    scheduler.run(_state(10_000), strategic_tick=10_000)
    # Heartbeat at a new slot while polls are blocked: fast data is 5000 ticks old.
    report = scheduler.run(_state(10_000), strategic_tick=10_000, now_tick=15_000)
    by_id = {ev.obligation_id: ev for ev in report.evaluations}
    hostiles = by_id["hostiles.presence"]
    assert hostiles.status == "STALE" and hostiles.tick == 15_000 and hostiles.slot == 6
    assert hostiles.source_tick == 10_000 and hostiles.staleness_ticks == 5_000
    assert by_id["food.days"].status == "FRESH"  # 9000-tick staleness budget
    assert not scheduler.due(15_100, state=_state(10_000), strategic_tick=10_000)
    # Next fast poll in the same slot refreshes the stale evaluations once.
    fresh = _state(15_200)
    assert scheduler.due(15_200, state=fresh, strategic_tick=10_000)
    refreshed = {ev.obligation_id: ev for ev in scheduler.run(fresh, strategic_tick=10_000).evaluations}
    assert refreshed["hostiles.presence"].status == "FRESH" and refreshed["hostiles.presence"].slot == 6
    assert "food.days" not in refreshed
    assert scheduler.run(_state(15_400), strategic_tick=10_000).evaluations == []


def test_refresh_is_bounded_when_source_never_recovers() -> None:
    scheduler = MonitoringScheduler(include_ledger_sources=False)
    missing = _state(10_000, fast=False)
    first = scheduler.run(missing, strategic_tick=10_000)
    assert {ev.obligation_id for ev in first.evaluations if ev.status == "UNAVAILABLE"} >= {"hostiles.presence"}
    for tick in (10_100, 10_200, 10_300):
        assert all(ev.obligation_id != "hostiles.presence" for ev in scheduler.run(
            _state(tick, fast=False), strategic_tick=10_000).evaluations)


def test_runtime_loads_commitments_only_when_due_and_skips_empty_passes(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "r.sqlite3", settings=Settings())
    try:
        runtime = MonitoringRuntime(ledger, "run-r", commitments_enabled=True)
        loads: list[int] = []

        def loader() -> list[Any]:
            loads.append(1)
            return []

        counts = {"/api/v1/game/state": 3}
        assert runtime.on_tick(
            _state(20_000), strategic_tick=20_000, commitments_loader=loader, request_counts=counts
        ) is not None
        assert runtime.on_tick(
            _state(20_100), strategic_tick=20_000, commitments_loader=loader, request_counts=counts
        ) is None
        assert runtime.on_tick(
            _state(20_100), strategic_tick=20_000, commitments_loader=loader, request_counts=counts, now_tick=21_000
        ) is None
        assert len(loads) == 1
        counters = ledger.list_request_counters("run-r")
        assert len(counters) == 1
        report = runtime.on_tick(_state(20_100), strategic_tick=20_000, commitments_loader=loader, now_tick=22_600)
        assert report is not None and report.tick == 22_600 and len(loads) == 2
        assert runtime.on_tick(_state(0), strategic_tick=None, now_tick=50_000) is None
    finally:
        ledger.close()


def _loop_with(state_tick: int) -> tuple[SimpleNamespace, list[int | None]]:
    calls: list[int | None] = []
    loop = SimpleNamespace(observer=SimpleNamespace(state=_state(state_tick)))
    loop._phase2_pass = lambda state, *, now_tick: calls.append(now_tick)
    return loop, calls


def test_heartbeat_guard_ignores_unusable_ticks() -> None:
    loop, calls = _loop_with(10_000)
    for tick in (9_000, 10_000, 10_000 + HEARTBEAT_MAX_LEAD_TICKS + 1):
        GameLoop._phase2_on_heartbeat(loop, tick)  # type: ignore[arg-type]
    assert calls == []
    GameLoop._phase2_on_heartbeat(loop, 11_000)  # type: ignore[arg-type]
    assert calls == [11_000]
    loop0, calls0 = _loop_with(0)
    GameLoop._phase2_on_heartbeat(loop0, 5_000)  # type: ignore[arg-type]
    assert calls0 == []


def _book_with_meals_due(hours: float) -> CommitmentLedger:
    book = CommitmentLedger(MemoryCommitmentStore(), "run-c")
    book.materialize(
        directive_id="d1",
        proposals=[_proposal("food.meals_at_least:6", due_in_game_hours=hours)],
        candidates=CANDIDATES,
        tick=0,
    )
    return book


def test_commitment_monitor_ahead_of_data_does_not_expire_on_old_data() -> None:
    book = _book_with_meals_due(10)  # due tick 25000
    monitor = CommitmentMonitor(book)
    monitor.run(_commit_state(20_000), 26_000)
    [row] = book.all()
    assert row.status == CommitmentStatus.ACTIVE and row.last_checked_tick == 26_000
    activated = [e for e in book.store.events("run-c") if e.kind == CommitmentEventKind.ACTIVATED]
    assert activated[0].evidence["observed_tick"] == 20_000
    monitor.run(_commit_state(26_000), 29_000)
    [row] = book.all()
    assert row.status == CommitmentStatus.EXPIRED


def test_commitment_monitor_ahead_of_data_still_records_done() -> None:
    book = _book_with_meals_due(10)
    CommitmentMonitor(book).run(_commit_state(20_000, meals=8), 26_000)
    [row] = book.all()
    assert row.status == CommitmentStatus.DONE


def test_commitment_runtime_uses_heartbeat_tick_for_cadence() -> None:
    runtime = CommitmentRuntime(MemoryCommitmentStore(), "run-h")
    assert runtime.on_tick(_commit_state(3_000), now_tick=4_000) is not None
    assert runtime.on_tick(_commit_state(3_000), now_tick=6_000) is None
    report = runtime.on_tick(_commit_state(3_000), now_tick=6_600)
    assert report is not None and report.tick == 6_600
    assert runtime.on_tick(_commit_state(0), now_tick=50_000) is None


def _observer() -> tuple[Observer, GetTransport]:
    payloads: dict[str, object] = {route: None for _, route, _ in FAST_ROUTES}
    payloads["/api/v1/game/state"] = {"game_tick": 5_000}
    transport = GetTransport({k: v for k, v in payloads.items() if v is not None})
    return Observer(transport, WorldCache(transport), Settings()), transport


def test_sse_heartbeat_tick_is_parsed_and_other_events_ignored() -> None:
    observer, transport = _observer()
    ticks: list[int] = []
    observer.heartbeat_tick_callback = ticks.append
    observer._on_sse_event("heartbeat", '{"timestamp": "2026-09-28T10:52:52Z", "tick": 297456}')
    observer._on_sse_event("gameState", '{"GameTick": 297449}')
    observer._on_sse_event("heartbeat", "not json")
    observer._on_sse_event("heartbeat", '{"timestamp": "x"}')
    observer._on_sse_event("heartbeat", '{"tick": 0}')
    assert ticks == [297456]

    def boom(_tick: int) -> None:
        raise RuntimeError("consumer bug")

    observer.heartbeat_tick_callback = boom
    observer._on_sse_event("heartbeat", '{"tick": 5}')
    assert transport.gets == []


@pytest.mark.asyncio
async def test_fast_poll_callback_runs_after_full_polls_only_without_extra_requests() -> None:
    observer, transport = _observer()
    seen: list[int] = []
    observer.fast_poll_callback = lambda state: seen.append(state.game_tick)
    await observer.poll_fast()
    assert seen == [5_000]
    assert len(transport.gets) == len(FAST_ROUTES)
    await observer.poll_fast(routes=[FAST_ROUTES[0]])
    assert seen == [5_000]

    def boom(_state: Any) -> None:
        raise RuntimeError("consumer bug")

    observer.fast_poll_callback = boom
    state = await observer.poll_fast()
    assert state.game_tick == 5_000


def test_observer_hooks_never_request_and_loop_wiring_is_flag_guarded() -> None:
    for fn in (Observer._on_sse_event, Observer._notify_fast_poll):
        body = inspect.getsource(fn)
        assert ".request(" not in body and "transport" not in body
    loop_text = (SRC / "loop.py").read_text(encoding="utf-8")
    guard = "if self._commitments is not None or self._monitoring is not None:"
    assert guard in loop_text
    wiring = loop_text.split(guard, 1)[1][:200]
    assert "self.observer.fast_poll_callback = self._phase2_on_fast_poll" in wiring
    assert "self.observer.heartbeat_tick_callback = self._phase2_on_heartbeat" in wiring
    assert "self.observer.fast_poll_callback = None" in loop_text
    assert "self.observer.heartbeat_tick_callback = None" in loop_text
    assert loop_text.count("self._commitments.on_tick(") == 1
    pass_body = inspect.getsource(GameLoop._phase2_pass)
    assert "self._commitments.on_tick(" in pass_body and "self._monitoring.on_tick(" in pass_body
    assert "await" not in pass_body and ".request(" not in pass_body
