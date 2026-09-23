"""PRE50 Track H offline contracts (H001–H033). Live smoke deferred to Gate 3."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from rimplayer.blocking_dialog.manager import BlockingDialogManager, dialog_speed_resume_allowed
from rimplayer.config import AiMode, RagMode, Settings
from rimplayer.grand_strategy.cadence import advance_due_tick
from rimplayer.intents import ActionIntent
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag import (
    RagComponentScores,
    RagRetrievalDiagnostics,
    RagRetrievalResult,
    RagScoredDocument,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.modes import layer_rag_mode
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult
from rimplayer.qualification.hierarchy import (
    GRAND_DAYS,
    MAX_DAYS,
    NEEDLE_HOURS,
    STRATEGIST_DAYS,
    _evaluate,
    is_disqualified_pass_evidence,
    smoke_rag_settings,
)
from rimplayer.state import ColonyState
from tests.rag.factories import make_rag_document, make_rag_query


def _pass_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ai_mode": "hybrid",
        "grand": {
            "pause_calls": 2,
            "resume_calls": 2,
            "grand_scheduled": 2,
            "needle_briefs": 2,
            "status_label": "ACTIVE",
            "missed_boundary_count": 1,
        },
        "epoch": {
            "epochs_started": 3,
            "epochs_completed": 3,
            "real_needle_calls": 2,
            "heuristic_fallback_calls": 0,
            "needle_runtime": "REAL_LOCAL_AI_16L",
            "resume_failures": 0,
            "pause_failures": 0,
            "commander_status": "OK",
            "missed_boundary_count": 1,
        },
        "needle": {"event_calls": 2},
        "dialogs": {},
        "grand_real": 1,
        "commander_real": 1,
        "start_tick": 7_196,
        "end_tick": 190_000,
        "planner_decisions": 3,
        "run_id": "fresh-hierarchy-smoke-001",
        "rag_grand_rows": 1,
        "rag_commander_rows": 1,
        "rag_needle_injected": 0,
    }
    base.update(overrides)
    return base


def test_h001_cab98cb4_is_not_pass_evidence() -> None:
    assert is_disqualified_pass_evidence("cab98cb4-f00a-4de1-9927-3a23ce270643") is True
    assert is_disqualified_pass_evidence("fresh-run") is False
    ok, reasons, _metrics = _evaluate(**_pass_kwargs(run_id="cab98cb4-f00a-4de1-9927-3a23ce270643"))
    assert ok is False
    assert "HISTORICAL_FAIL_RUN_NOT_PASS_EVIDENCE" in reasons


def test_h005_h006_smoke_cadence_is_compressed() -> None:
    assert GRAND_DAYS == 2
    assert STRATEGIST_DAYS == 1.0
    assert NEEDLE_HOURS == 6.0
    assert MAX_DAYS == 3
    settings = Settings(ai_mode=AiMode.NONE, **smoke_rag_settings())
    assert settings.ai_mode == AiMode.NONE  # smoke_rag only; hybrid forced by phase
    assert settings.rag_grand is RagMode.SHADOW
    assert settings.rag_commander is RagMode.SHADOW
    assert settings.rag_needle is RagMode.OFF
    assert settings.rag_vector_enabled is False


def test_h011_planner_decisions_required() -> None:
    ok, reasons, _ = _evaluate(**_pass_kwargs(planner_decisions=0))
    assert ok is False
    assert "PLANNER_DECISIONS_REQUIRED" in reasons


def test_h012_h013_skipped_boundary_catchup_still_one_review() -> None:
    next_due, missed = advance_due_tick(127_196, 128_848, 120_000)
    assert missed == 1
    assert next_due == 247_196
    multi_due, multi_missed = advance_due_tick(100_000, 1_000_000, 120_000)
    assert multi_missed == 8
    assert multi_due == 1_060_000


def test_h016_orphan_pause_rejected() -> None:
    ok, reasons, metrics = _evaluate(
        **_pass_kwargs(grand={"pause_calls": 2, "resume_calls": 1, "grand_scheduled": 2, "needle_briefs": 2})
    )
    assert ok is False
    assert "ORPHAN_PAUSE_OWNER" in reasons
    assert metrics["orphan_pause"] is True


def test_h019_h023_rag_shadow_rows_and_needle_off() -> None:
    settings = Settings(**smoke_rag_settings())
    assert layer_rag_mode(settings, KnowledgeLayer.GRAND) is RagMode.SHADOW
    assert layer_rag_mode(settings, KnowledgeLayer.COMMANDER) is RagMode.SHADOW
    assert layer_rag_mode(settings, KnowledgeLayer.NEEDLE) is RagMode.OFF

    ok, reasons, _ = _evaluate(**_pass_kwargs(rag_grand_rows=0))
    assert "RAG_GRAND_SHADOW_ROW_REQUIRED" in reasons
    assert ok is False

    ok2, reasons2, _ = _evaluate(**_pass_kwargs(rag_commander_rows=0))
    assert "RAG_COMMANDER_SHADOW_ROW_REQUIRED" in reasons2
    assert ok2 is False

    ok3, reasons3, _ = _evaluate(**_pass_kwargs(rag_needle_injected=1))
    assert "RAG_NEEDLE_MUST_STAY_OFF" in reasons3
    assert ok3 is False


def test_h019_h021_commander_shadow_records_without_injection(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    class FakeHybrid:
        def retrieve(self, query: object, options: object = None) -> RagRetrievalResult:
            del options
            doc = make_rag_document(document_id="CARD-RAG-CMD", layers=[KnowledgeLayer.COMMANDER])
            return RagRetrievalResult(
                query=query,  # type: ignore[arg-type]
                documents=[
                    RagScoredDocument(
                        document=doc,
                        scores=RagComponentScores(final=1.0, lexical=1.0, reasons=["topic:food"]),
                        rank=1,
                    )
                ],
                diagnostics=RagRetrievalDiagnostics(
                    mode="shadow",
                    layer=KnowledgeLayer.COMMANDER,
                    lexical_candidate_count=1,
                    selected_count=1,
                    latency_ms=1.0,
                    vector_status=VectorIndexStatus.DISABLED_BY_CONFIG,
                ),
                retrieval_id="ret-cmd-1",
            )

    ledger = Ledger(tmp_path / "cmd_shadow.sqlite3")
    settings = Settings(**smoke_rag_settings())
    loop = GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=ledger,
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=settings,
    )
    from rimplayer.knowledge.rag.service import RagService

    hybrid = FakeHybrid()
    loop._rag = RagService(settings, hybrid=hybrid, auto_load=False)  # type: ignore[arg-type]
    loop._rag._loaded = True  # noqa: SLF001
    loop._rag._lexical_ok = True  # noqa: SLF001
    loop._rag._hybrid = hybrid  # noqa: SLF001
    loop.run_id = ledger.start_run(ai_mode="hybrid")
    query = make_rag_query(layer=KnowledgeLayer.COMMANDER, topics=["food"])
    injected = loop._rag_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=10,
        layer=KnowledgeLayer.COMMANDER,
    )
    assert injected is None
    rows = ledger.rag_retrievals(loop.run_id)
    assert len(rows) == 1
    assert rows[0]["rag_mode"] == "shadow"
    assert rows[0]["layer"] == "COMMANDER"
    assert rows[0]["context_injected"] == 0
    ledger.close()


def test_h029_dialog_must_not_resume_grand_or_commander_pause() -> None:
    assert (
        dialog_speed_resume_allowed(
            held_pause=True,
            blocks_planning=False,
            still_blocking=False,
            other_pause_owner=True,
        )
        is False
    )
    assert (
        dialog_speed_resume_allowed(
            held_pause=True,
            blocks_planning=False,
            still_blocking=False,
            other_pause_owner=False,
        )
        is True
    )
    assert (
        dialog_speed_resume_allowed(
            held_pause=True,
            blocks_planning=True,
            still_blocking=False,
            other_pause_owner=False,
        )
        is False
    )


class _DialogWorld:
    def __init__(self, windows: list[dict[str, object]]) -> None:
        self.windows = windows

    def state(self, tick: int = 100) -> ColonyState:
        return ColonyState(windows=list(self.windows), game_tick=tick, day=2, map_id=0)


class _DialogExecutor:
    last_api_error: str | None = None

    def __init__(self, world: _DialogWorld) -> None:
        self.world = world
        self.intents: list[ActionIntent] = []

    async def execute(self, item: ActionIntent) -> ActionResult:
        self.intents.append(item)
        if item.semantic == "close_window":
            types = item.args["body"]["window_types"]
            self.world.windows = [
                row for row in self.world.windows if row.get("window_type") not in types
            ]
        return ActionResult.SUCCESS


@pytest.mark.asyncio
async def test_h027_h031_safe_info_resolves_and_persists(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "safe_info.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id)
    manager = BlockingDialogManager(ledger, run_id=run_id, timeline_id=timeline)
    world = _DialogWorld(
        [
            {
                "window_type": "Dialog_MessageBox",
                "force_pause": True,
                "title": "Letter",
                "text": "A trade caravan has left the map.",
                "buttons": ["OK"],
            }
        ]
    )
    executor = _DialogExecutor(world)
    cycle = await manager.handle(world.state(), executor, refresh=world.state)
    assert cycle.resolved == 1
    assert world.windows == []
    events = ledger.list_dialog_events(run_id)
    assert events
    assert events[0]["category"] == "INFO"
    assert ledger.list_dialog_attempts(run_id)
    assert ledger.list_dialog_resolutions(run_id)
    ledger.close()


@pytest.mark.asyncio
async def test_h028_unknown_dialog_fail_safe_no_click(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "unsafe.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    manager = BlockingDialogManager(ledger, run_id=run_id, timeline_id="tl")
    world = _DialogWorld(
        [
            {
                "window_type": "Dialog_MessageBox",
                "force_pause": True,
                "title": "Confirm",
                "text": "Destroy the colony?",
                "buttons": ["Yes", "No"],
            }
        ]
    )
    executor = _DialogExecutor(world)
    cycle = await manager.handle(world.state(), executor, refresh=world.state)
    assert executor.intents == []
    assert cycle.status == "ESCALATED"
    assert world.windows
    ledger.close()


def test_h033_evaluate_green_path_offline() -> None:
    ok, reasons, metrics = _evaluate(**_pass_kwargs())
    assert reasons == []
    assert ok is True
    assert metrics["planner_decisions"] == 3
    assert metrics["rag_grand_rows"] == 1
    assert metrics["shared_boundaries_completed"] == 1
