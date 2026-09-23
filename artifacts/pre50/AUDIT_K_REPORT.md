# Track K — Read-only audit (K001–K012)

**Date:** 2026-09-23  
**Workspace:** `D:\Rim_worldplayer`  
**Mode:** READ-ONLY (source untouched; this report is the only write)  
**Plan:** `pre50_readiness_campaign_c70597b7` Track K

---

## AGENT RETURN (§41 / agent contract)

```
AGENT: Track K (read-only audit)
ROOT_CAUSE: n/a (audit; no defect fix)
EVIDENCE: artifacts/pre50/AUDIT_K_REPORT.md (this file); code paths cited under FINDINGS
RED_TEST: none (audit does not add tests)
FILES_CHANGED: artifacts/pre50/AUDIT_K_REPORT.md only
SHARED_CHANGE_REQUESTS: none required by this audit
FOCUSED_TESTS: none run (read-only; architecture import check executed in-process only)
RESULT: AUDIT_COMPLETE — 8 PASS / 2 PARTIAL / 2 NOT_IMPLEMENTED (soak pending Track I)
LIVE_MICROCHECK_NEEDED: false
READY_TO_FREEZE: false (audit track; soak stop/no-reroll not yet implementable)
REMAINING_RISK: 50-day soak harness absent (K008–K010); clear-raid not on FORBIDDEN_ROUTES (deny-by-default still blocks); combat freeze has policy doc but no content hash baseline; dashboard routes do not pass a separate controller_db_path (same path by construction)
```

---

## FINDINGS (K001–K012)

### K001 — Mutation boundaries (only ActionExecutor for player mutations) — **PASS**

| Check | Evidence |
| --- | --- |
| Single writer | `ActionExecutor` docstring: “The only runtime component allowed to mutate RimWorld.” Mutations go through `authorize()` then `transport.request`. |
| Intent-only modules | `brain`, `planner/*`, `grand_strategy/*`, `reflexes`, `combat`, `medical`, `production`, `map_analyst`, `playbooks/*` emit `ActionIntent` only; no `rimplayer.transport` imports. |
| Architecture guard | `tests/unit/test_architecture_guards.py` + live AST scan: **offenders NONE** against banned packages. |
| Saves / lifecycle | `SaveManager.save/load` and lifecycle gameplay writes call `executor.execute(...)`. Lifecycle/observer/cli use `transport.request` for **GET**/health/lifecycle reads only in sampled paths. |

**Residual:** Diagnostic CLI live-write and qualification setup use Transport outside the forbidden planner packages by design; player mutations still authorize through ActionExecutor when using the production loop.

---

### K002 — Qualification admin routes off Grand / Commander / Needle / reflexes / ActionExecutor — **PASS** (soft note)

| Check | Evidence |
| --- | --- |
| `rimplayer-test` call sites | Confined to `qualification/scenarios/*` (+ docs in contracts). Not imported by Grand, Commander, Needle, reflexes, combat, medical, production. |
| Executor hard ban | `FORBIDDEN_ROUTES` lists injure/fire/food-deplete/set-temperature/power-fixture/clear-manhunters/etc. `authorize()` rejects forbidden and non-allowlisted routes. |
| Live check | `POST /api/extensions/rimplayer-test/clear-raid` is **not** in `FORBIDDEN_ROUTES`, but `authorize(...)` raises `AuthorizationError: route not in allowlist`. Deny-by-default holds. |
| Model tools | `FORBIDDEN_MODEL_TOOLS` bans raw RIMAPI / draft / Goto / etc. Grand client prompts forbid ActionIntents and RIMAPI. |

**FINDING-K002-SOFT:** Register `clear-raid` (and any other test-extension POSTs used only by ScenarioTransport) on `FORBIDDEN_ROUTES` for defense-in-depth. Not a production bypass today.

---

### K003 — Normal-profile protection — **PASS**

