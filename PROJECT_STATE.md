# RIMPLAYER PROJECT STATE

Last updated: 2026-09-24
Repository commit: e5362b7 (+ Phase 5 report artifacts on tip after commit)
State schema version: 1.0

## Development Branch History

| Ref | Role | Commit / tag |
| --- | --- | --- |
| `refactor/active-core-01` | **Active base** (only branch for consolidation) | branched from `p50/integration` |
| `p50/integration` | Historical product merge base | `0416c15` · tags `snapshot/p50-integration-before-active-core`, `pre-active-core-20260924` |
| `p50/01-intelligence-runtime` | Historical / reference only | `a1c089f` · `snapshot/p50-01-before-active-core` |
| `p50/02-strategic-quality` | Historical / reference only | `b4b3f82` · `snapshot/p50-02-before-active-core` |
| `p50/03-survival-closure` | Historical / reference only | `6fd51eb` · `snapshot/p50-03-before-active-core` |
| `p50/04-command-center-truth` | Historical / reference only | `9c34cc7` · `snapshot/p50-04-before-active-core` |

Machine copies: `artifacts/refactor/P50_BASELINE.json`, `artifacts/refactor/BASELINE.json`. Do **not** wholesale-merge sibling P50 worktrees; cherry-pick only if ACTIVE.

## 1. EXECUTIVE HANDOFF

RimPlayer is a Windows Python controller that plays live RimWorld 1.5.4063 through RIMAPI. Deterministic systems own lifecycle, survival, combat, medical, and recovery; AI proposes strategy only. Hierarchy: User → Grand Strategist (doctrine, ~10d) → Commander (~2d) → Needle 16L (~6h async) → Reflexes → **ActionExecutor** → RimWorld. LangGraph ends at `list[ActionIntent]`.

**Currently active:** GameLoop + observer + SQLite ledger + ActionExecutor; food/temp/power/equip survival; combat director (frozen); Grand/Commander/Needle production path; intelligence runtime; lexical KB + RAG SHADOW; dashboard command center; qualify intelligence / intelligence-runtime / pre50.

**Works:** Gates 0A–9A live PASS (historical). P50-01 LIVE_PASS (0 intel mutations). P50-02 Tier-1 offline PASS. P50-03 food/temp/power selective LIVE_PASS. P50-04 dashboard LIVE_PASS. `PRE50_READY=true`. ACTIVE-CORE-01 Phase 5 offline gate PASS: ruff/mypy/pytest **1129**/2 skipped, Vitest 22, npm build, validate_kb, check_project_state.

**Broken / historical FAIL (not current next step):** compressed all-layer smoke `cab98cb4` (Grand boundary miss, APIConnectionError, Commander schema) — see SQLite/ledger + `runtime/logs/rimplayer.log`; archived tracker §22.

**Degraded / accepted gaps:** P50-02 Tier-2 OpenRouter NOT_RUN (no API key). P50-04 no IDE browser MCP (HTTP/WS accepted). Semantic/vector RAG OFF. Needle RAG OFF. Blocking Dialog Manager offline-only (no fresh live PASS). Optional `/alerts` page not built. Phase 5 live short check BLOCKED (RIMAPI unreachable at verify time).

**Frozen:** combat; food; temperature; power; actions_equip; dialogs; hierarchy (see §13). Semantic RAG FROZEN_OFF.

**Exact next step:** ACTIVE-CORE-01 **PASS** — STOP for operator review. Await explicit soak **GO** (fingerprint revalidate → immutable lock → dashboard → ONE 50-day). Do **not** write `soak50_lock`, start soak, resume P50-01..05, or touch Gate 9B without GO.

## 2. ENVIRONMENT

