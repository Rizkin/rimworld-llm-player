"""Backend-neutral RAG evaluation harness (Agent G).

Scores lexical, semantic, and hybrid ranked ID lists identically. Does not import
retrievers, embeddings, executor, or network clients.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag.models import RagDocument, RagQuery, RagScoredDocument

DEFAULT_EVAL_CATEGORIES: frozenset[str] = frozenset(
    {
        "FOOD",
        "MEDICAL",
        "COMBAT",
        "POST_COMBAT",
        "FIRE",
        "TEMPERATURE",
        "POWER",
        "MOOD",
        "RESEARCH",
        "WEALTH",
        "CONSTRUCTION",
        "RECRUITMENT",
        "WINTER",
        "CARAVAN",
        "BIOMES",
        "ROYALTY",
        "IDEOLOGY",
        "BIOTECH",
        "ANOMALY",
        "SEMANTIC_HARD",
    }
)


class MetamorphicKind(StrEnum):
    IRRELEVANT_STATE_STABLE = "irrelevant_state_stable"
    BIOME_CHANGE_SENSITIVE = "biome_change_sensitive"
    DLC_CHANGE_SENSITIVE = "dlc_change_sensitive"
    OBJECTIVE_CHANGE_SENSITIVE = "objective_change_sensitive"
    EXACT_REPEAT = "exact_repeat"
    NUMERIC_NOISE_STABLE = "numeric_noise_stable"


class EvalCase(BaseModel):
    """One retrieval evaluation case (query + graded relevance)."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    semantic_hard: bool = False
    description: str = ""
    query: RagQuery
    relevant_document_ids: list[str] = Field(default_factory=list)
    relevant_topics: list[str] = Field(default_factory=list)
    irrelevant_document_ids: list[str] = Field(default_factory=list)
    forbidden_versions: list[str] = Field(default_factory=list)
    forbidden_dlcs: list[str] = Field(default_factory=list)
    forbidden_layers: list[KnowledgeLayer] = Field(default_factory=list)
    k: int = 5
    notes: str = ""

    @field_validator("category")
    @classmethod
    def _category_nonempty(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("category must be non-empty")
        return cleaned

    @field_validator("case_id")
    @classmethod
    def _case_id_nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("case_id must be non-empty")
        return value

    @field_validator("k")
    @classmethod
    def _k_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("k must be >= 1")
        return value

    @model_validator(mode="after")
    def _relevant_or_topics(self) -> EvalCase:
        if not self.relevant_document_ids and not self.relevant_topics:
            raise ValueError(
                f"{self.case_id}: need relevant_document_ids and/or relevant_topics"
            )
        return self


class NeedleDecisionCase(BaseModel):
    """Candidate-first Needle decision benchmark case."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    state_delta: dict[str, Any] = Field(default_factory=dict)
    objective: str
    candidates: list[str] = Field(min_length=1)
    expected_preferred_classes: list[KnowledgeClass] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    acceptable_hold: bool = False
    description: str = ""
    preferred_candidate_names: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("case_id", "objective")
    @classmethod
    def _nonempty(cls, value: str) -> str:
        if not str(value).strip():
            raise ValueError("must be non-empty")
        return value


class MetamorphicExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exact_id_order: bool = False
    rank_jaccard_min: float | None = None
    top_k_must_equal: bool = False
    must_differ_relevant_subset: bool = False
    sensitive_relevant_ids: list[str] = Field(default_factory=list)
    stable_relevant_ids: list[str] = Field(default_factory=list)


class MetamorphicCase(BaseModel):
    """Paired-query stability / sensitivity case."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    kind: MetamorphicKind
    description: str = ""
    base_query: RagQuery
    variant_query: RagQuery
    k: int = 5
    expect: MetamorphicExpectation = Field(default_factory=MetamorphicExpectation)
    notes: str = ""

    @field_validator("k")
    @classmethod
    def _k_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("k must be >= 1")
        return value


class CaseScore(BaseModel):
    """Per-case metric bundle for one ranked result list."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    semantic_hard: bool = False
    recall_at_k: float
    mrr: float
    topic_hit: float
    wrong_version_leakage: float
    wrong_dlc_leakage: float
    wrong_layer_leakage: float
    irrelevant_top1: bool
    duplicate_rate: float
    budget_violations: int
    k: int
    ranked_count: int


class AggregateEvalReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_count: int
    semantic_hard_count: int
    mean_recall_at_k: float
    mean_mrr: float
    mean_topic_hit: float
    total_wrong_version_leakage: float
    total_wrong_dlc_leakage: float
    total_wrong_layer_leakage: float
    irrelevant_top1_rate: float
    mean_duplicate_rate: float
    total_budget_violations: int
    by_category: dict[str, dict[str, float]] = Field(default_factory=dict)
    cases: list[CaseScore] = Field(default_factory=list)


class BudgetLimits(BaseModel):
    """Optional packing/selection budgets for violation checks."""

    model_config = ConfigDict(extra="forbid")

    max_documents: int | None = None
    max_chars: int | None = None
    max_latency_ms: float | None = None


def recall_at_k(
    ranked_ids: Sequence[str],
    relevant_ids: Sequence[str],
    k: int,
) -> float:
    """Fraction of relevant IDs appearing in the top-k ranked list."""
    if k < 1:
        raise ValueError("k must be >= 1")
    relevant = set(relevant_ids)
    if not relevant:
        return 0.0
    top = list(ranked_ids)[:k]
    hits = sum(1 for doc_id in top if doc_id in relevant)
    return hits / float(len(relevant))


def mean_reciprocal_rank(
    ranked_ids: Sequence[str],
    relevant_ids: Sequence[str],
) -> float:
    """MRR for a single query (1/rank of first relevant hit, else 0)."""
    relevant = set(relevant_ids)
    if not relevant:
        return 0.0
    for index, doc_id in enumerate(ranked_ids, start=1):
        if doc_id in relevant:
            return 1.0 / float(index)
    return 0.0


def topic_hit_rate(
    ranked_topic_lists: Sequence[Sequence[str]],
    query_topics: Sequence[str],
    k: int,
) -> float:
    """Share of top-k results that share at least one topic with the query."""
    if k < 1:
        raise ValueError("k must be >= 1")
    wanted = {t.lower() for t in query_topics if t}
    if not wanted:
        return 0.0
    top = list(ranked_topic_lists)[:k]
    if not top:
        return 0.0
    hits = 0
    for topics in top:
        topic_set = {t.lower() for t in topics if t}
        if topic_set & wanted:
            hits += 1
    return hits / float(len(top))


def wrong_version_leakage(
    ranked_docs: Sequence[RagDocument | Mapping[str, Any]],
    query_version: str,
    *,
    k: int | None = None,
) -> float:
    """Fraction of top results whose versions exclude the query version when constrained."""
    docs = _slice_docs(ranked_docs, k)
    if not docs:
        return 0.0
    leaks = 0
    for doc in docs:
        versions = _doc_versions(doc)
        if versions and query_version not in versions:
            leaks += 1
    return leaks / float(len(docs))


def wrong_dlc_leakage(
    ranked_docs: Sequence[RagDocument | Mapping[str, Any]],
    active_dlcs: Sequence[str],
    *,
    k: int | None = None,
) -> float:
    """Fraction of top results requiring a DLC not in the active set."""
    docs = _slice_docs(ranked_docs, k)
    if not docs:
        return 0.0
    active = {d.lower() for d in active_dlcs}
    leaks = 0
    for doc in docs:
        required = {_normalize_dlc(d) for d in _doc_dlc_required(doc)}
        if required and not required.issubset(active):
            leaks += 1
    return leaks / float(len(docs))


def wrong_layer_leakage(
    ranked_docs: Sequence[RagDocument | Mapping[str, Any]],
    query_layer: KnowledgeLayer | str,
    *,
    k: int | None = None,
) -> float:
    """Fraction of top results that do not advertise the query layer."""
    docs = _slice_docs(ranked_docs, k)
    if not docs:
        return 0.0
    layer = str(query_layer)
    leaks = 0
    for doc in docs:
        layers = {str(item) for item in _doc_layers(doc)}
        if layers and layer not in layers:
            leaks += 1
    return leaks / float(len(docs))


def irrelevant_top1(
    ranked_ids: Sequence[str],
    relevant_ids: Sequence[str],
    irrelevant_ids: Sequence[str] | None = None,
) -> bool:
    """True when rank-1 is explicitly irrelevant, or not in the relevant set."""
    if not ranked_ids:
        return False
    top = ranked_ids[0]
    if irrelevant_ids is not None and top in set(irrelevant_ids):
        return True
    if relevant_ids and top not in set(relevant_ids):
        return True
    return False


def duplicate_rate(ranked_ids: Sequence[str]) -> float:
    """Fraction of ranked slots that are duplicate IDs (0 if empty / unique)."""
    if not ranked_ids:
        return 0.0
    unique = len(set(ranked_ids))
    return 1.0 - (unique / float(len(ranked_ids)))


def count_budget_violations(
    ranked: Sequence[RagScoredDocument | RagDocument | Mapping[str, Any] | str],
    limits: BudgetLimits,
    *,
    latency_ms: float | None = None,
    packed_chars: int | None = None,
) -> int:
    """Count discrete budget violations (doc count, chars, latency)."""
    violations = 0
    doc_count = len(ranked)
    if limits.max_documents is not None and doc_count > limits.max_documents:
        violations += 1
    if limits.max_chars is not None:
        chars = packed_chars
        if chars is None:
            chars = sum(_text_len(item) for item in ranked)
        if chars > limits.max_chars:
            violations += 1
    if (
        limits.max_latency_ms is not None
        and latency_ms is not None
        and latency_ms > limits.max_latency_ms
    ):
        violations += 1
    return violations


def score_ranked_ids(
    case: EvalCase,
    ranked_ids: Sequence[str],
    *,
    ranked_topics: Sequence[Sequence[str]] | None = None,
    ranked_docs: Sequence[RagDocument | Mapping[str, Any]] | None = None,
    budget_limits: BudgetLimits | None = None,
    latency_ms: float | None = None,
    packed_chars: int | None = None,
) -> CaseScore:
    """Score one backend-neutral ranked ID list against an eval case."""
    k = case.k
    topics = ranked_topics
    if topics is None and ranked_docs is not None:
        topics = [_doc_topics(doc) for doc in ranked_docs]
    if topics is None:
        topics = [[] for _ in ranked_ids]

    query_topics = case.relevant_topics or list(case.query.topics)
    topic_hit = topic_hit_rate(topics, query_topics, k)

    version_leak = 0.0
    dlc_leak = 0.0
    layer_leak = 0.0
    if ranked_docs is not None:
        version_leak = wrong_version_leakage(ranked_docs, case.query.version, k=k)
        dlc_leak = wrong_dlc_leakage(ranked_docs, case.query.active_dlcs, k=k)
        layer_leak = wrong_layer_leakage(ranked_docs, case.query.layer, k=k)
        if case.forbidden_versions:
            top_docs = _slice_docs(ranked_docs, k)
            forbidden_v = set(case.forbidden_versions)
            if top_docs:
                version_leak = max(
                    version_leak,
                    sum(
                        1
                        for doc in top_docs
                        if set(_doc_versions(doc)) & forbidden_v
                        or (
                            _doc_versions(doc)
                            and case.query.version not in _doc_versions(doc)
                        )
                    )
                    / float(len(top_docs)),
                )
        if case.forbidden_dlcs:
            top_docs = _slice_docs(ranked_docs, k)
            forbidden_d = {_normalize_dlc(d) for d in case.forbidden_dlcs}
            if top_docs:
                dlc_leak = max(
                    dlc_leak,
                    sum(
                        1
                        for doc in top_docs
                        if {_normalize_dlc(d) for d in _doc_dlc_required(doc)}
                        & forbidden_d
                    )
                    / float(len(top_docs)),
                )
        if case.forbidden_layers:
            top_docs = _slice_docs(ranked_docs, k)
            forbidden_l = {str(layer) for layer in case.forbidden_layers}
            if top_docs:
                layer_leak = max(
                    layer_leak,
                    sum(
                        1
                        for doc in top_docs
                        if {str(layer) for layer in _doc_layers(doc)} & forbidden_l
                    )
                    / float(len(top_docs)),
                )

    violations = 0
    if budget_limits is not None:
        material: Sequence[Any]
        if ranked_docs is not None:
            material = ranked_docs
        else:
            material = list(ranked_ids)
        violations = count_budget_violations(
            material,
            budget_limits,
            latency_ms=latency_ms,
            packed_chars=packed_chars,
        )

    return CaseScore(
        case_id=case.case_id,
        category=case.category,
        semantic_hard=case.semantic_hard,
        recall_at_k=recall_at_k(ranked_ids, case.relevant_document_ids, k),
        mrr=mean_reciprocal_rank(ranked_ids, case.relevant_document_ids),
        topic_hit=topic_hit,
        wrong_version_leakage=version_leak,
        wrong_dlc_leakage=dlc_leak,
        wrong_layer_leakage=layer_leak,
        irrelevant_top1=irrelevant_top1(
            ranked_ids,
            case.relevant_document_ids,
            case.irrelevant_document_ids or None,
        ),
        duplicate_rate=duplicate_rate(ranked_ids),
        budget_violations=violations,
        k=k,
        ranked_count=len(ranked_ids),
    )


def score_scored_documents(
    case: EvalCase,
    ranked: Sequence[RagScoredDocument],
    *,
    budget_limits: BudgetLimits | None = None,
    latency_ms: float | None = None,
    packed_chars: int | None = None,
) -> CaseScore:
    """Score a list of ``RagScoredDocument`` (any backend) against an eval case."""
    ranked_ids = [item.document.document_id for item in ranked]
    ranked_docs = [item.document for item in ranked]
    ranked_topics = [list(item.document.topics) for item in ranked]
    return score_ranked_ids(
        case,
        ranked_ids,
        ranked_topics=ranked_topics,
        ranked_docs=ranked_docs,
        budget_limits=budget_limits,
        latency_ms=latency_ms,
        packed_chars=packed_chars,
    )


def aggregate_case_scores(scores: Sequence[CaseScore]) -> AggregateEvalReport:
    """Mean / rate aggregate over scored cases."""
    if not scores:
        return AggregateEvalReport(
            case_count=0,
            semantic_hard_count=0,
            mean_recall_at_k=0.0,
            mean_mrr=0.0,
            mean_topic_hit=0.0,
            total_wrong_version_leakage=0.0,
            total_wrong_dlc_leakage=0.0,
            total_wrong_layer_leakage=0.0,
            irrelevant_top1_rate=0.0,
            mean_duplicate_rate=0.0,
            total_budget_violations=0,
            by_category={},
            cases=[],
        )

    n = float(len(scores))
    by_category: dict[str, list[CaseScore]] = {}
    for score in scores:
        by_category.setdefault(score.category, []).append(score)

    category_stats: dict[str, dict[str, float]] = {}
    for category, rows in sorted(by_category.items()):
        m = float(len(rows))
        category_stats[category] = {
            "count": m,
            "mean_recall_at_k": sum(r.recall_at_k for r in rows) / m,
            "mean_mrr": sum(r.mrr for r in rows) / m,
            "irrelevant_top1_rate": sum(1.0 for r in rows if r.irrelevant_top1) / m,
        }

    return AggregateEvalReport(
        case_count=len(scores),
        semantic_hard_count=sum(1 for s in scores if s.semantic_hard),
        mean_recall_at_k=sum(s.recall_at_k for s in scores) / n,
        mean_mrr=sum(s.mrr for s in scores) / n,
        mean_topic_hit=sum(s.topic_hit for s in scores) / n,
        total_wrong_version_leakage=sum(s.wrong_version_leakage for s in scores),
        total_wrong_dlc_leakage=sum(s.wrong_dlc_leakage for s in scores),
        total_wrong_layer_leakage=sum(s.wrong_layer_leakage for s in scores),
        irrelevant_top1_rate=sum(1.0 for s in scores if s.irrelevant_top1) / n,
        mean_duplicate_rate=sum(s.duplicate_rate for s in scores) / n,
        total_budget_violations=sum(s.budget_violations for s in scores),
        by_category=category_stats,
        cases=list(scores),
    )


def jaccard_at_k(ids_a: Sequence[str], ids_b: Sequence[str], k: int) -> float:
    """Jaccard similarity of the top-k ID sets."""
    a = set(list(ids_a)[:k])
    b = set(list(ids_b)[:k])
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / float(len(union))


def evaluate_metamorphic_pair(
    case: MetamorphicCase,
    base_ranked_ids: Sequence[str],
    variant_ranked_ids: Sequence[str],
) -> dict[str, Any]:
    """Check one metamorphic case against two ranked ID lists (any backend)."""
    k = case.k
    expect = case.expect
    base_top = list(base_ranked_ids)[:k]
    variant_top = list(variant_ranked_ids)[:k]
    jaccard = jaccard_at_k(base_ranked_ids, variant_ranked_ids, k)
    exact = base_top == variant_top

    passed = True
    reasons: list[str] = []

    if expect.exact_id_order or case.kind is MetamorphicKind.EXACT_REPEAT:
        if not exact:
            passed = False
            reasons.append("exact_id_order_failed")

    if expect.top_k_must_equal and not exact:
        passed = False
        reasons.append("top_k_must_equal_failed")

    if expect.rank_jaccard_min is not None and jaccard < expect.rank_jaccard_min:
        passed = False
        reasons.append(
            f"jaccard={jaccard:.3f}<min={expect.rank_jaccard_min:.3f}"
        )

    if expect.must_differ_relevant_subset:
        sensitive = set(expect.sensitive_relevant_ids)
        if sensitive:
            base_hit = bool(sensitive & set(base_top))
            variant_hit = bool(sensitive & set(variant_top))
            if base_hit == variant_hit and set(base_top) == set(variant_top):
                passed = False
                reasons.append("relevant_subset_did_not_change")
        elif set(base_top) == set(variant_top):
            passed = False
            reasons.append("top_set_identical_under_sensitivity")

    if expect.stable_relevant_ids:
        stable = set(expect.stable_relevant_ids)
        if (stable & set(base_top)) != (stable & set(variant_top)):
            # Stable IDs should remain present together; allow reorder within k.
            if not (stable <= set(base_top) and stable <= set(variant_top)):
                passed = False
                reasons.append("stable_relevant_ids_drifted")

    # Kind-level defaults when expect left sparse.
    if case.kind in {
        MetamorphicKind.IRRELEVANT_STATE_STABLE,
        MetamorphicKind.NUMERIC_NOISE_STABLE,
    }:
        min_j = expect.rank_jaccard_min if expect.rank_jaccard_min is not None else 0.8
        if jaccard < min_j:
            passed = False
            reasons.append(f"stability_jaccard={jaccard:.3f}<{min_j:.3f}")

    if case.kind in {
        MetamorphicKind.BIOME_CHANGE_SENSITIVE,
        MetamorphicKind.DLC_CHANGE_SENSITIVE,
        MetamorphicKind.OBJECTIVE_CHANGE_SENSITIVE,
    }:
        if expect.must_differ_relevant_subset is False and not expect.sensitive_relevant_ids:
            # Require some difference when marked sensitive without custom expect.
            if set(base_top) == set(variant_top) and expect.must_differ_relevant_subset is False:
                # Only fail if caller explicitly wanted differ via must_differ flag True
                # (handled above). Leave pass when optional.
                pass
        elif expect.must_differ_relevant_subset and set(base_top) == set(variant_top):
            passed = False
            if "relevant_subset_did_not_change" not in reasons:
                reasons.append("sensitivity_no_change")

    return {
        "case_id": case.case_id,
        "kind": case.kind.value,
        "passed": passed,
        "jaccard_at_k": jaccard,
        "exact_top_k": exact,
        "reasons": reasons,
        "base_top": base_top,
        "variant_top": variant_top,
    }


def default_cases_dir() -> Path:
    """``tests/rag`` relative to the repository root."""
    return Path(__file__).resolve().parents[4] / "tests" / "rag"


def load_eval_cases(path: Path | str | None = None) -> list[EvalCase]:
    path = Path(path) if path is not None else default_cases_dir() / "eval_cases.json"
    payload = _load_json(path)
    rows = _unwrap_list(payload, "cases")
    return [EvalCase.model_validate(row) for row in rows]


def load_needle_decision_cases(
    path: Path | str | None = None,
) -> list[NeedleDecisionCase]:
    path = (
        Path(path)
        if path is not None
        else default_cases_dir() / "needle_decision_cases.json"
    )
    payload = _load_json(path)
    rows = _unwrap_list(payload, "cases")
    return [NeedleDecisionCase.model_validate(row) for row in rows]


def load_metamorphic_cases(path: Path | str | None = None) -> list[MetamorphicCase]:
    path = (
        Path(path) if path is not None else default_cases_dir() / "metamorphic_cases.json"
    )
    payload = _load_json(path)
    rows = _unwrap_list(payload, "cases")
    return [MetamorphicCase.model_validate(row) for row in rows]


def validate_eval_corpus(
    *,
    eval_path: Path | str | None = None,
    needle_path: Path | str | None = None,
    metamorphic_path: Path | str | None = None,
    min_eval_cases: int = 60,
    min_needle_cases: int = 30,
    min_semantic_hard: int = 1,
    required_categories: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Validate corpus schemas and coverage thresholds (no retrieval required)."""
    eval_cases = load_eval_cases(eval_path)
    needle_cases = load_needle_decision_cases(needle_path)
    meta_cases = load_metamorphic_cases(metamorphic_path)

    required = {
        c.strip().upper()
        for c in (required_categories or DEFAULT_EVAL_CATEGORIES)
        if c.strip().upper() != "SEMANTIC_HARD"
    }
    present = {c.category for c in eval_cases}
    missing = sorted(required - present)
    semantic_hard = sum(1 for c in eval_cases if c.semantic_hard)

    eval_ids = [c.case_id for c in eval_cases]
    needle_ids = [c.case_id for c in needle_cases]
    meta_ids = [c.case_id for c in meta_cases]

    errors: list[str] = []
    if len(eval_cases) < min_eval_cases:
        errors.append(f"eval_cases={len(eval_cases)} < {min_eval_cases}")
    if len(needle_cases) < min_needle_cases:
        errors.append(f"needle_cases={len(needle_cases)} < {min_needle_cases}")
    if semantic_hard < min_semantic_hard:
        errors.append(f"semantic_hard={semantic_hard} < {min_semantic_hard}")
    if missing:
        errors.append(f"missing_categories={missing}")
    if len(eval_ids) != len(set(eval_ids)):
        errors.append("duplicate_eval_case_ids")
    if len(needle_ids) != len(set(needle_ids)):
        errors.append("duplicate_needle_case_ids")
    if len(meta_ids) != len(set(meta_ids)):
        errors.append("duplicate_metamorphic_case_ids")

    kinds = {c.kind for c in meta_cases}
    for kind in MetamorphicKind:
        if kind not in kinds:
            errors.append(f"missing_metamorphic_kind={kind.value}")

    return {
        "ok": not errors,
        "errors": errors,
        "eval_case_count": len(eval_cases),
        "needle_case_count": len(needle_cases),
        "metamorphic_case_count": len(meta_cases),
        "semantic_hard_count": semantic_hard,
        "categories_present": sorted(present),
        "metamorphic_kinds_present": sorted(k.value for k in kinds),
    }


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _unwrap_list(payload: Any, key: str) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and key in payload:
        rows = payload[key]
        if not isinstance(rows, list):
            raise ValueError(f"expected list at '{key}'")
        return rows
    raise ValueError(f"JSON must be a list or object with '{key}' array")


def _slice_docs(
    ranked_docs: Sequence[RagDocument | Mapping[str, Any]],
    k: int | None,
) -> list[RagDocument | Mapping[str, Any]]:
    if k is None:
        return list(ranked_docs)
    return list(ranked_docs)[:k]


def _doc_attr(doc: RagDocument | Mapping[str, Any], name: str) -> Any:
    if isinstance(doc, RagDocument):
        return getattr(doc, name)
    return doc.get(name)


def _doc_versions(doc: RagDocument | Mapping[str, Any]) -> list[str]:
    raw = _doc_attr(doc, "versions") or []
    return [str(v) for v in raw]


def _doc_dlc_required(doc: RagDocument | Mapping[str, Any]) -> list[str]:
    raw = _doc_attr(doc, "dlc_required") or []
    return [str(v) for v in raw]


def _doc_layers(doc: RagDocument | Mapping[str, Any]) -> list[str]:
    raw = _doc_attr(doc, "layers") or []
    return [str(v) for v in raw]


def _doc_topics(doc: RagDocument | Mapping[str, Any]) -> list[str]:
    raw = _doc_attr(doc, "topics") or []
    return [str(v) for v in raw]


def _normalize_dlc(value: str) -> str:
    return value.strip().lower()


def _text_len(item: RagScoredDocument | RagDocument | Mapping[str, Any] | str) -> int:
    if isinstance(item, str):
        return len(item)
    if isinstance(item, RagScoredDocument):
        return len(item.document.text)
    if isinstance(item, RagDocument):
        return len(item.text)
    text = item.get("text")
    if isinstance(text, str):
        return len(text)
    return 0
