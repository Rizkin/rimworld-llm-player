# ACTIVE-CORE-01 REPORT

**Phase:** 5 — verify, report, STOP  
**Branch:** `refactor/active-core-01`  
**Commit verified:** `e5362b7` (includes diagnose bundle `b3ecd1c`)  
**Timestamp (UTC):** 2026-09-24T05:57Z  
**Verdict:** **ACTIVE-CORE-01 PASS** (offline + CLI smoke + handoff). Live short check **BLOCKED** (RIMAPI unreachable) — not faked as LIVE_PASS.

---

## BASELINE

| Item | Value |
| --- | --- |
| Base branch | `p50/integration` @ `0416c15` |
| Phase 0 baseline | `artifacts/refactor/BASELINE.json` |
| P50 snapshots | `artifacts/refactor/P50_BASELINE.json` |
| Inventory | `artifacts/refactor/ACTIVE_FEATURE_INVENTORY.json` |

### Active features before → after

- **Before (integration tip):** full P50-integrated product surface; 321 `src/rimplayer` Python files; living multi-tracker docs.
- **After:** same production path; 312 active source files; HIGH-confidence inactive slices in `archive/pre_pod/2026-09-24/`; single tracker `PROJECT_STATE.md`.

Inventory classifications (Phase 1): CORE_PRODUCTION 32 · ACTIVE_SUPPORT 4 · ACTIVE_VALIDATION 11 · UNKNOWN_KEEP 1 · ARCHIVE_CANDIDATE 11 (MEDIUM left in place).

---

## ARCHIVED FEATURES

From `archive/pre_pod/2026-09-24/MANIFEST.md` (HIGH only):

| original_path | reason |
| --- | --- |
| `intelligence/rag_queries.py` | Unused duplicate RAG wrapper |
| `knowledge/rag/phase4_runner.py` | Historical SHADOW phase-4 eval |
| `latency/depth.py` (+ worker/cases/compare/report) | Needle 20v16 depth harness |
| `latency/optimization.py` | Needle opt bench CLI |
| `planner/memory.py` | Never-wired StrategicMemory |
| `tests/unit/test_needle_depth.py` | Depth-only tests |
| `planner/graph.py::compile_graph` | Unused stub deleted (not a file mv) |
| Living trackers → `docs/tracking/` | Replaced by `PROJECT_STATE.md` |

MEDIUM candidates (vector RAG, five_day, soak, benchmark, smokes, strategy_eval) intentionally **not** moved.

---

## ACTIVE CORE

| Layer | Contents |
| --- | --- |
| Production | GameLoop, observer, ledger, executor, authorization, reflexes, medical, combat (FROZEN), production, power, temperature_safety, grand_strategy, planner, intelligence, knowledge (lexical/SHADOW), dashboard |
| Dashboard | FastAPI + React command center; SQLite only |
| Validation | `qualify` (intelligence / intelligence-runtime / pre50 / scenarios), diagnostic/doctor, smokes kept as ACTIVE_VALIDATION |
| Compatibility | Fallbacks, migrations, depth_models inspect/hash, MEDIUM UNKNOWN_KEEP surfaces |

Machine map: `artifacts/refactor/ACTIVE_MODULE_MAP.json`.

---

## UNKNOWN_KEEP

| Item | Why keep |
| --- | --- |
| Social intelligence collector (inventory) | Reachability unclear; no HIGH archive evidence |
| MEDIUM ARCHIVE_CANDIDATEs still under `src/` | Policy: archive only at HIGH confidence |

---

## CODE SIZE

See `artifacts/refactor/SIZE_REPORT.json`.

| Metric | Before (Phase 0 @ 0416c15) | After (Phase 5 @ e5362b7) | Archived |
| --- | --- | --- | --- |
| `src/rimplayer` `.py` files | 321 | 312 | 9 |
| Approx LOC (line count) | 95 971 | 102 301* | 3 415 |
| `tests/**/test_*.py` | 131 | 132 | 1 |

\*LOC rose vs Phase 0 baseline because Phase 3–4 added tracker/diagnostic code on the branch after the 0416c15 snapshot; net **−9** source files from HIGH archive.

---

## TESTS

| Suite | Result |
| --- | --- |
| pytest | **1129 passed**, 2 skipped |
| Vitest | **22 passed** |
| Architecture | no `archive`/`pre_pod` imports; one-tracker rule |

(Pre-archive integration tip cited 1141 passed / 1 skipped; delta matches archived + suite drift.)

---

## CLI

Top-level count unchanged (**16**): doctor, probe, observe, smoke, planner-eval, run, benchmark, report, dashboard, dashboard-check, qualify, diagnose, latency, capabilities, kb, rag.

Removed with archive: `latency needle-depth`, `latency needle-opt`. `rag eval` corpus-only. `diagnose bundle` = ACTIVE_DIAGNOSTIC.

### CLI `--help` smoke (UTF-8)

All PASS: doctor, diagnose, diagnose bundle, run, dashboard, qualify, qualify intelligence-runtime, kb, rag.  
(Note: Windows cp1252 can UnicodeEncodeError on qualify help without `PYTHONIOENCODING=utf-8`.)

---

## CONFIG / DEPENDENCIES

- No inactive HIGH-only extras removed beyond archived CLI wiring.
- `pyproject.toml`: archive excluded from ruff/pytest/mypy; setuptools `where=["src"]`.
- Combat / food / temp / power / strategy behavior **unchanged** in Phase 5 (verify-only).

