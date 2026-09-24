# ACTIVE FEATURE INVENTORY — Phase 1

- **Branch:** `refactor/active-core-01` @ `49e008a` (base integration `0416c15`)
- **Generated:** 2026-09-24T05:36:00Z
- **Scope:** inventory only — no `git mv`, no archive moves, no `PROJECT_STATE.md`, no live RimWorld

## Counts by classification

| Classification | Count |
|---|---:|
| `ACTIVE_SUPPORT` | 4 |
| `ACTIVE_VALIDATION` | 11 |
| `ARCHIVE_CANDIDATE` | 11 |
| `CORE_PRODUCTION` | 32 |
| `UNKNOWN_KEEP` | 1 |
| **Total features** | **59** |

## HIGH archive candidates (coordinator may auto-batch next phase)

### `intelligence_rag_queries_dup` — `src/rimplayer/intelligence/rag_queries.py`
- **Recommendation:** ARCHIVE
- **Evidence:**
  - loop uses knowledge.rag.query_builder.RagQueryBuilder directly
  - intelligence.rag_queries only imported by unit tests
  - AST imported_by=[]
- **Notes:** Duplicate wrapper over RagQueryBuilder.

### `rag_phase4_eval_runner` — `src/rimplayer/knowledge/rag/phase4_runner.py`
- **Recommendation:** ARCHIVE
- **Evidence:**
  - cli rag eval → phase4_runner only
  - historical SHADOW gate; not on run path
- **Notes:** eval.py scoring kept separately as ACTIVE_VALIDATION.

### `latency_needle_20v16` — `src/rimplayer/latency/depth.py + depth_worker.py + depth_cases.py + depth_compare.py + depth_models.py + depth_report.py`
- **Recommendation:** ARCHIVE
- **Evidence:**
  - cli latency needle-depth
  - production needle_layers=16
  - 20L only fallback label in strategy.needle_runtime
  - depth_worker invoked as python -m string (dynamic)
  - tests/unit/test_needle_depth.py
- **Notes:** Experiment complete; 16L is production. Keep needle_runtime 20L fallback label in strategy/.

### `latency_needle_opt` — `src/rimplayer/latency/optimization.py`
- **Recommendation:** ARCHIVE
- **Evidence:**
  - cli latency needle-opt
  - only imported by cli
  - 16L+compact context bench

### `planner_memory_unused` — `src/rimplayer/planner/memory.py`
- **Recommendation:** ARCHIVE
- **Evidence:**
  - StrategicMemory class never imported outside its file
  - AST imported_by=[]

### `langgraph_compile_stub` — `src/rimplayer/planner/graph.py::compile_graph`
- **Recommendation:** DELETE_STUB_KEEP_plan()
- **Evidence:**
  - compile_graph builds unused 2-node StateGraph
  - plan() bypasses it
  - tests/planner/test_graph_routing.py calls compile_graph()
  - langgraph optional import
- **Notes:** Do not archive whole graph.py.

## MEDIUM — leave as `ARCHIVE_CANDIDATE` (do not auto-move)

- **`rag_vector_semantic`** (`src/rimplayer/knowledge/rag/vector.py + embeddings.py`): ARCHIVE_AFTER_STRIP_OPTIONAL_IMPORTS
  - Code reachable but feature OFF. MEDIUM until service stops importing.
- **`qualify_five_day`** (`src/rimplayer/qualification/five_day.py`): ARCHIVE_CANDIDATE
  - Leave ARCHIVE_CANDIDATE for coordinator; still CLI-wired.
- **`qualify_soak_gate9b`** (`src/rimplayer/qualification/soak/`): ARCHIVE_CANDIDATE_KEEP_LOCK_HELPERS
  - HIGH only for live soak runner bulk after lock helpers extracted; MEDIUM overall.
- **`latency_distribution_benches`** (`src/rimplayer/latency/runner.py + report.py + scenarios.py + stats.py + openrouter_*.py + commander_cases.py`): ARCHIVE_CANDIDATE
  - Useful diagnostics for model tuning; MEDIUM — may keep as ACTIVE_DIAGNOSTIC.
- **`benchmark_gate9`** (`src/rimplayer/benchmark.py + benchmark_runner.py`): ARCHIVE_CANDIDATE
- **`smoke_suites`** (`src/rimplayer/*_smoke.py + day0_start.py + demo_start.py + observer_day.py + write_probe.py + replay.py + regressions.py`): KEEP_MOST_ARCHIVE_OBSOLETE_VARIANTS_LATER
  - Not HIGH archive: still CLI+test wired.
- **`tests_strategy_eval_p50_02`** (`tests/strategy_eval/ (not src)`): KEEP_COMPACT_ARCHIVE_LARGE_IF_ANY
  - Harness is tests/ not src/. Large P50-02 exploratory outside this path → archive scripts later.

## UNKNOWN_KEEP

- **`intelligence_collectors_social`** (`src/rimplayer/intelligence/collectors/social.py + models/social.py`): insufficient production caller evidence

## Verified KEEP (core product)

