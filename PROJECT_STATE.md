# RIMPLAYER PROJECT STATE

Last updated: 2026-09-26
Repository commit: 83053d1
State schema version: 2.0 (STATUS-CONTRACT-01)
Status schema version: 1.0
Machine artifact: `artifacts/status/STATUS_CONTRACT_01.json`

## Status contract (canonical)

Every product-facing feature row below uses **exactly one** `PRODUCT_STATUS`:

| PRODUCT_STATUS | Meaning |
| --- | --- |
| `PROVEN` | Live (or BOTH) evidence shows the product behavior works as claimed |
| `DEPLOYED_UNPROVEN` | Wired on the production path; confidence incomplete or evidence thin |
| `KNOWN_GAP` | Accepted missing or incomplete product capability |
| `BLOCKED_ENGINEERING` | Engineering work required before product progress |
| `USER_ACTION_REQUIRED` | Blocked on an explicit human/operator action (key, GO, machine) |
| `NOT_PRODUCT` | Not a product claim (harness, archive, optional research, campaign tooling) |

Orthogonal fields (not confidence):

| Field | Values | Notes |
| --- | --- | --- |
| `RUNTIME` | `ENABLED` \| `DISABLED` \| `N/A` | What the running system does today |
| `TEST_EVIDENCE` | `NONE` \| `OFFLINE` \| `LIVE` \| `BOTH` | Kind of verification on record |
| `LAST_VERIFIED` | ISO date or artifact id | Optional |
| `CHANGE_POLICY` | `LOCKED` \| `NORMAL` | Change-control only. **Frozen ≠ confidence.** Legacy labels `FROZEN` / `FROZEN_PASS` / `FROZEN_OFF` mean `CHANGE_POLICY=LOCKED` (and for OFF, usually `RUNTIME=DISABLED`), not a product-status value |

Do **not** use mixed legacy status words (`ACTIVE`, `FROZEN_PASS`, `DEGRADED`, `ARCHIVE_CANDIDATE`) as the product status cell.

### USER_ACTION_REQUIRED protocol

Applies to all RimPlayer engineering tracks. If a task cannot continue because only the operator can resolve the blocker: **STOP THAT TRACK** and print prominently:

```text
USER_ACTION_REQUIRED
TRACK: <task / blocker id>
WHAT IS REQUIRED: <one concrete operator step>
WHY: <why work cannot continue without it>
CURRENT EVIDENCE: <artifact / log pointer>
WHAT WILL HAPPEN AFTER: <next engineering step once resolved>
```

Rules:

1. Put the same action in the blocker table `USER_ACTION` column (non-empty).
2. Do **not** invent engineering work to bypass the action unless the row is also `BLOCKED_ENGINEERING`.
3. Do **not** silently mark `NOT_RUN`, mock and call PASS, bury in a report, or keep retrying.
4. Do **not** mark `PROVEN` until the action is done **and** the required `TEST_EVIDENCE` class exists.
5. Other independent tracks may continue.
6. **Clearing:** operator completes the action → update evidence → set the new `PRODUCT_STATUS` in this file only.
7. Soak / Gate 9B / lock files stay `USER_ACTION_REQUIRED` or `NOT_PRODUCT` until an **explicit** GO; never auto-start.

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

RimPlayer is a Windows Python controller that plays live RimWorld 1.5.4063 through RIMAPI. Deterministic systems own lifecycle, survival, combat, medical, and recovery; AI proposes strategy only. **Current effective runtime** (Council on): Observer → GameLoop with parallel P0/P1 Reflex → ActionIntent, and Guardian Council → FiveDayDirective → Needle → ActionIntent; sole mutator **ActionExecutor**. Reflex is a parallel safety path into intents, **not** upstream of Council. LangGraph ends at `list[ActionIntent]`. Legacy Grand → Commander path remains in code only when `settings.council_enabled=false`.

**Product posture (canonical):** Survival food/temp/power/equip, medical basic, combat basic, intelligence runtime, KnowledgeService lexical KB, alerts rail, Guardian Council live, council UI persistence, and dashboard backend/HTTP/WS are `PROVEN`. Historical Grand install identity stays `PROVEN` (CONFIRM-01); under Council mode Grand/Commander **RUNTIME=DISABLED**. Needle product quality, lexical RAG shadow, and SSE stay `DEPLOYED_UNPROVEN`. Dialog automation, hostile positioning, dashboard browser MCP truth, meal bills, and research DefName safety are `KNOWN_GAP`. Semantic/vector RAG, Needle RAG, Pre50 qualifier, Gate 9B tooling, soak, benchmarks/smokes, and latency tooling are `NOT_PRODUCT`. Lexical RAG shadow remains `RUNTIME=ENABLED` without a removal decision.

**Change-control (`CHANGE_POLICY=LOCKED`):** combat; food; temperature; power; actions_equip; dialogs; hierarchy; semantic/vector RAG off. Unlock only with explicit thaw + required re-evidence.

**Hierarchy / Gate 9B tip:** Guardian Council live `PROVEN` + UI shared persistence `PROVEN`; `PERSISTENT_COUNCIL_ENABLED=true` (Stage D). Series-4 overnight **12/12 counted** → verdict `GATE9B_ENGINEERING_BLOCKED` (7/12 `ENGINEERING_SIMULATION_STALLED` censored engineering exits; 5/12 reached day 15 = 3 HEALTHY + 2 SURVIVAL; **111/180** colony-days — not a gameplay survival rate) · `artifacts/rimplayer_overnight_final_closeout_01/20260925_224826/`. Attempt 0 strong recovery is `HUMAN_INTERVENTION_OBSERVED` / `ATTEMPT_0_CONTROL_VALID=false` — not autonomous recovery proof · `artifacts/gate9b_stall_observability_and_diag_01/20260926_164449/STALL_FORENSIC.json`. Stall diag `stall_216000`: paused, speed 0, `pause_owner=None`, strong 216000→216461; early screenshot minimized; root cause unresolved. Minimize probe class A, ~458s, `DETECTOR_BOUND_VIOLATED=true`; minimize did not stop ticks; original RiB `UNKNOWN`. Detector-bound close: offline constants wired; `LIVE_STALL_TRIGGERED=false` → live real-stall proof `NOT_YET`. **Code defect (record only):** `restart_and_load` / `_stop_rimworld` / `cold_start` / `_wait_map_loaded` do not clip to remaining T0+180 budget — end-to-end 180s ceiling **not PROVEN**.

**Campaign:** `PRE50_READY=true` is a soak readiness flag only — **not** Gate 9B GO. Soak remains operator **GO** (`USER_ACTION_REQUIRED`). `NEXT_FULL_PRODUCT_RUN_TYPE=UNDECIDED`. Do **not** write `soak50_lock`, start soak, Gate 9B, Cycle 3, or patches without explicit GO.

**Offline gate (historical MINIMAL-CORE-02):** ruff/mypy/pytest **1132**/2 skipped, `check_project_state` PASS, wheel `PACKAGE_BUILD_PASS`. Later stall closeouts used **touched-module** ruff/mypy/pytest only — not a fresh full-repo clean claim.

## MINIMAL-CORE-02

- Status: `PASS` (NOT_PRODUCT subtraction)
- Artifact: `artifacts/minimal_core_02/20260924T103038Z`
- Modules: 313 → 294; CLI: 16 → 11; relocated 20; archived 0; UNKNOWN_KEEP 25 (left in place)
- Dropped product CLI: smoke, planner-eval, latency, kb, rag (moved under `tools/` / `research/`)
- Flags: `PRODUCT_DECISION_BEHAVIOR_CHANGED=false` `ACTION_BEHAVIOR_CHANGED=false` `SAFETY_BEHAVIOR_CHANGED=false` `RUNTIME_SURFACE_CHANGED=true` `OBSERVABILITY_SURFACE_CHANGED=false` `PACKAGE_BUILD_PASS=true`
- Next: OBSERVABILITY-TRUST-01 → see section (artifact `20260924T110807Z`)

## OBSERVABILITY-TRUST-01

