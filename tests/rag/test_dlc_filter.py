"""DLC eligibility at retrieval time (compile retains all DLC docs)."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.eligibility import is_dlc_eligible
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from tests.rag.factories import make_rag_document, make_rag_query


def test_disabling_biotech_removes_biotech_only_document() -> None:
    biotech = make_rag_document(
        document_id="CARD-BIOTECH-GENES",
        title="Gene assembler food crisis response",
        topics=["food", "biotech", "genes"],
        entities=["GeneAssembler"],
        keywords=["biotech", "genes", "food"],
        text="Use gene packs only when Biotech DLC is active.",
        dlc_required=["Biotech"],
        layers=[KnowledgeLayer.COMMANDER],
        versions=["1.5"],
    )
    core = make_rag_document(
        document_id="CARD-FOOD-CORE",
        title="Low food with raw ingredients available",
        topics=["food", "food_shortage"],
        keywords=["food", "cook", "meals"],
        text="Cook available meals from raw food before hunger spikes.",
        dlc_required=[],
        layers=[KnowledgeLayer.COMMANDER],
        versions=["1.5"],
    )
    assert is_dlc_eligible(biotech, active_dlcs=["Royalty", "Ideology", "Biotech", "Anomaly"])
    assert not is_dlc_eligible(biotech, active_dlcs=["Royalty", "Ideology", "Anomaly"])

    retriever = LexicalRetriever([biotech, core])
    with_biotech = retriever.retrieve(
        make_rag_query(
            topics=["food", "food_shortage"],
            semantic_query="food shortage colony starving",
            layer=KnowledgeLayer.COMMANDER,
            active_dlcs=["Royalty", "Ideology", "Biotech", "Anomaly"],
        ),
        top_n=10,
    )
    without_biotech = retriever.retrieve(
        make_rag_query(
            topics=["food", "food_shortage"],
            semantic_query="food shortage colony starving",
            layer=KnowledgeLayer.COMMANDER,
            active_dlcs=["Royalty", "Ideology", "Anomaly"],
        ),
        top_n=10,
    )
    with_ids = {h.document.document_id for h in with_biotech}
    without_ids = {h.document.document_id for h in without_biotech}
    assert "CARD-BIOTECH-GENES" in with_ids
    assert "CARD-BIOTECH-GENES" not in without_ids
    assert "CARD-FOOD-CORE" in without_ids
