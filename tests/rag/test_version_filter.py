"""Version hard-filter at retrieval eligibility time."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.eligibility import is_version_eligible
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from tests.rag.factories import make_rag_document, make_rag_query


def test_version_1_6_document_excluded_for_1_5_query() -> None:
    docs = [
        make_rag_document(
            document_id="CARD-HEAT-15",
            title="Heat wave cooler failure",
            topics=["temperature", "heat"],
            keywords=["heat", "heatwave"],
            text="During a heat wave keep coolers powered.",
            versions=["1.5"],
            layers=[KnowledgeLayer.COMMANDER],
        ),
        make_rag_document(
            document_id="CARD-HEAT-16",
            title="Heat wave cooler failure 1.6",
            topics=["temperature", "heat"],
            keywords=["heat", "heatwave"],
            text="During a heat wave keep coolers powered.",
            versions=["1.6"],
            layers=[KnowledgeLayer.COMMANDER],
        ),
    ]
    assert is_version_eligible(docs[0], version="1.5")
    assert not is_version_eligible(docs[1], version="1.5")

    retriever = LexicalRetriever(docs)
    hits = retriever.retrieve(
        make_rag_query(
            topics=["heat", "temperature"],
            semantic_query="heat wave emergency",
            layer=KnowledgeLayer.COMMANDER,
            version="1.5",
        ),
        top_n=10,
    )
    ids = [h.document.document_id for h in hits]
    assert "CARD-HEAT-15" in ids
    assert "CARD-HEAT-16" not in ids