- Status: `PASS` (scoped qualification; not whole-product PROVEN)
- Artifact: `artifacts/observability_trust_01/20260924T110807Z`
- Scenarios: 18 · Contracts: 30 · Mismatches: 0 · CRITICAL/HIGH fails: 0
- WS no-reload update: `PASS` (poll `/ws/live` + `record_live_sample`)
- Flags: `DASHBOARD_API_WS_TRUTH=PROVEN` `BROWSER_OBSERVABILITY_TRUTH=PROVEN`
- PRODUCT_BUG_FOUND: `False`
- Next: LIVE-HIERARCHY track complete through CONFIRM-01 — see sections below (not blocked on OpenRouter key)

## LIVE-HIERARCHY-QUAL-01

- Status: `PASS` (mechanics / mutation chain stand)
- LIVE_HIERARCHY_INTEGRATION: `PROVEN` for ActionExecutor path + hierarchy scheduling only (not real Grand install identity)
- Artifact: `artifacts/live_hierarchy_qual_01/20260924T130948Z`
- Gates that stood: Day-0 ordering, recurring Commander, Needle post-Day-0/post-refresh, 55 real mutations, 42 verified effects, 0 unexpected provider calls, 0 direct mutation bypass
- Original isolation gate: `FAIL` (do not rewrite to PASS) — see CLOSEOUT-01
- PRODUCT_BUG_FOUND: `False`
- USER_ACTION_REQUIRED: `False`
- Next: closed by CLOSEOUT-01 + CONFIRM-01; not Gate 9B

## LIVE-HIERARCHY-CLOSEOUT-01

- Status: `COMPLETE` (forensic only; no RimWorld launch)
- Artifact: `artifacts/live_hierarchy_closeout_01/20260924T141534Z`
- Source qual: `artifacts/live_hierarchy_qual_01/20260924T130948Z` / run `4a73a3ff-bcff-4d52-bbec-355fd47c01ab`
- Profile: `ORIGINAL_ISOLATION_GATE=FAIL`; only `Player.log` / `Player-prev.log` (`UNITY_VOLATILE_LOG`); saves/config untouched; `ROOT_CAUSE=profiles_equal treats Unity Player.log and Player-prev.log as protected profile state`
- Grand forensic: 2 real provider attempts, 2 schema-valid responses not installed, 1 baseline `DEGRADED` (`grand-ccdb1d8ea73e`); class `OTHER/STALE_DOSSIER_STAMP`
- Corrected isolation exclusions (definition only): `Player.log`, `Player-prev.log` — frozen into CONFIRM-01 preflight
- Next: CONFIRM-01 executed — see below

## LIVE-HIERARCHY-CONFIRM-01

- Status: `FAIL` (historical; superseded by GRAND-STAMP-CLOSE-01 / GRAND-INSTALL-CONFIRM-01)
- REAL_GRAND_INSTALL: was `UNPROVEN`
- PROFILE_ISOLATION: `PROVEN` (protected paths; sha256; exclusions frozen from CLOSEOUT manifest)
- Artifact (FAIL evidence): `artifacts/live_hierarchy_confirm_01/20260924T143630Z`
- run_id: `c1ba2d73-819c-4636-8d59-49200a3e722b`
- stop_reason: `STALE_DOSSIER_STAMP` (tick_delta 570/0; not TICK_STALE)
- Next: closed by GRAND-STAMP-CLOSE-01 — see below

## GRAND-STAMP-CLOSE-01

- Status: `PASS`
- Stage 0 Space Bunny retirement: `PASS` (`active_references_after=0`; learnings preserved)
- Stage A stamp repair: `APPLIED` — failing predicate `map_id` (Day-0 `manager._map_id` unset vs colony `map_id`)
- Production code corrected: `true` (`dossier.map_id` + `same_stamp` uses dossier map identity)
- Stage B GRAND-INSTALL-CONFIRM-01: `PASS`
- REAL_GRAND_INSTALL: `PROVEN`
- PROFILE_ISOLATION: `PROVEN`
- LIVE_HIERARCHY_INTEGRATION: `PROVEN`
- Repair artifact: `artifacts/grand_stamp_repair_01/20260924T162342Z`
- Confirm artifact: `artifacts/grand_install_confirm_01/20260924T163058Z`
- confirm run_id: `44c503cb-1c4e-4677-ad97-034167ab10fe`
- installed: `grand-51a7330dfe29` ACTIVE / PROVIDER (1 physical call; all five predicates matched)
- EFFECTIVE_GRAND_MODEL: `openai/gpt-5.6-sol-pro`
- SPACE_BUNNY_ACTIVE_REFERENCES: `0`
- Next: operator review before Gate 9B (do not auto-start)

## COUNCIL-UI-SHARED-PERSISTENCE-01

- Status: `PASS`
- Stamp: `artifacts/council_ui_shared_persistence_01/20260925T052934Z/`
- Lane C: `PASS` (UPSERT / CROSS_PROCESS / RESTART / RUN_ISOLATION / HISTORY / dashboard independent)
- COUNCIL_UI_SHARED_STORE: `PROVEN`
- COUNCIL_UI_CROSS_PROCESS: `PROVEN`
- COUNCIL_UI_TRUTH: `PROVEN`
- COUNCIL_UI_TRUTH_EVIDENCE: `CROSS_PROCESS_PRODUCTION_LEDGER_FORMAT`
- LIVE_COUNCIL_UI_SAME_RUN_EVIDENCE: `NOT_AVAILABLE_PRE_PERSISTENCE`
- GUARDIAN_COUNCIL_LIVE: `PROVEN` (retained)
- QWEN_COUNCIL_PROVIDER_COMPATIBILITY: `PROVEN` (retained)
- PROFILE_ISOLATION: `PROVEN` (retained)
- GUARDIAN_COUNCIL_OPERATOR_ENABLED: `true`
- PERSISTENT_COUNCIL_ENABLED: `true`
- Grand/Commander runtime in Council mode: `DISABLED`
- GATE9B_STARTED: `true`
- GATE9B_COMPLETED: `false`
- GATE9B_ABORT: `HARNESS_LIVELOCK_SOFT_RECOVERY` (historical RUN-01)
- WEBUI_PRESENT_DURING_GATE9B: `true`
- Artifact: `artifacts/gate9b_run_01/20260925T091352Z/`
- Guardian Council development: `CLOSED`
- NEXT: superseded — Series-4 + stall forensics (§17); RUN-01 abort retained as history

## COUNCIL-DASHBOARD-REVAMP-02

- COUNCIL_DASHBOARD_SHELL: `PROVEN`
- COLONY_STRESS_UI: `PROVEN`
- HUD_ASSET_HARVEST: `PROVEN`
- Evidence: `artifacts/council_dashboard_revamp_02/20260925T122326Z/`
- Note: UI-only; Gate 9B / livelock status unchanged

## COUNCIL-DASHBOARD-REVAMP-03

- COUNCIL_DASHBOARD_REVAMP_03: `PASS`
- FOUR_VIEW_IA: `PROVEN` (Overview / Colony / Feed / Runs)
- PHOSPHOR_FEED: `PROVEN`
- COLONIST_SILHOUETTE_FALLBACK: `PROVEN`
- Evidence: `artifacts/council_dashboard_revamp_03/20260925T184759Z/`
- Note: UI-only; Gate 9B / livelock status unchanged

## COUNCIL-DASHBOARD-TRUTH-CLEANUP-01

- COUNCIL_DASHBOARD_TRUTH_CLEANUP_01: `PASS`
- FOUR_VIEW_IA: `PROVEN` (Overview summaries / Colony / Feed sole event home / Runs compact table)
- NO_DUPLICATE_FEED: `PROVEN` (Overview concern counts only; Feed owns detailed rows)
- LEGACY_GRAND_COMMANDER_REMOVED_FROM_LIVE: `PROVEN` (Council → Directive → Needle → ActionExecutor; Reflex override; Grand/Commander only on historical legacy runs)
- PORTRAIT_SOURCE: `FIXED_FALLBACK` (`LIVE_PAWN_PORTRAIT_AVAILABLE=false`; inline SVG; no card-face debug string)
- DEAD_CODE_REMOVED: `PROVEN` (Strategy/Timeline/Dialogs/System page exports + Overview folds deleted)
- Evidence: `artifacts/council_dashboard_truth_cleanup_01/20260925_191726/`
- Note: UI-only; Gate 9B / livelock status unchanged
- NEXT: historical soft-recovery livelock track; tip now Series-4 engineering stalls + detector bound (§17)

