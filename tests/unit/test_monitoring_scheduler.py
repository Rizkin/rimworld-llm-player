from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.council.models import CouncilCommitmentContext, Severity
from rimplayer.ledger import Ledger
from rimplayer.monitoring.obligations import (
    EXCLUDED_OBLIGATIONS,
    OBLIGATIONS,
    SOURCE_ROUTES,
    obligation_document,
)
from rimplayer.monitoring.runtime import MonitoringRuntime
from rimplayer.monitoring.scheduler import MonitoringScheduler
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.needle_context import MAX_SIGNAL_LINE_CHARS, signal_lines

SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"


def _pawn(pid: int, *, downed: bool = False) -> dict[str, Any]:
    medical = {"is_dead": False, "is_downed": downed, "hediffs": []}
    return {"id": pid, "name": f"P{pid}", "colonist_medical_info": medical}


def _state(tick: int, *, fast: bool = True, strategic: bool = True, **derived: Any) -> ColonyState:
    pawns = [_pawn(1), _pawn(2)]
    raw_fast: dict[str, Any] = {}
    raw_strategic: dict[str, Any] = {}
    if fast:
        raw_fast = {
            "/api/v1/map/weather": {"temperature": 12.0},
            "/api/v1/map/creatures/summary": {},
            "/api/v1/ui/alerts": [],
            "/api/v1/colonists": pawns,
        }
    if strategic:
        raw_strategic = {
            "/api/v1/map/things": [],
            "/api/v1/resources/summary": {},
            "/api/v2/colonists/detailed": pawns,
            "/api/v1/research/progress": {"name": "Electricity"},
        }
    state = ColonyState(
        game_tick=tick,
        pawns=pawns,
        things=[] if strategic else None,
        weather={"temperature": 12.0} if fast else {},
        resources={"critical_resources": {"medicine_total": 10}},
        research={"progress": {"name": "Electricity"}},
        raw_fast=raw_fast,
        raw_strategic=raw_strategic,
    )
    state.derived = compute_derived(state)
    if derived:
        state.derived = state.derived.model_copy(update=derived)
    return state


def _ids(scheduler: MonitoringScheduler) -> list[str]:
    return [ob.obligation_id for ob, _ in scheduler.obligations]


def test_obligation_set_is_fixed_and_exclusions_documented() -> None:
    ids = [ob.obligation_id for ob, _ in OBLIGATIONS]
    assert ids == [
        "food.days",
        "medicine.stock",
        "temperature.outdoor",
        "hostiles.presence",
        "fire.alert",
        "population.downed",
        "population.living",
        "research.current",
        "commitments.open",
        "alerts.lethal_needs",
    ]
    assert len(set(ids)) == len(ids)
    assert "power.margin" in EXCLUDED_OBLIGATIONS
    for ob, _ in OBLIGATIONS:
        assert ob.source_query in SOURCE_ROUTES
        assert ob.max_staleness_ticks >= ob.cadence_game_ticks or ob.cadence_game_ticks == ob.max_staleness_ticks
    doc = obligation_document()
    assert len(doc["obligations"]) == len(OBLIGATIONS)
    assert {row["obligation_id"] for row in doc["excluded"]} == set(EXCLUDED_OBLIGATIONS)


def test_ledger_sources_dropped_when_commitments_off() -> None:
    assert "commitments.open" not in _ids(MonitoringScheduler(include_ledger_sources=False))
    assert "commitments.open" in _ids(MonitoringScheduler())