| Item | Value |
| --- | --- |
| OS | Windows 11 |
| RimWorld | 1.5.4063 |
| RIMAPI | 1.10.0 |
| Production URL | `http://localhost:8765` (config default `http://127.0.0.1:8765`; live often needs localhost) |
| Save isolation | `D:\Rim_worldplayer\runtime\rimworld_data` (`-savedatafolder`); session `BOT_DISPOSABLE_TEST` |
| Active DLCs (isolated ModsConfig) | Royalty, Ideology, Biotech, Anomaly + Harmony, Core, RIMAPI, RimPlayerBridge |
| SQLite ledger | `runtime/data/rimplayer.sqlite3` |
| Dashboard | `http://127.0.0.1:8787` |
| Models | `runtime/models/needle3_16L.cact` (prod); `needle3.cact` fallback |
| KB corpus | `research/rimworld_kb` |
| Verified save (historical) | `runtime/rimworld_data/Saves/rimplayer_gate5_targeted.rws` |

Normal Ludeon profile is never written. Isolated ModsConfig order is fixed (Harmony→…→RIMAPI→Bridge).

## 3. ACTIVE ARCHITECTURE

```text
Observer (poll) → GameLoop
  → Reflexes / Medical / Combat / Production / Temperature / Power
  → BlockingDialog (if wired) → Grand doctrine → Commander epoch → Needle brief
  → Arbiter → ActionExecutor (sole RIMAPI mutator) → RimWorld
IntelligenceStore (read-only GET collectors) ← GameLoop refresh hooks
Dashboard ← SQLite only (no RIMAPI)
```

Active packages (keep): `loop`, `observer`, `executor`, `authorization`, `ledger`, `state`, `reflexes`, `combat`, `medical`, `production`, `temperature_safety`, `power`, `grand_strategy`, `planner` (needle/cloud/graph), `intelligence`, `knowledge` (lexical + RAG shadow), `dashboard`, `qualification` (intelligence/pre50/scenarios), `diagnostic`, `blocking_dialog`, `alerts`, `lifecycle`/`launcher`.

Archive root: `archive/pre_pod/2026-09-24/` (not importable). Inventory: `artifacts/refactor/ACTIVE_FEATURE_INVENTORY.md`.

## 4. ACTIVE FEATURES

| Feature | Status | Production path | Evidence | Current test | Notes |
| --- | --- | --- | --- | --- | --- |
| GameLoop / observer / ledger | ACTIVE | `run` | Gates 1–5 historical | unit + architecture | Single writer via executor |
| ActionExecutor allowlist | ACTIVE | all mutations | Gate 0B partial | unit | Deny-by-default DTOs |
| Food survival | FROZEN_PASS | production + scenarios | `artifacts/scenarios/20260923T161821Z/food` + selective | survival tests | P50-03 |
| Temperature safety | FROZEN_PASS | temperature_safety | safe + selective artifacts | survival tests | P50-03 |
| Power recovery | FROZEN_PASS | power helpers | `20260923T190053Z/power` | survival tests | P50-03 |
| Equip readback | FROZEN_PASS | production equip | `P006_EQUIP_READBACK.json` | survival | P50-03 |
| Combat director | FROZEN | combat.py | Gate 6 historical | unit; waves SKIPPED | Do not edit without operator thaw |
| Grand / Commander / Needle | ACTIVE / DEGRADED live smoke | hybrid `run` | P50-02 offline; §22 FAIL historical | planner + strategy_eval | Cadence 10d/2d/6h |
| Intelligence runtime | ACTIVE | GameLoop hooks | P50-01 LIVE | qualify intelligence-runtime | mutations=0 |
| Lexical KB / RAG SHADOW | ACTIVE | knowledge + planner | validate_kb; RAG reports | kb/rag tests | Vector OFF |
| Dashboard | ACTIVE | `dashboard` | P50-04 LIVE | Vitest 22 | HTTP/WS evidence |
| Dialogs / hierarchy | FROZEN_PASS | qualify + smoke | frozen artifacts | qualify | PRE50 reused |
| Qualify pre50 | ACTIVE | `qualify pre50` | PRE50_READINESS_REPORT | unit | readiness only |
| Gate 9B / soak code | ARCHIVE_CANDIDATE (MEDIUM) | qualify soak / five_day | lock unused | — | Not product path |