## DASHBOARD-VISUAL-QA-01

- DASHBOARD_VISUAL_QA: `WEAK`
- Nav: Overview / Colony / Feed (Runs folded into Feed dual phosphor windows)
- Evidence: `artifacts/dashboard_visual_qa_01/20260925_193904/`
- Note: UI-only; Gate 9B / livelock status unchanged
- NEXT: historical soft-recovery livelock track; tip now Series-4 engineering stalls + detector bound (§17)

## GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01

- Status: `PASS` (inspection + harness repair; historical — Gate 9B later ran as Series-4)
- PRODUCT_STATUS: `NOT_PRODUCT`
- Artifact: `artifacts/guardian_council_gate9b_preflight_01/20260925T072816Z/`
- `GATE9B_PREFLIGHT`: `PASS`
- `READY_FOR_GATE9B`: `true`
- `GATE9B_STARTED`: `false`
- `LOCK_AI_MODE`: `none` (legacy provenance; lock not rewritten)
- `RUNTIME_AI_MODE`: `hybrid` (ordinary production Settings)
- `LEGACY_LOCK_AI_MODE_USED_FOR_RUNTIME`: `false`
- `runtime_strategy_system`: `GUARDIAN_COUNCIL`
- `legacy_lock_architecture_override_ignored`: `true`
- `USES_PRODUCTION_GAMELOOP`: `true`
- `DAY0_SETUP_PRESERVED`: `true`
- `LONG_RUNNING_LOOP_EXPECTED`: `true` (15-day `GameLoop.max_days`, not one-tick)
- `PER_RUN_STATE_ISOLATION`: `true` (unique run_id/timeline/save; cleanup between attempts)
- Harness repair: removed Gate-9B `AiMode.NONE` overrides; Day-0 prepare → production `GameLoop`; resume Series-3 lock without rewrite
- Lock identity: series 3, n=12, rng `1855573211`, world `backgammon`, `runs_started=false`
- OpenRouter: DNS + `GET /models` only (qwen/qwen3.7-flash present); no completions
- RimWorld / colony / Gate 9B run: not launched
- Next: historical — Series-4 ran; current tip `GATE9B_ENGINEERING_BLOCKED` (§17)

## GUARDIAN-COUNCIL-FINAL-INTEGRATION-01

- Status: `PASS`
- LIVE_PASS: `True`
- GUARDIAN_COUNCIL_LIVE: `PROVEN`
- COUNCIL_UI_TRUTH: `PROVEN` (cross-process ledger; see COUNCIL-UI-SHARED-PERSISTENCE-01)
- INSTALL_SOURCE: `PROVIDER`
- model_order_status: `MODEL_ORDER_ACCEPTED`
- run_id: `4e7258db-71c0-49a9-bd5b-94d12d47af91`
- Artifact: `artifacts/guardian_council_final_integration_01/20260925T035006Z`
- REAL_QWEN_COMPLETIONS: `1`
- Grand/Commander managers: absent (`grand=False` `commander=False`)
- PROFILE_ISOLATION: `PROVEN`
- PERSISTENT_COUNCIL_ENABLED: `true` (Stage D; see COUNCIL-UI-SHARED-PERSISTENCE-01)
- Offline barrier retained: OFFLINE_UNIT_PASS / UI_OFFLINE_PASS / F4 300/300
- Gate 9B: historical Series-4 completed → `GATE9B_ENGINEERING_BLOCKED` (§17); this stamp predates overnight
- Next: closed for preflight — superseded by Series-4 + stall forensics
## OPENROUTER-DNS-GATE-01

- Status: `FAIL`
- Artifact: `artifacts/openrouter_dns_gate_01/20260925T021059Z`
- DNS_GATE: `PASS` / `None`
- JIT: `PASS`
- LIVE: `FAIL` artifact `artifacts/guardian_council_live_qual_01/20260925T021109Z`
- INSTALL_SOURCE: `BASELINE_SURVIVAL`
- REAL_QWEN_COMPLETIONS: `1`
- RIMWORLD_LAUNCHES: `1`
- LIVE_QUAL_BLOCKER: `LIVE_QUAL_FAIL`
- COUNCIL_UI_TRUTH: `NOT_RUN`
- GUARDIAN_COUNCIL_LIVE: `DEPLOYED_UNPROVEN`
- QWEN_COUNCIL_PROVIDER_COMPATIBILITY: `PROVEN`
- COUNCIL_UI_IMPLEMENTATION: `DEPLOYED_UNPROVEN`
- PERSISTENT_COUNCIL_ENABLED: `false`
- Next: freeze evidence; do not second-colony; classify from exception chain
## GUARDIAN-COUNCIL-V2

- Status: `PROVEN` live + Needle + isolation (`GUARDIAN-COUNCIL-FINAL-INTEGRATION-01`)
- RUNTIME: `ENABLED` for operators (`PERSISTENT_COUNCIL_ENABLED=true`; Stage D)
- LIVE_QUAL: `PASS` — artifact `artifacts/guardian_council_final_integration_01/20260925T035006Z`
- run_id: `4e7258db-71c0-49a9-bd5b-94d12d47af91`
- INSTALL_SOURCE: `PROVIDER`
- model_order_status: `MODEL_ORDER_ACCEPTED`
- COUNCIL_UI_TRUTH: `PROVEN`
- PROFILE_ISOLATION: `PROVEN`
- Smoke PROVEN retained: `artifacts/qwen_council_smoke/20260924T175646Z`
- Next: Series-4 overnight completed (§17); no auto Cycle 3
## GUARDIAN-COUNCIL-CLOSEOUT-01

- Status: `FAIL`
- Artifact: `artifacts/guardian_council_closeout_01/20260924T191347Z`
- TIMEOUT_ROOT_CAUSE: `CONNECT_TIMEOUT` (prior 11401ms failure; code: classify cause-chain + connect 10→30s; read 90s)
- Live retry physical failure: `CONNECTION_ERROR` (DNS `getaddrinfo failed`) — one Qwen attempt spent
- LIVE_QUAL_STATUS: `FAIL`
- GUARDIAN_COUNCIL_LIVE (previous FAIL retained): `artifacts/guardian_council_live_qual_01/20260924T182715Z`
- INSTALL_SOURCE: `BASELINE_SURVIVAL`
- COUNCIL_UI_TRUTH: `NOT_RUN` (Stage B did not PASS)
- PROFILE_ISOLATION: `PROVEN`
- OPENROUTER_MODEL default: `qwen/qwen3.7-flash` (Needle unchanged; Commander DeepSeek explicit)
- PERSISTENT_COUNCIL_ENABLED: `false`
- Next: freeze evidence and stop dedicated Council qualification until operator review.


## GUARDIAN-COUNCIL-V1 (historical)

- Status: superseded by V2; provider smoke was `BLOCKED` (string objectives)
- Smoke artifact: `artifacts/qwen_council_smoke/20260924T172004Z`
- Root cause: Qwen returned `objectives` as strings; V2 shrinks model output to catalog ids

## GRAND-MODEL-SPACE-BUNNY-01

