# Knowledge Base Status (KB-INTEGRATION-01)

Updated: 2026-09-23  
Primary tracker: [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md) (`kb_integration_01`)  
Corpus snapshot: [`artifacts/kb_integration/phase0_snapshot.json`](../artifacts/kb_integration/phase0_snapshot.json)

## Corpus

| Field | Value |
|-------|-------|
| Root | `research/rimworld_kb` |
| kb_version | `1.0.1-extract-integration` |
| Target RimWorld | 1.5.4063 |
| Retrieval cards | 303 |
| Sources | 190 |
| Corpus fingerprint | `2e8e762e8d39c43275c86384f86f36a1b37516ed179eaf8ee0d77845244bebbf` |
| Canaries | SRC-000183, SRC-000190, MECH-FOOD-0008, STRAT-FOOD-0004, CARD-0301..0303 present |

## Twelve status rows

| ID | Item | Status |
|----|------|--------|
| KB01 | Corpus validate (`validate_kb.py`) | **PASS** |
| KB02 | Loader / classify / version·DLC·modded filters | **PASS** |
| KB03 | Deterministic retriever + canaries K0501–K0510 | **PASS** |
| KB04 | Context sanitizer + hard budgets + injection wrapper | **PASS** |
| KB05 | KnowledgeService + CLI `kb status\|validate\|compile\|query\|smoke` | **PASS** |
| KB06 | Grand / Commander / Needle adapters | **PASS** |
| KB07 | Ledger `knowledge_retrievals` (additive) | **PASS** |
| KB08 | Mode gate OFF / SHADOW / ACTIVE (K12/K13) | **PASS** offline |
| KB09 | Default runtime mode | **SHADOW** (`KB_MODE=shadow`) |
| KB10 | LIVE_SHADOW | **NOT_STARTED** |
| KB11 | LIVE_ACTIVE | **NOT_STARTED** |
| KB12 | LIVE_KB_SMOKE | **PENDING** |

## Layer injection defaults

| Layer | KB enabled flag | Inject when |
|-------|-----------------|-------------|
| Grand | `kb_grand_enabled=true` | `KB_MODE=active` only |
| Commander | `kb_commander_enabled=true` | `KB_MODE=active` only |
| Needle | `kb_needle_enabled=true` | `KB_MODE=active` only (budget ≤350 chars) |
| Reflex | — | **No KB dependency** |

## Gaps (accepted)

- Standalone `artifacts/kb_integration/retrieval_eval.json` / `KB_INTEGRATION_01_REPORT.md` / full `docs/KNOWLEDGE_BASE_INTEGRATION.md` were not finished as a separate Phase 3 pack; RAG-INTEGRATION-02 ran the broader offline gate and documents hybrid overlay separately.
- `retrieval_id` not propagated into `ActionIntent`.
- OTHER-class cards remain in the active set by design when unresolved.
- 1.6 / MODDED exclusion paths are fixture-tested only (live corpus is all 1.5).

## Related

- Hybrid RAG overlay status: [`docs/RAG_INTEGRATION_STATUS.md`](RAG_INTEGRATION_STATUS.md)
- RAG full report: [`artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md`](../artifacts/rag_integration/RAG_INTEGRATION_02_REPORT.md)