## 5. CURRENT BLOCKERS

Operational campaign blockers for soak start: **none technical** — `PRE50_READY=true`. Remaining gate is **operator GO**.

| ID | severity | component | symptom | reproduction | root cause | evidence | next exact action |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B-SOAK-GO | INFO | soak50 | AWAITING_OPERATOR_GO | n/a | policy | `artifacts/soak50/READY_FOR_SOAK50.md` | Wait for explicit GO; then fingerprint revalidate |

No engineering blocker is marked BLOCKED for PRE50_READY. Historical smoke FAIL is not a soak blocker (accepted / repaired offline; not re-run as campaign tip).

## 6. OPEN NON-BLOCKING ISSUES

| ID | severity | component | symptom | evidence | next exact action |
| --- | --- | --- | --- | --- | --- |
| O-P50-02-T2 | LOW | strategic quality | Tier-2 OpenRouter sample NOT_RUN | `P50_02_REPORT.md` | Optional when API key available |
| O-P50-04-MCP | LOW | dashboard | No IDE browser MCP | `LIVE_BROWSER_REPORT.md` | Accept HTTP/WS or re-run with MCP |
| O-E4 | MED | combat | No hostile distance/position | archived ERROR_LOG E-4 | Deferred while combat FROZEN |
| O-C10 | MED | production/bills | Meal `bill_add` building target gap | archived ERROR_LOG C-10 | Keep Needle tools hidden until allowlist accepts |
| O-C11 | MED | arbiter | Failed draft kind can block undraft | archived ERROR_LOG C-11 | Fix when combat thawed |
| O-R1 | LOW | models | `buildingId` string DTO | archived ERROR_LOG R-1 | Confirm RIMAPI schema then StrictInt |
| O-R2 | LOW | observer SSE | Unbounded reconnect | archived ERROR_LOG R-2 | Cap retries (SSE optional/off) |
| O-R3 | LOW | planner | Free-form research DefName | archived ERROR_LOG R-3 | Validate against live research summary |
| O-BDM-LIVE | MED | blocking_dialog | Offline landing; no fresh live PASS | archived ERROR_LOG §18 | Live microcheck when scheduled |
| O-ALERTS-PAGE | LOW | dashboard | Optional `/alerts` page missing | UI notes | Home SeverityRail covers; optional later |
| O-VECTOR-RAG | LOW | knowledge | Vector/semantic ARCHIVE_CANDIDATE | inventory | Leave OFF; strip imports later |
| O-OPENROUTER-LAT | LOW | latency | Incomplete OpenRouter bench | no REPORT under artifacts/latency/openrouter | Do not invent numbers |

## 7. RESOLVED ISSUE REGISTER

Compact deduped rows (food/temp/power collapsed once). Historical narrative: `archive/pre_pod/2026-09-24/docs/tracking/ERROR_LOG.md`.

| ID | component | resolution | verification artifact |
| --- | --- | --- | --- |
| E-1 / C-1..C-4 / C-14 | combat / arbiter | Survival patch 1 stand-down, ownership TTL, wave keys | hive day-1 smoke; unit `test_survival_*` |
| C-5 / C-6 / C-7 / C-8 | medical / observer / stale / watchdog | Patch 1 + follow-ups | unit + hive |
| FOOD / TEMP / POWER | survival | P50-03 LIVE_PASS (supersedes pack FAIL rows) | `artifacts/pre50/survival/P50_03_REPORT.md`; selective `20260923T191138Z` |
| EQUIP | production | Inventory readback LIVE | `P006_EQUIP_READBACK.json` |
| D-1..D-7 / D-11 | docs | Corrected then superseded by PROJECT_STATE | this file |
| Q-001 | run AI_MODE | hybrid forced for all-layer qualify | `artifacts/qualification/20260922T163413Z` |
| P50-01 | intelligence | LIVE_PASS mutations=0 | `artifacts/pre50/intelligence_runtime/P50_01_REPORT.md` |
| P50-04 | dashboard | LIVE_PASS HTTP/WS | `artifacts/pre50/dashboard/P50_04_REPORT.md` |
| CI-01 | intelligence | COLONY-INTELLIGENCE-01 COMPLETE | `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md` |
| Series 1/2 | Gate 9B | Archived aborted | `artifacts/runs/series1_aborted`, `series2_aborted` |

