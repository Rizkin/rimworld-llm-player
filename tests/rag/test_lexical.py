"""Lexical / BM25 retrieval: canaries, determinism, protocol surface."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.bm25 import Bm25Index, tokenize
from rimplayer.knowledge.rag.lexical import LexicalRetriever, query_tokens
from rimplayer.knowledge.rag.protocols import LexicalRetrieverProtocol
from tests.rag.factories import make_rag_document, make_rag_query


def _fixture_corpus() -> list:
    return [
        make_rag_document(
            document_id="CARD-HEAT-WAVE",
            title="Heat wave cooler redundancy",
            topics=["temperature", "heat", "heat_wave"],
            entities=["Cooler"],
            keywords=["heat", "heatwave", "temperature", "cooler"],
            text=(
                "TITLE:\nHeat wave cooler redundancy\n\n"
                "SUMMARY:\nDuring a heat wave keep coolers powered and add backup."
            ),
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.NEEDLE],
            versions=["1.5"],
        ),
        make_rag_document(
            document_id="CARD-FOOD-SHORTAGE",
            title="Low food with raw ingredients available",
            topics=["food", "food_shortage"],
            entities=["MealSimple"],
            keywords=["food", "cook", "meals", "shortage"],
            text=(
                "TITLE:\nLow food with raw ingredients available\n\n"
                "SUMMARY:\nCook available meals from raw food before hunger spikes."
            ),
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.NEEDLE],
            versions=["1.5"],
        ),
        make_rag_document(
            document_id="CARD-GEOTHERMAL",
            title="Geothermal power as baseload",
            topics=["power", "geothermal", "energy"],
            entities=["GeothermalGenerator"],
            keywords=["geothermal", "power", "generator", "baseload"],
            text=(
                "TITLE:\nGeothermal power as baseload\n\n"
                "SUMMARY:\nBuild geothermal generators on steam geysers for stable power."
            ),
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.GRAND],
            versions=["1.5"],
        ),
        make_rag_document(
            document_id="CARD-COMBAT-RAID",
            title="Active raid defensive positions",
            topics=["combat", "raid"],
            entities=["Pawn"],
            keywords=["raid", "combat", "killbox"],
            text="Hold chokepoints during an active raid.",
            layers=[KnowledgeLayer.COMMANDER],
            versions=["1.5"],
        ),
    ]


def test_bm25_scores_prefer_overlapping_terms() -> None:
    corpus = [
        tokenize("heat wave cooler failure temperature"),
        tokenize("food shortage cook meals hunger"),
        tokenize("geothermal power steam geyser"),
    ]
    index = Bm25Index(corpus)
    heat_scores = index.scores(tokenize("heat wave temperature"))
    assert heat_scores[0] > heat_scores[1]
    assert heat_scores[0] > heat_scores[2]


def test_lexical_retriever_satisfies_protocol() -> None:
    retriever = LexicalRetriever(_fixture_corpus())
    assert isinstance(retriever, LexicalRetrieverProtocol)


def test_heat_wave_ranks_heat_document() -> None:
    retriever = LexicalRetriever(_fixture_corpus())
    hits = retriever.retrieve(
        make_rag_query(
            topics=["heat", "temperature", "heat_wave"],
            entities=[],
            semantic_query="heat wave emergency coolers failing",
            layer=KnowledgeLayer.COMMANDER,
        ),
        top_n=5,
    )
    assert hits
    assert hits[0].document.document_id == "CARD-HEAT-WAVE"
    assert hits[0].scores.lexical > 0
    assert hits[0].scores.matched_terms
    assert set(hits[0].scores.matched_fields) <= {
        "title",
        "topics",
        "entities",
        "keywords",
        "text",
    }


def test_food_shortage_ranks_food_document() -> None:
    retriever = LexicalRetriever(_fixture_corpus())
    hits = retriever.retrieve(
        make_rag_query(
            topics=["food", "food_shortage"],
            semantic_query="Short-term food shortage with limited prepared meals.",
            layer=KnowledgeLayer.COMMANDER,
        ),
        top_n=5,
    )
    assert hits
    assert hits[0].document.document_id == "CARD-FOOD-SHORTAGE"
    assert "food" in hits[0].scores.matched_terms or "shortage" in hits[0].scores.matched_terms


def test_geothermal_ranks_geothermal_document() -> None:
    retriever = LexicalRetriever(_fixture_corpus())
    hits = retriever.retrieve(
        make_rag_query(
            topics=["power", "geothermal"],
            entities=["GeothermalGenerator"],
            semantic_query="need geothermal baseload on steam geyser",
            layer=KnowledgeLayer.COMMANDER,
        ),
        top_n=5,
    )
    assert hits
    assert hits[0].document.document_id == "CARD-GEOTHERMAL"


def test_retrieval_order_is_deterministic() -> None:
    retriever = LexicalRetriever(_fixture_corpus())
    query = make_rag_query(
        topics=["food", "food_shortage"],
        semantic_query="food shortage meals",
        layer=KnowledgeLayer.COMMANDER,
    )
    a = retriever.retrieve(query, top_n=5)
    b = retriever.retrieve(query, top_n=5)
    assert [
        (h.document.document_id, h.scores.lexical, h.scores.matched_terms, h.rank) for h in a
    ] == [
        (h.document.document_id, h.scores.lexical, h.scores.matched_terms, h.rank) for h in b
    ]


def test_corrupt_document_is_skipped_and_retrieval_continues() -> None:
    class _Broken:
        """Intentionally not a RagDocument."""

        document_id = "BROKEN"

    docs = [
        _Broken(),
        make_rag_document(
            document_id="CARD-FOOD-OK",
            title="Food shortage response",
            topics=["food", "food_shortage"],
            keywords=["food", "shortage"],
            text="Cook meals during a food shortage.",
            layers=[KnowledgeLayer.COMMANDER],
        ),
        object(),
    ]
    retriever = LexicalRetriever(docs)
    assert "CARD-FOOD-OK" in retriever.document_ids
    assert "BROKEN" not in retriever.document_ids
    hits = retriever.retrieve(
        make_rag_query(
            topics=["food", "food_shortage"],
            semantic_query="food shortage",
            layer=KnowledgeLayer.COMMANDER,
        ),
        top_n=5,
    )
    assert [h.document.document_id for h in hits] == ["CARD-FOOD-OK"]


def test_layer_filter_excludes_wrong_layer_before_scoring() -> None:
    docs = [
        make_rag_document(
            document_id="CARD-GRAND-ONLY",
            title="Long-horizon geothermal doctrine",
            topics=["power", "geothermal"],
            keywords=["geothermal", "power"],
            text="Geothermal doctrine for grand strategy.",
            layers=[KnowledgeLayer.GRAND],
        ),
        make_rag_document(
            document_id="CARD-CMD-GEO",
            title="Geothermal power as baseload",
            topics=["power", "geothermal"],
            keywords=["geothermal", "power"],
            text="Build geothermal generators on steam geysers.",
            layers=[KnowledgeLayer.COMMANDER],
        ),
    ]
    retriever = LexicalRetriever(docs)
    hits = retriever.retrieve(
        make_rag_query(
            topics=["geothermal", "power"],
            semantic_query="geothermal power",
            layer=KnowledgeLayer.COMMANDER,
        ),
        top_n=5,
    )
    ids = [h.document.document_id for h in hits]
    assert "CARD-CMD-GEO" in ids
    assert "CARD-GRAND-ONLY" not in ids


def test_query_tokens_include_topics_and_semantic() -> None:
    q = make_rag_query(
        topics=["food_shortage"],
        entities=["MealSimple"],
        semantic_query="Cook meals now",
    )
    toks = query_tokens(q)
    assert "food_shortage" in toks
    assert "mealsimple" in toks
    assert "cook" in toks