- Status: `COMPLETE` / `RETIRED` / `MODEL_COMPATIBILITY=BLOCKED` (NOT_PRODUCT)
- Artifact (frozen evidence preserved): `artifacts/grand_model_space_bunny_01/20260924T152718Z`
- EFFECTIVE during bench: `stealth/space-bunny-alpha` → after BLOCKED revert: `openai/gpt-5.6-sol-pro`
- Cases: 300/300 completed on production `request_grand_plan` path
- OUTPUT_CONTRACT_VALID_rate: 0.0 (all `PROVIDER_ERROR` / OpenRouter 404 Filter-by-Parameters)
- SAME_MATERIAL_OFFLINE_VALID_rate: 1.0
- OFFLINE_INSTALLABLE_rate: 0.0
- MODEL_COMPATIBILITY: `BLOCKED` — Space Bunny plain chat OK; production `require_parameters=true` + Grand strict `json_schema` rejects the only endpoint
- Retirement: harness refuses activation; Grand stays `openai/gpt-5.6-sol-pro`; audit in `artifacts/grand_stamp_repair_01/20260924T162342Z/SPACE_BUNNY_REFERENCE_AUDIT.json`
- Next: do not re-run Space Bunny benchmark; no `require_parameters=false` product exception without explicit operator GO

## WEBUI-AVAILABILITY-01

- Status: `PASS`
- Artifact: `artifacts/webu_availability_01/20260924T160334Z`
- Root cause: dashboard process was not running (nothing on `127.0.0.1:8787`); dist + ledger + startup wiring OK
- Startup: `python -m rimplayer dashboard --port 8787`
- Checks: GET `/` 200 · `/api/dashboard/live` 200 · `/api/dashboard/diagnostics` 200 · `/ws/live` OK · browser render `Colony operations deck`
- PRODUCT_BUG_FOUND: `False`
- Next: leave dashboard running for local ops; no observability-suite rerun

## SYN-00 HISTORICAL-CORPUS

- Status: `PROVEN` / `CHANGE_POLICY=LOCKED` (NOT_PRODUCT harvest; frozen)
- Corpus: `artifacts/hierarchy_sim/corpus/20260924T081707Z`
- Headlines: runs=150, timelines=166, actions=37535, planner_decisions=216 (by_layer={'UNKNOWN': 216}), grand_cycles=25, commander_epochs=55
- Frozen: source_manifest_sha256=`9fcb29e9616b7bdcf8ffa5903f6dde491b861f8aaca486e9fb74a3a3fedbbf5b`, corpus_sqlite_sha256=`90bd27c5950877943b24738b34e0515c8636d2ba4f03304de677f1c03b3d4132`
- Next: SYN-00 locked — do not re-ingest; combat/soak/Gate 9B untouched.

## SYN-01A FIELD-DISCOVERY

- Status: `PASS` (NOT_PRODUCT)
- Output: `artifacts/hierarchy_sim/syn01a/20260924T083804Z`
- Headlines: KEEP=46, KEEP_SPARSE=27, KEEP_OPTIONAL=53, OMIT=982, DEFER_01C=3
- Notes: row+run+timeline coverage; intelligence per-store only (combined=NOT_COMPUTED / SOURCE_OWNERSHIP_UNRESOLVED_SYN01C); explicit STRATEGIC_VALUE map; type_conflict→DEFER_SYN01B
- Next: locked input for SYN-FAST (do not rewrite).

## SYN-01A-R SEMANTIC-OVERLAY

- Status: `PASS` (NOT_PRODUCT)
- Output: `artifacts/hierarchy_sim/syn01a_r/20260924T085110Z`
- Promotions: 6 / cap 25 (KEEP_OPTIONAL_CONTAINER + KEEP_OPTIONAL; containers `do_not_explode`)
- Parent SYN-01A hashes unchanged: field_decisions_sha256=`a20a39eb8eb92145…`, coverage_matrix_sha256=`13a6a5b5b2c8ce9a…`
- Next: locked input for SYN-FAST (do not rewrite).

## SYN-01C1 INTELLIGENCE-ATTRIBUTION

- Status: `PASS` (NOT_PRODUCT)
- Output: `artifacts/hierarchy_sim/syn01c1/20260924T091054Z`
- Status counts: `{'RESOLVED_RUN_AND_TIMELINE': 244, 'CONFLICT': 37, 'UNRESOLVED': 18}`
- Input/output rows: `299` / `299` (equation 244+11+44=299 verified)
- Parent corpus sha256: `90bd27c595087794…`
- Next: locked input for SYN-FAST F1 import (do not recompute).

## SYN-FAST

- Status: `SYNTHETIC_DATA_COMPLETE=true` (NOT_PRODUCT)
- F1 ATTRIBUTION: `PASS` path=`artifacts/hierarchy_sim/f1/20260924T092257Z` (intel 299; planner 217; route≠layer)
- F2 NORMALIZATION: `PASS` path=`artifacts/hierarchy_sim/f2/20260924T092500Z` states=1436 runs=32 quality=`SUFFICIENT_FOR_CALIBRATION` union=79
- F3 TRANSITIONS: `PASS` path=`artifacts/hierarchy_sim/f3/20260924T092618Z` transitions=1387 event_families=15 kb_questions=5
- F4 SYNTHETIC DATASET: `PASS` path=`artifacts/hierarchy_sim/f4/20260924T092834Z` scenarios=300 states=6093 dataset_hash=`9ec2d2158b64d294…` lock=`SCENARIO_LOCK.json` runs_started=false
- Next: SYN-REPLAY-01 complete — see section; LIVE-HIERARCHY track at CONFIRM-01 stamp repair (not Gate 9B).

## SYN-REPLAY-01

- Status: `PASS` (NOT_PRODUCT)
- Artifact: `artifacts/hierarchy_sim/syn_replay_01/20260924T122236Z`
- Scenarios: `300/300`
- F4 input locked: `artifacts/hierarchy_sim/f4/20260924T092834Z` sha256=`9ec2d2158b64d294…`
- Next: LIVE-HIERARCHY track closed by GRAND-STAMP-CLOSE-01 (`REAL_GRAND_INSTALL=PROVEN`); no soak / Gate 9B auto-start.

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
Observer → GameLoop
  ├─ P0/P1 Reflex → ActionIntent ─┐
  └─ Guardian Council → FiveDayDirective → Needle → ActionIntent
                                  ↓
                           ActionExecutor → RimWorld
