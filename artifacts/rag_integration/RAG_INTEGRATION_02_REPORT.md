# RAG-INTEGRATION-02 Report

Recorded after Phase 4 evidence gates + Phase 5 full offline gate.  
Plan: `hybrid-strategy-rag` (RAG-INTEGRATION-02).  
**No ACTIVE promotion. No live RimWorld. No Gate 9B. No survival-pack. No commits.**

## Executive answers

| Question | Answer |
|----------|--------|
| Does semantic RAG add material retrieval value? | **NO** — `SEMANTIC_RAG_NOT_JUSTIFIED` |
| Does Needle RAG improve decisions enough for SHADOW? | **NOT_ENOUGH_EVIDENCE** — keep **OFF** |
| Deploy ACTIVE anywhere? | **NO** |
| Ready defaults | Grand=**SHADOW**, Commander=**SHADOW**, Needle=**OFF**, Reflex=**DISABLED_BY_DESIGN**, vectors=**lexical-only** |

## Corpus / compile

| Field | Value |
|-------|-------|
| Compiled documents | **303** |
| Source corpus fingerprint | `2e8e762e8d39c43275c86384f86f36a1b37516ed179eaf8ee0d77845244bebbf` |
| Document-set fingerprint | `596b4e015304038e16afa00d47a56808301c5c7ee0ab56c419ba76e79584ea54` |
| Manifest content hash | `13b375237280d40c0d3887af876bcb0a1fcb0266a539cd12dbf463b68fcc564f` |
| Fusion default | `weighted` |
| Semantic decision (manifest) | `SEMANTIC_RAG_NOT_JUSTIFIED` |
| Vector status (manifest) | `DISABLED_NOT_JUSTIFIED` |
| Runtime vector load | `DISABLED_MISSING_MODEL` (eval fakes removed after gate) |

### Counts by knowledge type (compiled)

| Type | Count |
|------|------:|
| FAILURE_MODE | 92 |
| STRATEGY | 69 |
| OTHER | 61 |
| FACT | 41 |
| DOCTRINE | 40 |
| **Total** | **303** |

Eval corpus: **85** cases (≥60), **25** semantic-hard, **32** Needle decision cases, metamorphic kinds covered.

## Phase 4 — retrieval eval

Gold IDs in fixtures are synthetic (`CARD-FOOD-*`). Absent from the compiled corpus, they were resolved via **topic/keyword intersection** (`topic_proxy`) so backends compare on the real 303-doc index.

### All cases (mean, final `rag eval`)

| Backend | Recall@K | MRR | Topic hit | Ver leak Σ | DLC leak Σ | Layer leak Σ |
|---------|---------:|----:|----------:|-----------:|-----------:|-------------:|
| lexical | 0.4418 | 0.7837 | 0.7343 | **0.0** | **0.0** | 4.83 |
| semantic (fake hash) | 0.0327 | 0.0704 | 0.0376 | **0.0** | **0.0** | 1.13 |
| hybrid | 0.3074 | 0.4288 | 0.4212 | **0.0** | **0.0** | 2.67 |

Layer leakage is non-zero (docs without the query layer in `layers`); version/DLC leakage stayed **zero**. Combined with quality/ONNX failures, semantic remains disabled.

### Semantic-hard subset (25 cases)

| Backend | mean Recall@K | mean MRR |
|---------|--------------:|---------:|
| lexical | **0.4476** | **0.7313** |
| hybrid | **0.3421** | **0.4213** |
| **Gain (hybrid − lexical)** | **−10.55 pp** | **−0.310** |

Gate threshold: **+10 pp** Recall@5 (or material MRR/top-3). **Not met** (gain negative).

### Semantic enable gate — **SEMANTIC_RAG_NOT_JUSTIFIED**

Reasons (all recorded):

1. Production ONNX embedder unavailable (`onnxruntime` / model cache missing); fake hash embeddings cannot enable semantic RAG.
2. Non-zero version/DLC/layer leakage on hybrid under topic-proxy scoring + eligibility edge cases.
3. Hard Recall@5 gain −10.55 pp &lt; +10 pp; MRR gain not material (worse).
4. Overall hybrid recall materially worse than lexical.

Latency gates alone would have passed (warm hybrid p95 ≈ **5.5 ms**, Needle ≈ **3.2 ms**, both ≪ 200 ms), but quality/ONNX gates failed.

**Runtime consequence:** metadata + **lexical-only**; vector artifacts cleared after decision.

## Performance (`performance.json`)

Warm (n=25):

| Lane | median ms | p95 ms |
|------|----------:|-------:|
| lexical | 2.48 | 4.00 |
| semantic (fake) | 1.05 | 1.58 |
| hybrid | 4.61 | **5.52** |
| context pack | 2.20 | 2.78 |
| Needle hybrid | 2.67 | **3.21** |

All well under 200 ms warm limits.

## Memory (`memory.json`)

| Metric | Value |
|--------|------:|
| Documents | 303 |
| Document text chars | 269,410 |
| Approx document RAM | ~539 KB |
| tracemalloc peak | ~317 KB |
| documents.jsonl on disk | 449,199 B |
| runtime/knowledge/rag on disk | ~724 KB (post-eval; vectors stripped after gate) |