## 8. STRUCTURED FAILURE STATUS

Runtime failures are **not** copied here as stack traces.

| Source | Role |
| --- | --- |
| SQLite `failures` (+ related action/planner tables) | Authoritative structured failure rows per run |
| `runtime/data/rimplayer.sqlite3` | Ledger for runs, actions, alerts, grand/commander |
| `runtime/logs/rimplayer.log` | Controller wall log |
| `artifacts/diagnostic/<timestamp>/` | Bounded diagnostic bundles (`LATEST` pointer) |
| Dashboard `/api/dashboard/runs/{id}/failures` | Read-only projection |

Fingerprint/category summary belongs in diagnostic artifacts; PROJECT_STATE only points here.

## 9. ACTIVE TEST / QUALIFICATION STATUS

| Check | Last recorded (ACTIVE-CORE-01 Phase 5 @ e5362b7) |
| --- | --- |
| ruff | PASS |
| mypy `src/rimplayer` | PASS (312 files) |
| pytest | **1129 passed**, 2 skipped |
| dashboard Vitest | 22 passed |
| dashboard `npm run build` | PASS |
| `validate_kb` | PASS (190 sources, 958 records) |
| `scripts/check_project_state.py` | PASS |

Short live qualifications (BOT_DISPOSABLE_TEST only):

| Qual | Result |
| --- | --- |
| `qualify intelligence-runtime` | LIVE_PASS (historical P50-01); Phase 5 re-run **BLOCKED** (RIMAPI down) |
| `diagnose bundle` (Phase 5) | Diagnostic stage PASS; `rimapi=unreachable` evidence in `artifacts/diagnostic/20260924T055715Z/` |
| `qualify pre50` | PRE50_READY=true |
| survival-open selective food/temp/power | LIVE_PASS 3/3 |
| dashboard-check / P50-04 | LIVE_PASS |
| Combat waves | SKIPPED_FROZEN |

ACTIVE-CORE-01 Phase 5 offline gate **PASS**. Live short **BLOCKED** (not LIVE_PASS). Report: `artifacts/refactor/ACTIVE_CORE_01_REPORT.md`.

## 10. ACTIVE CLI

Top-level: `doctor`, `probe`, `observe`, `smoke`, `planner-eval`, `run`, `benchmark`, `report`, `dashboard`, `dashboard-check`, `qualify`, `diagnose`, `latency`, `capabilities`, `kb`, `rag`.

Common product commands:

```text
python -m rimplayer doctor
python -m rimplayer run --hybrid-ai --max-days 2
python -m rimplayer qualify intelligence
python -m rimplayer qualify intelligence-runtime
python -m rimplayer qualify pre50
python -m rimplayer dashboard
python -m rimplayer dashboard-check
python -m rimplayer diagnose <stage>
```

Removed in Phase 2: `latency needle-depth`, `latency needle-opt`. `rag eval` validates corpus only (phase4 runner archived).

## 11. ACTIVE CONFIG

Important `Settings` / `.env` fields: `rimapi_url`, `rimworld_version` (1.5.4063), isolated save path, `AI_MODE` (`hybrid` for product), Grand/Commander/Needle cadence (10d / 2d / 6h), Needle model path (`needle3_16L.cact`), OpenRouter base URL + keys, RAG modes (Grand/Commander SHADOW, Needle OFF, vector OFF), dashboard bind `127.0.0.1:8787`, artifacts dir.

`run` requires `session_provenance=BOT_DISPOSABLE_TEST`.

