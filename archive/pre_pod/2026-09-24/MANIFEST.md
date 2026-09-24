# Pre-pod archive MANIFEST — 2026-09-24

Phase 2 of ACTIVE-CORE-01. HIGH-confidence inactive slices only.
Restore: `git mv` path back under `src/` / `tests/` and rewire CLI/imports from this table.

## Mid-pass re-verify

| Item | Decision | Evidence |
|---|---|---|
| `latency/depth_models.py` | **KEPT** (`ACTIVE_SUPPORT`) | `planner.needle` imports `inspect_cact` / `sha256_file` for production weights metadata |
| MEDIUM candidates (vector, five_day, soak, benchmark, smokes, strategy_eval) | **left in place** | No stronger HIGH evidence mid-pass |

## Moved entries

| original_path | archived_path | reason | evidence | last_known_use | tests/config/CLI removed | restore_notes |
|---|---|---|---|---|---|---|
| `src/rimplayer/intelligence/rag_queries.py` | `archive/pre_pod/2026-09-24/src/rimplayer/intelligence/rag_queries.py` | Duplicate RAG query wrapper unused by production | AST `imported_by=[]`; loop uses `RagQueryBuilder` | WAVE3 Agent K offline | Dropped `test_m005_*` / `test_rag_grand_*` assertions from living intelligence tests (mixed files kept) | Move back; restore test assertions if wrapper still needed |
| `src/rimplayer/knowledge/rag/phase4_runner.py` | `…/knowledge/rag/phase4_runner.py` | Historical SHADOW phase-4 eval runner | Only `rag eval` CLI | Gate RAG phase-4 | `rag eval` now validates corpus only via `eval.py` | Restore runner + CLI `_cmd_eval` phase4 call |
| `src/rimplayer/latency/depth.py` | `…/latency/depth.py` | Needle 20v16 depth harness | CLI `latency needle-depth` | ERROR_LOG §14 | CLI parsers/handlers removed | Restore CLI + depth package |
| `src/rimplayer/latency/depth_worker.py` | `…/latency/depth_worker.py` | Child process for depth harness | `python -m rimplayer.latency.depth_worker` | same | same | same |
| `src/rimplayer/latency/depth_cases.py` | `…/latency/depth_cases.py` | Depth case builder | depth-only | same | `tests/unit/test_needle_depth.py` archived | same |
| `src/rimplayer/latency/depth_compare.py` | `…/latency/depth_compare.py` | Paired 20/16 compare | depth-only | same | same | same |
| `src/rimplayer/latency/depth_report.py` | `…/latency/depth_report.py` | Depth report render | depth-only | same | same | same |
| `src/rimplayer/latency/optimization.py` | `…/latency/optimization.py` | Needle 16L opt bench | CLI `latency needle-opt` | ERROR_LOG §15 artifacts | CLI removed | Restore CLI + module |
| `src/rimplayer/planner/memory.py` | `…/planner/memory.py` | Unused `StrategicMemory` | AST `imported_by=[]` | never wired | none | Move back if planner memory revived |
| `tests/unit/test_needle_depth.py` | `…/tests/unit/test_needle_depth.py` | Tests only cover archived depth harness | imports depth_* only | needle-depth work | moved with code | Move back with depth modules |
| `planner/graph.py::compile_graph` | _(deleted stub; not a file move)_ | Unused LangGraph 2-node stub | `plan()` bypasses it | optional langgraph | `test_graph_routing` no longer calls it | Re-add function if needed; keep `plan()` |

## Intentionally not moved

- `src/rimplayer/latency/depth_models.py` — production Needle archive inspect/hash
- MEDIUM inventory rows — vector RAG, five_day, soak, latency distribution benches, benchmark, smokes, strategy_eval
- `artifacts/` trees other than moved audit note, `research/rimworld_kb/`
- Static refs left at root: `DASHBOARD_SPEC.md`, `UI_REDESIGN_NOTES.md`

## Phase 3 — tracker consolidation

Living status trackers `git mv`'d to `archive/pre_pod/2026-09-24/docs/tracking/` with banner `ARCHIVED TRACKER — current state is PROJECT_STATE.md`. Canonical status: root `PROJECT_STATE.md`.

| original_path | archived_path | reason |
|---|---|---|
| `PLAN.md` | `…/docs/tracking/PLAN.md` | living tracker → PROJECT_STATE |
| `CHECKLIST.md` | `…/docs/tracking/CHECKLIST.md` | living tracker → PROJECT_STATE |
| `IMPLEMENTATION_STATUS.md` | `…/docs/tracking/IMPLEMENTATION_STATUS.md` | living tracker → PROJECT_STATE |
| `ERROR_LOG.md` | `…/docs/tracking/ERROR_LOG.md` | living tracker → PROJECT_STATE |
| `QUALIFICATION_MATRIX.md` | `…/docs/tracking/QUALIFICATION_MATRIX.md` | living tracker → PROJECT_STATE |
| `CAPABILITY_MATRIX.md` | `…/docs/tracking/CAPABILITY_MATRIX.md` | status matrix; discover writes `artifacts/capabilities/` |
| `NEEDLE_TOOL_MATRIX.md` | `…/docs/tracking/NEEDLE_TOOL_MATRIX.md` | status matrix |
| `RimWorld_AFk_LLM_Player_PLAN.md` | `…/docs/tracking/RimWorld_AFk_LLM_Player_PLAN.md` | superseded plan copy |
| `artifacts/audit/LAY_OF_THE_LAND.md` | `…/docs/tracking/LAY_OF_THE_LAND.md` | evolving audit status note |

Guard: `scripts/check_project_state.py`, `tests/architecture/test_one_tracker_rule.py`.

## Tooling exclusions

- `pyproject.toml`: ruff `extend-exclude = archive`; pytest `norecursedirs` includes `archive`; mypy `exclude` archive; setuptools find stays `where=["src"]`
- Architecture: `tests/architecture/test_no_pre_pod_imports.py`, `tests/architecture/test_one_tracker_rule.py`
- Drift check: `scripts/check_project_state.py`
