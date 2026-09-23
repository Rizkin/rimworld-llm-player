# RAG-INTEGRATION-02 — Baseline (Phase 0)

Recorded: 2026-09-23  
Source plan: `hybrid-strategy-rag` (RAG-INTEGRATION-02)  
Audit scope: R001–R006 against existing KB-INTEGRATION-01 substrate

## R001 — Existing KB package inventory

| Component | Path | Status |
|-----------|------|--------|
| Loader | `src/rimplayer/knowledge/loader.py` | Present — version/DLC/modded filters, fingerprint |
| Models | `src/rimplayer/knowledge/models.py` | Present — KnowledgeCard/Query/Hit/Bundle/Status |
| Index | `src/rimplayer/knowledge/index.py` | Present — topic/keyword/entity/strategy indexes |
| Retriever | `src/rimplayer/knowledge/retriever.py` | Present — deterministic keyword retriever (baseline A) |
| Context builder | `src/rimplayer/knowledge/context.py` | Present — hard-budgeted prompt packing + sanitizer |
| Security | `src/rimplayer/knowledge/security.py` | Present |
| Service | `src/rimplayer/knowledge/service.py` | Present — load/retrieve/status/reload |
| Grand adapter | `src/rimplayer/knowledge/adapters/grand.py` | Present |
| Commander adapter | `src/rimplayer/knowledge/adapters/commander.py` | Present |
| Needle adapter | `src/rimplayer/knowledge/adapters/needle.py` | Present |
| Diagnostics / CLI | `diagnostics.py`, `cli.py`; registered in `rimplayer.cli` | Present — `kb status\|validate\|compile\|query\|smoke` |
| Telemetry | `knowledge_retrievals` ledger shape + failure categories | Present (Phase 2 wiring) |
| Modes | `KbMode` OFF/SHADOW/ACTIVE; default SHADOW | Present |
| YAML strategy library | `knowledge/library.py` (legacy, separate channel) | Present; not the RAG primary unit |

**R002:** Do not duplicate the deterministic retriever — RAG lexical lane extends it (BM25 + existing index signals).

## R003 — Corpus validate

```text
python research/rimworld_kb/scripts/validate_kb.py
→ RESULT: PASS
Sources indexed: 190
Records with IDs: 958
Warnings: 0  Errors: 0
```

## R004 — `kb status`

```text
python -m rimplayer kb status
→ KB mode: shadow
→ Target: RimWorld 1.5.4063
→ Loaded: True
→ Cards loaded: 303
→ Sources: 190
→ Exclusions (version/DLC/modded): 0 / 0 / 0
→ Invalid source refs / records: 0 / 0
```

Focused KB tests (Phase 0 surface + service + diagnostics): **14 passed**.

## R005 — Counts, version, DLC, fingerprints

| Field | Value |
|-------|-------|
| KB root | `research/rimworld_kb` |
| kb_version | `1.0.1-extract-integration` |
| target_rimworld_version | `1.5.4063` |
| DLCs (master_index) | Core, Royalty, Ideology, Biotech, Anomaly |
| mechanics | 151 |
| entities | 180 |
| strategies | 106 |
| playbooks | 62 |
| failure_modes | 139 |
| doctrines | 17 |
| retrieval_cards | **303** |
| biomes | 8 |
| storytellers | 4 |
| sources | **190** |
| **corpus fingerprint** (SHA256 over seven runtime files) | `2e8e762e8d39c43275c86384f86f36a1b37516ed179eaf8ee0d77845244bebbf` |

### Per-file SHA256 (seven runtime files)