| Check | Evidence |
| --- | --- |
| Path constant | `USER_LUDEON_CONFIG` = `%LOCALAPPDATA%\...\RimWorld by Ludeon Studios`. |
| Hard refuse | `prepare_isolated_data`, `write_isolated_modsconfig`, Prefs patch, `qualify` guards, scenario flows: abort / `normal_profile_touched` if savedata resolves to Ludeon path. |
| Isolation | Default `runtime/rimworld_data`; `session_provenance=BOT_DISPOSABLE_TEST`; CLI refuses live runs without disposable marker. |
| ModsConfig | Isolated order rewritten only under isolated savedata (`ISOLATED_ACTIVE_MODS`). |

---

### K004 — Dashboard read-only (vs RimWorld) — **PASS**

| Check | Evidence |
| --- | --- |
| Package contract | `dashboard/__init__.py`, `repository.py` (SQLite `mode=ro`), routes docstring. |
| No RIMAPI writers | `assert_dashboard_mutation_isolation` bans imports of `executor` / `transport` / `intents` / `loop`. |
| Writes allowed | `PUT` personality/cadence enqueue **controller config requests** into SQLite only — never RIMAPI. |
| CLI | `dashboard` help: “does not call RIMAPI”. |

---

### K005 — run_id / timeline_id correctness — **PASS**

| Check | Evidence |
| --- | --- |
| Latest selection | `latest_run_id()` = `ORDER BY started_at DESC LIMIT 1`. |
| Scoped queries | actions/alerts/failures/planner/saves/epochs/grand/dialogs filtered `WHERE run_id = ?`. |
| Detail routes | `/api/dashboard/runs/{run_id}` → `_run_or_404` → `build(run_id)` (not latest). |
| Projection | `RunSummary.run_id` / `timeline_id` from requested run’s timeline/snapshot. |

**Residual:** Live home uses newest `started_at`; correct for “current” if only one live run. Historical `/run/:id` does not stick to live (API-level).

---

### K006 — Stale vs fresh dashboard semantics — **PASS**

| Check | Evidence |
| --- | --- |
| Fresh window | `_FRESH_SECONDS = 20.0` on snapshot age. |
| Badges | Heartbeat present + snapshot stale → `CONTROLLER_ALIVE_STATE_STALE`; fresh snapshot → `LIVE` / pause variants. |
| Flags | `GameSummary.snapshot_stale`, `snapshot_age_seconds`, `heartbeat_age_seconds`. |
| Colonists | `_colonists(..., stale=stale)` marks stale pawn views. |

---

### K007 — Failure visibility (no silent empty success) — **PASS** (residual UI risk)

| Check | Evidence |
| --- | --- |
| Repository | Section statuses: `OK` / `NO_DATA` / `QUERY_FAILED` / `DB_MISSING` / `DB_UNREACHABLE`. Core query failure → `DATA_ERROR`; optional → `DEGRADED`. |
| Truth | `dashboard/truth.py` `build_truth` / `_data_health`; `DB_MISMATCH` when dashboard ≠ controller path. |
| Projection | `build()` attaches `data_health` + `truth`; controller note set on `DATA_ERROR` / `DEGRADED` / `DB_MISMATCH`. |
| Check tool | `python -m rimplayer.dashboard.check` exists (`dashboard/check.py`). |
| Smoke | `build_live()` on missing DB → `data_health.status == DATA_ERROR` (not healthy empty). |

**FINDING-K007-RESIDUAL:** `routes.configure` / `create_app` construct `DashboardProjection(repo)` **without** `controller_db_path` (defaults to same file via CLI). Mismatch detection needs an explicit second path. Frontend must render `data_health` / `DATA_ERROR` (Track E); this audit did not re-prove UI copy.

---

### K008 — 50-day stop conditions — **NOT_IMPLEMENTED**

| Check | Evidence |
| --- | --- |
| Soak harness | No `qualify soak`, no `src/rimplayer/**/soak*.py`, no `artifacts/soak50/`. Track I still open. |
| Related bounds | Scenario phase machine has 30s no-progress; day0/observer use elapsed ticks — **not** the 50-day soak contract. |
| Plan requirement | Elapsed ticks `>= 3_000_000`, wall no-progress watchdog, dashboard-fail-stop, crash artifacts — **absent** for soak50. |

**Blocks PRE50 soak start until Track I delivers stop conditions.**

---

### K009 — Save / checkpoint logic — **PARTIAL**