- **game_loop** → `CORE_PRODUCTION` — cli run → GameLoop
- **observer_poll** → `CORE_PRODUCTION` — _runtime() constructs Observer
- **ledger_sqlite** → `CORE_PRODUCTION` — _runtime Ledger(db_path)
- **action_executor** → `CORE_PRODUCTION` — only mutation writer per architecture rules
- **reflexes_survival** → `CORE_PRODUCTION` — loop imports medical/production/reflexes
- **combat_director** → `CORE_PRODUCTION` — loop CombatDirector
- **grand_strategy** → `CORE_PRODUCTION` — loop grand review path
- **planner_needle_cloud** → `CORE_PRODUCTION` — loop graph_plan → run_route → Needle/Cloud
- **intelligence_runtime** → `CORE_PRODUCTION` — loop IntelligenceRuntime hooks
- **knowledge_lexical_kb** → `CORE_PRODUCTION` — loop knowledge adapters grand/commander/needle
- **rag_lexical_shadow** → `CORE_PRODUCTION` — loop RagQueryBuilder + RagService SHADOW
- **dashboard_stack** → `CORE_PRODUCTION` — cli dashboard + dashboard-check
- **diagnostic_campaign** → `ACTIVE_SUPPORT` — cli diagnose → diagnostic.commands
- **qualify_intelligence_pre50** → `ACTIVE_VALIDATION` — cli qualify intelligence | intelligence-runtime | pre50
- **sse_observer** → `CORE_PRODUCTION` — loop.start_sse / stop_sse

## ARCHIVE_CANDIDATE full list (for coordinator review)

1. **[HIGH]** `src/rimplayer/intelligence/rag_queries.py` — ARCHIVE
2. **[MEDIUM]** `src/rimplayer/knowledge/rag/vector.py + embeddings.py` — ARCHIVE_AFTER_STRIP_OPTIONAL_IMPORTS
3. **[HIGH]** `src/rimplayer/knowledge/rag/phase4_runner.py` — ARCHIVE
4. **[MEDIUM]** `src/rimplayer/qualification/five_day.py` — ARCHIVE_CANDIDATE
5. **[MEDIUM]** `src/rimplayer/qualification/soak/` — ARCHIVE_CANDIDATE_KEEP_LOCK_HELPERS
6. **[HIGH]** `src/rimplayer/latency/depth.py + depth_worker.py + depth_cases.py + depth_compare.py + depth_models.py + depth_report.py` — ARCHIVE
7. **[HIGH]** `src/rimplayer/latency/optimization.py` — ARCHIVE
8. **[MEDIUM]** `src/rimplayer/latency/runner.py + report.py + scenarios.py + stats.py + openrouter_*.py + commander_cases.py` — ARCHIVE_CANDIDATE
9. **[MEDIUM]** `src/rimplayer/benchmark.py + benchmark_runner.py` — ARCHIVE_CANDIDATE
10. **[HIGH]** `src/rimplayer/planner/memory.py` — ARCHIVE
11. **[HIGH]** `src/rimplayer/planner/graph.py::compile_graph` — DELETE_STUB_KEEP_plan()

## CLI classification

| Command | Class | Archive hint |
|---|---|---|
| `doctor` | ACTIVE_DIAGNOSTIC | KEEP |
| `probe` | ACTIVE_DIAGNOSTIC | KEEP |
| `observe` | ACTIVE_DIAGNOSTIC | KEEP |
| `smoke` | ACTIVE_VALIDATION | KEEP (MEDIUM later) |
| `planner-eval` | ACTIVE_VALIDATION | KEEP |
| `run` | ACTIVE_PRODUCT | KEEP |
| `benchmark` | HISTORICAL | ARCHIVE_CANDIDATE MEDIUM |
| `report` | ACTIVE_DIAGNOSTIC | KEEP |
| `dashboard` | ACTIVE_PRODUCT | KEEP |
| `dashboard-check` | ACTIVE_DIAGNOSTIC | KEEP |
| `qualify` | ACTIVE_VALIDATION | KEEP; sub: five-day/soak HISTORICAL/POSTPONED |
| `qualify intelligence|intelligence-runtime|pre50` | ACTIVE_VALIDATION | KEEP |
| `diagnose` | ACTIVE_DIAGNOSTIC | KEEP |
| `latency needle|openrouter` | HISTORICAL | ARCHIVE_CANDIDATE MEDIUM |
| `latency needle-depth` | HISTORICAL | ARCHIVE HIGH |
| `latency needle-opt` | HISTORICAL | ARCHIVE HIGH |
| `capabilities` | ACTIVE_DIAGNOSTIC | KEEP |
| `kb` | ACTIVE_PRODUCT | KEEP |
| `rag` | ACTIVE_PRODUCT | KEEP; phase4 eval HISTORICAL |

## Evidence sources

- `artifacts/refactor/IMPORT_GRAPH.json` (321 modules)
- `artifacts/refactor/BASELINE.json` (CLI/routes/Settings)
- `src/rimplayer/cli.py` entrypoints
- Dynamic: `importlib` in needle/latency/embeddings; `python -m rimplayer.latency.depth_worker`

## Contradicted plan hypotheses

- **SSE-only observer unused if polling-only:** FALSE — GameLoop.start_sse() + httpx_sse; KEEP observer SSE
- **LangGraph leftovers unused:** PARTIAL — compile_graph unused HIGH archive; plan() + GraphState CORE
- **survival-pack superseded by survival-open:** FALSE for now — both CLI-wired; open is combat-frozen subset

