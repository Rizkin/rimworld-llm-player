# Lay of the land — architecture & observability audit

**Audit date:** 2026-09-23  
**Method:** static source + existing logs/DB/artifacts only. No project Python imports, no pytest/ruff/mypy/builds, no HTTP, no process control, no Ledger mutations.  
**Contract:** only this file was written under the audit pass.  
**Evidence rule:** every material claim carries `EVIDENCE_TYPE` + path + symbol/line. `CODE_WIRED` ≠ works. Historical PASS ≠ works now.

### Post-audit status tip (2026-09-23) — not part of the audit evidence

Living project tip (see `IMPLEMENTATION_STATUS.md` / `CHECKLIST.md` / ERROR_LOG §25): **COLONY-INTELLIGENCE-01 COMPLETE** — WAVE 6 live `qualify intelligence` LIVE_PASS (0 mutations); offline pytest **1086**; report `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`. Survival-pack REPAIR-04 still OPEN on food/temp/power (**combat FROZEN**); Gate 9B on hold. Next: isolate one survival subsystem. This note does not retract any audit claim below.

---

## PROCESS_TOPOLOGY

| Process | Role | How started | stdout/stderr | Talks to |
| --- | --- | --- | --- | --- |
| **Controller** (`python -m rimplayer …`) | GameLoop, Observer, planners, ActionExecutor | User CLI | stdout StreamHandler + `runtime/logs/rimplayer.log` | RIMAPI HTTP, OpenRouter HTTP, SQLite |
| **RimWorld + RIMAPI + RimPlayerBridge** | Game + HTTP API | `Launcher.launch` → `subprocess.Popen(cmd)` (no stdout/stderr redirect → **inherited**) | Inherited console / Unity `Player.log` | Controller via `:8765` |
| **Dashboard** | Read-only UI + config enqueue | `cmd_dashboard` → `uvicorn.run` **in-process** (not a separate Popen) | uvicorn log_level=info to console | SQLite only (no RIMAPI) |
| **SQLite** | Controller history SoT | `Ledger` connect at runtime | n/a | Controller + dashboard |
| **Cloud (OpenRouter)** | Grand + Commander structured JSON | httpx from grand/commander clients | n/a | Controller outbound |
| **Needle (local)** | Operational semantic proposals | Cactus/16L runtime or heuristic fallback | n/a | In-process |

```text
User CLI
  ├─ doctor/probe/observe/smoke/run/benchmark/qualify/…  → Controller
  │     ├─ Launcher.Popen ──────────────────────────────→ RimWorld(+RIMAPI+Bridge)
  │     ├─ Transport GET/POST ──────────────────────────→ RIMAPI
  │     ├─ OpenRouter ──────────────────────────────────→ Grand/Commander
  │     ├─ Needle runtime (local) ──────────────────────→ proposals
  │     └─ Ledger SQLite ←──────────────────────────────→ dashboard uvicorn
  └─ dashboard  → uvicorn in same process → React SPA
```

**Evidence:** `CODE_WIRED` `launcher.py:270–304` (`Popen(cmd)` no `stdout=`/`stderr=`); `cli.py:1252–1260` (`uvicorn.run`); `logging.py:18–20`; `loop.py:214–615`.

---

## DATA_FLOW

```text
Observer.poll_fast / poll_strategic / SSE
  → ColonyState (+ alerts.observe, map_analyst)
  → [optional] intelligence collectors → IntelligenceStore / synthesis / briefs
  → collect_deterministic_intents (reflexes/combat/medical/production/day0)
  → [optional] Grand doctrine (pause) → Commander epoch plan (pause)
  → [optional] Needle schedule/event → graph_plan → SemanticProposal
  → validate → capability_router → ActionIntent
  → IntentArbiter → ActionExecutor.authorize → Transport.request
  → Verifier.classify_acceptance → ledger.record_action (+ pending)
  → dashboard sampler snapshot / heartbeat (+ optional /api/dashboard/intelligence)
```

**Evidence:** `CODE_WIRED` `loop.py:258–535`; `executor.py:82–241`; Grand doctrine-only `grand_strategy/manager.py` package docs + `client.py` (no ActionIntent). Intelligence package `src/rimplayer/intelligence/` is read-only; GameLoop persist wiring still SCR (ERROR_LOG §25).

---

## ERROR_FLOW

```text
exception
  → catcher (LOG_AND_CONTINUE | FALLBACK | PERSIST_AND_CONTINUE | RE-RAISE)
  → logger (format: asctime level name message; traceback only if exc_info=True)
  → SQLite failures{}  **almost only SAVE_* via saves.record_failure**
  → strategy tables may store DEGRADED / fallback labels
  → dashboard badge from heartbeat age / snapshot / failures count
  → colony usually continues (AI fallbacks; executor returns ActionResult)
```

**Pre-ledger init:** `Ledger.__init__` / sqlite connect has **no** try/except → process abort; no `run_id` / failure row possible.  
**Evidence:** `CODE_WIRED` `ledger.py:404–420` region (connect+_init); `saves.py:209`, `:242` only `record_failure` call sites; `logging.py:22–26`.