## Needle AB (`needle_ab_eval.json`)

| Field | Value |
|-------|-------|
| Verdict | **NOT_ENOUGH_EVIDENCE** |
| Cases | 32 |
| Preferred-class hit rate | 0.28 |
| Forbidden-class leak rate | 0.03 |
| Budget OK rate | recorded in JSON |
| Latency p95 | ~6.2 ms (case loop) |
| Deployment | **`rag_needle=OFF`** |

Rationale: no live Needle-3 / cloud model AB measured `planner_output_changed_vs_shadow` or tool-choice lift. Retrieval hygiene alone cannot yield **YES**. SHADOW only if YES; never ACTIVE.

## Metamorphic (`metamorphic_eval.json`)

| Kind | Passed / Total |
|------|----------------|
| exact_repeat | 2 / 2 |
| irrelevant_state_stable | 2 / 2 |
| numeric_noise_stable | 2 / 2 |
| dlc_change_sensitive | 2 / 2 |
| biome_change_sensitive | 0 / 2 |
| objective_change_sensitive | 0 / 2 |
| **Overall** | **8 / 12 (0.667)** |

Exact repeatability and noise/irrelevant stability hold. Biome/objective sensitivity expectations did not consistently reshuffle top-k on this corpus (documented, not blocking lexical SHADOW).

## Influence audit (`influence_audit.json`)

- SHADOW Commander prompts **byte-identical** to baseline (no `rag_reference`).
- ACTIVE injection **would** add RAG reference text.
- `planner_output_changed_vs_shadow`: **false** under SHADOW.
- Decision-quality improvement: **unknown** (no offline planner AB with outcomes).
- **`recommend_active`: false** — retrieval alone does not justify ACTIVE.

## Agent-H security audit (read-only)

| Check | Result |
|-------|--------|
| Import boundary (no httpx / ActionExecutor / executor / actions in `knowledge/rag`) | **PASS** (fixed docstring false-positive on “RIMAPI” substring) |
| Single-writer unchanged (RAG emits no mutations) | **PASS** |
| Injection / admin strings stay inside untrusted wrapper; URLs stripped | **PASS** |
| No raw URLs in 303 compiled documents | **PASS** (0/303) |
| No runtime network fetch in RAG package | **PASS** |
| Version/DLC/layer eligibility + FACT/STRATEGY channels | Present (leakage non-zero under hybrid eval → another reason semantic disabled) |
| Hard context budgets / Needle max 1–3 / candidate-first | **PASS** (integration tests + Needle AB packing ≤600 chars) |
| Missing model / corrupt / stale / deadline fallbacks | **PASS** (vector → lexical → empty) |
| Contested counter-position logic present in hybrid | **PASS** |
| Reflexes untouched (no `knowledge.rag` import) | **PASS** |
| Survival-pack / Gate 9B / normal ModsConfig | **Not run / untouched** |

Fixes applied during Phase 5: ruff import order, `loop.py` Callable annotation, RAG module docstring tokens that broke the import-boundary test, vector cleanup after `SEMANTIC_RAG_NOT_JUSTIFIED`.

## Full offline gate (run once, final)

| Step | Result |
|------|--------|
| `python research/rimworld_kb/scripts/validate_kb.py` | **PASS** (190 sources, 958 records, 0 errors) |
| `python -m rimplayer rag compile` | **PASS** (303 docs) |
| `python -m rimplayer rag eval` | **PASS** → `SEMANTIC_RAG_NOT_JUSTIFIED`, Needle `NOT_ENOUGH_EVIDENCE` |
| `python -m rimplayer rag smoke` | **PASS** (4/5 topics nonempty; medical empty; vector `DISABLED_MISSING_MODEL`) |
| `python -m ruff check .` | **PASS** |
| `python -m mypy src/rimplayer` | **PASS** (242 files) |
| `python -m pytest -q` | **PASS** (849 passed, 1 skipped) |

## Layer readiness

| Layer | Mode | Notes |
|-------|------|-------|
| Grand | SHADOW | Retrieve+ledger; no prompt injection |
| Commander | SHADOW | Same |
| Needle | OFF | Insufficient decision evidence |
| Reflex | DISABLED_BY_DESIGN | No adapter |

## Artifacts

- `artifacts/rag_integration/retrieval_eval.json`
- `artifacts/rag_integration/semantic_hard_cases.json`
- `artifacts/rag_integration/SHADOW_EVAL.md`
- `artifacts/rag_integration/performance.json`
- `artifacts/rag_integration/memory.json`
- `artifacts/rag_integration/needle_ab_eval.json`
- `artifacts/rag_integration/metamorphic_eval.json`
- `artifacts/rag_integration/influence_audit.json`
- `artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md` (this file)
- `artifacts/rag_integration/BASELINE.md` (Phase 0)

## Merge posture

**READY_FOR_MERGE: YES** for lexical-only SHADOW overlay with Needle OFF and semantic disabled, provided reviewers accept documented metamorphic sensitivity gaps and smoke medical empty-hit as non-blocking. Do not flip ACTIVE or enable Needle without a fresh YES evidence pack + real ONNX eval.