```

Reflex is the immediate safety path into `ActionIntent`, **not** a stage that feeds Council. When `settings.council_enabled=false`, legacy Grand doctrine → Commander epoch → Needle still constructs (code path remains). IntelligenceStore (read-only GET collectors) ← GameLoop refresh hooks. Dashboard ← SQLite only (no RIMAPI).

Active packages (keep): `loop`, `observer`, `executor`, `authorization`, `ledger`, `state`, `reflexes`, `combat`, `medical`, `production`, `temperature_safety`, `power`, `council`, `grand_strategy` (legacy when Council off), `planner` (needle/cloud/graph), `intelligence`, `knowledge` (lexical + RAG shadow), `dashboard`, `qualification` (intelligence/pre50/scenarios), `diagnostic`, `blocking_dialog`, `alerts`, `lifecycle`/`launcher`, `progress_detector`, `stall_incident`.

Non-product (relocated MINIMAL-CORE-02): smokes / latency runners / planner-eval / KB·RAG CLIs under `tools/` and `research/kb_cli/` (not packaged). Archive root: `archive/pre_pod/2026-09-24/` (not importable). Inventory: `artifacts/refactor/ACTIVE_FEATURE_INVENTORY.md`.

## 4. ACTIVE FEATURES

| Feature | PRODUCT_STATUS | RUNTIME | TEST_EVIDENCE | LAST_VERIFIED | CHANGE_POLICY | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| GameLoop | PROVEN | ENABLED | BOTH | Gates 1–5; ACTIVE-CORE offline | NORMAL | Sole tick loop; single writer via executor |
| Observer (poll) | PROVEN | ENABLED | BOTH | unit + live attach | NORMAL | Poll path production |
| Ledger (SQLite) | PROVEN | ENABLED | BOTH | dashboard + run path | NORMAL | Authoritative run/action store |
| ActionExecutor | PROVEN | ENABLED | BOTH | Gate 0B + unit | NORMAL | Deny-by-default DTOs |
| Authorization | PROVEN | ENABLED | OFFLINE | unit allowlist | NORMAL | AllowedMutation + forbid extras |
| Lifecycle / launcher | PROVEN | ENABLED | BOTH | lifecycle 3/3 save endurance | NORMAL | Isolated -savedatafolder |
| Food survival | PROVEN | ENABLED | BOTH | P50-03; `20260923T191138Z/food` | LOCKED | Selective live evidence |
| Temperature safety | PROVEN | ENABLED | BOTH | P50-03; selective heat effect | LOCKED | Safe + selective artifacts |
| Power recovery | PROVEN | ENABLED | BOTH | `20260923T190053Z/power` | LOCKED | Detect + recover + calm reset |
| Equip readback | PROVEN | ENABLED | BOTH | `P006_EQUIP_READBACK.json` | LOCKED | Inventory GET readback |
| Medical (basic) | PROVEN | ENABLED | BOTH | Gate/hive + unit C-5..C-8 | NORMAL | Deterministic medical controller |
| Combat (basic director) | PROVEN | ENABLED | BOTH | Gate 6 historical + unit | LOCKED | Do not edit without thaw |
| Combat (hostile positioning) | KNOWN_GAP | ENABLED | NONE | — | LOCKED | E-4; impact=no engagement distance; accepted while LOCKED |
| Grand Strategist | PROVEN | DISABLED | BOTH | GRAND-INSTALL-CONFIRM-01 `20260924T163058Z` (historical ACTIVE PROVIDER install) | NORMAL | PRODUCT_STATUS historical. RUNTIME=DISABLED when `council_enabled=true` (Council replaces managers). Reachable only if `council_enabled=false` (legacy) |
| Commander | DEPLOYED_UNPROVEN | DISABLED | BOTH | QUAL-01 + GRAND-INSTALL-CONFIRM-01 Day-0 consume | NORMAL | Same condition as Grand: DISABLED under Council; legacy path iff `council_enabled=false` |
| Needle 16L | DEPLOYED_UNPROVEN | ENABLED | BOTH | QUAL-01 + Series-4 Council→Needle; GRAND-INSTALL-CONFIRM-01 rebrief | NORMAL | Consumes Council directive when Council on; strategic quality not PROVEN |
| Guardian Council | PROVEN | ENABLED | BOTH | FINAL-INTEGRATION-01 + Series-4 overnight | NORMAL | Effective strategy system when `council_enabled` / `PERSISTENT_COUNCIL_ENABLED=true` |
| Hierarchy integration | PROVEN | ENABLED | BOTH | GRAND-STAMP-CLOSE-01; Council path Series-4 | LOCKED | REAL_GRAND_INSTALL historical PROVEN; live hierarchy now Council→Needle |
| Progress / stall detector | DEPLOYED_UNPROVEN | ENABLED | OFFLINE | `stall_detector_bound_close_01/20260926_140616` | NORMAL | T0+60/180 wired in ProgressDetector; live real-stall `NOT_YET`; restart/load budget overrun = code defect |
| Intelligence runtime | PROVEN | ENABLED | BOTH | P50-01 mutations=0 | NORMAL | GameLoop hooks |
| KnowledgeService (lexical KB) | PROVEN | ENABLED | OFFLINE | validate_kb 190/958 | NORMAL | kb_mode=SHADOW default (retrieve+record) |
| Lexical RAG shadow | DEPLOYED_UNPROVEN | ENABLED | BOTH | shadow retrieve+record; RAG tests | NORMAL | Wired; no ACTIVE inject; no removal decision |
| Grand RAG | DEPLOYED_UNPROVEN | ENABLED | BOTH | rag_grand=SHADOW | NORMAL | Layer shadow path |
| Commander RAG | DEPLOYED_UNPROVEN | ENABLED | BOTH | rag_commander=SHADOW | NORMAL | Layer shadow path |
| Needle RAG | NOT_PRODUCT | DISABLED | OFFLINE | rag_needle=OFF | NORMAL | Not product inject path |
| Semantic / vector RAG | NOT_PRODUCT | DISABLED | OFFLINE | rag_vector_enabled=False | LOCKED | ARCHIVE_CANDIDATE; stay off |
| Dashboard backend / HTTP / WS | PROVEN | ENABLED | BOTH | P50-04; WEBUI-AVAILABILITY-01 `20260924T160334Z` | NORMAL | SQLite projection truth; start via `python -m rimplayer dashboard` |
| Dashboard browser MCP truth | KNOWN_GAP | N/A | LIVE | LIVE_BROWSER_REPORT (no MCP) | NORMAL | Impact=no IDE MCP; workaround=HTTP/WS accepted |
| Blocking Dialog Manager | KNOWN_GAP | ENABLED | OFFLINE | `07_dialogs` reused | LOCKED | Impact=unknown pause stall; workaround=fail-closed offline |
| Alerts (pipeline + home rail) | PROVEN | ENABLED | OFFLINE | ERROR_LOG §19; SeverityRail | NORMAL | Optional /alerts page separate gap |
| Meal bill capability | KNOWN_GAP | ENABLED | NONE | archived C-10 | NORMAL | Impact=bill_add target gap; workaround=hide Needle tools |
| Research selection safety | KNOWN_GAP | ENABLED | NONE | archived R-3 | NORMAL | Impact=free-form DefName; deferred validate |
| Observer SSE | DEPLOYED_UNPROVEN | ENABLED | OFFLINE | wired; often off in smokes | NORMAL | Unbounded reconnect (R-2) |
| Pre50 qualifier | NOT_PRODUCT | N/A | BOTH | PRE50_READINESS_REPORT | NORMAL | Validation/readiness only |
| Gate 9B | NOT_PRODUCT | N/A | LIVE | Series-4 overnight `20260925_224826` | NORMAL | `GATE9B_ENGINEERING_BLOCKED`; not a product survival claim; separate operator decision |
| Soak runner | NOT_PRODUCT | N/A | NONE | SOAK50_PROPOSAL | NORMAL | Awaiting GO; PRE50_READY≠Gate9B GO |
| Benchmarks / smokes / strategy_eval | NOT_PRODUCT | N/A | OFFLINE | ACTIVE_VALIDATION | NORMAL | Not product runtime |
| Latency tooling | NOT_PRODUCT | N/A | NONE | Needle hist.; OpenRouter incomplete | NORMAL | Optional benches |
| Capability discovery | NOT_PRODUCT | N/A | OFFLINE | `capabilities` CLI | NORMAL | Support/diagnostic |

### OpenRouter (separated axes — not one global status)

Do **not** say "OpenRouter unvalidated" globally. Connectivity and provider/schema path are historically proven (Gate 7B). Live hierarchy QUAL-01 and GRAND-INSTALL-CONFIRM-01 exercised real Grand (`openai/gpt-5.6-sol-pro`) and Commander with usable credentials. **REAL_GRAND_INSTALL=PROVEN** after GRAND-STAMP-CLOSE-01 (`map_id` stamp fix). Dedicated OPENROUTER-CLOSE-01 strategic-quality fixtures remain optional.

```text
TRACK CLOSED: HIERARCHY-STAMP-REPAIR-01
RESOLUTION: GRAND-STAMP-CLOSE-01 PASS — failing predicate map_id; production dossier.map_id + same_stamp uses dossier map identity
EVIDENCE: artifacts/grand_stamp_repair_01/20260924T162342Z ; artifacts/grand_install_confirm_01/20260924T163058Z
NEXT: historical closed; tip = PROJECT_STATE §17 (Gate9B engineering-blocked; no auto-start)
```

| Axis | PRODUCT_STATUS | RUNTIME | TEST_EVIDENCE | Notes |
| --- | --- | --- | --- | --- |
| OPENROUTER_CONNECTIVITY | PROVEN | ENABLED | LIVE | Gate 7B + QUAL-01/CONFIRM-01 live calls; Series-4 used OpenRouter under Council |
| OPENROUTER_SCHEMA_INTEGRATION | PROVEN | ENABLED | LIVE | Gate 7B + CONFIRM-01 `schema_valid=true` Grand reviews; Council Qwen path Series-4 |
| REAL_MODEL_STRATEGIC_QUALITY_SAMPLE | DEPLOYED_UNPROVEN | ENABLED | LIVE | Live hierarchy/Council used real models; formal OPENROUTER-CLOSE-01 fixture set still optional/unrun |
| OPENROUTER_LATENCY_BENCHMARK | NOT_PRODUCT | N/A | NONE | Optional tooling |
| OPENROUTER_LIVE_TRANSCRIPT_CAPTURE | DEPLOYED_UNPROVEN | N/A | NONE | Recent stall stamps: `LIVE_CAPTURE=NOT_YET` |

## 5. CURRENT BLOCKERS

One blocker table only. Campaign soak has **no** engineering blocker for `PRE50_READY`; remaining soak gate is operator GO. Hierarchy stamp install blocker is **closed**. Gate 9B product progress is **engineering-blocked** (stalls + detector ceiling defect).

**Canonical hierarchy blocker:** none — `REAL_GRAND_INSTALL=PROVEN` (GRAND-STAMP-CLOSE-01). Live strategy path is Council.

| ID | STATUS | COMPONENT | IMPACT | USER_ACTION | ENGINEERING_ACTION | WORKAROUND | EVIDENCE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B-HIERARCHY-STAMP | RESOLVED | Grand `same_material` / install | Was UNPROVEN Day-0 map_id stamp mismatch | — | Applied dossier.map_id + same_stamp uses dossier map; GRAND-INSTALL-CONFIRM-01 PASS | — | `artifacts/grand_stamp_repair_01/20260924T162342Z`; `artifacts/grand_install_confirm_01/20260924T163058Z` |
| B-STALL-180-OVERRUN | BLOCKED_ENGINEERING | lifecycle `restart_and_load` | T0+180 end-to-end ceiling not enforced through stop/cold_start/load/wait_map | Decide when to authorize code fix (not this task) | Clip `_stop_rimworld` / `cold_start` / save load / `_wait_map_loaded` to remaining global deadline; do not give recovery a fresh 180s | None — record only | Code: `lifecycle.py` `restart_and_load`/`_stop_rimworld`/`cold_start`/`_wait_map_loaded` lack budget; only `_verify_tick_progress` clips. Live class A ~458s: `minimize_background_stall_probe_01/20260926_190221` |
| B-GATE9B-STALL | BLOCKED_ENGINEERING | simulation stall / recovery | 7/12 Series-4 ENGINEERING_SIMULATION_STALLED; root pause_owner=None unresolved | Explicit GO before any Gate 9B / Cycle 3 | After GO: pause ownership + detector bound repair (separate) | None | Overnight `20260925_224826`; stall diag `20260926_164449`; minimize `20260926_190221` |
| B-OPENROUTER-T2 | DEPLOYED_UNPROVEN | OpenRouter sample / OPENROUTER-CLOSE-01 | Formal fixture strategic-quality sample still optional/unrun | Optional: approve ≤$5 CLOSE-01 fixture budget | Optional CLOSE-01 fixtures on production clients | Live QUAL/CONFIRM provider calls already used real models | `artifacts/openrouter/current_model_validation.json` (stale blank-key claim); live confirm artifact supersedes key blocker |
| B-SOAK-GO | USER_ACTION_REQUIRED | soak50 | Cannot start 50-day colony | Explicit soak GO after review | On GO: fingerprint + ModsConfig revalidate → immutable `soak50_lock` → dashboard → ONE run | None — wait | `artifacts/soak50/READY_FOR_SOAK50.md`; PRE50_READY=true |
| B-PHASE5-LIVE | USER_ACTION_REQUIRED | RIMAPI live re-verify | Optional Phase 5 live short still blocked | Start RIMAPI + isolated save; re-run diagnose / intelligence-runtime | None until reachable | Rely on prior P50-01 LIVE_PASS | `artifacts/diagnostic/20260924T055715Z/`; ACTIVE_CORE_01_REPORT |
| B-BROWSER-MCP | KNOWN_GAP | dashboard browser | IDE browser MCP not used for P50-04 | Optional: re-run with browser MCP | None required | Accept HTTP/WS LIVE evidence | `artifacts/pre50/dashboard/LIVE_BROWSER_REPORT.md` |
| B-DIALOG-LIVE | KNOWN_GAP | blocking_dialog | No fresh live dialog PASS | Schedule live microcheck when desired | Keep offline fail-closed; no product claim upgrade until LIVE | Reused frozen `07_dialogs` | `artifacts/qualification/20260923T162001Z/07_dialogs` |
| B-COMBAT-POS | KNOWN_GAP | combat | No hostile distance/positioning | None while LOCKED | After thaw: implement/qualify positioning | Basic combat only | archived ERROR_LOG E-4 |
| B-C10 | KNOWN_GAP | production / bills | Meal bill_add building target gap | — | Extend allowlist when product needs meal bills | Keep Needle bill tools hidden | archived ERROR_LOG C-10 |
| B-R3 | KNOWN_GAP | planner research | Free-form research DefName | — | Validate against live research summary | Manual / deferred | archived ERROR_LOG R-3 |
| B-R2 | KNOWN_GAP | observer SSE | Unbounded SSE reconnect | — | Cap retries | Run with SSE off | archived ERROR_LOG R-2 |
| B-ALERTS-PAGE | KNOWN_GAP | dashboard | Optional /alerts page missing | — | Build page if wanted | Home SeverityRail + AlertStack | UI notes |
| B-VECTOR | NOT_PRODUCT | semantic/vector RAG | Vector lane OFF; not product | — | Strip optional imports only if archiving | Leave rag_vector_enabled=False | inventory ARCHIVE_CANDIDATE |
| B-OR-LAT | NOT_PRODUCT | OPENROUTER_LATENCY_BENCHMARK | No completed latency REPORT | Optional: run when key + budget available | Complete latency openrouter report | Do not invent numbers | no artifacts/latency/openrouter/ REPORT |

Historical compressed all-layer smoke `cab98cb4` FAIL is **not** a campaign tip blocker (accepted / repaired offline; not re-run).

## 6. OPEN NON-BLOCKING ISSUES

| ID | severity | component | symptom | evidence | next exact action |
| --- | --- | --- | --- | --- | --- |
| O-C10 | MED | production/bills | Meal `bill_add` building target gap | archived ERROR_LOG C-10 | Keep Needle tools hidden until allowlist accepts |
| O-C11 | MED | arbiter | Failed draft kind can block undraft | archived ERROR_LOG C-11 | Fix when combat thawed |
| O-R1 | LOW | models | `buildingId` string DTO | archived ERROR_LOG R-1 | Confirm RIMAPI schema then StrictInt |
| O-R2 | LOW | observer SSE | Unbounded reconnect | archived ERROR_LOG R-2 | Cap retries (SSE optional/off) |
| O-R3 | LOW | planner | Free-form research DefName | archived ERROR_LOG R-3 | Validate against live research summary |
| O-ALERTS-PAGE | LOW | dashboard | Optional `/alerts` page missing | UI notes | Home SeverityRail covers; optional later |

OpenRouter / dialog / combat-position / browser-MCP items live in §4–§5 (canonical status), not duplicated as confidence words here.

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

| Check | Last recorded (ACTIVE-CORE-01 Phase 5 @ e5362b7; tip 83053d1 docs/artifacts) |
| --- | --- |
| ruff | PASS |
| mypy `src/rimplayer` | PASS (312 files) |
| pytest | **1129 passed**, 2 skipped |
| dashboard Vitest | 22 passed |
| dashboard `npm run build` | PASS |
| `validate_kb` | PASS (190 sources, 958 records) |
| `scripts/check_project_state.py` | PASS (STATUS-CONTRACT-01) |

Short live qualifications (BOT_DISPOSABLE_TEST only):

| Qual | Result |
| --- | --- |
| `qualify intelligence-runtime` | LIVE_PASS (historical P50-01); Phase 5 re-run **USER_ACTION_REQUIRED** (RIMAPI down) |
| `diagnose bundle` (Phase 5) | Diagnostic stage PASS; `rimapi=unreachable` evidence in `artifacts/diagnostic/20260924T055715Z/` |
| `qualify pre50` | PRE50_READY=true |
| survival-open selective food/temp/power | LIVE_PASS 3/3 |
| dashboard-check / P50-04 | LIVE_PASS (HTTP/WS) |
| Combat waves | SKIPPED (`CHANGE_POLICY=LOCKED`) |

ACTIVE-CORE-01 Phase 5 offline gate **PASS**. Live short optional re-verify blocked on RIMAPI. Report: `artifacts/refactor/ACTIVE_CORE_01_REPORT.md`.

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

## 13. CHANGE-CONTROL LOCKS (`CHANGE_POLICY=LOCKED`)

Frozen is **change-control**, not product confidence. Product confidence is §4 `PRODUCT_STATUS`.

| Component | Why locked | Evidence | Edit allowed when |
| --- | --- | --- | --- |
| combat | Operator freeze; PRE50 waves skipped | `artifacts/pre50/FROZEN.json` | Explicit thaw + live re-qualify |
| food | Proven + locked after P50-03 | food + selective artifacts | Regression only with new live evidence |
| temperature | Proven + locked | temp artifacts | same |
| power | Proven + locked | power artifacts | same |
| actions_equip | Proven + locked | P006 equip readback | same |
| dialogs | Locked; live still gap | qualify `07_dialogs` | thaw + fresh live PASS to upgrade claim |
| hierarchy | Locked; deployed unproven | hierarchy smoke artifact | thaw + stronger multi-day evidence |
| semantic/vector RAG | Locked off (`RUNTIME=DISABLED`) | FROZEN.json / RAG-INTEGRATION-02 | Product decision to enable |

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

- Live hostile pawn positions / engagement distance (E-4) — tracked as `KNOWN_GAP` combat positioning.
- Whether meal bills can be created with current allowlist (C-10).
- Social intelligence collector production callers (`UNKNOWN_KEEP`).
- OpenRouter Commander latency distribution — `LATENCY_BENCHMARK` axis incomplete.
- Root cause of Series-4 / diag `paused_unknown` (speed=0, `pause_owner=None`) — map vs dialog still unresolved; early diag screenshot minimized.
- Whether original stall `runInBackground` was true — minimize probe left RiB `UNKNOWN`.
- End-to-end T0+180 enforcement through strong restart (code can overrun; not fixed here).
- True multi-day hierarchy soak (PRE50 reused frozen smoke + tip hooks).
- IDE browser MCP dashboard verification.
- `NEXT_FULL_PRODUCT_RUN_TYPE` — UNDECIDED (soak GO ≠ Gate 9B GO).

## 16. PRE50 STATE

**PRE50_READY=true.** Proposal issued. **AWAITING_OPERATOR_GO=true** → blocker `B-SOAK-GO` = `USER_ACTION_REQUIRED`. Soak readiness is **independent** of Gate 9B engineering block.

| Item | Value |
| --- | --- |
| Command | `python -m rimplayer qualify pre50` |
| Report | `artifacts/pre50/PRE50_READINESS_REPORT.md` |
| Summary | `artifacts/pre50/PRE50_CHECK_SUMMARY.json` |
| Proposal | `artifacts/soak50/SOAK50_PROPOSAL.json` |
| Readiness | `artifacts/soak50/READY_FOR_SOAK50.md` |
| `soak50_lock` | **false** (do not write) |
| `runs_started` | **false** |

Accepted limitations for proposal: OpenRouter Tier-2 NOT_RUN; no browser MCP; compressed hierarchy tip-supplemented; RAG vector OFF.

## 17. GATE9B STATE

**NOT_PRODUCT** relative to soak. Do not mix with PRE50 soak. Current tip: engineering-blocked after Series-4 + stall forensics.

| Item | Value |
| --- | --- |
| Overnight closeout | `RIMPLAYER-OVERNIGHT-FINAL-CLOSEOUT-01` · stamp `20260925_224826` |
| Verdict | **`GATE9B_ENGINEERING_BLOCKED`** |
| Series 4 | 12/12 counted · lock rng `1855573211` · 0 unbounded livelock · 0 ActionExecutor bypass · 0 profile breach · budget not exhausted |
| Day-15 reach | **5/12** (3 HEALTHY + 2 SURVIVAL) · colony-days **111/180** — seven stalls are **censored**; not a gameplay survival rate |
| Engineering stalls | **7/12** `ENGINEERING_SIMULATION_STALLED` |
| Attempt 0 recovery | `HUMAN_INTERVENTION_OBSERVED` · `ATTEMPT_0_CONTROL_VALID=false` — not autonomous recovery control |
| Stall observability + diag | stamp `20260926_164449` · incident `stall_216000_0e758291ae` · paused / speed 0 / `pause_owner=None` · strong 216000→216461 · API no blocking dialog · early PNG minimized · root cause unresolved · Plan H stop |
| Minimize probe | stamp `20260926_190221` · class A · ~458s · `DETECTOR_BOUND_VIOLATED=true` · `MINIMIZE_TICKS_CONTINUE` · original RiB `UNKNOWN` |
| Detector-bound close | stamp `20260926_140616` · offline T0+60/180 constants · `LIVE_STALL_TRIGGERED=false` → live real-stall proof `NOT_YET` |
| OpenRouter physical transcript | `LIVE_CAPTURE=NOT_YET` (minimize/detector stamps) |
| Code defect (unfixed) | `restart_and_load` stages can overrun T0+180 (`B-STALL-180-OVERRUN`) |
| Prior RUN-01 | historical abort `HARNESS_LIVELOCK_SOFT_RECOVERY` · `artifacts/gate9b_run_01/20260925T091352Z/` |
| Gate 9C / Cycle 3 | **not started**; no auto-patch |

## 17A. CURRENT VERIFICATION SNAPSHOT

| Area | Latest evidence | Result | Evidence level | Proves | Does not prove |
| --- | --- | --- | --- | --- | --- |
| Series-4 overnight | `…/20260925_224826/` | `GATE9B_ENGINEERING_BLOCKED` | LIVE | 12/12 counted; 5/12 day15; 7/12 engineering stall; budget/livelock/bypass/profile invariants | Gameplay survival rate; att0 autonomous recovery |
| Stall forensic / att0 | `STALL_FORENSIC.json` | Intervention contaminates att0 | LIVE+forensic | Att0 not clean control | Strong-recovery reliability |
| Stall diag 30d | `…/20260926_164449/` | `MAP_VISIBLE_NO_POPUP_STOP` | LIVE | Pause unknown + strong tick advance on this incident | Normal-map visual at detect (minimized); root cause |
| Minimize probe | `…/20260926_190221/` | class A / bound violated | LIVE | ~458s freeze before recovery; minimize≠tick-stop under RiB=True prefs | Original stall caused by minimize; RiB at stall |
| Detector bound close | `…/20260926_140616/` | offline PASS; live stall false | OFFLINE (+live advancing ticks) | ProgressDetector T0/60/180 logic offline | End-to-end 180s through restart; live real-stall trigger |
| T0+180 restart path | `lifecycle.py` code audit | Overrun possible | CODE | `_verify_tick_progress` clips remaining budget | Full-path ceiling PROVEN |
| Detector unit tests | `test_progress_detector.py` | tautology at exclusion post-grace | OFFLINE | Tick reset / candidate@60 / deadline constant | Instant `should_diagnose` after grace (`False or True`) |
| Stall closeout lint | `OFFLINE_PROOF.json` | touched-module ruff/mypy/pytest | OFFLINE | Focused suites for stall modules | Full-repo ruff/mypy/pytest clean |
| OpenRouter transcript | minimize/detector stamps | `LIVE_CAPTURE=NOT_YET` | NONE | — | Physical OpenRouter transcript on these stamps |
| Council runtime | Series-4 + `loop.py` | ENABLED under Council | LIVE+CODE | Grand/Commander managers absent when `council_enabled` | Grand/Commander effective on Council runs |

## 17B. NEXT FULL PRODUCT RUN READINESS

| Field | Value |
| --- | --- |
| `NEXT_FULL_PRODUCT_RUN_TYPE` | **UNDECIDED** (repo does not name next product run; soak GO ≠ Gate 9B GO) |
| `READY_TO_START_NEXT_FULL_PRODUCT_RUN` | **NO** |

### Hard run-start blockers

| id | problem | evidence | exact close | code required | live evidence required |
| --- | --- | --- | --- | --- | --- |
| H-180-OVERRUN | Strong `restart_and_load` can exceed T0+180 (`_stop_rimworld` ≤60+90+15s; `cold_start`/`wait_for_api`/`_wait_map_loaded`≤180s unbounded vs remaining budget) | `lifecycle.py`; class A ~458s live | Clip all awaited recovery stages to remaining global deadline; recovery must not get fresh 180s | **yes** | Re-prove bound after fix |
| H-GATE9B-ENG | Series-4 verdict engineering-blocked; 7/12 stalled | overnight + stall stamps | Operator names run type + authorizes engineering track; stalls addressed | yes (after GO) | yes for Gate 9B-class run |
| H-RUN-TYPE | Next full product run type unset | this file | Operator sets soak vs Gate9B vs other | no | no |

### Product-proof blockers

| id | problem | evidence | exact close | code required | live evidence required |
| --- | --- | --- | --- | --- | --- |
| P-LIVE-STALL | Live controlled real-stall proof `NOT_YET` | detector closeout `LIVE_STALL_TRIGGERED=false` | Controlled no-progress seam + incident | maybe | **yes** |
| P-ATT0 | Att0 not autonomous recovery control | `HUMAN_INTERVENTION_OBSERVED` | Clean recovery control without popup ack | maybe | **yes** |
| P-ROOT-CAUSE | `pause_owner=None` / speed0 root unresolved | stall_216000; Series-4 cluster | Identified cause + fix or accepted mitigation | likely | **yes** |
| P-OR-TRANSCRIPT | OpenRouter physical transcript not captured on recent stamps | `LIVE_CAPTURE=NOT_YET` | Capture on authorized live call | no | **yes** |

### Non-blocking known gaps

Dialog live microcheck; combat positioning; browser MCP; meal bills; research DefName; SSE reconnect; outcome taxonomy mislabel (Series-4 rows not rewritten); post-recovery play_speed=1 vs lock 3; detector test tautology (do not repair in this task).

## 17C. FULL PRODUCT RUN ENTRY CRITERIA

| Criterion | Status |
| --- | --- |
| Operator named `NEXT_FULL_PRODUCT_RUN_TYPE` | FAIL (`UNDECIDED`) |
| Explicit operator GO for that run type | FAIL |
| T0+180 end-to-end ceiling enforced through strong restart | FAIL (code overrun) |
| No outstanding hard engineering block for chosen run | FAIL (`GATE9B_ENGINEERING_BLOCKED` / H-180) |
| Isolated ModsConfig / BOT_DISPOSABLE_TEST session | PASS (invariant) |
| ActionExecutor sole mutator / deny-by-default | PASS (Series-4 + architecture) |
| Profile isolation | PASS |
| PRE50_READY (soak only) | PASS if soak chosen; NOT_REQUIRED for Gate 9B |
| OpenRouter key present | UNPROVEN for next run (prior live used key; no auto-start) |
| Live real-stall detector proof | UNPROVEN (`NOT_YET`) |
| Invented survival % gate | NOT_REQUIRED |

## 17D. FULL PRODUCT RUN SUCCESS CRITERIA

| Criterion | Status |
| --- | --- |
| Run type completed per lock (days/attempts) without unbounded livelock | UNPROVEN for next run; Series-4 had 0 unbounded |
| Engineering stalls within accepted budget for that run type | FAIL on Series-4 (7/12) |
| Zero ActionExecutor bypass | PASS (Series-4) |
| Zero normal-profile breach | PASS (Series-4) |
| Budget not exhausted (if OpenRouter capped) | PASS (Series-4) |
| Detector bound held end-to-end (≤180s unresolved) | FAIL / UNPROVEN (class A ~458s; restart overrun) |
| Gameplay survival rate claimed | NOT_REQUIRED (do not invent %) |
| Att0-style recovery as autonomous control | FAIL (`HUMAN_INTERVENTION_OBSERVED`) |

## 18. EXACT NEXT STEPS

1. **STOP for operator.** Documentation refresh complete. No implementation, Cycle 3, Gate 9B, or soak auto-start.
2. Operator decides `NEXT_FULL_PRODUCT_RUN_TYPE` and whether to authorize engineering on `B-STALL-180-OVERRUN` / stall root cause (separate tasks).
3. Soak remains independent: explicit soak **GO** only → fingerprint + ModsConfig → `soak50_lock` → ONE 50-day colony. Soak GO ≠ Gate 9B GO.
4. Combat remains `CHANGE_POLICY=LOCKED`.

## 19. PROTECTED INVARIANTS

- **Single writer:** only `ActionExecutor` mutates RIMAPI.
- **Deny-by-default:** allowlisted `AllowedMutation` + `extra=forbid` DTOs; integer IDs.
- **No god-mode:** no health/needs/stat edits, spawn, teleport, weather, goodwill, etc.
- **Normal profile protection:** never write Ludeon user `ModsConfig` / saves; isolated `-savedatafolder` only.
- **No DevQuick** / admin cheats on production path.
- **Test-admin separation:** qualification admin/test routes stay out of Needle/cloud prompts.
- **AI boundary:** Council/Grand doctrine → intents only; no raw HTTP/routes/coords to models.
- **No unbounded retry loops** in production controllers.
- **Live PASS only from live evidence** — never “looks correct.”
- **One tracker:** human/LLM status lives only in `PROJECT_STATE.md` (+ slim `README.md`).
- **Status contract:** product claims use § Status contract enums only; frozen = change-control.

## 20. LLM HANDOFF BLOCK

```text
CURRENT STATUS:
  Branch refactor/active-core-01 @ 83053d1 (working tree dirty; docs refresh only this task).
  Runtime architecture: Observer→GameLoop; P0/P1 Reflex∥Council→Directive→Needle→ActionIntent→ActionExecutor.
  Grand/Commander RUNTIME=DISABLED when council_enabled; legacy only if council_enabled=false.
  Series-4 COMPLETE → GATE9B_ENGINEERING_BLOCKED (7/12 STALLED; 5/12 day15; 111/180 days).
  Att0 recovery HUMAN_INTERVENTION_OBSERVED — not autonomous control.
  Stall diag stall_216000: pause unknown; strong recovered; root unresolved; minimized detect PNG.
  Minimize probe class A ~458s DETECTOR_BOUND_VIOLATED; minimize≠cause; RiB UNKNOWN.
  Detector offline T0+60/180; LIVE_STALL_TRIGGERED=false; LIVE_CAPTURE=NOT_YET.
  CODE DEFECT (unfixed): restart_and_load stages can overrun T0+180 (B-STALL-180-OVERRUN).
  NEXT_FULL_PRODUCT_RUN_TYPE=UNDECIDED; READY_TO_START_NEXT_FULL_PRODUCT_RUN=NO.
  PRE50_READY=true ≠ Gate9B GO; B-SOAK-GO USER_ACTION_REQUIRED.
  CHANGE_POLICY=LOCKED: combat, food, temp, power, equip, dialogs, hierarchy, vector RAG off.

ACTIVE BLOCKERS:
  B-STALL-180-OVERRUN BLOCKED_ENGINEERING — code change required; not fixed here.
  B-GATE9B-STALL BLOCKED_ENGINEERING — wait operator GO before engineering.
  B-SOAK-GO USER_ACTION_REQUIRED — independent soak track.
  B-HIERARCHY-STAMP RESOLVED.

NEXT COMMAND/TASK:
  Wait for operator. Do not implement. Do not start soak / Gate 9B / Cycle 3.
  Read PROJECT_STATE.md §§1, 3, 17–17D, 20.

DO NOT:
  Write soak50_lock / start 50-day / start Gate 9B without explicit GO.
  Treat 5/12 as gameplay survival rate.
  Mark T0+180 end-to-end PROVEN.
  Treat pytest tautologies as contract proof.
  Create new root STATUS/CHECKLIST/ERROR_LOG trackers.
  Fix code in a documentation-only task.
```