---

## DOCUMENTATION

| Item | Status |
| --- | --- |
| Old living trackers | Archived under `archive/pre_pod/2026-09-24/docs/tracking/` |
| Canonical state | `D:\Rim_worldplayer\PROJECT_STATE.md` |
| README | Slim; points at PROJECT_STATE |
| Handoff review | **PASS** (see below) |

---

## Fresh-context handoff (10 questions)

Answered from `PROJECT_STATE.md` only:

1. **What does the program currently do?** Windows Python controller plays RimWorld 1.5.4063 via RIMAPI; deterministic systems + AI strategy hierarchy ending at ActionExecutor.
2. **What are the active modules/features?** GameLoop/observer/ledger/executor; survival food/temp/power/equip; combat (frozen); Grand/Commander/Needle; intelligence runtime; lexical KB + RAG SHADOW; dashboard; qualify intelligence / intelligence-runtime / pre50.
3. **What currently fails?** No technical soak blocker. Historical compressed smoke `cab98cb4` recorded as historical FAIL, not campaign tip.
4. **What is degraded?** P50-02 Tier-2 OpenRouter NOT_RUN; P50-04 no IDE browser MCP; semantic/vector RAG OFF; Blocking Dialog Manager offline-only (no fresh live PASS); optional `/alerts` page missing.
5. **What should be done next?** STOP for operator review; await explicit soak **GO** (fingerprint revalidate → lock → ONE 50-day). Do not resume P50-01..05 implementation from this pass.
6. **What must not be touched?** Combat (FROZEN); normal Ludeon profile; Gate 9B without separate decision; `soak50_lock` without GO; god-mode / non-ActionExecutor mutations.
7. **What is archived?** HIGH slices + living trackers under `archive/pre_pod/2026-09-24/` (MANIFEST).
8. **How do I reproduce the current blocker?** Operational blocker is policy `B-SOAK-GO` — wait for operator GO (`artifacts/soak50/READY_FOR_SOAK50.md`). No engineering BLOCKED for PRE50_READY.
9. **Where is failure evidence?** SQLite `failures` + `runtime/data/rimplayer.sqlite3` + `runtime/logs/rimplayer.log` + `artifacts/diagnostic/<ts>/`.
10. **What is the latest test state?** This Phase 5 gate: ruff/mypy/pytest/Vitest/build/validate_kb/check_project_state all PASS (counts in § OFFLINE).

**Handoff result:** PASS — PROJECT_STATE is sufficient.

### Top-level package existence

Every remaining `src/rimplayer` top-level package/module has a current “why” in `ACTIVE_MODULE_MAP.json` (production, validation, compat, or frozen). No remaining top-level answer is solely “old experiment / someday.”

---

## OFFLINE GATE

| Check | Result |
| --- | --- |
| `python research/rimworld_kb/scripts/validate_kb.py` | **PASS** (190 sources, 958 records, 0 errors) |
| `python -m ruff check .` | **PASS** |
| `python -m mypy src/rimplayer` | **PASS** (312 files) |
| `python -m pytest -q` | **PASS** 1129 passed, 2 skipped |
| `python scripts/check_project_state.py` | **PASS** (`git_commit=e5362b7`) |
| dashboard `npm test` | **PASS** 22 |
| dashboard `npm run build` | **PASS** |

Dirty uncommitted P50 working-tree changes were **stashed** for this gate so results reflect committed tip `e5362b7`.

---

## LIVE SHORT CHECK

| Attempt | Result |
| --- | --- |
| RIMAPI `http://localhost:8765` / `127.0.0.1:8765` | **DOWN** — connection failed / timeout |
| `python -m rimplayer diagnose bundle` | Stage **PASS** as diagnostic; recorded `rimapi_status=unreachable` |
| Evidence | `artifacts/diagnostic/20260924T055715Z/DEBUG_BUNDLE.json` (`rimapi.status=unreachable`, probes NETWORK_FAILURE) |
| `qualify intelligence-runtime` | **NOT_RUN** (would require live RIMAPI; 0-mutation rule N/A) |
| Claimed LIVE_PASS? | **No** — recorded **BLOCKED** |

---

## PROTECTED

| Invariant | Status |
| --- | --- |
| Normal Ludeon profile | Untouched |
| Gate 9B | UNTOUCHED (no series start) |
| 50-day soak | Not started; `soak50_lock` not written |
| Combat behavior | Unchanged / FROZEN |
| P50-01..05 implementation | Not resumed |

---

## PASS CRITERIA CHECKLIST

| Criterion | Met? |
| --- | --- |
| Inventory complete | Yes |
| Archived items HIGH-confidence | Yes |
| No production import from archive | Yes (architecture tests + offline gate) |
| Archive off package path | Yes |
| Inactive tests archived with code | Yes |
| Inactive CLI removed | Yes (needle-depth/opt) |
| Active offline tests PASS | Yes |
| Dashboard build PASS | Yes |
| Short live PASS where used | BLOCKED with evidence (RIMAPI down) |
| Artifacts trees not wholesale archived | Yes |
| Old trackers archived | Yes |
| PROJECT_STATE complete | Yes |
| Fresh-context handoff PASS | Yes |
| Normal profile / Gate9B / soak / combat protected | Yes |

**ACTIVE-CORE-01 PASS** — STOP for operator review. Awaiting soak GO still.
