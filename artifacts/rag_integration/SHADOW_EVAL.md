# RAG SHADOW evaluation (Phase 4)

Defaults unchanged: Grand=SHADOW, Commander=SHADOW, Needle=OFF. No ACTIVE promotion from this gate.

## Corpus

- Eval cases: 85
- Semantic-hard subset: 25
- Embedding mode: `fake_hash`
- Vector compile: `{"document_count": 303, "dimension": 32, "row_map_fingerprint": "016d18615528b9ca33798336e6ff838f0bcbb098a8a40b0d918082ce329d9544", "embedding_model_id": "fake/deterministic-hash"}`

## Retrieval (all cases)

| Backend | Recall@K | MRR | Topic hit | Ver leak | DLC leak | Layer leak |
|---------|---------:|----:|----------:|---------:|---------:|-----------:|
| lexical | 0.4418 | 0.7837 | 0.7343 | 0.0000 | 0.0000 | 4.8333 |
| semantic | 0.0327 | 0.0704 | 0.0376 | 0.0000 | 0.0000 | 1.1333 |
| hybrid | 0.3074 | 0.4288 | 0.4212 | 0.0000 | 0.0000 | 2.6667 |

## Semantic-hard subset

| Backend | Recall@K | MRR | Topic hit |
|---------|---------:|----:|----------:|
| lexical | 0.4476 | 0.7313 | 0.5900 |
| semantic | 0.0753 | 0.1367 | 0.0560 |
| hybrid | 0.3421 | 0.4213 | 0.3520 |

## Semantic enable gate

- **Decision:** `SEMANTIC_RAG_NOT_JUSTIFIED`
- Hard Recall@5 gain: -10.55 pp (threshold +10 pp)
- Hard MRR gain: -0.3100
- Leakage zero: False
- Hybrid p95: 5.52 ms (limit 200.0)
- Needle p95: 3.21 ms (limit 200.0)

Reasons:

- production ONNX embedder unavailable; fake/hash embeddings cannot enable semantic RAG
- non-zero version/DLC/layer leakage on hybrid
- hard Recall@5 gain -0.1055 < 0.1 and MRR gain -0.3100 not material
- overall hybrid recall materially worse than lexical

## Needle AB

- Verdict: **NOT_ENOUGH_EVIDENCE**
- Deployment: `rag_needle=off`

- No live Needle-3 / cloud model AB harness was available to measure planner_output_changed_vs_shadow or tool-choice lift.
- Retrieval hygiene recorded for candidate-first cases only.
- Default remains rag_needle=OFF; SHADOW requires YES.

## Metamorphic

- Passed 8/12 (rate 0.667)

## Performance (warm)

- Hybrid p95: 5.52 ms
- Needle hybrid p95: 3.21 ms

## Influence audit

- SHADOW keeps prompts byte-stable without RAG injection. ACTIVE would inject reference text, but no offline harness measured improved objective/candidate/hold decisions. Retrieval alone does not justify ACTIVE.
- recommend_active: False

