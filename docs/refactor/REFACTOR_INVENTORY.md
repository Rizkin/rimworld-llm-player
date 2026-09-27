# Refactor inventory (efficiency-prune-01)

Base: `52177cee9d4ae999a90c3412b5a94a73c6e9b228` (tag `pre-refactor-20260927`). Machine-readable: `REFACTOR_INVENTORY.json`.

## src/rimplayer modules by class

| Class | Modules |
| --- | ---: |
| ACTIVE_AI | 129 |
| ACTIVE_CLI | 2 |
| CORE_OBSERVABILITY | 26 |
| CORE_RECOVERY | 15 |
| CORE_RUNTIME | 42 |
| EXPERIMENTAL | 6 |
| LEGACY_FALLBACK | 22 |
| QUALIFICATION_TOOLING | 75 |

## Other tracked Python by class

| Class | Files |
| --- | ---: |
| EXPERIMENTAL | 10 |
| GENERATED | 3 |
| NOT_PRODUCT | 22 |
| QUALIFICATION_TOOLING | 64 |
| TEST_SUPPORT | 168 |

## Evidence method

- **imports**: AST import graph over all tracked .py (src, tests, tools, scripts, research, archive, artifacts) incl. relative imports and `from pkg import submodule`
- **references**: whole-word identifier scan across tracked .py, tracked .ts/.tsx/.js/.md/.toml/.json/.ps1/.yml, and ALL untracked artifacts/**/*.py harnesses
- **cli_registration**: argparse build_parser(): 11 top-level commands, 13 incl. subcommands; none reference removed symbols
- **config**: Settings (91 fields) + pyproject; no removed symbol named in config
- **entry_points**: pyproject [project.scripts] rimplayer = rimplayer.cli:main only
- **dynamic_imports**: importlib.import_module targets: needle, onnxruntime, tokenizers, numpy; __import__: rimplayer.grand_strategy.models; alerts.__getattr__ lazy names -> alerts.tracker. No string-built module/attr lookups for removed symbols
- **sqlite_schema**: removed symbols are not ledger/store schema; ledger-row-shaped models kept as candidates
- **tests**: no test imports or monkeypatch strings reference removed symbols

## DEAD_CONFIRMED (removed in commit 1)

