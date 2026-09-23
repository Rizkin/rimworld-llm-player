"""Deterministic lexical RAG retrieval: KnowledgeIndex candidates + BM25.

Preserves ``KnowledgeRetriever`` as the KB baseline. This module is the RAG
lexical lane over compiled ``RagDocument`` rows.
"""

from __future__ import annotations

from collections.abc import Sequence

from rimplayer.knowledge.index import KnowledgeIndex
from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass
from rimplayer.knowledge.rag.bm25 import Bm25Index, tokenize, tokenize_many
from rimplayer.knowledge.rag.eligibility import is_metadata_eligible
from rimplayer.knowledge.rag.models import (
    RagComponentScores,
    RagDocument,
    RagQuery,
    RagScoredDocument,
)

_LEXICAL_FIELDS: tuple[str, ...] = ("title", "topics", "entities", "keywords", "text")


def document_field_tokens(document: RagDocument) -> dict[str, list[str]]:
    """Tokenize each BM25 field separately (for matched_fields tracking)."""
    return {
        "title": tokenize(document.title),
        "topics": tokenize_many(document.topics),
        "entities": tokenize_many(document.entities),
        "keywords": tokenize_many(document.keywords),
        "text": tokenize(document.text),
    }


def document_corpus_tokens(document: RagDocument) -> list[str]:
    """Concatenated field tokens used as the BM25 document bag."""
    fields = document_field_tokens(document)
    out: list[str] = []
    for name in _LEXICAL_FIELDS:
        out.extend(fields[name])
    return out


def query_tokens(query: RagQuery) -> list[str]:
    """Deterministic query bag: topics, entities, then semantic_query tokens."""
    parts: list[str] = []
    parts.extend(query.topics)
    parts.extend(query.entities)
    if query.semantic_query:
        parts.append(query.semantic_query)
    # Preserve order; BM25 dedupes when scoring.
    return tokenize_many(parts)


def matched_terms_and_fields(
    query_toks: Sequence[str],
    field_tokens: dict[str, list[str]],
) -> tuple[list[str], list[str]]:
    """Return sorted unique matched terms and fields that contain them."""
    field_sets = {name: set(toks) for name, toks in field_tokens.items()}
    matched_terms: list[str] = []
    matched_fields: list[str] = []
    seen_terms: set[str] = set()
    seen_fields: set[str] = set()
    for term in query_toks:
        if term in seen_terms:
            continue
        hit_fields = [name for name in _LEXICAL_FIELDS if term in field_sets.get(name, set())]
        if not hit_fields:
            continue
        seen_terms.add(term)
        matched_terms.append(term)
        for name in hit_fields:
            if name not in seen_fields:
                seen_fields.add(name)
                matched_fields.append(name)
    return matched_terms, matched_fields


def _card_from_document(document: RagDocument) -> KnowledgeCard:
    """Minimal card so ``KnowledgeIndex`` candidate signals stay reusable."""
    return KnowledgeCard(
        id=document.document_id,
        title=document.title,
        topics=list(document.topics),
        entities=list(document.entities),
        layer=[layer.value for layer in document.layers],
        trigger_keywords=list(document.keywords),
        knowledge_class=document.knowledge_type
        if isinstance(document.knowledge_type, KnowledgeClass)
        else KnowledgeClass.OTHER,
        versions=list(document.versions),
        dlc_required=list(document.dlc_required),
        confidence=float(document.confidence),
        source_ids=list(document.source_ids),
        contested=bool(document.contested),
        version_sensitive=bool(document.version_sensitive),
        evidence_type=document.evidence_type,
    )


def _safe_document(raw: object) -> RagDocument | None:
    """Accept RagDocument or skip corrupt / incomplete rows without raising."""
    if isinstance(raw, RagDocument):
        try:
            _ = raw.document_id, raw.title, raw.text, raw.topics, raw.entities, raw.keywords
            _ = raw.layers, raw.versions, raw.dlc_required
        except Exception:
            return None
        return raw
    return None


class LexicalRetriever:
    """BM25 lexical backend implementing ``LexicalRetrieverProtocol``.

    Flow: load docs → build KnowledgeIndex + BM25 stats → on retrieve:
    metadata eligibility → index candidates → BM25 score → top_n by
    (-lexical_score, document_id).
    """

    def __init__(
        self,
        documents: Sequence[object] | None = None,
        *,
        index: KnowledgeIndex | None = None,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self._documents: dict[str, RagDocument] = {}
        self._field_tokens: dict[str, dict[str, list[str]]] = {}
        self._row_ids: list[str] = []
        corpus: list[list[str]] = []
        cards: list[KnowledgeCard] = []

        for raw in documents or ():
            doc = _safe_document(raw)
            if doc is None:
                continue
            if doc.document_id in self._documents:
                # First wins; keep compile order stable.
                continue
            self._documents[doc.document_id] = doc
            fields = document_field_tokens(doc)
            self._field_tokens[doc.document_id] = fields
            self._row_ids.append(doc.document_id)
            corpus.append(document_corpus_tokens(doc))
            cards.append(_card_from_document(doc))

        if index is not None:
            self._index = index
            if not index.cards_by_id and cards:
                index.build(cards)
            elif cards and not index.topic_index and not index.keyword_index:
                index.build(cards)
        else:
            self._index = KnowledgeIndex()
            if cards:
                self._index.build(cards)

        self._bm25 = Bm25Index(corpus, k1=k1, b=b)
        self._id_to_row = {doc_id: i for i, doc_id in enumerate(self._row_ids)}

    @property
    def document_ids(self) -> list[str]:
        return list(self._row_ids)

    @property
    def index(self) -> KnowledgeIndex:
        return self._index

    def retrieve(
        self,
        query: RagQuery,
        *,
        top_n: int = 40,
    ) -> list[RagScoredDocument]:
        if top_n < 0:
            raise ValueError("top_n must be >= 0")
        if top_n == 0 or not self._documents:
            return []

        q_tokens = query_tokens(query)
        # Index candidate signals: topics, entities, and all query tokens as keywords.
        candidate_ids = self._index.candidate_ids(
            topics=query.topics,
            keywords=[*query.topics, *q_tokens],
            entities=query.entities,
        )
        if not candidate_ids:
            # Fall back to all known rows so BM25 can still match semantic_query-only terms.
            candidate_ids = list(self._row_ids)

        scored: list[RagScoredDocument] = []
        for doc_id in candidate_ids:
            doc = self._documents.get(doc_id)
            if doc is None:
                continue
            try:
                if not is_metadata_eligible(doc, query):
                    continue
                row = self._id_to_row.get(doc_id)
                if row is None:
                    continue
                lexical = self._bm25.score_document(q_tokens, row)
                if lexical <= 0.0:
                    continue
                terms, fields = matched_terms_and_fields(
                    q_tokens,
                    self._field_tokens.get(doc_id, {}),
                )
                if not terms:
                    continue
                scored.append(
                    RagScoredDocument(
                        document=doc,
                        scores=RagComponentScores(
                            lexical=lexical,
                            matched_terms=terms,
                            matched_fields=fields,
                            reasons=[f"lexical:{t}" for t in terms],
                        ),
                        rank=0,
                    )
                )
            except Exception:
                # Corrupt / unexpected document shape: continue retrieval.
                continue

        scored.sort(key=lambda item: (-item.scores.lexical, item.document.document_id))
        limited = scored[:top_n]
        for i, item in enumerate(limited, start=1):
            item.rank = i
        return limited
