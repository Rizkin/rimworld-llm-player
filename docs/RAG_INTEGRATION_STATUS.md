# RAG Integration Status (RAG-INTEGRATION-02)

Updated: 2026-09-23  
Primary tracker: [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md) (`rag_integration_02`)  
Full report: [`artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md`](../artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md)

## Executive posture

| Question | Answer |
|----------|--------|
| Semantic RAG material improvement? | **NO** — `SEMANTIC_RAG_NOT_JUSTIFIED` |
| Needle RAG decision improvement? | **NOT_ENOUGH_EVIDENCE** — stay **OFF** |
| Deploy ACTIVE? | **NO** |
| Offline gate | **PASS** (849 pytest / mypy 242 / ruff / validate_kb / rag compile·eval·smoke) |

## Layer readiness

| Layer | Mode | Notes |
|-------|------|-------|
| Grand | **SHADOW** | Retrieve + `rag_retrievals`; no prompt inject |
| Commander | **SHADOW** | Same |
| Needle | **OFF** | Candidate-first path exists; not enabled |
| Reflex | **DISABLED_BY_DESIGN** | No adapter / no imports |

## Runtime defaults

| Setting | Value |
|---------|-------|
| `rag_mode` | shadow (ceiling) |
| `rag_grand` / `rag_commander` | shadow |
| `rag_needle` | off |
| Vector / semantic | disabled (`DISABLED_NOT_JUSTIFIED` / `DISABLED_MISSING_MODEL`) |
| Lexical | BM25 + existing index eligibility (version hard; DLC at retrieve) |

## Compile / fingerprints

| Field | Value |
|-------|-------|
| Documents | 303 |
| Source corpus fp | `2e8e762e…` |
| Document-set fp | `596b4e015304038e16afa00d47a56808301c5c7ee0ab56c419ba76e79584ea54` |
| Fusion default | weighted |

## Evidence snapshot

| Metric | Lexical | Hybrid |
|--------|--------:|-------:|
| Recall@K (all) | 0.442 | 0.307 |
| MRR (all) | 0.784 | 0.429 |
| Hard Recall gain | — | **−10.55 pp** (need ≥ +10) |
| Ver / DLC leak | 0 / 0 | 0 / 0 |
| Warm hybrid p95 | — | ~5.5 ms (≪ 200 ms) |

Metamorphic: 8/12. Influence: SHADOW prompts byte-identical → `recommend_active=false`.

## CLI

```text
python -m rimplayer rag status
python -m rimplayer rag compile
python -m rimplayer rag query ...
python -m rimplayer rag eval
python -m rimplayer rag smoke
```

## Do not

- Auto-promote ACTIVE
- Enable Needle without a YES decision AB
- Re-enable semantic without real ONNX MiniLM + gate pass
- Touch survival-pack / Gate 9B / normal ModsConfig for RAG work

## Next (optional, not campaign-blocking)

1. Install optional `[rag]` extra + cache `Xenova/all-MiniLM-L6-v2` quantized ONNX; re-run `rag eval`.
2. Needle planner AB if reconsidering `rag_needle=shadow`.
3. Campaign next step: STOP — awaiting explicit operator GO for SOAK50 (see `IMPLEMENTATION_STATUS.md` `next_exact_step` / ERROR_LOG §26). RAG modes for soak remain Grand+Commander SHADOW, Needle OFF, vector OFF.
