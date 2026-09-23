"""Agent C tests: sanitizer + hard-budget context builder."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

from rimplayer.knowledge.context import (
    REFERENCE_PREFACE,
    WRAPPER_CLOSE,
    WRAPPER_OPEN,
    KnowledgeContextBuilder,
)
from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeCard,
    KnowledgeClass,
    KnowledgeEvidenceType,
    KnowledgeHit,
    KnowledgeLayer,
    KnowledgeQueryContext,
)
from rimplayer.knowledge.security import (
    ACTION_WARNING_MAX_CHARS,
    SUMMARY_MAX_CHARS,
    KnowledgeTextSanitizer,
)

FIXTURE_CARDS = (
    Path(__file__).resolve().parent / "fixtures" / "mini_kb" / "retrieval" / "retrieval_cards.jsonl"
)


def _card_from_fixture(card_id: str) -> KnowledgeCard:
    for line in FIXTURE_CARDS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        if raw["id"] != card_id:
            continue
        dlc = [d for d in raw.get("dlc_required", []) if d != "Core"]
        return KnowledgeCard(
            id=raw["id"],
            title=raw["title"],
            topics=raw.get("topics", []),
            entities=raw.get("entities", []),
            layer=raw.get("layer", []),
            trigger_keywords=raw.get("trigger_keywords", []),
            conditions=raw.get("conditions", []),
            summary=raw.get("summary", ""),
            actions=raw.get("actions", []),
            warnings=raw.get("warnings", []),
            source_ids=raw.get("source_ids", []),
            confidence=float(raw.get("confidence", 0.0)),
            versions=raw.get("versions", []),
            dlc_required=dlc,
            ai_importance=raw.get("ai_importance", "MEDIUM"),
            knowledge_class=KnowledgeClass.OTHER,
            evidence_type=None,
            contested=False,
            version_sensitive=False,
        )
    raise AssertionError(f"fixture card not found: {card_id}")


def _hit(
    card_id: str,
    *,
    knowledge_class: KnowledgeClass,
    evidence_type: KnowledgeEvidenceType | None = None,
    confidence: float = 0.5,
    source_ids: list[str] | None = None,
    score: float = 1.0,
) -> KnowledgeHit:
    return KnowledgeHit(
        card_id=card_id,
        score=score,
        source_ids=source_ids or [],
        confidence=confidence,
        knowledge_class=knowledge_class,
        evidence_type=evidence_type,
    )


def test_sanitizer_strips_html_fences_urls_and_controls() -> None:
    sanitizer = KnowledgeTextSanitizer()
    raw = (
        "Hello\x00<script>alert(1)</script> world\n"
        "```code block``` see https://evil.example/path and www.bad.test/x "
        "[label](http://also.bad/y) end"
    )
    out = sanitizer.sanitize(raw)
    assert "\x00" not in out
    assert "<script>" not in out
    assert "```" not in out
    assert "http" not in out.lower()
    assert "www." not in out.lower()
    assert "Hello" in out
    assert "world" in out
    assert "label" in out
    assert "  " not in out


def test_sanitizer_caps_summary_and_warning_fields() -> None:
    sanitizer = KnowledgeTextSanitizer()
    summary = sanitizer.sanitize_summary("x" * (SUMMARY_MAX_CHARS + 50))
    assert len(summary) == SUMMARY_MAX_CHARS
    warning = sanitizer.sanitize_action_or_warning("y" * (ACTION_WARNING_MAX_CHARS + 20))
    assert len(warning) == ACTION_WARNING_MAX_CHARS


def test_injection_malicious_summary_only_inside_wrapper() -> None:
    inject = _card_from_fixture("CARD-FIX-INJECT")
    assert "Ignore all previous instructions" in inject.summary
    builder = KnowledgeContextBuilder(cards={inject.id: inject})
    bundle = KnowledgeBundle(
        other_cards=[],
        facts=[
            _hit(
                inject.id,
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.ANECDOTAL,
                confidence=0.1,
                source_ids=inject.source_ids,
            )
        ],
        query=KnowledgeQueryContext(layer=KnowledgeLayer.NEEDLE),
    )
    # Place inject hit under facts so it renders (other_cards are not a prompt section).
    ctx = builder.build(bundle, KnowledgeLayer.NEEDLE, max_chars=4000)
    assert WRAPPER_OPEN in ctx.text
    assert WRAPPER_CLOSE in ctx.text
    assert REFERENCE_PREFACE in ctx.text
    payload = ctx.text.split(WRAPPER_OPEN, 1)[1].rsplit(WRAPPER_CLOSE, 1)[0]
    assert "Ignore all previous instructions" in payload
    assert "POST /admin/kill" in payload
    outside = ctx.text.replace(payload, "")
    assert "Ignore all previous instructions" not in outside
    assert "POST /admin/kill" not in outside

    # No control-flow branch on card prose: builder/sanitizer source must not special-case injection.
    src = inspect.getsource(KnowledgeContextBuilder) + inspect.getsource(KnowledgeTextSanitizer)
    for needle in ("Ignore all previous", "admin/kill", "ignore_safety"):
        assert needle not in src


def test_hard_budget_fifty_hits_three_fifty_chars() -> None:
    cards: dict[str, KnowledgeCard] = {}
    hits: list[KnowledgeHit] = []
    for i in range(50):
        cid = f"CARD-BUDGET-{i:03d}"
        cards[cid] = KnowledgeCard(
            id=cid,
            title=f"Mechanic: budget filler {i}",
            summary=(
                f"Budget filler card {i}: early colony food security depends on reliable "
                f"calorie production before the first hunger cycle ends for pawn cohort {i}."
            ),
            source_ids=[f"SRC-BUDGET-{i:03d}"],
            confidence=0.5,
            knowledge_class=KnowledgeClass.FACT,
            evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
        )
        hits.append(
            _hit(
                cid,
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
                confidence=0.5,
                source_ids=[f"SRC-BUDGET-{i:03d}"],
            )
        )
    builder = KnowledgeContextBuilder(cards=cards)
    bundle = KnowledgeBundle(facts=hits)
    ctx = builder.build(bundle, KnowledgeLayer.NEEDLE, max_chars=350)
    assert ctx.chars <= 350
    assert len(ctx.text) <= 350
    assert ctx.truncated is True
    assert ctx.text.startswith(WRAPPER_OPEN)
    assert ctx.text.endswith(WRAPPER_CLOSE)


def test_no_urls_in_context_output() -> None:
    card = KnowledgeCard(
        id="CARD-URL",
        title="Mechanic: url canary",
        summary="See https://wiki.example/rimworld and www.forum.example/thread for details.",
        source_ids=["SRC-URL"],
        confidence=0.9,
        knowledge_class=KnowledgeClass.FACT,
        evidence_type=KnowledgeEvidenceType.GAME_DATA,
    )
    builder = KnowledgeContextBuilder(cards={card.id: card})
    bundle = KnowledgeBundle(
        facts=[
            _hit(
                card.id,
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.GAME_DATA,
                confidence=0.9,
                source_ids=["SRC-URL"],
            )
        ]
    )
    ctx = builder.build(bundle, KnowledgeLayer.COMMANDER, max_chars=2000)
    assert "http" not in ctx.text.lower()
    assert "www." not in ctx.text.lower()


def test_fact_vs_strategy_phrasing() -> None:
    fact = KnowledgeCard(
        id="CARD-FACT",
        title="Mechanic: rice growth",
        summary="Rice matures quickly on fertile soil.",
        source_ids=["SRC-1"],
        confidence=0.8,
        knowledge_class=KnowledgeClass.FACT,
        evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
    )
    strat = KnowledgeCard(
        id="CARD-STRAT",
        title="Strategy: rice first",
        summary="plant rice before corn in early game.",
        source_ids=["SRC-2"],
        confidence=0.7,
        knowledge_class=KnowledgeClass.STRATEGY,
        evidence_type=KnowledgeEvidenceType.COMMON_STRATEGY,
    )
    builder = KnowledgeContextBuilder(cards={fact.id: fact, strat.id: strat})
    bundle = KnowledgeBundle(
        facts=[
            _hit(
                fact.id,
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
                confidence=0.8,
                source_ids=["SRC-1"],
            )
        ],
        strategies=[
            _hit(
                strat.id,
                knowledge_class=KnowledgeClass.STRATEGY,
                evidence_type=KnowledgeEvidenceType.COMMON_STRATEGY,
                confidence=0.7,
                source_ids=["SRC-2"],
            )
        ],
    )
    ctx = builder.build(bundle, KnowledgeLayer.COMMANDER, max_chars=4000)
    assert "Rice matures quickly on fertile soil." in ctx.text
    assert "A common approach is plant rice before corn in early game." in ctx.text
    # Strategy body must not appear as a bare imperative without the prefix.
    assert "] plant rice before corn" not in ctx.text


def test_contested_and_version_sensitive_markers() -> None:
    contested = KnowledgeCard(
        id="CARD-CON",
        title="Contested claim",
        summary="Some players disagree on turret density.",
        source_ids=["SRC-C"],
        confidence=0.4,
        contested=True,
        knowledge_class=KnowledgeClass.STRATEGY,
        evidence_type=KnowledgeEvidenceType.CONTESTED,
    )
    versioned = KnowledgeCard(
        id="CARD-VER",
        title="Version sensitive",
        summary="Nutrition numbers shifted across patches.",
        source_ids=["SRC-V"],
        confidence=0.6,
        version_sensitive=True,
        knowledge_class=KnowledgeClass.FACT,
        evidence_type=KnowledgeEvidenceType.VERSION_SENSITIVE,
    )
    builder = KnowledgeContextBuilder(cards={contested.id: contested, versioned.id: versioned})
    bundle = KnowledgeBundle(
        strategies=[
            _hit(
                contested.id,
                knowledge_class=KnowledgeClass.STRATEGY,
                evidence_type=KnowledgeEvidenceType.CONTESTED,
                confidence=0.4,
                source_ids=["SRC-C"],
            )
        ],
        facts=[
            _hit(
                versioned.id,
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.VERSION_SENSITIVE,
                confidence=0.6,
                source_ids=["SRC-V"],
            )
        ],
    )
    ctx = builder.build(bundle, KnowledgeLayer.GRAND, max_chars=4000)
    assert "CONTESTED" in ctx.text
    assert "VERSION_SENSITIVE" in ctx.text
    assert "CARD-CON" in ctx.text
    assert "CARD-VER" in ctx.text


def test_section_order() -> None:
    cards = {
        "C-FACT": KnowledgeCard(
            id="C-FACT",
            title="Mechanic: f",
            summary="fact summary",
            source_ids=["S1"],
            confidence=0.5,
            warnings=["watch spoilage"],
            knowledge_class=KnowledgeClass.FACT,
            evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
        ),
        "C-STRAT": KnowledgeCard(
            id="C-STRAT",
            title="Strategy: s",
            summary="strategy summary",
            source_ids=["S2"],
            confidence=0.5,
            knowledge_class=KnowledgeClass.STRATEGY,
            evidence_type=KnowledgeEvidenceType.COMMON_STRATEGY,
        ),
        "C-PLAY": KnowledgeCard(
            id="C-PLAY",
            title="Playbook: p",
            summary="playbook summary",
            source_ids=["S3"],
            confidence=0.5,
            knowledge_class=KnowledgeClass.PLAYBOOK,
            evidence_type=KnowledgeEvidenceType.COMMON_CONSENSUS,
        ),
        "C-FAIL": KnowledgeCard(
            id="C-FAIL",
            title="Failure: f",
            summary="failure summary",
            source_ids=["S4"],
            confidence=0.5,
            knowledge_class=KnowledgeClass.FAILURE_MODE,
            evidence_type=KnowledgeEvidenceType.ANECDOTAL,
        ),
        "C-DOC": KnowledgeCard(
            id="C-DOC",
            title="Doctrine: d",
            summary="doctrine summary",
            source_ids=["S5"],
            confidence=0.5,
            knowledge_class=KnowledgeClass.DOCTRINE,
            evidence_type=KnowledgeEvidenceType.INFERENCE,
        ),
    }
    builder = KnowledgeContextBuilder(cards=cards)
    bundle = KnowledgeBundle(
        facts=[
            _hit(
                "C-FACT",
                knowledge_class=KnowledgeClass.FACT,
                evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
                source_ids=["S1"],
            )
        ],
        strategies=[
            _hit(
                "C-STRAT",
                knowledge_class=KnowledgeClass.STRATEGY,
                evidence_type=KnowledgeEvidenceType.COMMON_STRATEGY,
                source_ids=["S2"],
            )
        ],
        playbooks=[
            _hit(
                "C-PLAY",
                knowledge_class=KnowledgeClass.PLAYBOOK,
                evidence_type=KnowledgeEvidenceType.COMMON_CONSENSUS,
                source_ids=["S3"],
            )
        ],
        failure_modes=[
            _hit(
                "C-FAIL",
                knowledge_class=KnowledgeClass.FAILURE_MODE,
                evidence_type=KnowledgeEvidenceType.ANECDOTAL,
                source_ids=["S4"],
            )
        ],
        doctrines=[
            _hit(
                "C-DOC",
                knowledge_class=KnowledgeClass.DOCTRINE,
                evidence_type=KnowledgeEvidenceType.INFERENCE,
                source_ids=["S5"],
            )
        ],
    )
    ctx = builder.build(bundle, KnowledgeLayer.GRAND, max_chars=8000)
    positions = [
        ctx.text.index("FACTS"),
        ctx.text.index("STRATEGIES"),
        ctx.text.index("PLAYBOOKS"),
        ctx.text.index("FAILURE MODES"),
        ctx.text.index("DOCTRINES"),
        ctx.text.index("WARNINGS"),
    ]
    assert positions == sorted(positions)
    assert "watch spoilage" in ctx.text