---

## TEST_TOPOLOGY

| Layer | What | Injection? |
| --- | --- | --- |
| Unit fixture | `tests/unit/*`, synthetic `ColonyState` | No RimWorld |
| Mock API | FakeTransport / FakeObserver smokes | No live POST |
| Real API | `tests/live/test_readonly.py`, smoke/qualify live phases | Player-action only via Executor |
| Natural live | Gate 9B benchmark, five-day qualify, `run` | Storyteller RNG; no admin inject |
| Injectable live | **Not present** in production allowlist | `/incident/trigger` = `ADMIN_FORBIDDEN` |

**Evidence:** `CODE_WIRED` `latency/scenarios.py:1–4`; `authorization.py:83`; `benchmark_runner.py:105–116`; `regressions.py` scenario builders (fixtures).

---

# Sections 1–25

## 1. CLI entrypoints

| Command | Module | Starts RW | Gameplay mutate | Cloud | Needle | DB | Artifacts | Read-only? |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `doctor` | `cli.cmd_doctor` | No (may focus window) | No | No | No | bind_facts write | print | Mostly RO; **CONTROLLER_CONFIG_WRITE** bind facts |
| `probe` | `cli.cmd_probe` | Optional live-write session | Yes if `--live-write` via Executor(+diagnostic) | No | No | Yes | write caps | No when live-write |
| `observe` | `cli.cmd_observe` | Attach | No | No | No | Yes | print | RO API |
| `smoke *` | `cli.cmd_smoke_*` | Yes (isolated) | Yes via Executor | suite-dependent | suite-dependent | Yes | `artifacts/rimapi_live/*` | No |
| `planner-eval` | `cli.cmd_planner_eval` | No | No | No | Offline eval | No | `artifacts/planner_eval` | Offline |
| `run` | `cli.cmd_run` | Yes | Yes | if AI mode | if AI mode | Yes | `ai_demo_2day.json` | No |
| `benchmark` | `cli.cmd_benchmark` | Yes | Yes (AiMode.NONE) | No | No | Yes | series lock/reports | No |
| `report` | `cli.cmd_report` | No | No | No | No | RO read | print | Yes |
| `dashboard` | `cli.cmd_dashboard` | No | No RIMAPI | No | No | RO + config enqueue | serves SPA | RIMAPI RO; **CONTROLLER_CONFIG_WRITE** personality/cadence |
| `qualify` | `qualification.commands` | Phase-dependent | Phase-dependent (`intelligence` = GET-only, 0 mutations) | cloud phase | hierarchy | Yes | `artifacts/qualification/` + `artifacts/intelligence/` | RO for `intelligence` |
| `diagnose` | `diagnostic.commands` | Stage-dependent | Mostly stubs | No | No | preflight RO | `artifacts/diagnostic/` | Mostly offline |
| `latency` | `cli.cmd_latency` | No (depth may spawn) | No gameplay | OpenRouter runners | Needle benches | No | `artifacts/latency` | Offline/cloud bench |
| `capabilities` | `cli.cmd_capabilities` | No | certify refuses POST without flags | No | No | No | catalogues | Discover RO |

**Evidence:** `CODE_WIRED` `cli.py:64–200` parsers; `cli.py:1902–1965` dispatch; `cmd_run:1115–1147`; `cmd_dashboard:1252–1260`.

---

## 2. GameLoop runtime order

`GameLoop.run` sequence (`loop.py:214+`):

1. `ledger.start_run` / `start_timeline`; bind executor context  
2. `AlertTracker`; `observer.start_sse`  
3. Load Needle runtime + `NeedlePlanner`; optional `StrategicEpochManager` / `GrandStrategyManager`  
4. `_restore_run_config`; `cloud_planner_for`; `BlockingDialogManager`  
5. `asyncio.create_task(_heartbeat_loop)`  
6. Per tick: `poll_fast` → apply controller config → `_execute_immediate` → dialogs → grand/epoch reviews → `poll_strategic` → alerts → analyst → watchdog → dashboard line/sample → deterministic intents → Needle graph (if due) → `sort_intents` → **`executor.execute`** → saves → recovery → sleep  

**Evidence:** `CODE_WIRED` `loop.py:214–558`, heartbeat `:617–636`.

---

## 3. Writers — six categories