## 12. ACTIVE DATA / PERSISTENCE

| Store | Path |
| --- | --- |
| Controller SQLite | `runtime/data/rimplayer.sqlite3` |
| Intelligence DB (if used) | under runtime / configured path |
| Isolated RimWorld saves | `runtime/rimworld_data/Saves/` |
| Artifacts | `artifacts/` (never archive-moved as a tree) |
| Knowledge corpus | `research/rimworld_kb/` |
| Needle weights | `runtime/models/` |
| Pre-pod archive | `archive/pre_pod/2026-09-24/` |

SQLite: no DROP; unused tables may be marked legacy later.

## 13. FROZEN COMPONENTS

| Component | Why frozen | Evidence | Edit allowed when |
| --- | --- | --- | --- |
| combat | Operator freeze; PRE50 waves skipped | `artifacts/pre50/FROZEN.json` | Explicit thaw + live re-qualify |
| food | FROZEN PASS after P50-03 | food + selective artifacts | Regression only with new live evidence |
| temperature | FROZEN PASS | temp artifacts | same |
| power | FROZEN PASS | power artifacts | same |
| actions_equip | FROZEN PASS | P006 equip readback | same |
| dialogs | FROZEN PASS | qualify `07_dialogs` | same |
| hierarchy | FROZEN PASS | hierarchy smoke artifact | same |
| semantic/vector RAG | FROZEN_OFF | FROZEN.json | Product decision to enable |

## 14. INACTIVE / PRE-POD INDEX

| Feature | Reason archived | Archive path | Restore notes |
| --- | --- | --- | --- |
| intelligence `rag_queries` dup | Unused wrapper | `…/src/rimplayer/intelligence/rag_queries.py` | Move back + restore tests |
| RAG phase4 runner | Historical eval | `…/knowledge/rag/phase4_runner.py` | Restore CLI phase4 call |
| Needle depth 20v16 harness | Historical latency | `…/latency/depth*.py` | Restore CLI `needle-depth` |
| Needle opt bench | Historical | `…/latency/optimization.py` | Restore CLI `needle-opt` |
| planner `memory.py` | Never wired | `…/planner/memory.py` | Move back if revived |
| `compile_graph` stub | Unused | deleted from `graph.py` | Re-add if needed; keep `plan()` |
| Living trackers | Replaced by PROJECT_STATE | `archive/…/docs/tracking/*` | Read-only history |
| MEDIUM candidates | Not moved | still under `src/` | vector, five_day, soak, benchmark, smokes, strategy_eval |

Full table: `archive/pre_pod/2026-09-24/MANIFEST.md`.

## 15. KNOWN UNKNOWNS

- Live hostile pawn positions / engagement distance (E-4).
- Whether meal bills can be created with current allowlist (C-10).
- Social intelligence collector production callers (`UNKNOWN_KEEP`).
- OpenRouter Commander latency distribution (incomplete; no REPORT).
- Gate 9B series 3 survival rates (registered, never started).
- True multi-day hierarchy soak (PRE50 reused frozen smoke + tip hooks).
- IDE browser MCP dashboard verification.

## 16. PRE50 STATE

**PRE50_READY=true.** Proposal issued. **AWAITING_OPERATOR_GO=true.**

| Item | Value |
| --- | --- |
| Command | `python -m rimplayer qualify pre50` |
| Report | `artifacts/pre50/PRE50_READINESS_REPORT.md` |
| Summary | `artifacts/pre50/PRE50_CHECK_SUMMARY.json` |
| Proposal | `artifacts/soak50/SOAK50_PROPOSAL.json` |
| Readiness | `artifacts/soak50/READY_FOR_SOAK50.md` |
| `soak50_lock` | **false** (do not write) |
| `runs_started` | **false** |

Accepted limitations for proposal: Tier-2 NOT_RUN; no browser MCP; compressed hierarchy tip-supplemented; RAG vector OFF.

## 17. GATE9B STATE

