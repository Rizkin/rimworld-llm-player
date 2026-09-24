# ACTIVE FEATURE INVENTORY — Phase 1 + Phase 2 update

- **Branch:** `refactor/active-core-01`
- **Phase 1 commit:** `4ff082a`
- **Phase 2:** HIGH archive batches under `archive/pre_pod/2026-09-24/` (see MANIFEST.md)
- **Scope Phase 2:** HIGH only; MEDIUM left as `ARCHIVE_CANDIDATE`; no tracker moves; no live RimWorld

## Counts by classification (post Phase 2)

| Classification | Count | Notes |
|---|---:|---|
| `CORE_PRODUCTION` | 32 | unchanged |
| `ACTIVE_SUPPORT` | 5 | +`depth_models` (mid-pass KEEP) |
| `ACTIVE_VALIDATION` | 11 | unchanged |
| `ARCHIVE_CANDIDATE` | 7 | MEDIUM only remaining |
| `ARCHIVED` | 6 feature ids | HIGH moved / stub deleted |
| `UNKNOWN_KEEP` | 1 | unchanged |

## ARCHIVED (Phase 2 HIGH)

| id | status | location |
|---|---|---|
| `intelligence_rag_queries_dup` | ARCHIVED | `archive/pre_pod/2026-09-24/src/rimplayer/intelligence/rag_queries.py` |
| `rag_phase4_eval_runner` | ARCHIVED | `…/knowledge/rag/phase4_runner.py` |
| `latency_needle_20v16` | ARCHIVED (partial) | depth.py/worker/cases/compare/report archived; **depth_models KEPT** |
| `latency_needle_opt` | ARCHIVED | `…/latency/optimization.py` |
| `planner_memory_unused` | ARCHIVED | `…/planner/memory.py` |
| `langgraph_compile_stub` | DELETED_STUB | `compile_graph` removed; `plan()` kept in `graph.py` |

### Mid-pass re-verify: `depth_models.py` KEPT

Production `planner.needle` imports `inspect_cact` / `sha256_file` from `latency.depth_models`. Reclassified **ACTIVE_SUPPORT** (not archived).

## MEDIUM — leave as `ARCHIVE_CANDIDATE` (do not auto-move)

- **`rag_vector_semantic`** (`src/rimplayer/knowledge/rag/vector.py + embeddings.py`): ARCHIVE_AFTER_STRIP_OPTIONAL_IMPORTS
- **`qualify_five_day`** (`src/rimplayer/qualification/five_day.py`): ARCHIVE_CANDIDATE
- **`qualify_soak_gate9b`** (`src/rimplayer/qualification/soak/`): ARCHIVE_CANDIDATE_KEEP_LOCK_HELPERS
- **`latency_distribution_benches`** (`src/rimplayer/latency/runner.py + report.py + scenarios.py + stats.py + openrouter_*.py + commander_cases.py`): ARCHIVE_CANDIDATE
- **`benchmark_gate9`** (`src/rimplayer/benchmark.py + benchmark_runner.py`): ARCHIVE_CANDIDATE
- **`smoke_suites`**: KEEP_MOST_ARCHIVE_OBSOLETE_VARIANTS_LATER
- **`tests_strategy_eval_p50_02`**: KEEP_COMPACT_ARCHIVE_LARGE_IF_ANY

## UNKNOWN_KEEP

- **`intelligence_collectors_social`**: insufficient production caller evidence

## Verified KEEP (core product)

- game_loop, observer_poll, ledger_sqlite, action_executor, reflexes_survival, combat_director, grand_strategy, planner_needle_cloud, intelligence_runtime, knowledge_lexical_kb, rag_lexical_shadow, dashboard_stack, diagnostic_campaign, qualify_intelligence_pre50, sse_observer
- **latency_depth_models** → `ACTIVE_SUPPORT` — Needle weights inspect/hash (Phase 2 KEEP)

## ARCHIVE_CANDIDATE remaining (MEDIUM only)

1. vector.py + embeddings.py
2. five_day.py
3. soak/
4. latency distribution benches
5. benchmark.py + benchmark_runner.py
6. smoke suites
7. tests/strategy_eval/

## CLI classification (Phase 2 deltas)

| Command | Status |
|---|---|
| `latency needle-depth` | **REMOVED** |
| `latency needle-opt` | **REMOVED** |
| `rag eval` | corpus validate only; phase4 runner archived |
| `latency needle|openrouter` | kept (MEDIUM) |

## Evidence

- Manifest: `archive/pre_pod/2026-09-24/MANIFEST.md`
- Mid-pass: `planner/needle.py` → `latency.depth_models`