| Relpath | SHA256 |
|---------|--------|
| `master_index.json` | `cd1393740acb52232c3f91af380cfaae79ce224e61277f459f6c65b5ac8ef865` |
| `retrieval/retrieval_cards.jsonl` | `672f89a2fe4bd3d8d42d9d5a60264851a8af0c49f6b57793fff84a8e69811d35` |
| `retrieval/topic_index.json` | `472cb4390a4246d1d4c98785a7a8e947beb62c61eb713c28a361d265504ce235` |
| `retrieval/keyword_index.json` | `0e092b72f35249c73c2a57e01c77ac08b4007833e5bf9dda648a57b6f841e465` |
| `retrieval/entity_index.json` | `9fe2a3c5ab429bf29326b83b3554669bd58c7a17a13485b7ab94e8f64f37607f` |
| `retrieval/strategy_index.json` | `504aa492cf4c5e67e6e3b26c93de85a47b58406cb22ef6ec5a09fdf43bf92207` |
| `sources/source_index.json` | `562688ca6b679abcc12b44536ad01ae7433472bbb4b71c32cdf40d91addecd7b` |

Matches `artifacts/kb_integration/phase0_snapshot.json` (KB-INTEGRATION-01 Phase 0).

Notes from corpus:

- All cards/records use `versions=["1.5"]`; zero 1.6 / MODDED_ONLY entries in the live corpus (exclusion paths covered by `tests/knowledge/fixtures/mini_kb`).
- Cards often use `dlc_required:["Core"]` for no-DLC; loader normalizes Core away. DLC eligibility is runtime-filtered.
- Embeddings manifest exists but `embeddings_generated: false` — no vector assets yet (RAG Agent C territory).

## R006 — Current retrieval capabilities (pre-RAG)

- **Primary unit:** retrieval cards (303), not raw scraped pages.
- **Retrieval:** deterministic keyword/topic/entity/strategy index scoring via `KnowledgeRetriever` + `KnowledgeIndex`.
- **Filtering:** version, active DLC, layer, knowledge class channels (FACT / STRATEGY / PLAYBOOK / FAILURE_MODE / DOCTRINE).
- **Context:** hard per-layer char budgets; sanitizer strips URLs/injection; FACT vs STRATEGY channels preserved.
- **Modes:** `KB_MODE=shadow` default — retrieve/persist without changing planner prompts until ACTIVE.
- **Layers wired:** Grand, Commander, Needle adapters; **Reflex** has KB adapter rules but RAG must not depend on Reflex.
- **CLI:** `python -m rimplayer kb status|validate|compile|query|smoke`.
- **Perf fixture (mini):** `artifacts/kb_integration/perf.json` — cold load ~0.35 ms, retrieval median ~0.06 ms on mocked mini corpus (not full 303-card live bench).

## KB-INTEGRATION-01 Phase 3 (as of RAG-02 close)

Standalone KB Phase 3 pack (`retrieval_eval.json`, `KB_INTEGRATION_01_REPORT.md`, full integration docs) was **not** finished as a separate deliverable. Status is tracked in:

- [`docs/KNOWLEDGE_BASE_STATUS.md`](../docs/KNOWLEDGE_BASE_STATUS.md)
- [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md) → `kb_integration_01`

RAG-INTEGRATION-02 completed the broader offline gate and hybrid overlay; see [`docs/RAG_INTEGRATION_STATUS.md`](../docs/RAG_INTEGRATION_STATUS.md).

Accepted KB gaps unchanged: `retrieval_id` not on `ActionIntent`; OTHER-class cards; 1.6/MODDED fixture-only.

## Cleanup performed this phase

- Removed accidental exploratory artifact `artifacts/kb_integration/_mission_extract.txt`.
- Research corpus under `research/rimworld_kb/` **not** rewritten.

## Phase 0 RAG surface added (for Phase 1 agents)

- Package: `src/rimplayer/knowledge/rag/` — models + protocols + `__init__` exports.
- Config: `RagMode` + per-layer defaults Grand/Commander=SHADOW, Needle=OFF; fusion/top-N/K/budgets/deadlines/embedding path fields; optional `rag` extra in `pyproject.toml`.
- Tests/factories: `tests/rag/`.