| Category | Typical loci | Notes |
| --- | --- | --- |
| **GAMEPLAY_RIMAPI_WRITE** | `ActionExecutor._execute_locked` → `transport.request` after `authorize` | Production path |
| **TEST_ADMIN_RIMAPI_WRITE** | `qualification/faults.py:451` raw `POST /game/pause`; probe `diagnostic_probe=True` cache routes | Outside normal gameplay allow; faults pause bypasses Executor |
| **SQLITE_PERSISTENCE_WRITE** | `ledger.py` INSERT/UPDATE | Controller history |
| **CONTROLLER_CONFIG_WRITE** | `dashboard/strategy_config.py` enqueue + `active.json`; bind_facts; write_probe caps | Not RimWorld gameplay |
| **FILESYSTEM_WRITE** | reports, artifacts, logs, bridge_debug.log (C#) | Many CLI/harness writers |
| **PROCESS_CONTROL** | `Launcher.launch` / `terminate` / `taskkill` | RimWorld lifecycle |

**Evidence:** `CODE_WIRED` `executor.py:59–60`, `:138–144`; `authorization.py:430–453`; `faults.py:451`; `strategy_config.py:1`, `:28–33`; `launcher.py:270–342`.

---

## 4. Is ActionExecutor the only production `GAMEPLAY_RIMAPI_WRITE`?

**Answer: YES for production gameplay mutations — with documented exceptions that are not production gameplay.**

| Path | Class | Verdict |
| --- | --- | --- |
| `ActionExecutor.execute` | GAMEPLAY_RIMAPI_WRITE | **Only** allowlisted semantic mutations in `run` / smokes / lifecycle / dialogs / saves that go through Executor |
| Lifecycle / dialogs / day0 / combat / demo_start | GAMEPLAY via Executor | Call `executor.execute` — not direct POST |
| `probe --live-write` | TEST_ADMIN (+ diagnostic_only cache) | Uses Executor with `diagnostic_probe=True` (`cli.py:717`) |
| `write_probe.py` | FILESYSTEM (caps JSON) | Does not POST itself |
| Dashboard personality/cadence | CONTROLLER_CONFIG_WRITE | Explicitly never RIMAPI (`strategy_config.py:1`) |
| `qualification/faults.py` `POST /game/pause` | TEST_ADMIN_RIMAPI_WRITE | **Exception:** raw Transport POST, not Executor |
| Observer / capabilities / doctor | READ | GET only |
| OpenRouter httpx | Cloud I/O | Not RIMAPI |

**Evidence:** `CODE_WIRED` `executor.py:59–60`; lifecycle `executor.execute` sites `lifecycle.py:229+`; `faults.py:451`; grep of `transport.request("POST"` under `src/rimplayer` → faults + Executor path only for gameplay.

---

## 5. Processes & pipe handling

| Launch | stdout | stderr | Notes |
| --- | --- | --- | --- |
| `subprocess.Popen(cmd)` RimWorld | **inherited** (default) | **inherited** | No PIPE/DEVNULL/CREATE_NO_WINDOW |
| Steam URI fallback | n/a (`os.startfile`) | n/a | Raises `LaunchError` — no handle |
| `taskkill` / `tasklist` | `capture_output=True` | captured | Terminate path only |
| Dashboard | in-process uvicorn | console | Not a child process |
| Qualify/diagnose npm/dotnet | `subprocess.run` with captured or logged output | varies | Harness only |

**Who reads RimWorld pipes?** Nobody in controller code — Unity logs to default `Player.log`.  
**Evidence:** `CODE_WIRED` `launcher.py:294`; `cli.py:1252–1260`.

---

## 6. Grand Strategy

- Constructed when `grand_strategy_days` set (`loop.py:240–248`).  
- `request_grand_plan` → OpenRouter structured plan; failures → `(None, record)` then manager `_fallback` → baseline / `GRAND_STRATEGY_DEGRADED`.  
- **Doctrine only** — no `ActionIntent`, no RIMAPI. Nested Needle in grand pause is a no-op (`review.py`).  
- Cadence: scheduled `needs_grand`; emergency via regime/personality (`manager.py`).  

**Evidence:** `CODE_WIRED` `loop.py:240–248`, `:307–310`; `grand_strategy/client.py:124–218`; `manager.py:433–451`; `baseline.py:49–65`.

---

## 7. Commander / strategic epochs

- Nested inside grand boundary or standalone `_epoch_review` (`loop.py:311–312`).  
- Output: `StrategicEpochPlan`; continuity fallback on credential/schema/exception (`commander_client.py:58–66`, `:137–151`) with `degraded=True`.  
- Epoch IDs from model or `epoch-{uuid}`; persisted via ledger epochs; bind to `grand_strategy_id`.  

**Evidence:** `CODE_WIRED` `planner/commander_client.py`; `strategy/epoch_manager.py` fallback paths.

---

## 8. Needle tools vs `NEEDLE_TOOL_MATRIX.md`

| Fact | Status |
| --- | --- |
| Registered tools | **93** — matches matrix |
| Presented / routed | **18** — matches matrix |
| Class labels (DUPLICATE/FUTURE/…) | **DOCUMENTATION_ONLY** in matrix; code uses `routed` / `legacy` |
| Pipeline | retrieve → catalogue tools → validate → `route_semantic_proposals` → `ActionIntent` → Executor → Verifier |
| Unrouted | early `[]` in router; dead meal-bill branch if `routed` skipped |

**Evidence:** `CODE_WIRED` `NEEDLE_TOOL_MATRIX.md:5–8`; `planner/semantic_registry.py`; `planner/capability_router.py`; `DOCUMENTATION_ONLY` class legend `NEEDLE_TOOL_MATRIX.md:14–25`.

---

## 9. Needle wake / runtime mechanisms

| Mechanism | Wired? | Evidence |
| --- | --- | --- |
| 16L prefer | **CODE_WIRED** | `needle.py` `production_weights_path` / `load_needle_runtime` |
| 20L archive fallback | **CODE_WIRED** | same; no hot-swap after bind |
| Heuristic runtime | **CODE_WIRED** | load failure → `HeuristicNeedleRuntime` |
| Scheduled wake | **CODE_WIRED** | `NeedleScheduler.due` `"scheduled"`; armed in loop |
| Event wake (policy/regime) | **CODE_WIRED** | `note_event` from loop watches |
| Event wake (alerts) | **PARTIAL gap** | `route_alert.wake_needle` queues; `consume_needle_wakeups` **never called from `loop.py`** |
| Stale rejection | **CODE_WIRED** | `stale_needle_reason` / `executable_proposals` / `router.stale` |

**Evidence:** `CODE_WIRED` `strategy/needle_schedule.py`; `alerts/tracker.py:324–327`; `alerts/routing.py:77–95`; loop grep shows no `consume_needle_wakeups`.

---

## 10. Correlation map

| ID | Created | Persisted | Dropped between layers? |
| --- | --- | --- | --- |
| `run_id` | `ledger.start_run` | runs + FKs | Survives |
| `timeline_id` | `start_timeline` | timelines + FKs | Survives; stale Needle if changes |
| `grand_strategy_id` | plan install uuid | grand_strategy_cycles / epochs | **Not** on ActionIntent / actions |
| `epoch_id` | Commander/fallback | strategic_epochs | On Needle stamp; **not** on ActionIntent |
| `planner_request_id` | `build_observation` | graph `snapshot_id` only | **Dropped** — `record_planner_decision` uses new `decision_id`; no FK on actions |
| `intent_id` | ActionIntent default uuid | `actions.intent_id` PK | No link to planner/epoch/grand |
| `alert_instance_id` | normalizer / `open_alert` | alerts + alert_events | Not on intents; wake unused by loop |
| `dialog_id` | **no field** | `blocking_dialog_events.event_id` + fingerprint | Dashboard may synthesize `dialog-{event_id}` |

**Evidence:** `CODE_WIRED` `ledger.py:17–111` schema; `executor.py:226–241`; `planner/router.py` `build_observation`; `loop.py:178–191`.

---

## 11. Exception handler taxonomy (major)

| Site | Class | Traceback survives? |
| --- | --- | --- |
| `loop._record_strategy` / `_publish_dashboard_sample` | LOG_AND_CONTINUE | Yes at DEBUG (`exc_info=True`) |
| `loop` epoch persist | LOG_AND_CONTINUE | Yes WARNING + `exc_info` |
| `loop` profile watch OSError | SILENT_SWALLOW | No |
| `loop` recovery LifecycleError | LOG_AND_CONTINUE | Message only |
| `observer` SSE Exception | LOG_AND_CONTINUE | No |
| `executor` AuthorizationError | LOG_AND_CONTINUE → REJECTED | No |
| `needle` generate/load | FALLBACK | str only |
| `commander_client` outer | FALLBACK continuity | `str(exc)` |
| `grand_strategy/client` | FALLBACK record | outcome string |
| `grand manager` commander except | LOG_AND_CONTINUE (**no log**) | events only |
| `saves` soft fail | PERSIST_AND_CONTINUE | message; **no TB in diagnostic** |
| `dashboard/repository` sqlite Error | SILENT_SWALLOW → `[]` | No |
| `cmd_run` top-level | LOG_AND_RE-RAISE path → `log.exception` | Yes then exit 2 |
| `blocking_dialog/*` | none local | bubbles |

**Evidence:** `CODE_WIRED` cited line ranges in §ERROR_FLOW sources; `cli.py:1145–1147`.

---

## 12. Hidden-failure pattern search

| Pattern | In `src/rimplayer` production path |
| --- | --- |
| `except BaseException` | none |
| bare `except:` | none (Bridge C# has empty catch for disk) |
| `contextlib.suppress` | `loop.py:561` CancelledError |
| `return_exceptions=True` | none |
| `add_done_callback` | none |
| Heartbeat `create_task` | cancelled in `finally`; **no** `task.exception()` reader while live |
| `sys`/`threading.excepthook` | none |
| `warnings.filterwarnings` / `logging.disable` / `propagate=False` | none |

**Evidence:** `CODE_WIRED` repo grep; `loop.py:253`, `:560–562`.

---

## 13. `record_failure` coverage

**Schema columns:** `failure_id`, `run_id`, `timeline_id`, `game_tick`, `category`, `message`, `diagnostic_json`, `created_at` — **no** exception_type, traceback, first_seen, count columns.  
**Signature:** `ledger.record_failure(*, run_id, timeline_id, game_tick, category, message, diagnostic=None)`.

| Component | Can throw? | Catcher | `record_failure`? | type/TB/tick/run_id | Continues? |
| --- | --- | --- | --- | --- | --- |
| Observer | Yes | SSE self / loop | **No** | log | often |
| Executor | Auth/API as results | self | **No** | actions row | yes |
| Lifecycle | LifecycleError | loop/benchmark | **No** | warn | often |
| Dialogs | Yes | uncaught → run crash | **No** | — | if uncaught: no |
| Needle | Yes | self FALLBACK | **No** | info | yes |
| Commander | Yes | self FALLBACK | **No** | call record | yes |
| Grand | Yes | manager FALLBACK | **No** (cycle status) | `_last_error` | yes |
| Dashboard publisher | Yes | broadcaster | **No** | debug+exc_info | yes |
| Benchmark | Lifecycle/Timeout | runner | **No** | report reason | series policy |
| Saves | soft | self | **Yes** SAVE_* | tick/run; TB unused | yes |
| Pre-ledger init | Yes | none | **impossible** | — | abort |

**Observed DB:** `OBSERVED_IN_EXISTING_DB` `runtime/data/rimplayer.sqlite3` — `failures_count=2`, both `SAVE_FAILURE`; 90 runs, 34299 actions.

---

## 14. Logging context

| Field | In format? | In messages? |
| --- | --- | --- |
| timestamp / level / logger name | **Yes** `%(asctime)s %(levelname)s %(name)s %(message)s` | — |
| function / PID | **No** | rare |
| run_id / timeline_id / tick / action_id / planner_request_id / model | **No** | only if interpolated by caller |
| exception type / traceback | **No** | only with `exc_info=True` |

`runtime/logs/rimplayer.log`: **CODE_WIRED** always created when `setup_logging` runs (`get_logger` auto-calls if unset). Not a separate env toggle.  
**Observed:** log ~2.0 MB; ~45 Traceback historical hits; `commander=DEGRADED` count 12; no `record_failure` string hits.

**Secrets:** `.env` **PRESENT**; `OPENAI_API_KEY=PRESENT` (value not copied). Path: `D:\Rim_worldplayer\.env`.

---

## 15. SQLite topology & repeated failures

**Configured DB:** `RIMPLAYER_DB=runtime/data/rimplayer.sqlite3` (`CONFIGURED` `.env` + `config.db_path`). Empty stub files `runtime/rimplayer.db` / `runtime/rimplayer.sqlite3` exist size 0 — not the live store.

**Related tables (live):** runs, timelines, actions, pending_actions, planner_decisions, failures, alerts (+ occurrence_count, first/last_seen), alert_events, strategic_epochs/objectives/memory, grand_strategy_*, blocking_dialog_*, dashboard_snapshots, controller_heartbeats, controller_config_requests, …

**Storm shape for `failures`:** each call **INSERT new row** — no upsert; no `first_seen`/`last_seen`/`count`/`last_exception` on failures. Alerts **do** aggregate via `occurrence_count` + last_seen updates. Arbiter breakers are **in-memory** (not DB).

**Evidence:** `CODE_WIRED` `ledger.py:102–111`, `:627–658`, alerts update paths; `OBSERVED_IN_EXISTING_DB` failure rows; `arbiter.py:109–145`.

---

## 16. Fallbacks — DEGRADED vs root cause

| Fallback | Root cause preserved? | Terminal? | SQLite | Dashboard DEGRADED? | Healthy lookalike? |
| --- | --- | --- | --- | --- | --- |
| Grand baseline | Partial (`_last_error`, cycle status) | No | grand_strategy_cycles | doctrine status can show DEGRADED | Baseline ACTIVE vs degraded status distinguishable if status read |
| Commander continuity | call record failure_class / degraded | No | epoch meta | commander_status | Phase may show ACTIVE while status DEGRADED |
| Needle heuristic | INFO str; runtime label | No | planner stats | needle_runtime label | Distinct labels by design |
| Observer partial/null routes | raw None | No | no | stale / GAME_DISCONNECTED | Stale detailed pawns can look partly healthy |
| Dashboard defaults | swallowed repo errors → empty | No | RO | empty ≠ DEGRADED | Quiet empty UI |

**Evidence:** `CODE_WIRED` manager/commander/needle fallbacks; `dashboard/repository.py:26–31`.

---

## 17. Dashboard visibility (six cases)

SPA routes: `/`, `/system`, `/timeline`, `/run/:id`, `/strategy` (+ colonists/dialogs/runs).  
Badge logic: `NO_RUN` / `CONTROLLER_ERROR` / `CONTROLLER_DISCONNECTED` / `GAME_DISCONNECTED` / `RUNNING` / `LIVE` (`projection.py`).

| Case | Console/file | DB | Dashboard | Full TB | Correlation | Silent? |
| --- | --- | --- | --- | --- | --- | --- |
| Executor mid-run exception | Usually ActionResult warn | actions row; rarely failures | may stay LIVE if heartbeat/sample ok | rarely | intent_id on actions | Partially — result codes vs crash |
| Grand schema failure | INFO/records | cycle DEGRADED | Grand DEGRADED layer | no | grand_strategy_id | Operational continues |
| Needle crash | INFO → heuristic | few planner rows | needle runtime label | no | planner_request dropped | Yes if labels ignored |
| Observer parse crash | SSE log / transport category | no failure row | GAME_DISCONNECTED / stale | no | run_id only | Reconnect sleep |
| Background heartbeat death | cancel in finally | heartbeat age | CONTROLLER_DISCONNECTED (>15s) | no | run_id | Until age threshold |
| Init before run | print/`log.exception` | **none** | NO_RUN empty | if top-level log.exception | none | High risk |

**Evidence:** `CODE_WIRED` `projection.py:407–446`, `:724–736`; `loop.py:211–212`, `:617–636`; `cli.py:1145–1147`.

---

## 18. Logs on disk & RIMAPI Enabled

| Artifact | Present | Evidence type |
| --- | --- | --- |
| `runtime/logs/rimplayer.log` | Yes (~2.0 MB) | OBSERVED_IN_EXISTING_LOG |
| Isolated `runtime/rimworld_data/Player.log` | **Absent** | OBSERVED |
| Default Ludeon `Player.log` | Yes (~14 KB) | OBSERVED |
| `runtime/bridge_debug.log` | Yes | OBSERVED |
| Latest qualify | `artifacts/qualification/20260923T034809Z` | OBSERVED_IN_EXISTING_ARTIFACT |
| Latest diagnostic | `artifacts/diagnostic/20260923T034340Z` | OBSERVED_IN_EXISTING_ARTIFACT |
| `ERROR_LOG.md` | Historical narrative | DOCUMENTATION_ONLY |

**RIMAPI Logging Enabled:**  
- Static Settings: **no** Enabled field (`config.py`) → current effective runtime **UNKNOWN**.  
- Most recent log line: `[RIMAPI] Logging setting updated. Enabled: False, Level: DEBUG` — `OBSERVED_IN_EXISTING_LOG` (default Player.log). This is RIMAPI’s **file logging** flag, not mod load (mods still initialize in same log).

---

## 19. RimPlayerBridge

- Namespace / extension id: `rimplayer-bridge` under `/api/extensions/rimplayer-bridge/…` and `/extensions/rimplayer-bridge/…`.  
- Endpoints: `GET /health`; `POST /naming/faction|settlement|faction-and-settlement`.  
- Logging: `BridgeLog.Write/Error` → `runtime/bridge_debug.log` + `Verse.Log`; naming catches log `Log.Error` with exception.  
- Registration Harmony postfix on `ApiServer.Start` + GameComponent backup.

**Evidence:** `CODE_WIRED` `RimPlayerBridge.cs:16–57`, `:526–532`, `:549–616`; `OBSERVED_IN_EXISTING_LOG` bridge_debug AddRoute lines 2026-09-23.

---

## 20. Circuit breakers / idempotency (storms)

- `IntentArbiter`: per-kind breaker opens at **≥5** failures; cooldowns; idempotency TTL (`arbiter.py:109–145`).  
- Benign API refusals (“disabled work type”, vanished thing) do **not** open breaker (`executor.py:23–33`, `:169–170`).  
- Repeated ActionResult REJECTED → many **actions** rows + log warnings; **not** aggregated in `failures`.  
- Alerts: `occurrence_count` + last_seen updates (aggregation exists).  

**Evidence:** `CODE_WIRED` cited; `OBSERVED_IN_EXISTING_DB` alerts columns.

---

## 21. Test inventory (compressed)

| Suite | Tags |
| --- | --- |
| `tests/unit/*` | pure Python + ColonyState fixtures / mocks |
| `tests/planner/*` | pure / heuristic / snapshots |
| `tests/integration/*` | FastAPI TestClient / playbook fixtures (no live RW asserts) |
| `tests/live/test_readonly.py` | real RIMAPI optional |
| `qualification/*` | offline gates + live phases (lifecycle, actions, combat, five_day, faults infra-only) |
| `diagnostic/*` | mostly NOT_RUN stubs; `repo` offline |
| `benchmark.py` / `benchmark_runner.py` | real RIMAPI natural wait; `god_mode=False`; AiMode.NONE |
| `latency/scenarios.py` | **fixtures only** — docstring forbids RimWorld/RIMAPI |
| `regressions.py` SCENARIOS | synthetic ColonyState + DiagnosticSignals |

**Waits with code bounds (examples):** live attach `timeout=15|30`; Gate 9B poll `poll_seconds=2.0`; day0 `wall_limit = max(180.0, (target_ticks/60)*1.2)`. Wall-clock for storyteller events: **UNKNOWN**.

---

## 22. Deterministic scenarios — fixture vs real RimWorld

| Scenario | Existing mechanism | Real-RW trigger in repo? |
| --- | --- | --- |
| starvation | Fixture `starvation_*` / snaps | Natural hunger only |
| medical | Fixture bleeding/downed | Tend via PLAYER_ACTION; no injury inject |
| raid | Fixture `hostiles` | Storyteller only; no inject |
| fire | Fixture `fires` | No admin fire inject |
| heat/cold | Fixture weather.temperature | Tile climate; weather change FORBIDDEN |
| restart | Fixture signals + **live** lifecycle qualify | Lifecycle PLAYER_ACTION via Executor |
| rollback | Fixture + ledger timeline invalidate | SQLite; not RW inject |
| AI outage | Fixture + live `AiMode.NONE` / mocks | Config/mock — no incident API |

Original plan deterministic scenarios remain **DOCUMENTATION_ONLY** as live inject harnesses; code shows **synthetic fixtures** (+ natural play / lifecycle).

**Evidence:** `CODE_WIRED` `regressions.py:151–325`; `latency/scenarios.py:1–4`; `authorization.py:70–84`.

---

## 23. Injection feasibility (analysis only)

Catalogue classes in code: `READ` / `PLAYER_ACTION` / `ADMIN_FORBIDDEN` / `SYSTEM_INTERNAL` / `UNKNOWN` — **no** `ADMIN_TEST_CAPABILITY` enum; closest = `diagnostic_only=True` cache mutations.

| Route example | Class |
| --- | --- |
| GET incidents / chance | READ |
| `POST /api/v1/incident/trigger` | **FORBIDDEN** (`ADMIN_FORBIDDEN`) |
| weather change, pawn/item spawn, health edit | FORBIDDEN |
| draft/zones/work/save/load/tend… | PLAYER_ACTION |
| cache clear/enable/disable | PLAYER_ACTION + diagnostic_only |

| Scenario | TRIGGERABLE | STATE_SETTABLE | OBSERVABLE | CLEANUP | Det. setup | Det. reset |
| --- | --- | --- | --- | --- | --- | --- |
| starvation | No | Fixture / natural | nutrition/alerts | natural | Fixture yes | Fixture yes / live no |
| medical | No inject | Fixture; tend yes | medical fields | tend | Fixture yes | Partial |
| raid | **No** | Fixture hostiles | creatures (observer gaps documented historically) | No | Fixture yes | No |
| fire | No | Fixture | fires/alerts | No | Fixture yes | No |
| heat/cold | No | Fixture temp | weather | No | Fixture yes | No |
| restart | N/A | Lifecycle | phase/PID | load | Bounded live | load checkpoint |
| rollback | N/A | Ledger | pending/alerts | new timeline | Offline yes | Yes |
| AI outage | N/A | settings/mocks | planner_route | restore | Offline yes | Yes |

A **test-only** extension could call Transport outside ActionExecutor; production Executor **cannot** reach FORBIDDEN routes. Faults phase: “no fake incidents” (`faults.py` docstring).

---

## 24. Gate 9B — CODE vs SPEC

| Lens | Answer |
| --- | --- |
| **CODE** | Runner sets `god_mode: False`, forces `AiMode.NONE`, locked tile assignments, no incident/weather/spawn calls. Does **not** need a separate “reject inject list” because inject APIs never enter the path. |
| **SPEC** | `gate9b_definition`: 12 preregistered random starts, ≤15 days, stratified, no rerolls, every attempt counted. Natural/unmodified storyteller play is the intended model (not verbatim “no inject” phrase). |

**Injected scenarios stay outside 9B** even if somehow forced.  
**Evidence:** `CODE_WIRED` `benchmark_runner.py:105–116`; `DOCUMENTATION_ONLY`/`CONFIGURED` `IMPLEMENTATION_STATUS.md:88` (definition text — not proof of a live PASS).

---

## 25. Design questions only (no fixes this pass)

1. **Test-bridge boundary:** Should a future scenario harness be a separate process/extension that never shares ActionExecutor allowlist, with deterministic setup+reset contracts per §23?  
2. **Observability consolidation:** Should `record_failure` (or an equivalent structured sink) become mandatory for Observer/Executor/Lifecycle/Needle/Commander/Grand/heartbeat deaths with exception type + traceback + correlation IDs?  
3. **Correlation first vs log volume:** Prefer attaching `planner_request_id` / `epoch_id` / `grand_strategy_id` onto actions and planner rows before adding more free-text logging?  
4. **Alert→Needle wake:** Keep the unused queue, wire `consume_needle_wakeups` into GameLoop, or delete the dead path?  
5. **Dashboard truth:** How should DEGRADED AI fallbacks be visually non-confusable with LIVE healthy play (global degraded banner vs layer chips only)?  
6. **Pre-run failures:** Where should init/doctor/launch errors go before `run_id` exists (sidecar JSON vs always-on failure log with null run_id)?  
7. **Gate 9B purity:** Confirm policy that any future injectable scenarios are qualification-only and never counted toward 9B generalization.

---

# Error visibility matrix

| Failure source | Console | File log | DB | Dashboard | Full traceback | Correlation ID | Can fail silently? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Executor API refuse | warn | yes | actions | action feed | no | intent_id | Partially (result codes) |
| Executor unexpected throw | if uncaught: log.exception | yes | maybe none | disconnect later | if top-level | run_id | Mid-loop uncaught rare |
| Observer SSE/parse | info/warn | yes | no failures | stale/disconnect | no | run_id | Yes (reconnect) |
| Lifecycle recover fail | warn | yes | no | watchdog text | no | run_id | Yes continues |
| Dialog uncaught | crash path | exception | no | freeze/disconnect | if cmd_run | maybe | High if uncaught |
| Needle fail | info | yes | no failures | needle label | no | dropped planner id | Yes if labels ignored |
| Commander fail | info | yes | epoch meta | commander DEGRADED | no | epoch_id | Possible ACTIVE+continuity |
| Grand fail | records | partial | cycle DEGRADED | Grand DEGRADED | no | grand_strategy_id | Continues on baseline |
| Dashboard sample fail | debug | yes DEBUG | no | stale snapshot | DEBUG only | run_id | **Yes** |
| Heartbeat task death | cancel | little | heartbeat age | CONTROLLER_DISCONNECTED | no | run_id | Until 15s |
| Save soft fail | warn | yes | **failures SAVE_*** | failure timeline | no | run_id/tick | No for DB path |
| Ledger init fail | process | maybe | **none** | NO_RUN | maybe | none | Process abort |
| Bridge naming error | Verse.Log | bridge_debug + Player | no | dialogs if ledger wrote | C# ex.Message | event_id | Partial |
| Qual faults raw pause | harness | phase artifacts | scratch DB | n/a | harness | phase | Test-only |

---

# Scenario feasibility matrix

| Scenario | Existing synthetic fixture | Real-game trigger available | Production-forbidden | Deterministic setup | Deterministic reset | Currently waits on RNG |
| --- | --- | --- | --- | --- | --- | --- |
| starvation | Yes (`regressions` / snaps) | Natural hunger only | health/needs edit FORBIDDEN | Fixture yes | Fixture yes; live no | Live hunger timing UNKNOWN |
| medical | Yes | Tend PLAYER_ACTION; no injury inject | spawn/edit health FORBIDDEN | Fixture yes | Partial (tend) | Live injuries RNG |
| raid | Yes (`hostiles`) | Storyteller only | `/incident/trigger` FORBIDDEN | Fixture yes | No | Yes (storyteller) |
| fire | Yes | None admin | no allowlisted inject | Fixture yes | No | Yes if natural |
| heat | Yes | Tile climate | weather change FORBIDDEN | Fixture yes | No | Seasonal/tile |
| cold | Yes | Tile climate | weather change FORBIDDEN | Fixture yes | No | Seasonal/tile |
| restart | Signal fixtures + live lifecycle | Lifecycle via Executor | n/a | Live bounded timeouts | load checkpoint | Process timing UNKNOWN |
| rollback | Signal + ledger invalidate | SQLite timeline | n/a | Offline yes | Yes | No |
| AI outage | Fixtures + mocks + AiMode.NONE | Config/mock providers | n/a | Offline yes | restore settings | No |

---

# Observability scorecard

| Area | Score | Why (if not GOOD) |
| --- | --- | --- |
| Process topology clarity | **GOOD** | Clear controller / RW / in-process dashboard / SQLite / cloud |
| Single gameplay writer discipline | **GOOD** | ActionExecutor gate + allowlist; exceptions are harness/diagnostic |
| AI hierarchy separation | **GOOD** | Doctrine → epoch → Needle intents → Executor is CODE_WIRED |
| Needle tool registry vs matrix | **PARTIAL** | Counts match; class labels doc-only; alert wake dead; unrouted dead branches |
| Correlation across layers | **POOR** | planner_request_id / epoch / grand not on actions; hard to stitch one decision |
| Exception → engineer visibility | **POOR** | Many FALLBACK/LOG_AND_CONTINUE; format lacks context; TB rare |
| `record_failure` coverage | **POOR** | Only SAVE_*; 2 rows vs 90 runs / 34k actions observed |
| Logging usefulness | **PARTIAL** | Always-on file log helps; unstructured; secrets-safe enough if unread dump |
| Dashboard operational truth | **PARTIAL** | Badges/layers exist; DEGRADED vs LIVE healthy easy to miss; sample failures silent |
| Fallback honesty | **PARTIAL** | Labels exist; phase ACTIVE + continuity can look healthy |
| Storm aggregation | **PARTIAL** | Alerts aggregate; failures/actions do not; arbiter memory-only |
| Test/fixture vs live scenarios | **PARTIAL** | Strong offline fixtures; no production-safe real inject; 9B correctly natural |
| Gate 9B purity | **GOOD** (policy+code intent) | Locked, god_mode false, no inject path — SPEC/CODE aligned on separation |
| Bridge observability | **PARTIAL** | Dedicated debug log; hardcoded path; naming errors logged |
| Pre-run failure capture | **POOR** | Before run_id/ledger, errors mostly console |

**Overall observability:** **POOR–PARTIAL** — architecture is readable and write discipline is strong; **failure visibility and cross-layer correlation are the primary gaps** before more long colony / qualification work.

---

# Audit meta

- Plan todos addressed: map-runtime, map-ai-tools, map-errors, map-tests, write-report (this file).  
- Empty `runtime/rimplayer.db` / `rimplayer.sqlite3` are not the configured store; live SoT is `runtime/data/rimplayer.sqlite3`.  
- No claim in this document asserts current live “works.”
