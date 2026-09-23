"""Metadata eligibility filters (version / layer / shared helpers)."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.eligibility import (
    filter_eligible,
    is_dlc_eligible,
    is_layer_eligible,
    is_metadata_eligible,
    is_version_eligible,
)
from tests.rag.factories import make_rag_document, make_rag_query


def test_version_eligible_requires_target_in_versions() -> None:
    ok = make_rag_document(document_id="v15", versions=["1.5"])
    bad = make_rag_document(document_id="v16", versions=["1.6"])
    empty = make_rag_document(document_id="vempty", versions=[])
    assert is_version_eligible(ok, version="1.5")
    assert not is_version_eligible(bad, version="1.5")
    assert not is_version_eligible(empty, version="1.5")


def test_layer_eligible_requires_query_layer() -> None:
    doc = make_rag_document(layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.NEEDLE])
    assert is_layer_eligible(doc, layer=KnowledgeLayer.COMMANDER)
    assert not is_layer_eligible(doc, layer=KnowledgeLayer.GRAND)
    empty = make_rag_document(layers=[])
    assert not is_layer_eligible(empty, layer=KnowledgeLayer.COMMANDER)


def test_metadata_eligible_combines_version_layer_dlc() -> None:
    doc = make_rag_document(
        versions=["1.5"],
        layers=[KnowledgeLayer.COMMANDER],
        dlc_required=["Biotech"],
    )
    query = make_rag_query(
        layer=KnowledgeLayer.COMMANDER,
        version="1.5",
        active_dlcs=["Royalty", "Ideology", "Biotech", "Anomaly"],
    )
    assert is_metadata_eligible(doc, query)
    assert not is_metadata_eligible(
        doc,
        make_rag_query(layer=KnowledgeLayer.GRAND, version="1.5", active_dlcs=query.active_dlcs),
    )
    assert not is_dlc_eligible(doc, active_dlcs=["Royalty", "Ideology", "Anomaly"])


def test_filter_eligible_preserves_order() -> None:
    docs = [
        make_rag_document(document_id="a", layers=[KnowledgeLayer.COMMANDER]),
        make_rag_document(document_id="b", layers=[KnowledgeLayer.GRAND]),
        make_rag_document(document_id="c", layers=[KnowledgeLayer.COMMANDER]),
    ]
    query = make_rag_query(layer=KnowledgeLayer.COMMANDER)
    ids = [d.document_id for d in filter_eligible(docs, query)]
    assert ids == ["a", "c"]