**UNTOUCHED** by SOAK50 proposal. Do not mix with PRE50 soak.

| Item | Value |
| --- | --- |
| Series 3 | REGISTERED (`artifacts/runs/series3/SERIES.json`) |
| Lock | `artifacts/runs/benchmark_lock.json` rng `1855573211` |
| `runs_started` | false |
| Series 1 / 2 | Archived aborted |
| Gate 9C | Optional; not started |

Starting Gate 9B requires a **separate** explicit operator decision (not soak GO alone).

## 18. EXACT NEXT STEPS

1. **DONE:** ACTIVE-CORE-01 Phases 0–5 (inventory, HIGH archive, PROJECT_STATE, diagnose bundle, offline gate + report). Verdict **PASS**; live short BLOCKED (RIMAPI down at verify).
2. **STOP** — operator reviews `PROJECT_STATE.md` + `artifacts/refactor/ACTIVE_CORE_01_REPORT.md`. Do **not** resume P50-01..05 implementation.
3. Optional when RIMAPI up: short `diagnose bundle` and/or `qualify intelligence-runtime` (0 intel mutations) on BOT_DISPOSABLE_TEST to clear Phase 5 live BLOCKED.
4. On explicit soak **GO** only: revalidate fingerprints + ModsConfig + versions → refuse on drift → write immutable `soak50_lock` → start dashboard → ONE 50-day colony.
5. Do **not** start Gate 9B from soak GO; require a separate decision. Combat remains FROZEN.

## 19. PROTECTED INVARIANTS

- **Single writer:** only `ActionExecutor` mutates RIMAPI.
- **Deny-by-default:** allowlisted `AllowedMutation` + `extra=forbid` DTOs; integer IDs.
- **No god-mode:** no health/needs/stat edits, spawn, teleport, weather, goodwill, etc.
- **Normal profile protection:** never write Ludeon user `ModsConfig` / saves; isolated `-savedatafolder` only.
- **No DevQuick** / admin cheats on production path.
- **Test-admin separation:** qualification admin/test routes stay out of Needle/cloud prompts.
- **AI boundary:** Grand = doctrine only; planners emit intents only; no raw HTTP/routes/coords to models.
- **No unbounded retry loops** in production controllers.
- **Live PASS only from live evidence** — never “looks correct.”
- **One tracker:** human/LLM status lives only in `PROJECT_STATE.md` (+ slim `README.md`).

## 20. LLM HANDOFF BLOCK

```text
CURRENT STATUS:
  Branch refactor/active-core-01 (from p50/integration @ 0416c15); tip e5362b7.
  PRE50_READY=true; AWAITING_OPERATOR_GO=true; soak50_lock=false; Gate9B=UNTOUCHED.
  Combat FROZEN. Food/temp/power FROZEN_PASS. P50-01..04 frozen as historical refs.
  ACTIVE-CORE-01 PASS (Phase 5 offline). Live short BLOCKED (RIMAPI unreachable).
  Report: artifacts/refactor/ACTIVE_CORE_01_REPORT.md

ACTIVE BLOCKERS:
  None technical for PRE50 — waiting on operator GO for soak.
  Phase 5 live re-verify blocked until RIMAPI is up (optional).
  Do not treat historical cab98cb4 smoke FAIL as the campaign tip.

NEXT COMMAND/TASK:
  STOP for operator review. Await soak GO (or optional live diagnose/qualify when RIMAPI up).
  Read PROJECT_STATE.md; failures → SQLite failures + artifacts/diagnostic + runtime/logs.

DO NOT:
  Write soak50_lock / start 50-day run / start Gate 9B without explicit GO.
  Resume P50-01..05 implementation from this consolidation pass.
  Edit combat while FROZEN.
  Merge wholesale from p50/01..04 worktrees.
  Create new root STATUS/CHECKLIST/ERROR_LOG/IMPLEMENTATION_STATUS trackers.
  Copy stack traces into PROJECT_STATE.
```