def test_fake_clock_schedules_every_obligation_once_per_slot() -> None:
    scheduler = MonitoringScheduler()
    evaluations: dict[str, list[int]] = {}
    start, end, step = 1000, 1000 + 3 * 60000, 700
    tick = start
    while tick <= end:
        if scheduler.due(tick):
            report = scheduler.run(_state(tick), strategic_tick=tick, commitments=[])
            for ev in report.evaluations:
                evaluations.setdefault(ev.obligation_id, []).append(ev.slot)
        tick += step
    for ob, _ in OBLIGATIONS:
        slots = evaluations[ob.obligation_id]
        assert slots == sorted(set(slots)), "each slot evaluated at most once"
        expected = list(range(start // ob.cadence_game_ticks, end // ob.cadence_game_ticks + 1))
        assert slots == expected, f"{ob.obligation_id} coverage {len(slots)}/{len(expected)}"


def test_due_is_false_until_next_slot() -> None:
    scheduler = MonitoringScheduler()
    scheduler.run(_state(5000), strategic_tick=5000, commitments=[])
    assert not scheduler.due(5000)
    assert not scheduler.due(7499)
    assert scheduler.due(7500)


def test_strategic_staleness_uses_last_strategic_tick() -> None:
    fresh = MonitoringScheduler().run(_state(20000), strategic_tick=19000, commitments=[])
    food = {ev.obligation_id: ev for ev in fresh.evaluations}["food.days"]
    assert food.status == "FRESH"
    assert food.staleness_ticks == 1000

    stale = MonitoringScheduler().run(_state(20000), strategic_tick=10000, commitments=[])
    food = {ev.obligation_id: ev for ev in stale.evaluations}["food.days"]
    assert food.status == "STALE"
    assert food.severity == Severity.HIGH
    assert food.signal == "STALE food.days age=4.0h"


def test_missing_sources_are_unavailable_with_stale_severity() -> None:
    scheduler = MonitoringScheduler()
    report = scheduler.run(_state(20000, fast=False, strategic=False), strategic_tick=None, commitments=[])
    by_id = {ev.obligation_id: ev for ev in report.evaluations}
    assert by_id["hostiles.presence"].status == "UNAVAILABLE"
    assert by_id["hostiles.presence"].severity == Severity.CRITICAL
    assert by_id["food.days"].status == "UNAVAILABLE"
    assert by_id["commitments.open"].status == "FRESH"
    assert "UNAVAILABLE hostiles.presence" in scheduler.critical_signals()
    assert "UNAVAILABLE fire.alert" in scheduler.critical_signals()


def test_fresh_critical_findings_surface_before_high() -> None:
    scheduler = MonitoringScheduler()
    state = _state(20000, food_days=1.5, hostile_presence=True, hostile_count=3, fire_emergency=True)
    scheduler.run(state, strategic_tick=20000, commitments=[])
    signals = scheduler.signals()
    assert signals[0].startswith("CRITICAL hostiles=3")
    assert signals[1] == "CRITICAL fire_alert"
    assert signals[2] == "HIGH food_days=1.5"
    assert len(signals) <= 6
    assert all(item.startswith(("CRITICAL", "HIGH", "STALE", "UNAVAILABLE")) for item in signals)


def test_quiet_colony_has_no_signals() -> None:
    scheduler = MonitoringScheduler()
    scheduler.run(_state(20000, food_days=10.0), strategic_tick=20000, commitments=[])
    assert scheduler.signals() == []
    assert scheduler.critical_signals() == []


def test_runtime_persists_evaluations_counters_and_surfacing(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "m.sqlite3", settings=Settings())
    runtime = MonitoringRuntime(ledger, "run-m", commitments_enabled=False)
    state = _state(20000, hostile_presence=True, hostile_count=2)
    report = runtime.on_tick(state, strategic_tick=20000, request_counts={"/api/v1/game/state": 5, "/api/v1/x": 2})
    assert report is not None
    assert runtime.on_tick(state, strategic_tick=20000, request_counts={}) is None
    rows = ledger.list_monitoring_evaluations("run-m")
    assert len(rows) == len(runtime.scheduler.obligations) == len(OBLIGATIONS) - 1
    counters = ledger.list_request_counters("run-m")
    assert counters[0]["total"] == 7
    assert counters[0]["by_route"] == {"/api/v1/game/state": 5, "/api/v1/x": 2}

    runtime.record_needle_surfacing(20000, runtime.signals())
    surfacing = ledger.list_monitoring_surfacing("run-m")
    assert surfacing[-1]["consumer"] == "needle"
    assert surfacing[-1]["available"] == surfacing[-1]["surfaced"]
    assert any(item.startswith("CRITICAL hostiles=2") for item in surfacing[-1]["surfaced"])
    assert runtime.errors == 0


def test_needle_surfacing_counts_truncated_signals_as_not_surfaced(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "m.sqlite3", settings=Settings())
    runtime = MonitoringRuntime(ledger, "run-t")
    runtime.scheduler.run(_state(20000, fast=False, strategic=False), strategic_tick=None, commitments=None)
    signals = runtime.signals() + ["CRITICAL " + "x" * MAX_SIGNAL_LINE_CHARS]
    runtime.record_needle_surfacing(20000, signals)
    row = ledger.list_monitoring_surfacing("run-t")[-1]
    rendered = " ".join(signal_lines(signals))
    assert set(row["surfaced"]) <= set(row["available"])
    assert all(item in rendered for item in row["surfaced"])


def test_council_factory_attaches_signals_and_records(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "m.sqlite3", settings=Settings())
    runtime = MonitoringRuntime(ledger, "run-c")
    runtime.scheduler.run(_state(20000, hostile_presence=True, hostile_count=1), strategic_tick=20000, commitments=[])

    standalone = runtime.council_factory(None, 20000)(["Food"])
    assert standalone is not None
    assert standalone.commitment_candidates is None
    assert standalone.allows_commitments is False
    assert standalone.monitoring_signals == runtime.signals()

    inner = CouncilCommitmentContext(commitment_candidates=[], active_commitments=[])
    wrapped = runtime.council_factory(lambda _g: inner, 20000)(["Food"])
    assert wrapped is not None
    assert wrapped.allows_commitments is True
    assert wrapped.monitoring_signals == runtime.signals()
    rows = [r for r in ledger.list_monitoring_surfacing("run-c") if r["consumer"] == "council"]
    assert len(rows) == 2
    assert all(r["available"] == r["surfaced"] for r in rows)


def test_council_factory_returns_none_when_quiet_and_no_inner(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "m.sqlite3", settings=Settings())
    runtime = MonitoringRuntime(ledger, "run-q")
    runtime.scheduler.run(_state(20000, food_days=10.0), strategic_tick=20000, commitments=[])
    assert runtime.council_factory(None, 20000)([]) is None


FORBIDDEN_IMPORTS = ("httpx", "rimplayer.transport", "rimplayer.executor", "rimplayer.observer", "rimplayer.actions")


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_monitoring_and_commitments_never_reach_rimapi() -> None:
    files = sorted((SRC / "monitoring").glob("*.py")) + sorted((SRC / "commitments").glob("*.py"))
    assert files
    for path in files:
        for name in _imports(path):
            assert not name.startswith(FORBIDDEN_IMPORTS), f"{path.name} imports {name}"
        text = path.read_text(encoding="utf-8")
        for token in ("AsyncClient", ".request(", "route_counts", "ActionExecutor", "reset_request_stats"):
            assert token not in text, f"{path.name} contains {token}"


def test_no_new_poller_or_rate_change() -> None:
    loop_text = (SRC / "loop.py").read_text(encoding="utf-8")
    observer_text = (SRC / "observer.py").read_text(encoding="utf-8")
    assert "monitoring" not in observer_text.lower()
    assert "create_task(self._monitoring" not in loop_text
    assert loop_text.count("self._monitoring.on_tick(") == 1