| Check | Evidence |
| --- | --- |
| Production saves | `SaveManager.save` → ActionExecutor `save_game`; verifies file stability; `ledger.record_checkpoint`; unverified → `SAVE_FAILURE`. |
| Lifecycle restart | Save → verify path → load; rejects `fresh_tick_before_checkpoint`. |
| Soak milestones | Day 0/2/5/10/20/30/40/50 checkpoint reports + no-overwrite + no reload on clean run — **not present** (depends on Track I). |

---

### K010 — No-reroll guarantee — **PARTIAL**

| Check | Evidence |
| --- | --- |
| Gate 9B | `benchmark_runner.py`: `no_rerolls: True`; in-flight attempts counted, never rerolled; tests cover interrupted attempts. |
| Five-day qualify | Resume skips completed indices. |
| Soak50 lock | `artifacts/soak50/soak50_lock.json` immutable no-reroll — **not present**. Plan §16–19 registration not started. |

---

### K011 — RAG read-only in SHADOW — **PASS**

| Check | Evidence |
| --- | --- |
| Defaults | `Settings`: `rag_grand=SHADOW`, `rag_commander=SHADOW`, `rag_needle=OFF`, `rag_mode=SHADOW`. |
| Injection gate | `GameLoop._rag_reference` / `_knowledge_reference`: returns text **only** when mode is `ACTIVE`; SHADOW persists retrieval row with `context_injected=False` and returns `None`. |
| Needle | Needle RAG OFF by default; builder returns `[]` when OFF. |
| Fail-open | Retrieval exceptions degrade to no RAG; planners continue. |

---

### K012 — Combat files unchanged — **PASS** (policy; no hash baseline)

| Check | Evidence |
| --- | --- |
| Freeze doc | `artifacts/scenarios/20260923T121015Z/survival-pack/FROZEN.md`: combat / combat-waves **FROZEN**; do not edit `combat.py` for pack work. |
| Intent-only | `combat.py` emits `ActionIntent` only; architecture guard still clean. |
| Git | Repo has **no commits on `main`**; cannot prove “unchanged since freeze” via `git log`/`git diff`. |
| Hash now | `combat.py` SHA-256 `9A3EBAA5330C0267A414D7C9BCF0A9FB5BB7FC73B28E204290DD2C5B8FAB62CA` (snapshot for later compare). |

**FINDING-K012-SOFT:** Freeze artifact lacks a recorded `combat.py` content hash. Coordinator should pin hash into `artifacts/pre50/FROZEN.json` when freezing for PRE50.

---

## Scoreboard

| ID | Topic | Verdict |
| --- | --- | --- |
| K001 | Mutation boundaries | **PASS** |
| K002 | Admin routes isolation | **PASS** (soft: clear-raid FORBIDDEN) |
| K003 | Normal profile | **PASS** |
| K004 | Dashboard RO | **PASS** |
| K005 | run_id / timeline_id | **PASS** |
| K006 | Stale vs fresh | **PASS** |
| K007 | Failure visibility | **PASS** (residual frontend / controller_db wiring) |
| K008 | 50-day stop conditions | **NOT_IMPLEMENTED** |
| K009 | Save / checkpoint | **PARTIAL** (production OK; soak milestones missing) |
| K010 | No-reroll | **PARTIAL** (9B OK; soak50 lock missing) |
| K011 | RAG SHADOW RO | **PASS** |
| K012 | Combat unchanged | **PASS** (policy; pin hash) |

**Track K overall:** `AUDIT_COMPLETE` — production safety boundaries look sound; **soak-path items K008–K010 block PRE50 soak** until Track I + registration.

---

## Soft SHARED notes (not applied; audit only)

1. Add `("POST", "/api/extensions/rimplayer-test/clear-raid")` to `FORBIDDEN_ROUTES`.
2. Pass `controller_db_path=settings.db_path()` explicitly into dashboard projection/check always.
3. Record `combat.py` SHA-256 in freeze metadata when writing `artifacts/pre50/FROZEN.json`.

---

## Absolute stops confirmed by this audit

- Do **not** start the 50-day soak: K008 stop conditions absent; K009/K010 soak guarantees absent; plan §16 `PRE50_READY` not claimed.
- Do **not** touch Gate 9B / normal Ludeon profile / combat (policy reaffirmed).
