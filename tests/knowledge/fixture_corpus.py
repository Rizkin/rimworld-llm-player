"""Shared mini-KB corpus helpers for retrieval canary tests."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.knowledge.index import KnowledgeIndex
from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass
from rimplayer.knowledge.retriever import KnowledgeRetriever

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "mini_kb"
REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_KB_ROOT = REPO_ROOT / "research" / "rimworld_kb"


def classify_from_title(title: str) -> KnowledgeClass:
    t = title.strip()
    lower = t.casefold()
    if lower.startswith("mechanic:"):
        return KnowledgeClass.FACT
    if lower.startswith("strategy:"):
        return KnowledgeClass.STRATEGY
    if lower.startswith("playbook:"):
        return KnowledgeClass.PLAYBOOK
    if lower.startswith("failure") or "failure mode" in lower:
        return KnowledgeClass.FAILURE_MODE
    if lower.startswith("doctrine:"):
        return KnowledgeClass.DOCTRINE
    return KnowledgeClass.OTHER


def _normalize_dlc(dlc_required: list[str]) -> list[str]:
    return [d for d in dlc_required if d.casefold() != "core"]


def _version_ok(versions: list[str], target: str = "1.5") -> bool:
    if not versions:
        return False
    target_l = target.casefold()
    for v in versions:
        vl = v.casefold()
        if vl == "modded_only":
            return False
        if vl.startswith(target_l):
            return True
    return False


def _is_modded(versions: list[str], dlc_required: list[str]) -> bool:
    tokens = [*(v.casefold() for v in versions), *(d.casefold() for d in dlc_required)]
    return "modded_only" in tokens


def _source_ids_resolvable(source_ids: list[str], known: set[str]) -> bool:
    return all(sid in known for sid in source_ids)


def load_source_ids(root: Path = FIXTURE_ROOT) -> set[str]:
    path = root / "sources" / "source_index.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(s["source_id"]) for s in data.get("sources", [])}


def load_raw_fixture_cards(root: Path = FIXTURE_ROOT) -> list[dict]:
    path = root / "retrieval" / "retrieval_cards.jsonl"
    cards: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        cards.append(json.loads(line))
    return cards


def card_from_raw(raw: dict) -> KnowledgeCard:
    dlc = _normalize_dlc(list(raw.get("dlc_required") or []))
    return KnowledgeCard(
        id=str(raw["id"]),
        title=str(raw.get("title") or ""),
        topics=list(raw.get("topics") or []),
        entities=list(raw.get("entities") or []),
        layer=list(raw.get("layer") or []),
        trigger_keywords=list(raw.get("trigger_keywords") or []),
        conditions=list(raw.get("conditions") or []),
        summary=str(raw.get("summary") or ""),
        actions=list(raw.get("actions") or []),
        warnings=list(raw.get("warnings") or []),
        source_ids=list(raw.get("source_ids") or []),
        confidence=float(raw.get("confidence") or 0.0),
        versions=list(raw.get("versions") or []),
        dlc_required=dlc,
        ai_importance=str(raw.get("ai_importance") or "MEDIUM"),
        knowledge_class=classify_from_title(str(raw.get("title") or "")),
        evidence_type=None,
        linked_record_ids=[],
        contested=False,
        version_sensitive=False,
    )


# Supplemental cards so K0501–K0507 can exercise scoring lanes the mini fixture
# alone does not cover (heat/power/combat-1.5/biome/doctrine/needle-only).
SUPPLEMENTAL_CARDS: list[KnowledgeCard] = [
    KnowledgeCard(
        id="CARD-FIX-COMBAT15",
        title="Strategy: Chokepoint defense under raid",
        topics=["combat", "raid"],
        entities=[],
        layer=["COMMANDER", "NEEDLE", "GRAND"],
        trigger_keywords=["raid", "combat", "hostile"],
        conditions=[{"phase": "mid"}],
        summary="1.5 combat strategy for active raids.",
        actions=[],
        warnings=["Do not invent raid timers."],
        source_ids=["SRC-FIX-0001"],
        confidence=0.7,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="HIGH",
        knowledge_class=KnowledgeClass.STRATEGY,
    ),
    KnowledgeCard(
        id="CARD-FIX-HEAT",
        title="Mechanic: Heat stroke and passive cooling",
        topics=["temperature", "heat"],
        entities=[],
        layer=["COMMANDER", "NEEDLE", "REFLEX"],
        trigger_keywords=["heat", "heatwave", "temperature"],
        conditions=[],
        summary="Heat emergencies threaten pawns and coolers.",
        actions=[],
        warnings=["Watch cooler failure during heat waves."],
        source_ids=["SRC-FIX-0001"],
        confidence=0.9,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="CRITICAL",
        knowledge_class=KnowledgeClass.FACT,
    ),
    KnowledgeCard(
        id="CARD-FIX-POWER",
        title="Mechanic: Battery and generator failover",
        topics=["power"],
        entities=["Battery"],
        layer=["COMMANDER", "NEEDLE", "REFLEX"],
        trigger_keywords=["power", "blackout", "battery"],
        conditions=[],
        summary="Power failure breaks cold chains and turrets.",
        actions=[],
        warnings=["Protect battery rooms from fire."],
        source_ids=["SRC-FIX-0001"],
        confidence=0.88,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="HIGH",
        knowledge_class=KnowledgeClass.FACT,
    ),
    KnowledgeCard(
        id="CARD-FIX-TUNDRA",
        title="Strategy: Tundra winter food buffer",
        topics=["tundra", "winter", "food"],
        entities=[],
        layer=["GRAND", "COMMANDER"],
        trigger_keywords=["tundra", "winter"],
        conditions=[{"biome": "tundra"}],
        summary="Tundra short growing seasons demand early food reserves.",
        actions=[],
        warnings=[],
        source_ids=["SRC-FIX-0001"],
        confidence=0.8,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="HIGH",
        knowledge_class=KnowledgeClass.STRATEGY,
    ),
    KnowledgeCard(
        id="CARD-FIX-DESERT",
        title="Strategy: Desert hydroponics dependence",
        topics=["desert", "food"],
        entities=[],
        layer=["GRAND", "COMMANDER"],
        trigger_keywords=["desert", "arid"],
        conditions=[{"biome": "desert"}],
        summary="Desert biomes lean on hydroponics and trade.",
        actions=[],
        warnings=[],
        source_ids=["SRC-FIX-0001"],
        confidence=0.75,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="MEDIUM",
        knowledge_class=KnowledgeClass.STRATEGY,
    ),
    KnowledgeCard(
        id="CARD-FIX-DOCTRINE",
        title="Doctrine: Long-horizon wealth caution",
        topics=["wealth", "doctrine"],
        entities=[],
        layer=["GRAND"],
        trigger_keywords=["wealth", "doctrine"],
        conditions=[],
        summary="Grand-only doctrine about wealth and raid pressure.",
        actions=[],
        warnings=[],
        source_ids=["SRC-FIX-0001"],
        confidence=0.7,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="HIGH",
        knowledge_class=KnowledgeClass.DOCTRINE,
    ),
    KnowledgeCard(
        id="CARD-FIX-NEEDLEONLY",
        title="Mechanic: Needle triage bandage order",
        topics=["medical", "health"],
        entities=[],
        layer=["NEEDLE"],
        trigger_keywords=["bleeding", "bandage", "medical"],
        conditions=[],
        summary="Needle-only medical triage fact.",
        actions=[],
        warnings=["Tend life-threatening bleeds first."],
        source_ids=["SRC-FIX-0001"],
        confidence=0.95,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="CRITICAL",
        knowledge_class=KnowledgeClass.FACT,
    ),
    KnowledgeCard(
        id="CARD-FIX-ENTITYONLY",
        title="Other: Rice entity trivia",
        topics=[],
        entities=["Rice"],
        layer=["GRAND", "COMMANDER"],
        trigger_keywords=[],
        conditions=[],
        summary="Entity-only card that GRAND should drop.",
        actions=[],
        warnings=[],
        source_ids=["SRC-FIX-0001"],
        confidence=0.5,
        versions=["1.5"],
        dlc_required=[],
        ai_importance="LOW",
        knowledge_class=KnowledgeClass.OTHER,
    ),
]


def load_active_fixture_cards(
    *,
    active_dlcs: list[str] | None = None,
    rimworld_version: str = "1.5",
    include_supplemental: bool = True,
) -> list[KnowledgeCard]:
    """Apply load-time version/DLC/modded/source filters to the mini fixture."""
    known_sources = load_source_ids()
    dlcs = active_dlcs if active_dlcs is not None else [
        "Royalty",
        "Ideology",
        "Biotech",
        "Anomaly",
    ]
    active_set = {d.casefold() for d in dlcs}
    active: list[KnowledgeCard] = []

    for raw in load_raw_fixture_cards():
        card = card_from_raw(raw)
        if _is_modded(card.versions, card.dlc_required):
            continue
        if not _version_ok(card.versions, rimworld_version):
            continue
        if card.dlc_required and not set(d.casefold() for d in card.dlc_required).issubset(
            active_set
        ):
            continue
        if not _source_ids_resolvable(card.source_ids, known_sources):
            continue
        active.append(card)

    if include_supplemental:
        for card in SUPPLEMENTAL_CARDS:
            if _is_modded(card.versions, card.dlc_required):
                continue
            if not _version_ok(card.versions, rimworld_version):
                continue
            if card.dlc_required and not set(d.casefold() for d in card.dlc_required).issubset(
                active_set
            ):
                continue
            active.append(card)

    active.sort(key=lambda c: c.id)
    return active


def make_retriever(
    *,
    active_dlcs: list[str] | None = None,
    rimworld_version: str = "1.5",
    include_supplemental: bool = True,
    cards: list[KnowledgeCard] | None = None,
) -> KnowledgeRetriever:
    if cards is None:
        cards = load_active_fixture_cards(
            active_dlcs=active_dlcs,
            rimworld_version=rimworld_version,
            include_supplemental=include_supplemental,
        )
    index = KnowledgeIndex()
    index.build(cards)
    return KnowledgeRetriever(cards, index, corpus_fingerprint="mini-fixture")
