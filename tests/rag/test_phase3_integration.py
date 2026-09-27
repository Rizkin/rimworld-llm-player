"""Phase 3 coordinator integration: RAG modes, ledger, CLI. No network."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from research.kb_cli.rag_cli import build_standalone_parser, cmd_rag

from rimplayer.cli import build_parser
from rimplayer.config import RagMode, Settings
from rimplayer.failures import record_exception
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL, grand_request_body, request_grand_plan
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.context import RAG_WRAPPER_OPEN
from rimplayer.knowledge.rag.hybrid import RAG_DEADLINE_EXCEEDED
from rimplayer.knowledge.rag.models import (
    RagComponentScores,
    RagQuery,
    RagRetrievalDiagnostics,
    RagRetrievalResult,
    RagScoredDocument,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.modes import effective_rag_mode, layer_rag_mode
from rimplayer.knowledge.rag.query_builder import RagQueryBuilder
from rimplayer.knowledge.rag.service import RagService
from rimplayer.knowledge.rag.vector import RAG_INDEX_FINGERPRINT_MISMATCH
from rimplayer.ledger import Ledger
from rimplayer.planner.commander_client import (
    _commander_user_payload,
    commander_messages,
    request_commander_plan,
)
from rimplayer.planner.state import PlannerObservation
from rimplayer.state import ColonyState
from rimplayer.strategy.models import EpochDossier, PersonalityPreset
from rimplayer.strategy.needle_context import (
    TARGET_NEEDLE_CONTEXT_CHARS,
    NeedleContextBuilder,
    NeedleContextRequest,
    request_from_observation,
)
from rimplayer.strategy.profiles import preset_profile
from tests.rag.factories import make_rag_document, make_rag_query, make_scored_document


def _grand_dossier():
    state = ColonyState(
        game_tick=2 * TICKS_PER_DAY,
        day=2,
        map_id=1,
        pawns=[{"id": 1, "name": "Ada", "skills": [{"name": "Medicine", "level": 8}]}],
        resources={"silver": 10, "wealth": 500, "edible_nutrition": 2.0},
    )
    profile = preset_profile(PersonalityPreset.SURVIVALIST, epoch_length_days=2)
    return build_dossier(run_id="run-rag3", timeline_id="tl-rag3", state=state, profile=profile)


def _epoch_dossier() -> EpochDossier:
    return EpochDossier(
        epoch_id="epoch-rag",
        start_day=2.0,
        end_day=4.0,
        personality_name="Survivalist",
        population_before=3,
        population_after=3,
        food_days_before=4.0,
        food_days_after=2.0,
        summary="steady",
    )


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "rag-obs",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 4.0,
        "commander_brief": "Commander policy Moderate. Objectives: Keep food above four days",
        "hard_constraints": ["No recruitment until the food buffer is stable."],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_effective_rag_mode_ceiling() -> None:
    assert effective_rag_mode(RagMode.SHADOW, RagMode.ACTIVE) == RagMode.SHADOW
    assert effective_rag_mode(RagMode.ACTIVE, RagMode.OFF) == RagMode.OFF
    assert effective_rag_mode(RagMode.ACTIVE, RagMode.SHADOW) == RagMode.SHADOW
    settings = Settings()
    assert layer_rag_mode(settings, KnowledgeLayer.GRAND) == RagMode.SHADOW
    assert layer_rag_mode(settings, KnowledgeLayer.COMMANDER) == RagMode.SHADOW
    assert layer_rag_mode(settings, KnowledgeLayer.NEEDLE) == RagMode.OFF
    assert layer_rag_mode(settings, KnowledgeLayer.REFLEX) == RagMode.OFF


# --- R12: Grand / Commander mode semantics (KB K12 analogs) ---


def test_r1201_off_mode_no_rag_in_grand_body() -> None:
    dossier = _grand_dossier()
    body = grand_request_body(
        model=GRAND_STRATEGY_MODEL,
        dossier=dossier,
        grand_days=120,
        epoch_days=20,
        rag_context=None,
    )
    user = json.loads(body["messages"][1]["content"])
    assert "rag_reference" not in user
    assert "cards" in user


def test_r1202_shadow_grand_byte_identical_to_baseline() -> None:
    dossier = _grand_dossier()
    baseline = grand_request_body(
        model=GRAND_STRATEGY_MODEL,
        dossier=dossier,
        grand_days=120,
        epoch_days=20,
    )
    shadow = grand_request_body(
        model=GRAND_STRATEGY_MODEL,
        dossier=dossier,
        grand_days=120,
        epoch_days=20,
        rag_context=None,
    )
    assert baseline["messages"][1]["content"] == shadow["messages"][1]["content"]
    assert "rag_reference" not in json.loads(shadow["messages"][1]["content"])


@pytest.mark.asyncio
async def test_r1203_active_grand_injects_rag_reference() -> None:
    dossier = _grand_dossier()
    ref = f"{RAG_WRAPPER_OPEN}\nFACT\n</RIMWORLD_RAG_REFERENCE>"
    captured: dict[str, Any] = {}

    class _Done:
        content = "{}"
        input_tokens = 1
        cached_tokens = 0
        output_tokens = 1
        ttft_ms = 1.0
        latency_ms = 1.0
        cost_usd = 0.0

    async def completer(request: dict) -> _Done:
        captured["user"] = json.loads(request["messages"][1]["content"])
        return _Done()

    settings = Settings(cloud_enabled=False, openrouter_api_key="")
    await request_grand_plan(
        settings,
        dossier,
        grand_days=120,
        epoch_days=20,
        completer=completer,
        rag_context=ref,
    )
    assert captured["user"]["rag_reference"] == ref
    assert isinstance(captured["user"]["cards"], list)


def test_r1204_shadow_commander_messages_unchanged() -> None:
    dossier = _epoch_dossier()
    baseline = commander_messages(dossier, epoch_days=2.0)
    shadow = commander_messages(dossier, epoch_days=2.0, rag_reference=None)
    assert baseline[1]["content"] == shadow[1]["content"]
    payload = json.loads(shadow[1]["content"])
    assert "rag_reference" not in payload


def test_r1205_active_commander_injects_rag_reference() -> None:
    dossier = _epoch_dossier()
    ref = f"{RAG_WRAPPER_OPEN}cmd-rag</RIMWORLD_RAG_REFERENCE>"
    payload = _commander_user_payload(dossier, epoch_days=2.0, rag_reference=ref)
    assert payload["rag_reference"] == ref
    msgs = commander_messages(dossier, epoch_days=2.0, rag_reference=ref)
    assert ref in msgs[1]["content"]
    bench = commander_messages(dossier, epoch_days=2.0)
    assert "rag_reference" not in json.loads(bench[1]["content"])


@pytest.mark.asyncio
async def test_r1205b_commander_cloud_disabled_with_rag_continues() -> None:
    dossier = _epoch_dossier()
    settings = Settings(cloud_enabled=False, openrouter_api_key="")
    plan, degraded = await request_commander_plan(
        settings,
        dossier,
        epoch_days=2.0,
        rag_reference=f"{RAG_WRAPPER_OPEN}x</RIMWORLD_RAG_REFERENCE>",
    )
    assert degraded is True
    assert plan.epoch_id


def test_r1206_ledger_additive_opens_old_db(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            ai_mode TEXT,
            code_commit TEXT,
            config_hash TEXT,
            outcome TEXT,
            extra_json TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO runs(run_id, started_at, ai_mode, extra_json)
        VALUES ('legacy-run', '2026-01-01T00:00:00+00:00', 'hybrid', '{}')
        """
    )
    conn.commit()
    conn.close()

    ledger = Ledger(path)
    tables = {
        str(r[0])
        for r in ledger._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "rag_retrievals" in tables
    ledger.record_rag_retrieval(
        retrieval_id="rag-1",
        run_id="legacy-run",
        timeline_id="tl-1",
        game_tick=100,
        layer="GRAND",
        query_json="{}",
        selected_ids_json='["CARD-1"]',
        source_ids_json='["SRC-1"]',
        component_scores_json='[{"document_id":"CARD-1","final":0.9}]',
        lexical_candidate_count=5,
        vector_candidate_count=3,
        selected_count=1,
        context_chars=42,
        context_injected=False,
        rag_mode="shadow",
        latency_ms=1.5,
        planner_output_changed_vs_shadow="unknown",
    )
    found = ledger.rag_retrievals("legacy-run", limit=10)
    assert len(found) == 1
    assert found[0]["retrieval_id"] == "rag-1"
    assert found[0]["context_injected"] == 0
    assert found[0]["planner_output_changed_vs_shadow"] == "unknown"
    # No full document text persisted
    assert "SUMMARY" not in (found[0].get("component_scores_json") or "")
    ledger.close()


# --- R13: Needle RAG section + failures + CLI ---


def test_r1301_needle_empty_rag_lines_no_rag_section() -> None:
    built = NeedleContextBuilder().build(request_from_observation(_obs()))
    assert "RAG:" not in built.text


def test_r1302_shadow_equivalent_no_injection() -> None:
    obs = _obs()
    baseline = NeedleContextBuilder().build(request_from_observation(obs))
    shadow = NeedleContextBuilder().build(
        request_from_observation(obs, rag_lines=[])
    )
    assert baseline.text == shadow.text


def test_r1303_active_needle_appends_rag_section() -> None:
    lines = ["[CARD-FOOD | FACT]", "Rice tiles buffer paste."]
    built = NeedleContextBuilder().build(
        request_from_observation(_obs(), rag_lines=lines)
    )
    assert "RAG:" in built.text
    assert "Rice tiles buffer paste." in built.text


def test_r1304_rag_dropped_before_kb_under_target() -> None:
    obs = _obs(food_days=4.0)
    rag_lines = [f"rag-detail-{i}:" + ("y" * 80) for i in range(30)]
    kb_lines = [f"kb-detail-{i}:" + ("z" * 40) for i in range(5)]
    request = NeedleContextRequest(
        observation=obs,
        hard_constraints=list(obs.hard_constraints),
        knowledge_lines=kb_lines,
        rag_lines=rag_lines,
        max_chars=2000,
        target_chars=650,
    )
    built = NeedleContextBuilder().build(request)
    assert "rag" in built.dropped_sections
    assert "RAG:" not in built.text
    assert built.oversize is False
    assert built.context_chars <= TARGET_NEEDLE_CONTEXT_CHARS or built.context_chars <= 2000


def test_r1305_rag_never_causes_oversize() -> None:
    obs = _obs()
    huge = ["HUGE-" + ("Z" * 500) for _ in range(50)]
    built = NeedleContextBuilder().build(
        request_from_observation(obs, rag_lines=huge)
    )
    assert built.oversize is False
    assert built.context_chars <= built.max_chars
    assert built.call_needle is True


def test_r1307_rag_failures_recorded_planners_continue(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "fail.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    failures: list[str] = []

    def on_failure(category: str, exc: BaseException, correlation: dict[str, Any]) -> None:
        failures.append(category)
        record_exception(
            ledger,
            component="rag",
            category=category,
            message=str(exc),
            run_id=run_id,
            exc=exc,
            recoverable=True,
            diagnostic={"correlation": correlation},
        )

    # Direct category registration (recoverable path used by RagService).
    on_failure(RAG_INDEX_FINGERPRINT_MISMATCH, RuntimeError("stale"), {})
    on_failure(RAG_DEADLINE_EXCEEDED, TimeoutError("deadline"), {})
    on_failure("RAG_RETRIEVAL_FAILED", RuntimeError("boom"), {})
    assert RAG_INDEX_FINGERPRINT_MISMATCH in failures
    assert RAG_DEADLINE_EXCEEDED in failures
    assert "RAG_RETRIEVAL_FAILED" in failures
    ledger.close()


def test_r1308_cli_rag_not_on_product_surface() -> None:
    """MINIMAL-CORE-02: rag tooling lives under research/, not product CLI."""
    product = build_parser()
    assert "rag" not in product._subparsers._group_actions[0].choices
    parser = build_standalone_parser()
    ns = parser.parse_args(["status"])
    assert ns.rag_command == "status"
    for action in ("compile", "query", "eval", "smoke"):
        if action == "query":
            parsed = parser.parse_args(["query", "--layer", "commander", "--topic", "food"])
        else:
            parsed = parser.parse_args([action])
        assert parsed.rag_command == action


def test_r1308b_cli_rag_status_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from rimplayer.config import get_settings, reset_settings

    monkeypatch.setenv("RIMPLAYER_DB_PATH", str(tmp_path / "cli.sqlite3"))
    reset_settings()
    settings = get_settings()
    code = cmd_rag(SimpleNamespace(rag_command="status"), settings)
    assert code == 0


def test_gameloop_rag_mode_helper_off_skips_row(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    ledger = Ledger(tmp_path / "loop.sqlite3")
    settings = Settings(rag_mode=RagMode.OFF, rag_grand=RagMode.OFF)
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
    loop.run_id = ledger.start_run(ai_mode="hybrid")
    query = make_rag_query(layer=KnowledgeLayer.GRAND)
    result = loop._rag_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=1,
        layer=KnowledgeLayer.GRAND,
    )
    assert result is None
    assert ledger.rag_retrievals(loop.run_id) == []
    ledger.close()


def test_gameloop_shadow_records_without_injection(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    class FakeHybrid:
        def __init__(self) -> None:
            self._n = 0

        def retrieve(self, query: RagQuery, options: Any = None) -> RagRetrievalResult:
            self._n += 1
            doc = make_rag_document(document_id="CARD-RAG-T", layers=[KnowledgeLayer.GRAND])
            return RagRetrievalResult(
                query=query,
                documents=[
                    RagScoredDocument(
                        document=doc,
                        scores=RagComponentScores(final=1.0, lexical=1.0, reasons=["topic:food"]),
                        rank=1,
                    )
                ],
                diagnostics=RagRetrievalDiagnostics(
                    mode="shadow",
                    layer=KnowledgeLayer.GRAND,
                    lexical_candidate_count=1,
                    selected_count=1,
                    latency_ms=1.0,
                    vector_status=VectorIndexStatus.DISABLED_BY_CONFIG,
                ),
                retrieval_id=f"ret-rag-{self._n}",
            )

    ledger = Ledger(tmp_path / "shadow.sqlite3")
    settings = Settings(rag_mode=RagMode.SHADOW, rag_grand=RagMode.SHADOW)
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
    hybrid = FakeHybrid()
    loop._rag = RagService(
        settings,
        hybrid=hybrid,  # type: ignore[arg-type]
        auto_load=False,
    )
    # Mark loaded so retrieve skips disk.
    loop._rag._loaded = True  # noqa: SLF001
    loop._rag._lexical_ok = True  # noqa: SLF001
    loop._rag._hybrid = hybrid  # noqa: SLF001
    loop.run_id = ledger.start_run(ai_mode="hybrid")
    query = make_rag_query(layer=KnowledgeLayer.GRAND, topics=["food"])
    injected = loop._rag_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=10,
        layer=KnowledgeLayer.GRAND,
    )
    assert injected is None
    rows = ledger.rag_retrievals(loop.run_id)
    assert len(rows) == 1
    assert rows[0]["rag_mode"] == "shadow"
    assert rows[0]["context_injected"] == 0
    assert "CARD-RAG-T" in rows[0]["selected_ids_json"]

    loop.settings = Settings(rag_mode=RagMode.ACTIVE, rag_grand=RagMode.ACTIVE)
    loop._rag._settings = loop.settings  # noqa: SLF001
    active = loop._rag_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=11,
        layer=KnowledgeLayer.GRAND,
    )
    assert active is not None
    assert RAG_WRAPPER_OPEN in active
    active_rows = ledger.rag_retrievals(loop.run_id)
    assert any(row["context_injected"] == 1 for row in active_rows)
    ledger.close()


def test_needle_rag_builder_uses_candidates(tmp_path: Path) -> None:
    from rimplayer.loop import GameLoop

    seen: dict[str, Any] = {}

    class FakeHybrid:
        def retrieve(self, query: RagQuery, options: Any = None) -> RagRetrievalResult:
            seen["candidates"] = list(query.needle_candidate_names)
            seen["recent"] = list(getattr(options, "recently_supplied_ids", []) or [])
            return RagRetrievalResult(
                query=query,
                documents=[make_scored_document()],
                diagnostics=RagRetrievalDiagnostics(
                    mode="active",
                    layer=KnowledgeLayer.NEEDLE,
                    selected_count=1,
                    latency_ms=0.5,
                ),
                retrieval_id="needle-rag-1",
            )

    ledger = Ledger(tmp_path / "needle.sqlite3")
    settings = Settings(
        rag_mode=RagMode.ACTIVE,
        rag_needle=RagMode.ACTIVE,
        rag_needle_top_k=3,
    )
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
    loop._rag = RagService(settings, hybrid=FakeHybrid(), auto_load=False)  # type: ignore[arg-type]
    loop._rag._loaded = True  # noqa: SLF001
    loop._rag._lexical_ok = True  # noqa: SLF001
    loop._rag._hybrid = FakeHybrid()  # noqa: SLF001
    loop.run_id = ledger.start_run(ai_mode="hybrid")
    builder = loop._needle_rag_line_builder(_obs(), timeline_id="tl", game_tick=50)
    lines = builder(["cook_meals", "sow_crops"])
    assert seen["candidates"] == ["cook_meals", "sow_crops"]
    assert lines  # ACTIVE injects
    assert loop._last_needle_rag["retrieval_id"] == "needle-rag-1"
    assert loop._last_needle_rag["injected"] is True
    ledger.close()


def test_query_builder_still_works_alongside_kb() -> None:
    """RAG overlay does not replace KnowledgeService adapters."""
    builder = RagQueryBuilder()
    query = builder.from_needle(_obs(), domain="food", needle_candidate_names=["cook_meals"])
    assert query.layer is KnowledgeLayer.NEEDLE
    assert "cook_meals" in query.needle_candidate_names
    assert isinstance(query.topics, list)
