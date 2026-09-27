"""Phase 2 coordinator integration: ledger, CLI, mode semantics K12/K13. No network."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from research.kb_cli.knowledge_cli import build_standalone_parser, cmd_kb

from rimplayer.cli import build_parser
from rimplayer.config import KbMode, Settings
from rimplayer.failures import record_exception
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL, grand_request_body, request_grand_plan
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeCard,
    KnowledgeClass,
    KnowledgeHit,
    KnowledgeLayer,
    KnowledgeQueryContext,
    LoaderDiagnostics,
    SourceReference,
)
from rimplayer.knowledge.service import KnowledgeService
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


def _grand_dossier():
    state = ColonyState(
        game_tick=2 * TICKS_PER_DAY,
        day=2,
        map_id=1,
        pawns=[{"id": 1, "name": "Ada", "skills": [{"name": "Medicine", "level": 8}]}],
        resources={"silver": 10, "wealth": 500, "edible_nutrition": 2.0},
    )
    profile = preset_profile(PersonalityPreset.SURVIVALIST, epoch_length_days=2)
    return build_dossier(run_id="run-kb2", timeline_id="tl-kb2", state=state, profile=profile)


def _epoch_dossier() -> EpochDossier:
    return EpochDossier(
        epoch_id="epoch-kb",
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
        "planner_request_id": "kb-obs",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 4.0,
        "commander_brief": "Commander policy Moderate. Objectives: Keep food above four days",
        "hard_constraints": ["No recruitment until the food buffer is stable."],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


# --- K12: Grand / Commander / ledger mode semantics ---


def test_k1201_off_mode_no_knowledge_in_grand_body() -> None:
    """K1201: OFF → prompts omit knowledge_reference (no injection)."""
    dossier = _grand_dossier()
    body = grand_request_body(
        model=GRAND_STRATEGY_MODEL,
        dossier=dossier,
        grand_days=120,
        epoch_days=20,
        knowledge_context=None,
    )
    user = json.loads(body["messages"][1]["content"])
    assert "knowledge_reference" not in user
    assert "cards" in user


def test_k1202_shadow_grand_byte_identical_to_baseline() -> None:
    """K1202: SHADOW passes None → user JSON byte-identical to today."""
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
        knowledge_context=None,
    )
    assert baseline["messages"][1]["content"] == shadow["messages"][1]["content"]
    assert "knowledge_reference" not in json.loads(shadow["messages"][1]["content"])


@pytest.mark.asyncio
async def test_k1203_active_grand_injects_via_completer() -> None:
    """K1203: ACTIVE → knowledge_reference injected; YAML cards field untouched."""
    dossier = _grand_dossier()
    ref = "<RIMWORLD_KNOWLEDGE_REFERENCE>\nFACTS\n[CARD-1]\n</RIMWORLD_KNOWLEDGE_REFERENCE>"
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
        knowledge_context=ref,
    )
    assert captured["user"]["knowledge_reference"] == ref
    assert isinstance(captured["user"]["cards"], list)
    assert captured["user"]["cards"]  # YAML strategy cards still present


def test_k1204_shadow_commander_messages_unchanged() -> None:
    """K1204: Commander without knowledge_reference matches latency-benchmark call shape."""
    dossier = _epoch_dossier()
    baseline = commander_messages(dossier, epoch_days=2.0)
    shadow = commander_messages(dossier, epoch_days=2.0, knowledge_reference=None)
    assert baseline[1]["content"] == shadow[1]["content"]
    payload = json.loads(shadow[1]["content"])
    assert "knowledge_reference" not in payload


def test_k1205_active_commander_injects_knowledge_reference() -> None:
    """K1205: ACTIVE Commander user payload gains knowledge_reference."""
    dossier = _epoch_dossier()
    ref = "<RIMWORLD_KNOWLEDGE_REFERENCE>cmd-ref</RIMWORLD_KNOWLEDGE_REFERENCE>"
    payload = _commander_user_payload(dossier, epoch_days=2.0, knowledge_reference=ref)
    assert payload["knowledge_reference"] == ref
    msgs = commander_messages(dossier, epoch_days=2.0, knowledge_reference=ref)
    assert ref in msgs[1]["content"]
    # Latency benchmark path omits the arg → still valid
    bench = commander_messages(dossier, epoch_days=2.0)
    assert "knowledge_reference" not in json.loads(bench[1]["content"])


@pytest.mark.asyncio
async def test_k1205b_commander_cloud_disabled_fallback_continues() -> None:
    """Commander cloud_enabled=False still returns degraded plan (no network)."""
    dossier = _epoch_dossier()
    settings = Settings(cloud_enabled=False, openrouter_api_key="")
    plan, degraded = await request_commander_plan(
        settings,
        dossier,
        epoch_days=2.0,
        knowledge_reference="<RIMWORLD_KNOWLEDGE_REFERENCE>x</RIMWORLD_KNOWLEDGE_REFERENCE>",
    )
    assert degraded is True
    assert plan.epoch_id


def test_k1206_ledger_additive_opens_old_db(tmp_path: Path) -> None:
    """K1206: Existing DB without knowledge_retrievals still opens; table is created."""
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
    rows = ledger._conn.execute("SELECT run_id FROM runs").fetchall()
    assert rows[0]["run_id"] == "legacy-run"
    tables = {
        str(r[0])
        for r in ledger._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "knowledge_retrievals" in tables
    ledger.record_knowledge_retrieval(
        retrieval_id="ret-1",
        run_id="legacy-run",
        timeline_id="tl-1",
        game_tick=100,
        layer="GRAND",
        query_json="{}",
        card_ids_json='["CARD-1"]',
        source_ids_json='["SRC-1"]',
        fact_count=1,
        strategy_count=0,
        playbook_count=0,
        context_chars=42,
        corpus_fingerprint="fp",
        kb_mode="shadow",
        latency_ms=1.5,
    )
    found = ledger.knowledge_retrievals("legacy-run", limit=10)
    assert len(found) == 1
    assert found[0]["retrieval_id"] == "ret-1"
    assert found[0]["layer"] == "GRAND"
    assert found[0]["context_chars"] == 42
    ledger.close()


# --- K13: Needle KB section + failures + CLI ---


def test_k1301_needle_empty_knowledge_lines_no_kb_section() -> None:
    """K1301: OFF / no lines → no KB section in built context."""
    built = NeedleContextBuilder().build(request_from_observation(_obs()))
    assert "KB:" not in built.text
    assert "kb" not in built.dropped_sections or "KB:" not in built.text


def test_k1302_shadow_equivalent_no_injection() -> None:
    """K1302: SHADOW leaves knowledge_lines empty → prompt unchanged vs baseline."""
    obs = _obs()
    baseline = NeedleContextBuilder().build(request_from_observation(obs))
    shadow = NeedleContextBuilder().build(
        request_from_observation(obs, knowledge_lines=[])
    )
    assert baseline.text == shadow.text


def test_k1303_active_needle_appends_kb_section() -> None:
    """K1303: ACTIVE knowledge_lines → KB: section present."""
    lines = ["[CARD-FOOD | FACT | conf=0.90]", "Rice tiles buffer paste."]
    built = NeedleContextBuilder().build(
        request_from_observation(_obs(), knowledge_lines=lines)
    )
    assert "KB:" in built.text
    assert "Rice tiles buffer paste." in built.text


def test_k1304_kb_dropped_preferentially_under_target() -> None:
    """K1304: KB fills last, so it is sacrificed before earlier optionals under TARGET."""
    obs = _obs(food_days=4.0)
    # Sizeable KB payload; modest target leaves room for metrics but not KB.
    kb_lines = [f"kb-detail-{i}:" + ("y" * 80) for i in range(30)]
    request = NeedleContextRequest(
        observation=obs,
        hard_constraints=list(obs.hard_constraints),
        knowledge_lines=kb_lines,
        max_chars=2000,
        target_chars=650,
    )
    built = NeedleContextBuilder().build(request)
    assert "kb" in built.dropped_sections
    assert "KB:" not in built.text
    # metrics is lower priority number → preferred keep when budget is tight
    assert "metrics" not in built.dropped_sections or "STATE" in built.text
    assert built.oversize is False
    assert built.context_chars <= TARGET_NEEDLE_CONTEXT_CHARS or built.context_chars <= 2000

def test_k1305_kb_never_causes_oversize() -> None:
    """K1305: Huge KB lines must not flip oversize when mandatory fits."""
    obs = _obs()
    huge = ["HUGE-" + ("Z" * 500) for _ in range(50)]
    built = NeedleContextBuilder().build(
        request_from_observation(obs, knowledge_lines=huge)
    )
    assert built.oversize is False
    assert built.context_chars <= built.max_chars
    assert built.call_needle is True


def test_k1306_kb_section_respects_caller_budget() -> None:
    """K1306: Caller clips to kb_needle_context_chars before attach."""
    budget = 350
    text = "A" * 500
    clipped = text[:budget]
    lines = [line for line in clipped.splitlines() if line.strip()] or [clipped]
    built = NeedleContextBuilder().build(
        request_from_observation(_obs(), knowledge_lines=lines)
    )
    kb_span = built.text[built.text.index("KB:") :] if "KB:" in built.text else ""
    assert len(kb_span) <= budget + 10  # header overhead


def test_k1307_knowledge_failures_recorded_planners_continue(tmp_path: Path) -> None:
    """K1307: retrieve/build failures record KB_* categories; empty result continues."""
    ledger = Ledger(tmp_path / "fail.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    failures: list[str] = []

    class BoomRetriever:
        def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
            raise RuntimeError("boom-retrieve")

    class BoomBuilder:
        def build(self, bundle: KnowledgeBundle, layer: KnowledgeLayer, max_chars: int) -> Any:
            raise RuntimeError("boom-build")

    class OkLoader:
        def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
            return (
                [KnowledgeCard(id="CARD-1", title="Mechanic: food")],
                [SourceReference(source_id="SRC-1")],
                LoaderDiagnostics(loaded_count=1, fingerprint="fp"),
            )

    def on_failure(category: str, exc: BaseException, correlation: dict[str, Any]) -> None:
        failures.append(category)
        record_exception(
            ledger,
            component="knowledge",
            category=category,
            message=str(exc),
            run_id=run_id,
            exc=exc,
            recoverable=True,
            diagnostic={"correlation": correlation},
        )

    svc = KnowledgeService(
        Settings(kb_mode=KbMode.SHADOW),
        loader=OkLoader(),
        retriever=BoomRetriever(),
        context_builder=BoomBuilder(),
        on_failure=on_failure,
    )
    svc.reload()
    ctx = KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, topics=["food"])
    bundle = svc.retrieve(ctx)
    assert bundle.facts == []
    assert "KB_RETRIEVAL_FAILED" in failures

    ok_bundle = KnowledgeBundle(
        facts=[
            KnowledgeHit(
                card_id="CARD-1",
                score=1.0,
                knowledge_class=KnowledgeClass.FACT,
            )
        ],
        query=ctx,
        retrieval_id="r1",
    )
    text = svc.build_context(ok_bundle, max_chars=400)
    assert text == ""
    assert "KB_CONTEXT_BUILD_FAILED" in failures
    ledger.close()


def test_k1308_cli_kb_not_on_product_surface() -> None:
    """MINIMAL-CORE-02: kb tooling lives under research/, not product CLI."""
    product = build_parser()
    assert "kb" not in product._subparsers._group_actions[0].choices
    parser = build_standalone_parser()
    ns = parser.parse_args(["status"])
    assert ns.kb_command == "status"
    for action in ("validate", "compile", "query", "smoke"):
        if action == "query":
            parsed = parser.parse_args(["query", "--layer", "commander"])
        else:
            parsed = parser.parse_args([action])
        assert parsed.kb_command == action


def test_k1308b_cli_kb_status_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """cmd_kb is reachable from research standalone CLI without network."""
    from types import SimpleNamespace

    from rimplayer.config import get_settings, reset_settings

    monkeypatch.setenv("RIMPLAYER_DB_PATH", str(tmp_path / "cli.sqlite3"))
    reset_settings()
    settings = get_settings()
    # status may fail to load real corpus; exit code still 0 by design
    code = cmd_kb(SimpleNamespace(kb_command="status"), settings)
    assert code == 0


def test_gameloop_knowledge_mode_helper_off_skips_row(tmp_path: Path) -> None:
    """GameLoop OFF mode: _knowledge_reference returns None and writes no row."""
    from rimplayer.loop import GameLoop

    ledger = Ledger(tmp_path / "loop.sqlite3")
    settings = Settings(kb_mode=KbMode.OFF)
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
    query = KnowledgeQueryContext(layer=KnowledgeLayer.GRAND, topics=["food"])
    result = loop._knowledge_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=1,
        enabled=True,
    )
    assert result is None
    assert ledger.knowledge_retrievals(loop.run_id) == []
    ledger.close()


def test_gameloop_shadow_records_without_injection(tmp_path: Path) -> None:
    """GameLoop SHADOW: records a retrieval row but returns None for prompt injection."""
    from rimplayer.loop import GameLoop

    class FakeRetriever:
        def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
            return KnowledgeBundle(
                facts=[
                    KnowledgeHit(
                        card_id="CARD-T",
                        score=3.0,
                        source_ids=["SRC-T"],
                        knowledge_class=KnowledgeClass.FACT,
                    )
                ],
                query=context,
                retrieval_id="ret-shadow",
                corpus_fingerprint="fp-s",
            )

    class FakeBuilder:
        def build(self, bundle: KnowledgeBundle, layer: KnowledgeLayer, max_chars: int) -> Any:
            return type("Ctx", (), {"text": "<RIMWORLD_KNOWLEDGE_REFERENCE>x</RIMWORLD_KNOWLEDGE_REFERENCE>"})()

    class FakeLoader:
        def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
            return (
                [KnowledgeCard(id="CARD-T", title="Mechanic: food", summary="food fact")],
                [SourceReference(source_id="SRC-T")],
                LoaderDiagnostics(loaded_count=1, fingerprint="fp-s"),
            )

    ledger = Ledger(tmp_path / "shadow.sqlite3")
    settings = Settings(kb_mode=KbMode.SHADOW)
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
    loop._knowledge = KnowledgeService(
        settings,
        loader=FakeLoader(),
        retriever=FakeRetriever(),
        context_builder=FakeBuilder(),
    )
    loop.run_id = ledger.start_run(ai_mode="hybrid")
    query = KnowledgeQueryContext(layer=KnowledgeLayer.GRAND, topics=["food"])
    injected = loop._knowledge_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=10,
        enabled=True,
    )
    assert injected is None
    rows = ledger.knowledge_retrievals(loop.run_id)
    assert len(rows) == 1
    assert rows[0]["kb_mode"] == "shadow"
    assert rows[0]["layer"] == "GRAND"

    loop.settings = Settings(kb_mode=KbMode.ACTIVE)
    loop._knowledge = KnowledgeService(
        Settings(kb_mode=KbMode.ACTIVE),
        loader=FakeLoader(),
        retriever=FakeRetriever(),
        context_builder=FakeBuilder(),
    )
    active = loop._knowledge_reference(
        query=query,
        max_chars=1000,
        timeline_id="tl",
        game_tick=11,
        enabled=True,
    )
    assert active is not None
    assert "RIMWORLD_KNOWLEDGE_REFERENCE" in active
    ledger.close()