- `src/rimplayer/intelligence/models/provenance.py` - compat shim re-exporting models.common; 0 importers anywhere (incl. untracked artifacts); docstring says kept only 'during WAVE 1 merge'
- `scripts/minimal_core_02_cli_surgery.py` - one-shot MINIMAL-CORE-02 migration script (stamp 20260924T103038Z) already applied; outputs frozen in artifacts/minimal_core_02/20260924T103038Z (do_not_overwrite). Not imported, not in CLI/pyproject/tests/docs; re-running would re-apply regex surgery, fail on moved files, or overwrite frozen evidence. Preserved at tag pre-refactor-20260927
- `scripts/minimal_core_02_discover.py` - one-shot MINIMAL-CORE-02 migration script (stamp 20260924T103038Z) already applied; outputs frozen in artifacts/minimal_core_02/20260924T103038Z (do_not_overwrite). Not imported, not in CLI/pyproject/tests/docs; re-running would re-apply regex surgery, fail on moved files, or overwrite frozen evidence. Preserved at tag pre-refactor-20260927
- `scripts/minimal_core_02_fix_rewrites.py` - one-shot MINIMAL-CORE-02 migration script (stamp 20260924T103038Z) already applied; outputs frozen in artifacts/minimal_core_02/20260924T103038Z (do_not_overwrite). Not imported, not in CLI/pyproject/tests/docs; re-running would re-apply regex surgery, fail on moved files, or overwrite frozen evidence. Preserved at tag pre-refactor-20260927
- `scripts/minimal_core_02_freeze.py` - one-shot MINIMAL-CORE-02 migration script (stamp 20260924T103038Z) already applied; outputs frozen in artifacts/minimal_core_02/20260924T103038Z (do_not_overwrite). Not imported, not in CLI/pyproject/tests/docs; re-running would re-apply regex surgery, fail on moved files, or overwrite frozen evidence. Preserved at tag pre-refactor-20260927
- `scripts/minimal_core_02_prune.py` - one-shot MINIMAL-CORE-02 migration script (stamp 20260924T103038Z) already applied; outputs frozen in artifacts/minimal_core_02/20260924T103038Z (do_not_overwrite). Not imported, not in CLI/pyproject/tests/docs; re-running would re-apply regex surgery, fail on moved files, or overwrite frozen evidence. Preserved at tag pre-refactor-20260927
- `pyproject [project.optional-dependencies].planner (langchain, langchain-core, langgraph, langchain-openai)` - 0 imports of langchain*/langgraph in any tree (incl. untracked artifacts). Only consumer planner/graph.py::compile_graph was archived in ACTIVE-CORE-01 (archive MANIFEST). plan() does not use LangGraph
- `src/rimplayer/blocking_dialog/models.py: ROUTE_NOT_ALLOWLISTED, DIALOG_ALERTS` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/capabilities.py: fingerprint_endpoints, load_readonly_capabilities, capability_or_null` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/models.py: CapabilityRecord (cascade: only user was capability_or_null)` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/dashboard/config_schema.py: ScheduleRail, AiCallMetrics, ticks_to_hours, ticks_to_days, PersonalityConfigBodyStrict` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/diagnostic/bundle.py: dump_bundle_pretty` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/intelligence/analyzers/wildlife.py: wildlife_opportunities_by_kind` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/intelligence/refresh.py: _CLASS_FROM_BOUNDARY` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/knowledge/index.py: INDEX_FILENAMES` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/knowledge/rag/compiler.py: compile_counts_by_type` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/knowledge/rag/vector.py: default_vector_dir` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/playbooks/crashlanded.py: DAY0_STEPS` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/commands.py: assert_cloud_blocked_without_offline` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/dashboard.py: _list_memories` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/gates.py: mark_not_run_phases` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/scenarios/food_contract.py: FOOD_CTRL001_WORK` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/scenarios/guards.py: active_scenario` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/scenarios/power_contract.py: POWER_INFO_METHOD, BUILDINGS_LIST_ROUTE` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/scenarios/power_helpers.py: POWER_JOB_TOKENS` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/soak/classify.py: classify_from_summary` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/soak/elapsed.py: days_for_ticks` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/qualification/soak/runner.py: evaluate_infra_watchdogs, SOAK_CADENCE` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/regressions.py: classified_from_live` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `src/rimplayer/strategy/profiles.py: load_profiles` - 0 references in src/tests/tools/scripts/research/archive, untracked artifacts/**/*.py, tracked docs/frontend
- `tests/unit/test_council.py: unused imports prune_candidates_for_packet, evaluate_level_c, project_council_snapshot (ruff F401)` - ruff F401 unused import
- `tests/unit/test_council_closeout.py: unused import pytest (ruff F401)` - ruff F401 unused import

## Dead but inside the no-behavior-change fence (not removed)

- `src/rimplayer/launcher.py: STEAM_APP_ID` - fence: launcher / isolated profile
- `src/rimplayer/lifecycle.py: SCHEDULER_TOLERANCE_SECONDS` - fence: lifecycle deadline
- `src/rimplayer/council/catalog.py: severity_for_kind` - fence: Guardian Council
- `src/rimplayer/council/emergency.py: MAX_EMERGENCY_CALLS_PER_DAY, amendment_may_drop_base_constraint` - fence: Guardian Council
- `src/rimplayer/verification.py: prefer_realtime_route` - fence: ActionExecutor (imported by executor)
- `src/rimplayer/world_cache.py: STATIC_ROUTES` - fence: Observer core (imported by observer)
- `src/rimplayer/planner/tools.py: FORBIDDEN_MODEL_TOOLS, registry_tool_count, needle_catalogue_tool_count, needle_catalogue_tool_names` - fence: Needle (imported by planner.needle)
- `src/rimplayer/planner/semantic_registry.py: specs_for_domain` - fence: Needle tool catalogue
- `src/rimplayer/planner/router.py: needs_planning` - fence: Needle routing (1 doc text reference)
- `src/rimplayer/strategy/models.py: OperationalObjective, StrategicReviewRequest, ReflexOverride` - fence: AI contract models imported by Needle/Council

## Candidates kept

- `src/rimplayer/knowledge/models.py: KnowledgeRetrievalRecord` - 0 refs but documents knowledge_retrievals ledger row shape (SQLite schema fence-adjacent)
- `src/rimplayer/dashboard/config_schema.py: ControllerConfigRequest` - 0 refs but mirrors ledger controller_config_requests table
- `src/rimplayer/knowledge/rag/embeddings.py: PINNED_ONNXRUNTIME_SPEC, PINNED_TOKENIZERS_SPEC, PINNED_NUMPY_SPEC` - 0 refs; documentation of [rag] extra pins referenced from pyproject
- `src/rimplayer/diagnostic/stages.py: TRUTH_CLASSES` - 0 refs; truth-class vocabulary constant
- `src/rimplayer/qualification/soak/constants.py: TICK_STALL_WALL_SECONDS_MIN/MAX, INTENTIONAL_PAUSE_OWNERS, WD_PENDING_HORIZON` - 0 refs; soak watchdog vocabulary/thresholds adjacent to the stall contract
- `src/rimplayer/analysis_telemetry.py` - 0 in-repo refs, but imported by untracked overnight campaign controller on disk
- `scripts/hierarchy_sim/*` - 30 pre-existing ruff errors; still used by tools via sys.path
- `tools/* one-shot live runners (gate9b_livelock_qual, grand_stamp_repair, guardian_council_*)` - qualification tooling; plan keeps old qualification unless unreachable; entry points by design

## LEGACY_FALLBACK / EXPERIMENTAL modules (kept)

- `rimplayer.analysis_telemetry` (EXPERIMENTAL) - no in-repo importer; imported by untracked overnight campaign controller artifacts/rimplayer_overnight_final_closeout_01/20260925_224826/cycle2_controller.py
- `rimplayer.grand_strategy` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.baseline` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.cadence` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.cards` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.client` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.compact` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.doctrine_view` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.dossier` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.invalidation` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.manager` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.map_analysis` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.models` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.pause` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.review` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.scorecard` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.store` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.transaction` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.grand_strategy.wire` (LEGACY_FALLBACK) - Grand Strategist RUNTIME=DISABLED under council_enabled; reachable iff council_enabled=false
- `rimplayer.knowledge.rag.embeddings` (EXPERIMENTAL) - ONNX embeddings for vector RAG; lazy import
- `rimplayer.knowledge.rag.hybrid` (EXPERIMENTAL) - hybrid lexical+vector fusion; vector OFF by default
- `rimplayer.knowledge.rag.vector` (EXPERIMENTAL) - vector RAG; rag_vector_enabled=False (NOT_PRODUCT)
- `rimplayer.latency` (EXPERIMENTAL) - latency package marker
- `rimplayer.latency.depth_models` (EXPERIMENTAL) - Needle depth model inspect/hash; tools/latency only
- `rimplayer.observer_day` (LEGACY_FALLBACK) - historical Gate observer-day harness; tests only, no CLI
- `rimplayer.planner.commander_client` (LEGACY_FALLBACK) - Commander client; legacy path
- `rimplayer.replay` (LEGACY_FALLBACK) - historical replay harness; tests only, no CLI
- `rimplayer.strategy.commander` (LEGACY_FALLBACK) - Commander DISABLED under Council; legacy path

## Duplicates

- AST-normalized top-level function bodies (name + docstring stripped) hashed across src/rimplayer; 43 groups.
- Commit 2: rimapi candidate URL order x3: cli.doctor_rimapi_candidate_urls, diagnostic.bundle.rimapi_candidate_urls, qualification.intelligence._candidate_urls -> diagnostic.bundle.rimapi_candidate_urls
- Commit 2: npm command resolution x2: diagnostic.offline._npm_command, qualification.offline._npm_command -> diagnostic.offline.npm_command
- Left in place: remaining groups are 2-11 line private helpers (_as_dict, _as_int, _now, _pi, _norm, ...) or involve fence modules (launcher._active_mods_from_xml, council, ledger._now, stall_incident._now_utc, planner.needle._confidence); consolidating adds cross-package coupling for little gain
