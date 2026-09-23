"""Pure-Python BM25Okapi for deterministic RAG lexical scoring.

No Elasticsearch / FTS / platform-native dependencies. Document statistics are
fixed at index build time (compile or retriever construction).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence

# Word tokens: letters/digits/underscore; underscore kept for topic_ids like food_shortage.
_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)

# BM25Okapi defaults (Robertson / Zaragoza).
_DEFAULT_K1 = 1.5
_DEFAULT_B = 0.75


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric(+underscore) tokens; empty string → empty list."""
    if not text:
        return []
    return [m.group(0).casefold() for m in _TOKEN_RE.finditer(text)]


def tokenize_many(parts: Iterable[str]) -> list[str]:
    """Tokenize and concatenate parts in order."""
    out: list[str] = []
    for part in parts:
        out.extend(tokenize(str(part)))
    return out


class Bm25Index:
    """In-memory BM25Okapi over a fixed tokenized corpus (row order = document order)."""

    def __init__(
        self,
        corpus: Sequence[Sequence[str]],
        *,
        k1: float = _DEFAULT_K1,
        b: float = _DEFAULT_B,
    ) -> None:
        self.k1 = float(k1)
        self.b = float(b)
        self._docs: list[list[str]] = [list(doc) for doc in corpus]
        self.n_docs = len(self._docs)
        self.doc_lens = [len(doc) for doc in self._docs]
        self.avgdl = (sum(self.doc_lens) / self.n_docs) if self.n_docs else 0.0

        # term → document frequency
        df: dict[str, int] = {}
        # per-doc term frequencies
        self._tfs: list[dict[str, int]] = []
        for doc in self._docs:
            tf: dict[str, int] = {}
            for term in doc:
                tf[term] = tf.get(term, 0) + 1
            self._tfs.append(tf)
            for term in tf:
                df[term] = df.get(term, 0) + 1
        self._df = df
        # Precompute IDF for terms seen at build time.
        self._idf: dict[str, float] = {
            term: self._idf_raw(freq) for term, freq in df.items()
        }

    def _idf_raw(self, df: int) -> float:
        # Lucene-style smoothed IDF (always non-negative for typical corpora).
        n = self.n_docs
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def idf(self, term: str) -> float:
        cached = self._idf.get(term)
        if cached is not None:
            return cached
        # Unseen at build → treat as df=0.
        return self._idf_raw(0)

    def score_document(self, query_tokens: Sequence[str], doc_index: int) -> float:
        """BM25 score for one document row; 0.0 if empty query or invalid index."""
        if not query_tokens or doc_index < 0 or doc_index >= self.n_docs:
            return 0.0
        tf_map = self._tfs[doc_index]
        doc_len = self.doc_lens[doc_index]
        avgdl = self.avgdl if self.avgdl > 0 else 1.0
        score = 0.0
        seen: set[str] = set()
        for term in query_tokens:
            if term in seen:
                continue
            seen.add(term)
            freq = tf_map.get(term)
            if not freq:
                continue
            idf = self.idf(term)
            denom = freq + self.k1 * (1.0 - self.b + self.b * doc_len / avgdl)
            score += idf * (freq * (self.k1 + 1.0)) / denom
        return score

    def scores(self, query_tokens: Sequence[str]) -> list[float]:
        """Score every document; length equals corpus size."""
        return [self.score_document(query_tokens, i) for i in range(self.n_docs)]
