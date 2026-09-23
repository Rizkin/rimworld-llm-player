# COLONY-INTELLIGENCE-01 / WAVE 3 Agent K — SHARED_CHANGE_REQUESTS
#
# Agent K implemented intelligence-local synthesis, RAG query surfaces, and
# Grand/Commander/Needle brief builders. Did NOT edit loop/grand_strategy/planner/
# needle/ledger/dashboard. Coordinator: apply shared wiring when merging WAVE 3.

## SCR-INTEL-K-001 — Package merge surface (applied additively by Agent K)
`models/__init__.py` now co-exports WAVE 1–2 + WAVE 3 (`briefs`, `bundle`, `synthesis`).
`analyzers/__init__.py` exports `synthesize`.
Prefer leaf imports:
- `rimplayer.intelligence.analyzers.synthesis`
- `rimplayer.intelligence.context`
- `rimplayer.intelligence.rag_queries`
Re-apply coalesce if a sibling agent overwrites `__init__.py`.

## SCR-INTEL-K-002 — GameLoop / Grand / Commander wiring (do NOT apply in Agent K)
1. After FULL_STARTUP intel dossiers exist, build `IntelligenceBundle` from collectors/analyzers.
2. `synth = synthesize(bundle)`.
3. Persist via `IntelligenceStore.persist_synthesis(meta=…, summary=synth.model_dump(mode="json"))`.
4. `grand_q = grand_rag_query(synth, bundle=bundle)` then existing `RagService.retrieve` (SHADOW).
5. `grand_brief = build_grand_startup_brief(bundle, synthesis=synth, kb_reference_ids=…)`.
6. Feed `grand_brief.text` (or structured sections) into Grand Strategist **instead of** / alongside
   legacy `GrandStrategyDossier` compaction — doctrine output only (no ActionIntent).
7. On Commander boundary: `commander_brief = build_commander_brief(...)`;
   `commander_rag_query(...)`; pass objectives as semantic intents to existing planner path.
8. Needle: `build_needle_compact_brief(...)` only — **do not** call `needle_rag_query`
   (always None / OFF per K001–K007).
9. Baseline: if `grand_brief.baseline_fallback`, keep existing `baseline_grand_doctrine(...)`.

## SCR-INTEL-K-003 — RagQueryBuilder extension (optional, coordinator)
Additive method on `knowledge/rag/query_builder.py`:
`from_intelligence_synthesis(synthesis, *, layer, bundle=None)` → delegate to
`rimplayer.intelligence.rag_queries.rag_query_from_synthesis`.
Until then, loop imports `rag_queries` directly.

## SCR-INTEL-K-004 — Failure classes
New codes in `intelligence/diagnostics.py`:
`INTEL_SYNTHESIS_DEGRADED`, `INTEL_BRIEF_BUDGET_EXCEEDED`,
`INTEL_BRIEF_BASELINE_FALLBACK`, `INTEL_RAG_NEEDLE_OFF`.

## SCR-INTEL-K-005 — Dashboard (WAVE 4 / Agent L)
Surface synthesis SWOT counts, brief freshness, degraded_domains, KB reference ids.
Never show full cell grids or hediff dumps.

## SCR-INTEL-K-006 — Security / architecture
Confirm intelligence package still has zero ActionExecutor / Transport mutation imports.
Briefs must not carry raw `/api/v1` routes or arbitrary coordinates.
