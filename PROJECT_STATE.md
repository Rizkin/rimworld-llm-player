# RIMPLAYER PROJECT STATE

Last updated: 2026-09-29
Repository commit: `50ce962` (= `origin/main`, pushed) + local `main` commits through the Phase 2 fix closeout (last code commit `c2c3852`, Phase 2 Council selection / reasoning budget / monitoring cadence fixes, flags default OFF; Gate B frozen batch ran on `bea0a06`)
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
| `main` | **Canonical branch** (tracks `origin/main`) | `3898402ea6321b257daa2a41f0061708235b00d0` (`docs: add refactor closeout for efficiency-prune-01`) |
| `pre-refactor-20260927` | **Rollback tag** (annotated; snapshot before efficiency prune) | commit `52177cee9d4ae999a90c3412b5a94a73c6e9b228` (tag object `b5f43ee`) |
| `refactor/active-core-01` | Historical (former consolidation base; superseded by `main`) | last tip recorded here `83053d1` (ancestor of `main`); branched from `p50/integration` |
| `p50/integration` | Historical product merge base | `0416c15` · tags `snapshot/p50-integration-before-active-core`, `pre-active-core-20260924` |
| `p50/01-intelligence-runtime` | Historical / reference only | `a1c089f` · `snapshot/p50-01-before-active-core` |
| `p50/02-strategic-quality` | Historical / reference only | `b4b3f82` · `snapshot/p50-02-before-active-core` |
| `p50/03-survival-closure` | Historical / reference only | `6fd51eb` · `snapshot/p50-03-before-active-core` |
| `p50/04-command-center-truth` | Historical / reference only | `9c34cc7` · `snapshot/p50-04-before-active-core` |

Machine copies: `artifacts/refactor/P50_BASELINE.json`, `artifacts/refactor/BASELINE.json`. Do **not** wholesale-merge sibling P50 worktrees; cherry-pick only if ACTIVE.

Efficiency prune (`GITHUB-BACKUP-AND-REFACTOR-01`) landed on `main` as `d9685e1` → `6cfde91` → `3898402`; fence (`lifecycle.py`, `progress_detector.py`, `executor.py`, council, needle, reflexes, …) unchanged by the prune · `docs/refactor/REFACTOR_CLOSEOUT.json`.

## V2.1 POSTURE (PARKED) AND RESUMPTION ORDER

Plan: `RIMPLAYER-V2_1-MEASURE-FIRST-RELIABILITY-01` (measure-first reliability pivot; spec held by operator, not copied into repo).

```text
PROJECT_POSTURE=PAUSED_BY_OPERATOR
LAST_COMPLETED_PHASE=V2_1-COMMITMENTS-ACT-01 (artifacts/v2_commitments_act/20260929_105845/CLOSEOUT.json; RESULT=PARTIAL; 4 items offline PASS behind COMMITMENT_ACTIONS_ENABLED=false; live §7 FAIL on 2/12 criteria (C3 primary 0 DONE, C5 0 Needle intents linked) in a throughput-starved run (~46 TPS, environmental); flags default OFF; hierarchy re-locked under THAW-03 §8 cond. 2)
PREVIOUS_PHASE=V2_1-PHASE2-FIX-COUNCIL-SELECTION-MONITORING-CADENCE-01 (artifacts/v2_phase2_fix/20260928_231206/CLOSEOUT.json; RESULT=PARTIAL; live §7 FAIL on C7 route sub-clause; hierarchy re-locked under ADR-02 §8 cond. 2)
NEXT_ENGINEERING_PHASE=OPERATOR_DECISION. Commitments-act default-ON not recommended: rerun the identical micro-run on an idle machine behind a pre-run throughput gate (own GO); if Needle still ignores the committed argument, argument binding needs a new ADR (native Needle schema is outside THAW-03). Alternatives, each own GO: Phase 3B STEWARD-UNFORBID, fire-domain ADR, or Phase 4
NO_AUTORUN=true
IMPLEMENTATION_AUTHORIZED=false   (every later phase needs its own explicit operator GO)
PHASE_0=docs-only truth refresh of PROJECT_STATE.md + README.md
```

Phase progress (each ran on its own operator GO):

| Phase | Result | Artifact |
| --- | --- | --- |
| 0 — documentation truth | COMPLETE (`5b9ef91`) | this file |
| 0.5 — measure-first (read-only Series-4 metrics) | COMPLETE | `artifacts/v2_measure_first/20260927_204327/MEASURE_FIRST_CLOSEOUT.json` |
| 1A — Prefs / pause / background experiments (isolated only) | COMPLETE: `pauseOnLoad` pause reproduced 3/3+3/3; `automaticPauseMode=MajorThreat` autopause INCONCLUSIVE (1 event vs 0); native force-pause naming dialog 2/2 runs, not cleared by `set_speed` | `artifacts/v2_pause_prefs_qual/20260927_210137/` |
| 1B — control-plane close | COMPLETE: 7/7 issues IMPLEMENTED offline (commits `0506cb3` `bb3e8f5` `34e5233` `7e5dfec` `ce228f9` `d8c7bd4` `5eb1ed3`); live proof deferred to Gate B | `artifacts/v2_control_plane_close/20260927_220123/CLOSEOUT.json` |
| Gate B — reliability micro-campaign | PASS (narrow claim): 61 attempts / 60 trials, frozen `bea0a06`, 15-min wall budget each; 56 `COMPLETED_BUDGET`, 4 `BLOCKING_DIALOG_TERMINAL` (predeclared non-qualifying), 1 `START_FAILURE` (not a trial); **0 qualifying engineering stalls** → 0/60, exact two-sided 95% Clopper–Pearson [0, 5.96%] (one-sided 95% upper 4.87%); freeze intact; 0 profile breach / bypass / crash / post-terminal controller mutation. Open: 4/60 dialog terminals (6.7%), strong recovery not exercised, hold-path terminal slip up to +2.64s past T0+180 | `artifacts/gate_b_reliability/20260927_234603/GATE_B_CLOSEOUT.json` |
| 1C — RIMAPI build contract + Interface Gap Gate (RP2-018) | PASS: build pinned (RIMAPI 1.10.0, loaded `1.5/Assemblies/RIMAPI.dll` sha256 `daa5163c…7304`, RimWorld 1.5.4063, exact 8-mod order) = Gate B freeze; one live `GET /dev/endpoints` returned 191 routes, response-data sha `9f527ab1…` identical to Gate B; 101 READ / 47 MUTATION / 40 DEV_ADMIN / 3 UNKNOWN; 98 read micro-probes + 300s SSE, 0 non-GET probes; 2 ActionExecutor mutations only (load_game, quit_game); capability matrix 12 VERIFIED_LIVE / 19 ROUTE_PRESENT_UNVERIFIED / 2 READ_ONLY / 6 MISSING / 1 UNSAFE_DEV_ONLY; only true interface gap = native dialog content + option choice; default `NO_BRIDGE`, no companion mod started | `artifacts/rimapi_build_contract/20260928_161738/CLOSEOUT.json` |
| 1C follow-up — scoped dialogs thaw + write probes (V2_1-DIALOGS-THAW-01) | PARTIAL: ADR `docs/adr/ADR-V2_1-DIALOGS-THAW-01.md` + allowlisted `close_faction_info_dialog` (`705eced`, +43 tests, no production wiring). Live dialog close **INCONCLUSIVE**: 3 disposable Gate B saves (~31 min wall); A and C `NOT_REPRODUCED`; B reproduced at tick 511801 ("Man in black" letter dialog) but trial is `OPERATOR_INTERVENTION_OBSERVED` / `CONTROL_VALID=false` (operator clicked the fullscreen window and closed the dialog by hand; executor sent **0** close POSTs, precondition already false). Write probes (ActionExecutor, restore each): research `VERIFIED_EFFECT`; ranked work priority, work toggle, forbid `NO_EFFECT`; draft `SUBMITTED_UNVERIFIED` (no drafted read field). Guards clean; 25 ledger rows = probe log + load/quit | `artifacts/dialog_thaw_probe/20260928_164121/CLOSEOUT.json` |
| Outcome fixes — SS-FIX-01..05 + LP-01/LP-03 + ADR re-lock micro-runs | PASS: 6 commits `15f2040` `1513765` `42b117b` `e413e42` `eebaa44` `0032304` (+128 tests; pytest 1F/1397P/2S → 1F/1525P/2S, same pre-existing failure; ruff 30 / mypy 11 identical). LP-01 PASS (Leather_Pig unforbid + forbid both `VERIFIED_EFFECT`, restored; first cold-observer pass labelled step 1 `SUBMITTED_UNVERIFIED`). LP-03 recorded: bill update/suspend/remove `GAME_REJECTED` (needs `building_id`). Micro-runs 900s each, `COMPLETED_BUDGET`, 0 stalls: work-priority sent 2 (simple) / 9 (manual) vs Gate B 33.6/run, 0 `NO_EFFECT`, 7 `VERIFIED_EFFECT` in manual mode; food rows 3/3 vs 127.9/run, max 1 per pair; food + actions_equip re-locked | `artifacts/outcome_fixes/20260928_203234/CLOSEOUT.json` |
| 2 — typed commitments + MonitoringScheduler (V2_1-TYPED-COMMITMENTS-MONITORING-01) | PARTIAL: ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-01.md` (`5ada116`) + 7 item commits `a98410c` `a33223c` `3e41e82` `7d30db8` `556ed41` `6ed2398` `4509a98` (+82 tests; pytest 1F/1525P/2S → 1F/1607P/2S, same pre-existing failure; ruff 30 / mypy 11 identical). Predicate registry 7 implemented / 6 blocked on missing readback; 10 monitoring obligations over cached observer data (0 RIMAPI requests). `COMMITMENTS_ENABLED` / `MONITORING_ENABLED` default OFF, byte-identical Council/Needle when OFF. Live 30-min flags-ON micro-run (`v21_base_manualprio` copy) `COMPLETED_BUDGET`, 0 stalls, 0 no-effect loops, guards clean, Council 3 calls $0.0018: **0 typed proposals** (2 parsed `commitments=[]`, 1 truncated at the 4096 output-token cap), 0 commitments, 0 silent drops; monitoring coverage 0.6455 (hook on planning cadence), critical surfaced 1.0, stale 0.0; rate proxy +15.6% vs Gate B / −6.8% vs same-save control. §7 FAIL → flags OFF, hierarchy re-locked (ADR §8 cond. 2) | `artifacts/v2_phase2/20260928_215715/CLOSEOUT.json` |
| 3A — change-policy / ownership ADRs (V2_1-STEWARD-OWNERSHIP-ADR-01) | PASS (docs only; proceeded on operator GO with Phase 2 PARTIAL): ownership table + 6 chore ADRs. **APPROVED_FOR_3B:** unforbid hygiene (post-Day-0, non-food, non-weapon, live-verified categories near the colony, never forbids, P9, Steward-local manual-touch lease, source-scoped breaker required). **DEFERRED:** research (Needle owns selection; no deterministic target without a live research commitment → Phase 2 is a hard prerequisite; queue route MISSING), bills/stock (LP-03 `GAME_REJECTED`, readback never exercised, no workbench; food thaw for meal bills). **DEFERRED_NEEDS_THAW:** work toggle (unexercised live; food/temperature/fire/hierarchy writers), ranked priorities (VERIFIED_LIVE on `v21_base_manualprio` only; 5 writers; spec §16 excludes). **REJECTED:** draft (combat-owned, readback MISSING). Arbiter order verified: lifecycle > P1 reflex > P2 combat > P3 medical > P4 fire/starve/temp > P5 infra > P6 Day-0 > P8 Needle; mismatches vs spec: lifecycle above reflex, no operator tier, no commitment tier, pawn-scoped ownership (no target lease), shared per-kind breaker. `STEWARD_PRIORITY` stays LOW | `docs/adr/PHASE_3A_SUMMARY.md`, `docs/adr/STEWARD_OWNERSHIP_TABLE.md` |
| 2 fix — Council selection, reasoning budget, monitoring cadence (V2_1-PHASE2-FIX-COUNCIL-SELECTION-MONITORING-CADENCE-01) | PARTIAL: ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-02.md` (`da3afe0`) + 3 fix commits `4b4b28d` (required typed selection when candidates exist, compact packet rows under a frozen 2048-byte budget) `8d003f8` (reasoning cap 2048 of 4096; `finish_reason=length` → `MODEL_OUTPUT_TRUNCATED`, no retry, prior directive) `c2c3852` (scheduler driven from fast polls + SSE `heartbeat` ticks, 0 new RIMAPI requests) (+35 tests; pytest 1F/1607P/2S → 1F/1642P/2S, same pre-existing failure; ruff 30 / mypy 11 identical). Offline replay 6 calls $0.0024: valid 1.0, 0 truncated, output max 2694. Live 30-min flags-ON micro-run (`v21_base_manualprio` copy) `COMPLETED_BUDGET`, 0 stalls, guards clean, Council 4 calls $0.0018: **9 typed commitments over 4/4 eligible calls**, 0 truncated (max 2743/4096), 8 EXPIRED with evidence + 1 ACTIVE, 0 DONE (CER 0), 0 silent drops; monitoring coverage 1.0 (was 0.6455), fresh-slot 0.64, stale 0.44 (was 0.0), surfaced 1.0; rate proxies −18.7% / −35.8% vs same-save control, 327 req/min (−25% vs Phase 2). §7 FAIL on C7 route sub-clause only: 3 allowlisted executor medical/combat routes (`pawn/edit/status`, `pawn/medical/tend`, `pawn/medical/bed-rest`) absent from the Phase 2 route set (attack/injury episode, not monitoring) → flags OFF, hierarchy re-locked (ADR-02 §8 cond. 2) | `artifacts/v2_phase2_fix/20260928_231206/CLOSEOUT.json` |
| 2 act — commitments drive Needle action (V2_1-COMMITMENTS-ACT-01) | PARTIAL: ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-03.md` (`5f53b94`) + 4 item commits `4663d3b` (actionability paths per predicate; only `set_work_priority` in manual mode and `set_research` count as verified; candidates without a path excluded `NO_VERIFIED_ACTION_PATH`; open ones BLOCKED with reason) `bd58014` (≤3 active targets in the Needle packet, target tools ranked first; Needle output validated: unknown/inactive id or out-of-path tool rejected with reason, else PATH_MATCH link; `NEEDLE_NO_ACTION` after 3 idle cycles; `ACTION_PATH_INEFFECTIVE` after 3 failed linked outcomes; intents stay `planner:needle` P8 through the unchanged arbiter) `7a6ac50` (additive `commitment_intent_links` table; actions/verified effects per commitment, blocked-with-reason rate) `3281e09` (monitoring carries the last reading forward with its data age; STALE only when age > max_staleness, thresholds unchanged; per-slot critical stale rate) (+54 tests; pytest 1F/1642P/2S → 1F/1696P/2S, same pre-existing failure; ruff 33 / mypy 11 identical). `COMMITMENT_ACTIONS_ENABLED` default OFF. Live 30-min micro-run (`v21_base_manualprio` copy, 4 flags controller-env only) `COMPLETED_BUDGET`, 0 stalls, guards clean, $0.0004: **throughput-starved** (~46 TPS, also after the controller exited; 82k ticks vs ~950k before), so 1 Council call → 1 commitment (`work_type_covered:Construction`), 3 Needle cycles in its window, Needle chose `rebalance_work emphasis=Cleaning` / `prioritize_survival_tech`, 0 linked, `NEEDLE_NO_ACTION`, EXPIRED with evidence. §7 FAIL on C3 (0 DONE, CER@6h/@1d 0.0 over 1) and C5 (0 linked); C1/C2/C4/C6 (stale 0.0)/C7 (re-declared; 104 req/min, 0 new read routes)/C8–C12 PASS, C6/C7 uninformative under the confound. No kill condition → flags OFF, hierarchy re-locked (THAW-03 §8 cond. 2) | `artifacts/v2_commitments_act/20260929_105845/CLOSEOUT.json` |
| Gate B follow-up — dialog-hold deadline fix + strong-recovery offline tests (offline only) | IMPLEMENTED (offline; hold deadline proven live 2026-09-29 on a harness-raised `Dialog_NodeTree`: terminal T0+178.0 s, slip 0, see overnight campaign row; strong recovery still not live): Gate B runs 23/35/36 terminalized 0.21/2.08/2.64s past T0+180 at `BLOCKING_DIALOG_WAIT` because the hold returned to the GameLoop, which only re-checked the deadline on its next `recover()` one ~17s cycle later. `lifecycle.py` now holds in place (read-only, `_await_deadline_stage(BLOCKING_DIALOG_WAIT)`, 1s poll, bounded poll count) when ≤26s (`SOFT_CYCLE_COST_SECONDS`) remain; ends on tick progress (recovered), a changed blocking-window set (back to the loop/dialog manager), or terminal at/before the deadline. No mutation, no allowlist change, dialogs domain unchanged. +9 tests (run_36 cadence replay: terminal ≤ T0+180, slip 0ms; old code slipped 13.7s in the same replay) incl. first end-to-end strong-recovery tests (reserve intact at start, recovered / hang → tripwire at deadline / no progress → structured exit 2). pytest 1F/1696P/2S → 1F/1705P/2S, same pre-existing failure; ruff 33 / mypy 11 identical | `tests/unit/test_blocking_dialog_hold_deadline.py`, `tests/unit/test_strong_recovery_offline.py` |
| Bill + DTO wire-shape fix — SS-FIX-09 + SS-FIX-06 stockpile (offline only) | IMPLEMENTED (offline; live success path pending LP-03b): bill update/suspend/remove now send query `building_id`+`bill_id` (bill `loadID`) via new `BillTargetQuery`; `load_id` and the silently dropped `allowed_ingredient_defs` removed from bodies (RIMAPI `UpdateBillRequest`/`BillSuspendRequest`, VERIFIED_BINARY + bundled docs). New finding: RIMAPI resolves `repeat_mode` with `GetNamed(errorOnFail:false)` and silently keeps the old mode, so `repeat_mode` is now `Literal[RepeatCount, TargetCount, Forever]` on bill add/update (emitters already send `Forever`). `stockpile_update` silently dropped `allowed_item_*` fields removed (RIMAPI `add_/remove_item_*` take unrestricted DefNames, not exposed; 0 emitters). Out of scope (LOCKED): `growing_zone_create` name/verifier (food, FOOD-THAW-01 §4.5), B-C10 (hierarchy/food). BLOCKED_NEEDS_LIVE_PROBE: bill effect readback. No emitter or locked-domain change. +36 tests; pytest 1F/1705P/2S → 1F/1741P/2S, same pre-existing failure; ruff 33 / mypy 11 identical | `artifacts/bill_dto_fix/20260929_141421/CLOSEOUT.json`, `tests/unit/test_bill_dto_wire_shape.py` |
| Fire detection fix — `ADR-V2_1-FIRE-DOMAIN-01` §4.1 (offline only) | IMPLEMENTED unflagged as a correctness fix (`29bc748`; operator answer Q4 2026-09-29). Root cause: `state.py` derived `fire_emergency` from `"fire" in str(alert)`, which matched the live "Need meal source" explanation ("… campfire …"). Now `state.fires` or a label classified `AlertKind.FIRE_ACTIVE` by the existing normalizer. Replay of 187 saved `/ui/alerts` lists (110 artifacts): old rule 127 true, new rule 0; 0 false→true flips. Fire label `"Fire"` still detected but **UNVERIFIED** live. Guard / back-stop / `claim_ownership` / `fire_thaw_enabled` not implemented; rest of the ADR stays PROPOSED (Q5 answered by `ADR-V2_1-HIERARCHY-THAW-04`). L2 ignition answer recorded in ADR §12.2 (harness or dev tools, operator setup only, never a controller mutation). Residual: `intelligence/analyzers/defense.py:233` keeps its own substring check (not `fire_emergency`) | `docs/adr/ADR-V2_1-FIRE-DOMAIN-01.md`, `tests/unit/test_fire_detection.py` |
| Fire thaw — `ADR-V2_1-FIRE-DOMAIN-01` §4.2–§4.5 (flag `fire_thaw_enabled`, default OFF) | IMPLEMENTED behind the flag (`39e9573`; ADR ACCEPTED 2026-09-29, user GO). Flag ON: mode-aware Firefighter readback guard (simple: any row satisfies; manual: only 1), back-stop ≤ 1 delivered write per pawn per fire episode (`loop.py` `fire_backstop`, reset when `fire_emergency` clears), fire intent `claim_ownership=False`. Flag OFF byte-identical. No new route / DTO / allowlist entry. +57 tests (`test_fire_thaw.py`). Live on `v21_base_manualprio` copies: **L1 no-fire PASS** (360 ticks/s pre, 394 in-run; 0 fire alerts, 0 `firefight:` rows, 0 P5–P8 deferrals; `fire.alert` monitoring sub-criterion NOT_EXERCISED, council-gated) and **L2 real fire PASS** on attempt 4 (360 / 352.5 ticks/s; test-route ignition in operator setup only, bush cell; controller ledger `Fire!` → `FIRE_ACTIVE`; colonist `BeatFire`; fire count → 0, 0 harness extinguish). Attempts 1–3 PARTIAL (bare soil / grass burned out unfought; short fire missed by controller). Live fire alert shape: label `Fire!`, `priority "Critical"`, `targets [fire id]`, `cells []`. Unproven live: guard write path, back-stop, ownership change (Day-0 had Firefighter=1 before any fire, 0 writes needed). Default-ON and §13 row (Q1) need their own GO | `docs/adr/ADR-V2_1-FIRE-DOMAIN-01.md` §13, `artifacts/fire_thaw/20260929_145322/{L1,L2}/CLOSEOUT.json` |
| Needle commitment slots — `ADR-V2_1-NEEDLE-SCHEMA-01` (offline only) | IMPLEMENTED (ACCEPTED; live acceptance §8.2 pending; operator chose implement-before-rerun, Q1 2026-09-29). `advance_commitment{target: T1\|T2\|T3}` in the native Needle catalogue only when `NEEDLE_COMMITMENT_SCHEMA_ENABLED` is effective (also needs `COMMITMENTS_ENABLED` + `COMMITMENT_ACTIONS_ENABLED`; runtime needs `COUNCIL_ENABLED`); per-cycle slot binding over THAW-03 targets; controller expansion to `rebalance_work` / `assign_backup_role` / research paths tagged `owning_commitment_id`, P8 via the unchanged router → arbiter → ActionExecutor; V1–V9 deny-by-default with `REJECTED` link rows; `via_slot` on link rows. No new route / DTO / allowlist entry. Flag default OFF; catalogue hash, `NEEDLE_SYSTEM` and context byte-identical when OFF (pinned). +64 tests; pytest 1F/1741P/2S → 1F/1817P/2S (incl. fire tests), same pre-existing failure; ruff 33 / mypy 11 identical. Hierarchy stays LOCKED outside ADR §4.5 | `docs/adr/ADR-V2_1-NEEDLE-SCHEMA-01.md` §14, `tests/unit/test_needle_commitment_slots.py` |
| Firefighter reserved for the fire reflex — `ADR-V2_1-HIERARCHY-THAW-04` (offline only) | IMPLEMENTED (ACCEPTED, user GO 2026-09-29; answers FIRE-DOMAIN-01 Q5 and NEEDLE-SCHEMA-01 Q5). Needle / cloud strategic proposals can no longer select `Firefighter`: shared work-type enum (`rebalance_work`, `assign_backup_role`, legacy `set_labour_emphasis`) now 21 values; validator issue `firefighter_reserved_for_reflex`; slot expansion never yields a Firefighter write (`REJECTED` link row); `_commitment_routed` rejects path-matched Firefighter proposals; `capability_router` emits no Firefighter write for model-chosen work. Fire reflex, `SAFE_FLOOR`, `DAY0_PRIORITIES`, `WORK_TYPE_DEF_NAMES` / DTO unchanged; no flag. Flag-OFF Needle catalogue hash changed by design `614fff52…eb715` → `964182b4…31ca2` (system prompt / context unchanged; tool index sidecar rewritten once at next start). +62 tests; pytest 1F/1817P/2S → 1F/1922P/2S (+43 from the night-run agent's uncommitted `test_night_run_logic.py`), same pre-existing failure; ruff 33 / mypy 11 identical | `docs/adr/ADR-V2_1-HIERARCHY-THAW-04.md`, `tests/unit/test_firefighter_reserved.py` |
| Night-run orchestrator (build + dry run only; nothing live executed) | BUILT: `python scripts/night_run/run_night.py --out artifacts/night_run/<stamp> [--dry-run] [--steps …] [--force-time]` runs tonight's live checks unattended in one session: 0 preflight + TPS gate (≥ 300 ticks/s over ≥ 60 s at speed 3, else whole night `NOT_EXERCISED_MACHINE_STARVED`; 20-s recheck before every later step), 1 commitments rerun with the Needle schema flag (NEEDLE-SCHEMA-01 §8.2), 2 bill probe LP-03b, 3 fire L1 no-fire, 4 hands-off dialog trial (commit `964991a`), 5 strong recovery. Budgets 25/55/25/40/80/5 min, hard cap 240 min; disposable copies only, base saves never written; RimWorld/controller stopped after each step and in `finally` (isolated instance only); harness writes via ActionExecutor only; single `NIGHT_CLOSEOUT.json/.md`; text artifacts redacted. Dry run: all static preflight checks clean except clock window; predicted `NOT_EXERCISED_NO_WORKTABLE` (0 work tables in 59 isolated saves; auto-captures one if step 1's controller builds it) and `NOT_EXERCISED_NO_SAFE_FAULT` (faults harness is offline mocks). Harvest replayed on recorded evidence reproduces known verdicts (pre-fix fire run FAIL, Gate B slips 2.08/2.64 s FAIL). +43 tests (`tests/unit/test_night_run_logic.py`); pytest 1F/1922P/2S, same pre-existing failure; ruff 33 / mypy 11 identical | `scripts/night_run/run_night.py` (README in docstring), `tests/unit/test_night_run_logic.py` |
| Food thaw 02 — growing-zone identity + B-C10 meal-bill table — `ADR-V2_1-FOOD-THAW-02` (flag `food_thaw_02_enabled`, default OFF) | IMPLEMENTED behind the flag (ACCEPTED, user GO 2026-09-29; live acceptance pending). Flag ON: `growing_zone_create` stops sending the dropped `name`, `plant_def` allowlisted (`Plant_Potato/Rice/Corn`), verifier proves the zone by the response `zone.id` read back in `/map/zones` (never "any growing zone"); B-C10: controller picks the work table (`ElectricStove > FueledStove > Campfire`, lowest id) and attaches query `building_id`, recipe allowlisted to `CookMealSimple`, per-building bill verifier. Meal tools stay hidden (`routed=False`): work-table/bill rows never seen live (LP-03a/b `NOT_EXERCISED_NO_WORKTABLE`). Flag OFF byte-identical (golden from `3976ca6`). Live LP-01 PASS at 356.7 ticks/s (`expand_crops` → zone id 2 `SUCCESS`/`VERIFIED_EFFECT`; same key `ALREADY_SATISFIED` no POST; overlap `GAME_REJECTED`; HEAD bug reproduced). New findings: `GET /map/zone/growing` ignores `zone_id` (reads map_id; VERIFIED_BINARY+LIVE); analyst `farm_A` overlapped an existing zone → 22-cell partial zone (ADR OQ-1, blocks default ON). +40 tests; pytest 0F/1984P/2S → 0F/2025P/1S; ruff 0 / mypy 11 identical | `docs/adr/ADR-V2_1-FOOD-THAW-02.md`, `artifacts/food_thaw_02/20260929_150226/CLOSEOUT.json`, `tests/unit/test_food_thaw_02.py` |
| Sliver-zone fix — `ADR-V2_1-FOOD-THAW-02` OQ-1 (behind `food_thaw_02_enabled`, default OFF) | IMPLEMENTED + live PASS (user GO 2026-09-29). Root cause: `map_analyst._farm_candidate` validated farm rectangles on terrain only and never read `state.zones`; the HEAD verifier mask hid it until the thaw. RIMAPI `ZoneDto` has no cell list (VERIFIED_BINARY), so flag ON: the controller records its own zone footprints from create responses (growing `zone.id`, stockpile `zone_id`), candidates avoid them, and zones with unknown footprint are assumed inside the rectangle; admissible only if free-cell lower bound ≥ max(36, 90 % of area). `ActionExecutor` refuses any `growing_zone_create` below that before sending (`REJECTED` / `GROWING_ZONE_FREE_AREA_BELOW_MIN`). Flag OFF unchanged (golden). No new route / DTO / allowlist entry. Live on `v21_base_manualprio` copy at 360.0 ticks/s: both farm candidates rejected (100 unknown zoned cells), recorded 22-cell-sliver rectangle refused locally, 0 mutations, no new zone. Default ON still needs its own GO; recommended first: LP-04 fresh-map day-0 (stockpile `zone_id` key unobserved) and a decision on restart (footprints are process memory, so pre-existing zones block new farms). +21 tests; pytest 0F/2030P/2S → 0F/2051P/2S; ruff 0 / mypy 11 identical | `docs/adr/ADR-V2_1-FOOD-THAW-02.md` §12, `artifacts/sliver_zone_fix/20260929_171928/CLOSEOUT.json`, `tests/unit/test_sliver_zone_fix.py` |
| Work-table save + LP-03b + B-C10 meal path (user GO 2026-09-29) | PASS live. New base save `v21_base_worktable.rws` (sha `e37febb6…`, local, not committed; pinned in night_run `BASE_SAVES`/`PROTECTED_SAVES`): no god-mode, existing allowlisted `blueprint_place` FueledStove via `ActionExecutor` on a `v21_base_manualprio` copy, colonists built it at speed 3 (100 s), normal save route; no new mutation / allowlist change. **LP-03a PASS** (live `WorkTableDto` row). **LP-03b PASS** at 359.3 ticks/s: bill add/update/suspend/delete (query `building_id`+`bill_id`) all `VERIFIED_EFFECT`. The fix makes the observer do a targeted `GET /buildings/bills?building_id=` fresh before and after the send, and the verifier matches by `load_id`; before it, update/suspend/delete were `SUBMITTED_UNVERIFIED`. **B-C10 controller path PASS** at 360.0 ticks/s (flag ON): table 35200 picked, `CookMealSimple` bill `VERIFIED_EFFECT`, same key `ALREADY_SATISFIED` no POST, no re-emit, `CookMealFine` refused locally; Needle meal tools stay hidden (un-hide needs its own GO). Night-run step 2 now defaults to `v21_base_worktable`. +18 tests; pytest 0F/2051P/2S → 0F/2069P/2S; ruff 0 / mypy 11 identical | `artifacts/worktable_bill_probe/20260929_171829/RECORD.md`, `docs/adr/ADR-V2_1-FOOD-THAW-02.md` §8.1, `tests/unit/test_bill_target_readback.py` |
| Needle meal-bill tool un-hide — `ADR-V2_1-HIERARCHY-THAW-05` (flag `needle_meal_bill_enabled`, default OFF, effective only with `food_thaw_02_enabled`) | IMPLEMENTED behind the flag (ACCEPTED, user GO 2026-09-29). Flag ON: `increase_meal_production` (no parameters) joins the native Needle catalogue; Needle never sees building/bill IDs, coordinates, routes or DefNames; controller keeps the FOOD-THAW-02 stove selector and `CookMealSimple` allowlist. Same check in retrieval (strip), validators (`invalid_args:…` / `meal_bill_no_work_table` / `meal_bill_already_present`) and a router last line (NEEDLE mode routes failed proposals); cloud shares candidates and validators; heuristic never emits it; Firefighter still reserved. Flag OFF byte-identical: catalogue `964182b4…31ca2`, `NEEDLE_SYSTEM`, context unchanged. Flag ON catalogue `cb28cb5a…d1d8` (19 tools; with commitment slots `f65a3879…dec9f`). No new route / DTO / allowlist entry. **Live `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE`** at 360.0 ticks/s on a `v21_base_worktable` copy: real 16L Needle with the flag-ON catalogue, 8 cycles, retrieval domain `MOOD`/`RESEARCH` (food 4.5–5.1 days), so the tool was never presented; 0 POSTs; no prompt/retrieval change to force it (ADR §10 Q2). +35 tests; pytest 0F/2069P/2S → 0F/2104P/2S; mypy 11 identical | `docs/adr/ADR-V2_1-HIERARCHY-THAW-05.md`, `artifacts/needle_meal_unhide/20260929_180708/CLOSEOUT.json`, `tests/unit/test_needle_meal_bill.py` |
| FOOD-THAW-02 default-ON blockers — `ADR-V2_1-FOOD-THAW-02` §13 (behind `food_thaw_02_enabled`, default still OFF) | IMPLEMENTED (user GO 2026-09-29; default not flipped). (1) Zone footprints persisted in new ledger table `zone_footprints`, keyed by save identity `map_seed=<seed>;tile=<starting_tile>` (read live; None → memory only), newest 256 per save, reloaded on first use, reconciled on every successful `/map/zones` read (dropped + deleted on `zone_absent` / `tick_before_creation` / `type_mismatch` / `cells_exceed_rect`); store attached in `ActionExecutor` (flag ON). (2) Failed `/map/zones` read → `state.zones_read_failed`; farm admission and the executor guard fail closed. (3) OQ-6: `BuilderService.CheckZone` read-only (raw IL); live shape `{can_build, issues: {terrain, ores, buildings, zones}}`, zone rows `{x, z, def_name, label, zone_type}`, **one row per overlapping zone** (IL + live), so no per-cell count exists and the 36 / 90 % threshold is unchanged; `rect_is_clear` parses it (flag ON); an empty `zones` list proves 0 growing/stockpile cells, listed zones keep their full count. (4) OQ-7 resolved: probe artefact (terrain read without `map_id`). Live on `v21_base_worktable` copies: run1 358.3 ticks/s — admitted farm → 64-cell zone = area `VERIFIED_EFFECT`, footprint reloaded after restart and applied (same rect refused; also refused without it because 2 pre-existing zones stay unknown); run2 359.2 ticks/s exposed a per-cell misreading in the first version (analyst admitted an overlapping rect; refine check-zone + executor guard stopped it, 0 growing-zone POSTs), fixed and replayed offline (corrected code not re-run live: 2-run limit). Still before default ON: LP-04 fresh-map day-0, pre-existing zones block steady-state `expand_crops` (only day-0 issues `zone_validate`), 2500-tick evidence lifetime, live re-run of the corrected check-zone path. +43 tests; pytest 0F/2069P/2S → 0F/2147P/2S (rest from concurrent work); ruff 0 / mypy 11 identical | `docs/adr/ADR-V2_1-FOOD-THAW-02.md` §13, `artifacts/food_flag_blockers/20260929_180154/RECORD.md`, `tests/unit/test_food_flag_blockers.py` |
| Meal-bill retrieval trigger — `ADR-V2_1-HIERARCHY-THAW-05` §3.10 / §10 Q2 (behind `needle_meal_bill_enabled`, default OFF; offline only) | IMPLEMENTED (user decision 2026-09-29). Flag effective: after normal retrieval, `increase_meal_production` is added to that cycle's candidates when `food_days < needle_meal_bill_trigger_food_days` (new setting, default **3.0**) OR a selectable table exists without a meal bill; the §3.3 gates still win (no table / bill present → hidden). Added alongside the primary domain (domain, ranking and `DOMAIN` line unchanged; lowest-ranked non-META tool makes room when full, set size ≤ limit; THAW-03 commitment tools keep it). Per-cycle reason code (`shown:domain` / `shown:trigger_food_low` / `shown:trigger_table_no_bill` / `hidden:meal_bill_present` / `hidden:no_meal_work_table` / `hidden:no_colony_state` / `hidden:no_slot`) in a router log line, `raw["meal_tool"]` and `planner_decisions.proposal_json` (no schema change). No hash change: flag-OFF catalogue `964182b4…31ca2` / `NEEDLE_SYSTEM` / context pins and flag-ON catalogue `cb28cb5a…d1d8` unchanged; flag ON + trigger true changes only the per-cycle `TOOLS` line. Heuristic still never emits it; Firefighter still reserved. Live re-check pending (ADR §9.2: on `v21_base_worktable` expect `presented=True reason=shown:trigger_table_no_bill`). +53 tests; pytest 0F/2147P/2S → 0F/2200P/2S; ruff 0 / mypy 11 identical | `docs/adr/ADR-V2_1-HIERARCHY-THAW-05.md` §3.10, `tests/unit/test_needle_meal_trigger.py` |
| FOOD-THAW-02 same-cycle check-zone for `expand_crops` — `ADR-V2_1-FOOD-THAW-02` §14 (4a + 4b, behind `food_thaw_02_enabled`, default still OFF) | IMPLEMENTED offline (user GO 2026-09-29; default not flipped; live rerun is a follow-up task). Check-zone is `POST /builder/check-zone` in discovery (allowlisted `zone_validate`; transport treats POST as a write), so it was not added to the observer read path: `farm.GrowingZoneCheckGate` (built per decision cycle in `GameLoop`, flag ON only) runs a `zone_validate` of exactly the create's rectangle through `ActionExecutor` right before each `expand_crops` `growing_zone_create`. Router offers `farm_A` then `farm_B` (valid or only `"zone overlap"`). Bounds: ≤ 2 checks per cycle, per-save 7500-tick cooldown, remaining creates skipped after one is accepted. Executor admits an `expand_crops` create only with a clear (`can_build` true, all issue lists empty), fresh (same save, ≤ 2500 ticks, zone list unchanged) check of that rectangle, consumed on use; else `REJECTED` / `GROWING_ZONE_CHECK_MISSING` / `_STALE` / `_FAILED` / `_NOT_CLEAR`, nothing sent. Day-0 unchanged; flag OFF byte-identical (golden). No new route / DTO / allowlist entry. +29 tests incl. run-2 overlap replay refused; pytest 0F/2200P/2S → 0F/2229P/2S; ruff 0 / mypy 11 identical. Still before default ON: LP-04, live rerun of §14 | `docs/adr/ADR-V2_1-FOOD-THAW-02.md` §14, `tests/unit/test_growing_zone_check_gate.py` |
| Pre-night live checks 2026-09-29 (FOOD-THAW-02 §14, HIERARCHY-THAW-05 §3.10, FIRE-DOMAIN-01 guard write path; no code change) | **§14 check-zone gate via real `GameLoop`: clear case PASS** (`food-check-zone:<create id>` right before the create, same rectangle, gaps 561 / 1128 ticks, `SUCCESS` / `VERIFIED_EFFECT`, cells = area 64 / 112, `farm_B` skipped after `farm_A`), **not-clear case PASS** (`REJECTED` `GROWING_ZONE_CHECK_NOT_CLEAR`, no POST, no zone; the rectangle overlapped pre-existing growing zone 1 plus a building), ≤ 2 checks per cycle and cooldown PASS, check-zone read-only, Day-0 unaffected. **Finding: `zone_footprints` row NOT persisted under `GameLoop` attach** (`save_identity` None because `ensure_playing_colony` never calls `poll_config`); open before default ON. **Meal trigger PASS** (11 / 11 cycles `presented=True reason=shown:trigger_table_no_bill`, tool in retrieval and prompt, no ids / DefNames, `planner_decisions` carry `meal_tool`, catalogue `cb28cb5a…d1d8`); Needle choice `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE`. **Fire guard write path PASS** on `v21_base_manualprio`: Firefighter lowered 1 → 3 by a test-setup `set_work_priority` through `ActionExecutor`, held 30 s, bush ignited by the test route → reflex wrote Firefighter=1 once (P4, `VERIFIED_EFFECT`), pawn already at 1 skipped, `Fire!` `FIRE_ACTIVE` seen, `BeatFire`, fire out; back-stop and `claim_ownership=False` not isolated live. 359.5–360.0 ticks/s; base saves, profile, mod order unchanged; lock released. Night-run dry run: only `TIME_WINDOW` (situational), step-1 flags all resolve true, step-2 save `v21_base_worktable` | `artifacts/pre_night_checks/20260929_185231/`; ADR FOOD-THAW-02 §14.12, HIERARCHY-THAW-05 §9.2, FIRE-DOMAIN-01 §13.4; `artifacts/night_run/dryrun_20260929_191408/` |
| Overnight reliability campaign 2026-09-29 (night run + debug loop + LP-04; 3 fixes, no flag default flipped) | **Night run** `artifacts/night_run/20260929_191724` (HEAD `5f9037b`, 107.7 min): 0 preflight + TPS gate PASS (360.0 ticks/s); 1 commitments / Needle slots **FAIL** N3 (360.0 pre); 2 bill probe LP-03b PASS (360.0); 3 fire L1 no-fire PASS (360.0; `monitoring_active=False`, `tps_post` measured after the controller exited); 4 hands-off dialog `NOT_EXERCISED_NO_DIALOG_REPRODUCED` (3 × 15 min, 359.3–359.8); 5 strong recovery `NOT_EXERCISED_NO_SAFE_FAULT`. The orchestrator does not take `runtime/LIVE_RUN.lock`; campaign runs wrapped it (`runtime/scratch_night/with_lock.py`). **Fixes** (worktree, offline tests, ff-merged with no live run active): `40dac67` `rimplayer run` attach reads map seed / settlement tile (`poll_config`), so `zone_footprints` persist under `GameLoop` (+5 tests; live PASS `artifacts/zone_footprint_attach/20260929_210809`, 360.0 ticks/s: row persisted, reloaded by a restarted controller, next farm placed elsewhere); `14e1424` per-cycle Needle / cloud evidence in `planner_decisions.proposal_json` + harvest summary (+4 tests); `45331d4` observer: RIMAPI returns `Ok([])` for `/colonists` once the last colonist dies (VERIFIED_BINARY) and cached detailed rows kept a dead colonist "living" (pop 1 for 340k ticks, writes to a pawn with nulled work settings, GameLoop zero-population stop never reached); a successful empty read now means 0 colonists (+4 tests; not exercised live). **Step 1 reruns (2 of 2):** rerun 1 `20260929_211212` FAIL: 16L chose `advance_commitment` twice, both EXPLICIT-linked and executed, but after the sole colonist died (bug above); rerun 2 `20260929_220650` (360.0 / 352.6) FAIL: 2 more EXPLICIT slot links `GAME_REJECTED` because the expansion wrote Doctor to a pawn with Doctor disabled (`capability_router._work_family` skips no blocked pawns; hierarchy LOCKED → needs a thaw); first live commitment **DONE** by predicate evidence (Research, `PATH_MATCH` link `VERIFIED_EFFECT`). **Dialog:** harness-raised `Dialog_NodeTree` (TEST_SCENARIO_SETUP `POST /ui/dialog`, harness, not the controller; no game effect) → `BLOCKING_DIALOG_TERMINAL` at T0+178.0 s, slip 0, exit 2, 0 dialog mutations, `control_valid` (359.8 pre) = first live proof of the Gate B hold-deadline fix; native `Dialog_NodeTreeWithFactionInfo` still not reproduced hands-off. **LP-04** fresh map day-0, flag ON, no operator (allowlisted `start_game` via `Lifecycle`): PASS, 359.6 ticks/s: stockpile response carries `zone_id`, both day-0 footprints persisted under the fresh identity, day-0 farm `VERIFIED_EFFECT`; finding: day-0 farm is not check-zone gated and made a 50/56-cell zone around ruins that the steady-state path refused. Open: slot expansion to incapable pawns (thaw), hybrid cloud 20 s timeout starves escalation (20–48 timeouts per run), `medical_tend` no-effect loop bounded by circuit breaker, step 3 monitoring inactive. Gates: ruff 0 / mypy 11 / pytest 0F | ADR NEEDLE-SCHEMA-01 §15, FOOD-THAW-02 §14.13; `artifacts/night_run/`, `artifacts/zone_footprint_attach/20260929_210809/`, `artifacts/dialog_inject/20260929_214910/`, `artifacts/lp04_fresh_day0/20260929_215622/` |
| 5 — Council typed domains, pull detail and ablation harness (V2_1-PHASE5-COUNCIL-01) | IMPLEMENTED behind flags (user GO 2026-09-29; ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-07.md`). **5A/5B** (`c9a6273`): `COUNCIL_TYPED_DOMAINS_ENABLED` (effective only with `COUNCIL_ENABLED` + `COMMITMENTS_ENABLED` and a commitment context) → one synthesis call returns `{snapshot_id, objective_plan, domains}` with 8 fixed sections (survival, security, medical, economy, infrastructure, research, population, world), each an assessment enum + ≤2 typed commitments. No prose fields (prose, flat commitments or unknown keys → whole reply `MODEL_RESULT_INVALID`); item-level deny-by-default with typed reason codes; flattened into the unchanged Phase 2 compiler / ledger. **5C:** `COUNCIL_PULL_DETAIL_ENABLED` → digest-first packet (Phase 4 `StrategicDigest` on live cycles, packet-derived adapter offline), ≤2 deterministic read-only domain views, ≤2 provider calls per cycle, no SQL / HTTP tool. Flags OFF byte-identical (golden pins from `7b5488a`). **5D/5E** (`507eca3`): offline ablation harness over 18 frozen Council packets, single-variable guard (C10/C3/C1 guardian summaries, `qwen/qwen3.7-flash` vs `openai/gpt-oss-20b`, push vs pull), append-only `CALL_LEDGER` with a hard cap. Pilot 20/40 paid calls, $0.0055, descriptive only: 5 upstream HTTP 429s never retried; recurring contract-ergonomics rejections (phase value as assessment, cross-section filing). Full ablation ~626 calls / ~$0.27 (~$0.36 with 429 headroom), **needs a separate GO** and ≥12 discriminating frozen cases. +47 tests; merged `6417413` (ruff 0 / mypy 11 / pytest 2416P 0F). Live smoke (typed + pull ON, `--local-ai` so Council is the only paid caller) **NOT_EXERCISED_MACHINE_STARVED**: 2 bounded attempts, launch/load, Prefs and ModsConfig OK, pre-run TPS recheck 46.1 / 46.0 ticks/s (< 300 floor), controller never started, 0 paid calls. Paid calls for the whole phase: 20/40 | `artifacts/phase5_council/CLOSEOUT.json`, `artifacts/phase5_council/PROTOCOL.md`, `artifacts/phase5_council/FULL_ABLATION_ESTIMATE.json`, `artifacts/phase5_council/CALL_LEDGER.jsonl` |
| 4 — StrategicDigest + SceneGraph (RP2-009 / RP2-010) | IMPLEMENTED behind flags, offline PASS (user GO 2026-09-29; ADR `docs/adr/ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01.md`). Read-only: no `ActionIntent`, no RIMAPI; `digest`/`scene` added to the transport import guard. **Digest** (`b72b012` interface merged first for Phase 5, `61a1437` corpus): pure `build_strategic_digest` → safety flags, 8 domain levels, ≤7 threats, ≤6 alerts, ≤4 commitments + counts, ≤5 trends, one-day execution summary; semantic text only (no ids / coordinates / routes / DefNames). Budget frozen **2560 bytes / 732 tokens** (3.5 bytes/token; recorded 3.58–3.73). Frozen corpus of 225 point-in-time cases from 4 live ledgers (134 Council cycles + 91 safety-event ticks): digest max 2524 B, median 1740 B (1434 B on Council cycles vs recorded Council user JSON median 11095 B); critical recall 236/236 (digest) and 7/7 vs **2/7 for the current packet** on the same Council snapshots (the packet has no alert list); 225/225 deterministic. **SceneGraph** (`8d9b1f8`): nodes colonist/downed, bed, door, bench, power, room, derived freezer, stockpile, growing, hostile and fire aggregates from live-probed shapes; edges NEAR and conservative bed IN_ROOM built; REACHABLE, BLOCKS, SUPPLIES, POWER_CONNECTED, hostile/fire THREATENS and colonist/building IN_ROOM are `BLOCKED_NEEDS_LIVE_PROBE`. **Wiring**: optional `strategic_digest` / `scene_relations` on the Council context and packet (outside the Phase 2 2048-B budget, omitted when unset, addendum only when present) and optional Needle `digest` / `scene` sections; `STRATEGIC_DIGEST_ENABLED` / `SCENE_GRAPH_ENABLED` default OFF, flag-OFF Council request and Needle catalogue / system / context byte-identical (existing pins). **Ablation** (0 model calls): digest adds median 525 / max 792 tokens (+14 % / +20 %) to the Council request; SceneGraph answers 17/17 spatial fixture questions correctly vs 0/17 answerable from the current Council + Needle context, 0.14 ms live fixture / ~7.5 ms stress; §39 kill not triggered. Typed Phase 5 Council path ignores the new packet fields (Needle only when typed flags ON). **Live smoke NOT_EXERCISED_MACHINE_STARVED**: 2 bounded attempts, launch/load, Prefs, ModsConfig and global checks OK, pre-run 46.2 / 46.0 ticks/s (< 300), controller never started, 0 model calls | `artifacts/v2_phase4/20260930_000410/CLOSEOUT.json`, `docs/adr/ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01.md` |
| HIERARCHY-THAW-06 — capable-pawn slot expansion (NEEDLE-SCHEMA-01 §15 item 3) | IMPLEMENTED offline behind `needle_commitment_schema_enabled` (default OFF; user GO 2026-09-29; ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-06.md`). `6b788dc`: when a `workforce.work_type_covered` slot expands, pawns that cannot do the work type are skipped; if no living colonist can, the slot is rejected `NO_CAPABLE_PAWN` (link row `REJECTED`, no intent) and the commitment moves to `BLOCKED` through the existing ledger transition (monitor keeps it blocked, non-sticky, unblocks when a capable pawn appears). Capability = the reflex check `work_policy.work_type_blocked` **plus** the relevant skill's `totally_disabled` / `permanently_disabled`: live RIMAPI rows omit disabled work types (VERIFIED_BINARY), so the reflex check alone misses Winnie's Doctor (open question: same blind spot in reflexes / candidates, needs its own GO). Firefighter still reserved; no new route / DTO / allowlist entry; flag-OFF behaviour and catalogue / system / context hashes unchanged; `capability_router`, `work_policy`, `reflexes` untouched. +23 tests incl. rerun-2 replay (0 Doctor writes to 670, Construction still written); ruff 0 / mypy 11 / pytest 2265P 0F / check_project_state PASS. **Live step 1 rerun `artifacts/night_run/20260929_235546` NOT_EXERCISED_MACHINE_STARVED**: step 0 TPS gate 45.8 ticks/s (< 300), step 1 never started, game stopped cleanly, lock released; machine-wide (every live launch 23:56–01:31 measured ~46 vs 360 earlier), second rerun not spent. §15 item 3 fixed offline, live N3 / N4 still open | `docs/adr/ADR-V2_1-HIERARCHY-THAW-06.md` §10, ADR NEEDLE-SCHEMA-01 §15.1, `tests/unit/test_hierarchy_thaw_06.py`, `artifacts/night_run/20260929_235546/` |
| 3B — capability-bounded Steward v1 (V2.1 §16) | PARTIAL (user GO 2026-09-29). Steward emits P9 `ActionIntent`s only, records `StewardDecision`s in additive `steward_decisions`, bounded (cadence, cooldown, readback, per-target attempts → STUCK, per-rule + source-scoped breaker, manual-touch lease, no-effect telemetry). **Admitted: unforbid hygiene** (`STEWARD_UNFORBID_ENABLED`, default OFF): live acceptance **PASS_WEAK_TPS** at 49 ticks/s (Steward unforbid `VERIFIED_EFFECT`, manual re-forbid leased, 0 re-proposals, 0 no-effect, guards clean). **Rejected at live acceptance: meal-bill stock target** (`STEWARD_BILLS_ENABLED` stays OFF): no controller path creates the `Forever` meal bill live (Day-0 / Needle match the stove on `def_name`, live buildings carry `def`), food pressure (`Low food`, 0 days stored) held all run, ownership not provable. Research and work toggle not admitted (§16 rule). Ablation STEWARD3B-ABL-01 (OFF vs ON=unforbid) protocol frozen: N recomputed from 83 ledgers = 39 pairs (retention +30 pp), ≈ 29 h; runs need ≥ 300 ticks/s, machine at ~46 since ~23:55 (displays asleep) → see summary for runs. All live evidence tonight weak (< 300 ticks/s). Gates: ruff 0 / mypy 11 / pytest 0F / check_project_state PASS | `docs/adr/PHASE_3B_SUMMARY.md`, `docs/adr/ADR-V2_1-STEWARD-{UNFORBID-01,BILLS-02}.md`, `docs/adr/PHASE_3B_ABLATION_PROTOCOL.md`, `artifacts/steward_3b/`, `artifacts/steward_ablation/STEWARD3B-ABL-01/` |

Canonical resumption order (do not skip earlier failed gates):

1. Phase 0 — documentation truth
2. Phase 0.5 — measure existing Series-4 evidence (read-only; no production code; no RimWorld)
3. Phase 1A — Prefs / pause / background experiments (isolated `BOT_DISPOSABLE_TEST` only; one reproduction ≠ root cause)
4. Phase 1B — only evidence-supported control-plane code fixes (pause owner, structured terminal, paused-action gate, outcome classes, focus/capture, then detector RP2-002 / recovery budget RP2-003 only if still needed)
5. Gate B — reliability micro-campaign (frozen batch; no mid-batch patches)
6. RIMAPI build contract + Interface Gap Gate
7. Phase 2 — typed commitments + MonitoringScheduler
8. Phase 3A — change-policy / ownership ADRs
9. Phase 3B — capability-bounded Steward v1
10. Phase 4 — StrategicDigest + SceneGraph
11. Phase 5 — Council adaptation and Council-size / model ablations
12. Phase 6 — memory / learning
13. Gate C — 2-day
14. Gate D — 5-day
15. Gate E — 15-day
16. Gate F — 50-day

**Next (after commitments act):** operator decision. Commitments can now reach Needle as targets with validated linkage, and monitoring staleness is judged on real data age, but the live run proved neither DONE nor linkage: RimWorld ran at ~46 TPS (environmental, also with no controller), so the one commitment saw only 3 Needle cycles, and Needle never chose the committed work type. Recommended: rerun the identical micro-run on an idle machine behind a predeclared pre-run throughput gate (own GO, no code change). If Needle still ignores the committed argument, binding it needs a new ADR (native Needle schema is outside THAW-03). `COMMITMENT_ACTIONS_ENABLED` stays default OFF; `ADR-V2_1-HIERARCHY-THAW-03` is closed. **Before (after Phase 2 fix):** operator decision. The three Phase 2 defects are fixed live (typed commitments emitted every eligible Council call, 0 truncation, monitoring coverage 1.0), but default-ON is not recommended yet: 0/9 commitments completed because nothing executes them, heartbeat-driven slots raised the critical stale rate to 0.44, and the C7 route clause failed as worded (executor routes vary with game events). A follow-up GO should give commitments an execution owner (or make Needle act on them), settle STALE-slot handling, re-declare C7 over observer/monitoring routes, and rerun one micro-run; hierarchy changes need a new thaw. Flags stay default OFF; `ADR-V2_1-HIERARCHY-THAW-02` is closed. **Before (after Phase 3A):** Phase 3B capability-bounded Steward v1 for the one admitted chore (`ADR-V2_1-STEWARD-UNFORBID-01`), pending operator GO; value is low (`STEWARD_PRIORITY=LOW`), so the read-only measurements in `docs/adr/PHASE_3A_SUMMARY.md` §3 are recommended first. Phase 2 fixes are not a hard prerequisite for that chore; they are for re-evaluating `STEWARD-RESEARCH`. Alternatives under their own GO: Phase 2 follow-ups, fire-domain ADR (fire has no §13 row although prose calls it LOCKED), or Phase 4. Nothing else is admitted to 3B; locked domains stay locked. **Before (after Phase 2):** Phase 3A change-policy / ownership ADRs, pending operator GO. Phase 2 code stays in tree behind `COMMITMENTS_ENABLED=false` / `MONITORING_ENABLED=false`; the `hierarchy` thaw (`ADR-V2_1-HIERARCHY-THAW-01`) is closed and re-locked after the failed §7 live re-evidence. Enabling either flag in production, fixing the Council commitment output (0 typed proposals, 1/3 truncated at 4096 tokens), or moving the monitoring hook to the fast-poll cadence each needs a new GO (and a thaw for any hierarchy change). **Before (after outcome fixes):** operator decision. Candidates: SS-FIX-06/09 bill + DTO wire-name fix (LP-03 confirmed the loud bill failure), a fire-domain ADR for a Firefighter reflex back-stop (the reflex re-emits every observation; now skipped locally as `UNCHANGED`, 214/218 rows per 15-min run), a hands-off dialog close re-trial, or Phase 2. Each needs its own GO. **Before (after 1C follow-up):** operator decision on dialog handling — production wiring of `close_faction_info_dialog` stays unauthorized and is not recommended until a control-valid (hands-off) close trial shows `VERIFIED_EFFECT`; alternatives below are unchanged. **Previously:** operator decision after Phase 1C — either Phase 2 (typed commitments + MonitoringScheduler) on the current RIMAPI contract with dialogs kept on `BLOCKING_DIALOG` hold/closeout, or interface-gap work (dialogs-domain thaw ADR, then a separately authorized minimal companion read route for native dialog title/text/options; option choice later). Each needs its own GO. **Not next:** Steward, typed commitments, digest / scene graph, Council ablations, memory, and any 2d/5d/15d/50d run, soak, or Gate 9B. Global stops still apply (normal-profile hash change, ActionExecutor bypass, unplanned mutation route, RIMAPI build differs from pinned identity, secret in tracked artifact, locked domain modified without ADR, new test failure, unexplained git drift).

## 1. EXECUTIVE HANDOFF

RimPlayer is a Windows Python controller that plays live RimWorld 1.5.4063 through RIMAPI. Deterministic systems own lifecycle, survival, combat, medical, and recovery; AI proposes strategy only. **Current effective runtime** (Council on): Observer → GameLoop with parallel P0/P1 Reflex → ActionIntent, and Guardian Council → FiveDayDirective → Needle → ActionIntent; sole mutator **ActionExecutor**. Reflex is a parallel safety path into intents, **not** upstream of Council. LangGraph ends at `list[ActionIntent]`. Legacy Grand → Commander path remains in code only when `settings.council_enabled=false`.

**Project posture (2026-09-28):** `PROJECT_POSTURE=PAUSED_BY_OPERATOR` · V2.1 Phases 0, 0.5, 1A, 1B, Gate B and 1C complete; 1C follow-up (scoped dialogs thaw + write probes) PARTIAL; outcome fixes SS-FIX-01..05 PASS; Phase 2 typed commitments + MonitoringScheduler PARTIAL (offline PASS, live FAIL, flags default OFF, hierarchy re-locked); Phase 3A ownership ADRs PASS (docs only; only unforbid hygiene admitted to 3B) · `NEXT_ENGINEERING_PHASE=Phase 3B (STEWARD-UNFORBID only) pending GO` · `NO_AUTORUN=true` · later phases `IMPLEMENTATION_AUTHORIZED=false`. Canonical branch `main`: commits through `50ce962` (silent-success investigation docs) pushed to `origin/main`; later commits are local, not pushed (scoped food/equip thaw ADR docs, outcome fixes `15f2040`..`0032304`, outcome-fixes closeout); rollback tag `pre-refactor-20260927` → `52177ce`. See **V2.1 POSTURE (PARKED) AND RESUMPTION ORDER** above.

**Phase 1C RIMAPI build contract (2026-09-28, `V2_1-RIMAPI-BUILD-CONTRACT-01/20260928_161738`, RP2-018):** build identity re-pinned and equal to the Gate B freeze (RIMAPI 1.10.0 `RedEyeDev.RIMAPI`; RimWorld 1.5 loads `1.5/Assemblies/RIMAPI.dll` sha256 `daa5163cddef2521de391ada07ef63b3ebe03879774230ac97cb4d14e7387304`; RimWorld 1.5.4063 rev1071; isolated ModsConfig exact 8-mod order sha `1fa8095b…`; Prefs sha `22c56778…`). Live: isolated launch, disposable copy of `gateb_frozen_base` loaded via ActionExecutor (Playing in 12.1s), `GET /api/v1/dev/endpoints` called once → 191 routes, response-data sha `9f527ab1…` identical to Gate B dump. Classified 101 READ / 47 MUTATION / 40 DEV_ADMIN / 3 UNKNOWN (+ manual SSE route `GET /api/v1/events`); 32 catalog routes allowlisted (+3 bridge naming routes outside RIMAPI), 33 in `FORBIDDEN_ROUTES`, no forbidden route classed MUTATION. 98 GET micro-probes + 300s SSE window (one client, 0.5s cadence, 0 non-GET, 0 retries). SSE live event types: `connected`, `gameState`, `heartbeat` (~3s), `colonist_ate`, `message_received`; `letter_received` / `dialog_option_selected` present only as DLL strings (no letter fired). Capability matrix (40 rows): 12 `VERIFIED_LIVE` (pause state, threat/alert/incident reads, message stream, SSE, work-priority readback, set_speed unpause [Phase 1A], goto [Gate B run_23], save, load, quit, colonist count, dev-mode read), 19 `ROUTE_PRESENT_UNVERIFIED` (draft, work priority on/off + ranked, bills, research, unforbid, zones/stockpiles, power, designations, tend, blueprint, bed rest, close_window, letter stream, camera, screenshot, generic job, naming bridge, pause), 2 `READ_ONLY` (open windows stack = `window_type` + `force_pause` only; policies), 6 `MISSING` (pause cause, dialog title/body/options, dialog option choose, letters GET, speed level readback, manual priorities mode), 1 `UNSAFE_DEV_ONLY` (UI/letter injection). Interface gap: only native dialog content + option choice is a true gap (Gate B `Dialog_NodeTreeWithFactionInfo`); pause cause and speed level are covered by deterministic inference (pinned Prefs + `force_pause` + tick-rate), letters by SSE (pending passive verification). Recommendation `NO_BRIDGE` by default; no companion mod started. Guards: normal-profile protected set `ff3f6033…` unchanged, base saves unchanged, RIMAPI mod tree unchanged, RimWorld quit gracefully (9.3s), 0 ActionExecutor bypass. `development_mode=true` observed in isolated settings (not changed).

**Silent-success investigation (2026-09-28, read-only, `silent_success_investigation/20260928_175443`):** No launch, no RIMAPI calls, no src changes. The write-probe NO_EFFECT rows are explained by game semantics plus controller misreads, not request bugs. Ranked work priority is inert because `useWorkPriorities=false` on this save. The work toggle works (absent row = 0). The forbid target was non-forbiddable. Draft is effective but has no readback. In Gate B, 1,918/1,923 delivered work-priority writes were inert, and 67.5% of delivered gameplay mutations changed nothing. Latent silent request-shape bugs exist in `stockpile_update` and `growing_zone_create`; bill routes have a mismatch that should fail loudly. Blockers `B-SILENT-SUCCESS`, `B-WORK-PRIORITY-MODE`, `B-REQ-SHAPE-LATENT`. Fixes are proposals only (`operator_go_required=true`).

**Operator decisions (2026-09-28, after the silent-success investigation):**

- **Manual priorities:** turn on manual work priorities (`useWorkPriorities=true`) in a **new base save**. This is a pending operator action in the RimWorld UI, because RIMAPI cannot read or write the setting. Ranked writes become effective on that save. `gateb_frozen_base` stays simple mode.
- **Food thaw approved:** scoped to SS-FIX-04, the food reflex work-priority guard (`docs/adr/ADR-V2_1-FOOD-THAW-01.md`). The guard must be correct in both `useWorkPriorities` modes and must bound emissions without relying on the arbiter TTL.
- **Equip thaw approved:** scoped to SS-FIX-05, which limits hunting-equip unforbid targets to proven-forbiddable things (`docs/adr/ADR-V2_1-EQUIP-THAW-01.md`). Re-evidence is `LP-01`.
- **Implementation:** both ADRs authorized only the scoped code change and its tests, after a separate implementation GO ("GO outcome fixes"). That GO was given and executed (next paragraph).
- **Git:** commits through `50ce962` are pushed to `origin/main`.

**Outcome fixes (2026-09-28, "GO outcome fixes", `artifacts/outcome_fixes/20260928_203234/`, RESULT=PASS):** five fixes landed serially, one commit each plus one follow-up:

- `15f2040` SS-FIX-01: the executor skips inert `set_work_priority` writes before POSTing. It is mode-aware: `WORK_PRIORITY_INERT_SIMPLE_MODE` when no colonist row reads 1, 2 or 4 and the write would not change enabled/disabled, `WORK_PRIORITY_INERT_SAME_VALUE` when the value already matches. Skipped writes are logged `UNCHANGED`.
- `1513765` SS-FIX-02: `set_work_priority`, `set_forbidden` and `set_research` re-read their strategic route right after the POST (`Observer.refresh_readback`), with categories `READBACK_FRESH` / `TIMEOUT` / `FAILED` / `UNAVAILABLE`.
- `42b117b` SS-FIX-03: work names must be WorkTypeDef names and priority 0–4. The Needle schema carries the enum; anything else is `AUTHORIZATION_REJECTED`.
- `e413e42`: follow-up to SS-FIX-01. Every colonist row counts as humanlike evidence, so an absent work row reads as 0.
- `eebaa44` SS-FIX-04: food guard per `ADR-V2_1-FOOD-THAW-01`. It is mode-aware, fails open on unknown readback, and adds a `foodcrit:` back-stop fed from `note_result`.
- `0032304` SS-FIX-05: the hunting-equip path unforbids only live rows with `is_forbidden is True` that are not chunk or corpse categories, at most 3 per intent, and never forbids (`ADR-V2_1-EQUIP-THAW-01`).

Tests went from 1F/1397P/2S to 1F/1525P/2S; the one failure is the same pre-existing test. ruff 30 and mypy 11 are identical to baseline.

Live results:

- **LP-01 PASS:** on a disposable `gateb_frozen_base` copy, `Leather_Pig` 20493 was unforbidden and re-forbidden, both `VERIFIED_EFFECT`. The state was restored and no other thing changed.
  - Finding: the first write before any strategic snapshot is labelled `SUBMITTED_UNVERIFIED`, which is conservative.
- **LP-03 recorded:** bill update/suspend/remove with the current DTO each return `GAME_REJECTED` ("building_id not found"). No fix was authorized.
- **ADR micro-runs** (900s each, same CLI as Gate B, `COMPLETED_BUDGET`, 0 stalls/tracebacks/focus calls):
  - Simple mode (`gateb_frozen_base`): 2 work-priority writes sent, 226 skipped.
  - Manual mode (`v21_base_manualprio`, created by the operator, sha `6e487aef…`): 9 sent, 7 `VERIFIED_EFFECT`, including the food reflex Hunting 3→1 reading 1. 223 skipped.
  - Gate B baseline: 33.6 sent per run, 0 verified.
  - Food reflex rows: 3 per run vs 127.9 per run in Gate B; at most 1 per pawn/work pair.

Food and actions_equip are re-locked. No kill condition fired and nothing was reverted. Normal-profile hashes are unchanged.

**Phase 1B control-plane close (2026-09-27, offline only):** isolated Prefs pinned `automaticPauseMode=Never` / `pauseOnLoad=False` / `runInBackground=True` at every disposable launch (normal profile refused); `PauseCoordinator` single controller-pause lease → `ExecutorContext.pause_owner`; paused + blocking window classified `BLOCKING_DIALOG` (no mutation, no restart; dialogs stay LOCKED); `SimulationStalledError` → one structured engineering closeout (no "controller crash"); DESIGNATION/JOB/LONG_RUNNING intents deferred `DEFERRED_PAUSED_UNKNOWN` under unowned pause; additive `actions.outcome_class` truth label (VERIFIED_EFFECT only with state readback); no window foregrounding when RiB pinned; detector candidate from a 1s memory-only timer (`CANDIDATE_BOUND_VIOLATED` separate from `TOTAL_DEADLINE_BOUND_VIOLATED`); 70s strong-recovery reserve soft cycles cannot consume. **All live claims are pending Gate B** — nothing here is `PROVEN`.

**Gate B reliability micro-campaign (2026-09-27/28, `V2_1-GATE-B-RELIABILITY-01/20260927_234603`, frozen `bea0a06`):** 61 attempts, 60 trials (fresh RimWorld + controller + ledger per run from byte-identical `gateb_frozen_base`, 900s wall budget, no mid-batch patch). Independently recounted from `run_NN/RUN_CLOSEOUT.json`: 56 `COMPLETED_BUDGET` (alive, game advancing at budget), 4 `BLOCKING_DIALOG_TERMINAL` (runs 14/23/35/36, all `Dialog_NodeTreeWithFactionInfo`, structured `UNHANDLED_DIALOG` closeout, no restart), 1 `START_FAILURE` (run 49: map Playing but `living_colonists=0` for 301s; controller never spawned), 0 gameplay loss, 0 controller crash. **Qualifying engineering stalls 0/60** → exact two-sided 95% Clopper–Pearson [0, 5.96%]; one-sided 95% upper 4.87%; predeclared zero-failure ≤~5% claim **PASS** (rule-of-three heuristic; 15-min horizon, one save; not a universal reliability claim). Caveat: if the 4 dialog terminals were counted as unresolved stops the rate would be 4/60 = 6.7% [1.8%, 16.2%]; they are predeclared non-qualifying in `FREEZE.json`. Freeze re-hashed after batch: HEAD, src tree, `.env`, isolated Prefs, RIMAPI DLLs, ModsConfig (exact 8-mod order), frozen save, Needle model, normal-profile protected set all unchanged; 122/122 before/after global checks true; secret scan clean. Live proofs: Prefs pin held (60/60 launches, Prefs.xml unchanged); dialog → `BLOCKING_DIALOG` hold + one closeout (4/4); stall candidate 60.1–61.0s after last progress (≤63s, 4/4 natural); 0 DESIGNATION/JOB POSTs while `paused_unknown` (12 deferrals); RIMAPI drained with window minimized (8 runs, two 100% iconic) and 0 focus calls; `outcome_class` on 30,088/30,088 actions (`VERIFIED_EFFECT` 1, `SUBMITTED_UNVERIFIED` 3,720, `UNCHANGED` 25,421). **Not exercised:** strong restart/load recovery (no non-dialog stall occurred). **Found:** hold-path terminal finished +0.21s / +2.08s / +2.64s after T0+180 in runs 23/35/36 (soft probes ran to 3.4s remaining; runner aggregate missed this — it read the detection-time `TOTAL_DEADLINE_BOUND_VIOLATED` snapshot, not the finish-time `DETECTOR_BOUND_VIOLATED` in `RESULT.json`).

**Product posture (canonical):** Survival food/temp/power/equip, medical basic, combat basic, intelligence runtime, KnowledgeService lexical KB, alerts rail, Guardian Council live, council UI persistence, and dashboard backend/HTTP/WS are `PROVEN`. Historical Grand install identity stays `PROVEN` (CONFIRM-01); under Council mode Grand/Commander **RUNTIME=DISABLED**. Needle product quality, lexical RAG shadow, and SSE stay `DEPLOYED_UNPROVEN`. Dialog automation, hostile positioning, dashboard browser MCP truth, meal bills, and research DefName safety are `KNOWN_GAP`. Semantic/vector RAG, Needle RAG, Pre50 qualifier, Gate 9B tooling, soak, benchmarks/smokes, and latency tooling are `NOT_PRODUCT`. Lexical RAG shadow remains `RUNTIME=ENABLED` without a removal decision.

**Change-control (`CHANGE_POLICY=LOCKED`):** combat; food (**re-locked 2026-09-28**: the SS-FIX-04 thaw `ADR-V2_1-FOOD-THAW-01` closed after offline tests + one live micro-run per priority mode, `outcome_fixes/20260928_203234`); temperature; power; actions_equip (**re-locked 2026-09-28**: the SS-FIX-05 thaw `ADR-V2_1-EQUIP-THAW-01` closed after offline tests + `LP-01` PASS); dialogs (scoped thaw for closing `Dialog_NodeTreeWithFactionInfo` only — `docs/adr/ADR-V2_1-DIALOGS-THAW-01.md`; probe + allowlist, no production wiring); hierarchy (**re-locked 2026-09-28**: the Phase 2 thaw `ADR-V2_1-HIERARCHY-THAW-01` closed under §8 condition 2 after the live re-evidence failed, `v2_phase2/20260928_215715`; the Phase 2 fix thaw `ADR-V2_1-HIERARCHY-THAW-02` closed under §8 condition 2 after C7 route sub-clause failed, `v2_phase2_fix/20260928_231206`; **re-locked 2026-09-29**: the commitments-act thaw `ADR-V2_1-HIERARCHY-THAW-03` closed under §8 condition 2 after C3/C5 failed, `v2_commitments_act/20260929_105845`; Phase 2 and commitment-action flags OFF); semantic/vector RAG off. Unlock only with explicit thaw + required re-evidence.

**Hierarchy / Gate 9B tip:** Guardian Council live `PROVEN` + UI shared persistence `PROVEN`; `PERSISTENT_COUNCIL_ENABLED=true` (Stage D). Series-4 overnight **12/12 counted** → verdict `GATE9B_ENGINEERING_BLOCKED` (7/12 `ENGINEERING_SIMULATION_STALLED` censored engineering exits; 5/12 reached day 15 = 3 HEALTHY + 2 SURVIVAL; **111/180** colony-days — not a gameplay survival rate) · `artifacts/rimplayer_overnight_final_closeout_01/20260925_224826/`. Attempt 0 strong recovery is `HUMAN_INTERVENTION_OBSERVED` / `ATTEMPT_0_CONTROL_VALID=false` — not autonomous recovery proof · `artifacts/gate9b_stall_observability_and_diag_01/20260926_164449/STALL_FORENSIC.json`. Stall diag `stall_216000`: paused, speed 0, `pause_owner=None`, strong 216000→216461; early screenshot minimized; root cause unresolved. Minimize probe class A, ~458s, `DETECTOR_BOUND_VIOLATED=true`; minimize did not stop ticks; original RiB `UNKNOWN`. Detector-bound close: offline constants wired; `LIVE_STALL_TRIGGERED=false` → live real-stall proof `NOT_YET`.

**Latest natural incident (2026-09-27):** `OVERNIGHT-50D-DEBUG-CAMPAIGN-01` stamp `20260927_155205`, incident `stall_243471_97b75a2736`, one attempt · `artifacts/overnight_50d_debug_campaign_01/20260927_155205/CAMPAIGN_CLOSEOUT.json`. Stop `ENGINEERING_SIMULATION_STALLED` / `GLOBAL_RECOVERY_DEADLINE_EXCEEDED` at `START_WAIT_PLAYABLE`, controller exit 2, wall ~462s. Scores: `DETECTOR_CONTRACT=FAIL` (candidate 66.1s vs 60s+3s bound; PROPOSED_FIX_03 `PROPOSED_ONLY_NOT_APPLIED`), `AUTONOMOUS_RECOVERY=NOT_PROVEN`, `VISUAL_EVIDENCE=FAILED` (window iconic; 160x28 title-bar frames), `ROOT_CAUSE_EVIDENCE=hypothesis` (RimWorld native auto-pause on MajorThreat — inferred, not observed). Window went iconic with no agent window calls (unattributed). Does not explain Series-4.

**T0+180 path — old defect vs current issue:** The nested-timeout defect recorded 2026-09-26 (recovery stages not clipped to the shared T0 deadline) is **repaired in code**: `lifecycle.py` at `52177ce` (carried to `main`) binds one global T0 deadline, runs `_stop_rimworld` / `cold_start` (launch, PID, wait-API, wait-playable) / save load / `_wait_map_loaded` stages through `_await_deadline_stage` bounded by remaining global budget (code audit, not live-proven), and terminalizes with `GLOBAL_RECOVERY_DEADLINE_EXCEEDED`; the 2026-09-27 incident terminated on that reason (terminal 173.0s from production T0, slip 0ms). **Current issue:** recovery-budget starvation — three soft cycles consumed T0+66s..T0+130s, leaving ~50s for strong restart/load (RP2-003, `INFERENCE_TO_TEST`, not authorized before Phase 1A). End-to-end 180s ceiling is still **not PROVEN** (no successful in-budget recovery on record; true-T0 terminal ~180.2–181.5s). Phase 1B (`5eb1ed3`) adds a strong-recovery reserve (70s + 2s terminalization reserve inside T0+180; offline replay of the 155205 timeline escalates at ~T0+89 with ~91s left vs 49.8s live); in-budget recovery still needs Gate B live proof.

**Campaign:** `PRE50_READY=true` is a soak readiness flag only — **not** Gate 9B GO. Soak remains operator **GO** (`USER_ACTION_REQUIRED`). `NEXT_FULL_PRODUCT_RUN_TYPE=UNDECIDED`. Do **not** write `soak50_lock`, start soak, Gate 9B, Cycle 3, or patches without explicit GO.

**Offline gate (historical MINIMAL-CORE-02):** ruff/mypy/pytest **1132**/2 skipped, `check_project_state` PASS, wheel `PACKAGE_BUILD_PASS`. Later stall closeouts used **touched-module** ruff/mypy/pytest only — not a fresh full-repo clean claim.

**Current offline baseline (refactor closeout, `main`):** extras `openai` | `needle` | `rag` | `dev` (`planner` extra removed); CLI 11 top-level commands; pytest collects **1260** (re-verified 2026-09-27); pytest **4 failed** / 1254 passed / 2 skipped — all pre-existing (`ENGINEERING_SIMULATION_STALLED` has no regression scenario); ruff **30** pre-existing (all `scripts/hierarchy_sim`); mypy **11** pre-existing; package build PASS. See §9.

**Current offline baseline (after Phase 1B, `main` @ `5eb1ed3`):** pytest **1 failed** / 1354 passed / 2 skipped (only pre-existing `test_faults_offline_suite_passes` → `commander_timeout` fault, hierarchy LOCKED); ruff **30** / mypy **11** unchanged (all pre-existing, none in touched files). See §9.

**Current offline baseline (2026-09-29, `main` @ `5aa7046`):** pytest **0 failed** — `commander_timeout` fault fixed in the harness (bare `TimeoutError` = `OUTER_ASYNC_TIMEOUT` since `52177ce`, `df2f3e0`); ruff **0** (`scripts/hierarchy_sim` cleaned, `runtime/` scratch excluded, `5aa7046`); mypy **11** pre-existing; defense analyzer `fire_alert_observed` now label-only (`4f1af2d`).

**2026-09-29 follow-up (offline):** scenario `fire_helpers.fire_alerts` now label/kind-only via `alert_kinds_present` (plain strings and "Need meal source" never fire; live `Fire!` still does); `qualification/cloud.normalize_failure_class` maps `OUTER_ASYNC_TIMEOUT` / `POOL_TIMEOUT` to existing `TIMEOUT` instead of `PROVIDER_ERROR`; pytest **2030** passed / 2 skipped, ruff **0**, mypy **11**.

**OpenRouter transcript:** `OPENROUTER-TRANSCRIPT-LIVE-CLOSE-01` stamp `20260926_192932` → `FULL_PRODUCT_TRANSCRIPT=PASS` (1 real provider call; request + raw response captured; no secret in artifacts). Older `LIVE_CAPTURE=NOT_YET` lines refer to the minimize/detector stamps only.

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
| ActionExecutor | PROVEN | ENABLED | BOTH | Gate 0B + unit | NORMAL | Deny-by-default DTOs. Phase 1B additions (paused gating, outcome labels) are separate rows below |
| Paused action gating | PROVEN | ENABLED | BOTH | Gate B `gate_b_reliability/20260927_234603` | NORMAL | Unowned pause (paused/speed 0, `pause_owner=None`) → DESIGNATION/JOB/LONG_RUNNING not POSTed, ledger `DEFERRED_PAUSED_UNKNOWN`; LIFECYCLE/IMMEDIATE/time control allowed. Gate B live: 12 deferrals (`tree_harvest`/`safe_hunt`) in runs 21/23/27/28/35/36/38/40; between dialog and terminal only `ALREADY_SATISFIED` rows + one rejected `pause`; 0 gated POSTs observed (ledger evidence; `actions.category` is NULL, judged by semantic) |
| Mutation outcome truth labels (ADR-007) | DEPLOYED_UNPROVEN | ENABLED | BOTH | Gate B `gate_b_reliability/20260927_234603` | NORMAL | Additive `actions.outcome_class` (8 classes); per-semantic `ReadbackSpec` for all 42 allowlisted semantics; 2xx without readback = `SUBMITTED_UNVERIFIED`. ActionResult flow unchanged. Game speed level unobservable (RIMAPI 1.10.0 gap). Gate B live: populated on 30,088/30,088 actions (0 NULL): `UNCHANGED` 25,421 · `SUBMITTED_UNVERIFIED` 3,720 · `REJECTED_PRECONDITION` 588 · `GAME_REJECTED` 358 · `VERIFIED_EFFECT` 1 (one `goto`). Verified-effect coverage ~0% (IG-RIMAPI-EFFECT-ECHO); readback freshness not assessed. Outcome fixes (`outcome_fixes/20260928_203234`): `set_work_priority` / `set_forbidden` / `set_research` now take a fresh post-write readback. Live `VERIFIED_EFFECT`: forbid/unforbid (LP-01 + day0 Leather), ranked work priority in manual mode (7), research (Needle, both runs). Capability rows: `CAPABILITY_MATRIX_ADDENDUM.json`. Caveat: the first write before any strategic snapshot has no before-state and is labelled `SUBMITTED_UNVERIFIED` |
| Pause coordinator + isolated Prefs pause policy | DEPLOYED_UNPROVEN | ENABLED | BOTH | Gate B `gate_b_reliability/20260927_234603`; Phase 1B `0506cb3`; Phase 1A `v2_pause_prefs_qual/20260927_210137` | NORMAL | Launcher pins isolated `automaticPauseMode=Never`, `pauseOnLoad=False`, `runInBackground=True` (normal profile refused); one controller-pause lease exposed as `pause_owner`; native/unknown pause never owned. Gate B live: pinned values read back after 60/60 successful loads; Prefs.xml sha unchanged after batch; hostiles present in 38 runs with no native-pause stall. Residual unowned pauses: 4 dialog holds + 5 transient pauses at game ticks ≡53079 mod 60000 (runs 21/27/28/38/40; cause unattributed, no letters GET) |
| Structured engineering terminal | PROVEN | ENABLED | BOTH | Gate B `gate_b_reliability/20260927_234603` | NORMAL | `SimulationStalledError` → one `artifacts/run_closeout/<run_id>_ENGINEERING_CLOSEOUT.json`, exit 2; `UNHANDLED_DIALOG` when `incident_class=BLOCKING_DIALOG`; soak/five_day/benchmark share mapping; regression scenario `simulation_stalled`. Gate B live: 4/4 terminals wrote exactly one closeout matching the incident dir, exit 2, 0 post-terminal controller mutations |
| Authorization | PROVEN | ENABLED | OFFLINE | unit allowlist | NORMAL | AllowedMutation + forbid extras |
| Lifecycle / launcher | PROVEN | ENABLED | BOTH | lifecycle 3/3 save endurance | NORMAL | Isolated -savedatafolder. Phase 1B (`ce228f9`): no window foregrounding when isolated RiB=True (passive window state only); recovery reserve is the stall row below. Gate B live: 61 fresh launches, 0 harness/controller focus calls; window iconic in runs 02/03/04/41/42/43/51/52 (43 and 52 iconic in 59/59 samples) with ticks advancing and budget completed |
| Food survival | PROVEN | ENABLED | BOTH | P50-03; `20260923T191138Z/food` | LOCKED | Selective live evidence. SS-FIX-04 food work-priority guard (`eebaa44`, `ADR-V2_1-FOOD-THAW-01`) is mode-aware, fails open on unknown readback, and has a `foodcrit:` back-stop. Micro-runs `outcome_fixes/20260928_203234`: 3 food reflex rows per 15-min run (Gate B 127.9), at most 1 per pawn/work pair; manual-mode Hunting 3→1 `VERIFIED_EFFECT`. Thaw closed, re-locked |
| Temperature safety | PROVEN | ENABLED | BOTH | P50-03; selective heat effect | LOCKED | Safe + selective artifacts |
| Power recovery | PROVEN | ENABLED | BOTH | `20260923T190053Z/power` | LOCKED | Detect + recover + calm reset |
| Equip readback | PROVEN | ENABLED | BOTH | `P006_EQUIP_READBACK.json` | LOCKED | Inventory GET readback. SS-FIX-05 (`0032304`, `ADR-V2_1-EQUIP-THAW-01`): the hunting-equip unforbid only targets live rows with `is_forbidden is True`, never chunks or corpses, at most 3 per intent, and never forbids. `LP-01` PASS (`outcome_fixes/20260928_203234`). Micro-runs: 0 qualifying targets, so the unforbid half was not exercised. Thaw closed, re-locked |
| Medical (basic) | PROVEN | ENABLED | BOTH | Gate/hive + unit C-5..C-8 | NORMAL | Deterministic medical controller |
| Combat (basic director) | PROVEN | ENABLED | BOTH | Gate 6 historical + unit | LOCKED | Do not edit without thaw |
| Combat (hostile positioning) | KNOWN_GAP | ENABLED | NONE | — | LOCKED | E-4; impact=no engagement distance; accepted while LOCKED |
| Grand Strategist | PROVEN | DISABLED | BOTH | GRAND-INSTALL-CONFIRM-01 `20260924T163058Z` (historical ACTIVE PROVIDER install) | NORMAL | PRODUCT_STATUS historical. RUNTIME=DISABLED when `council_enabled=true` (Council replaces managers). Reachable only if `council_enabled=false` (legacy) |
| Commander | DEPLOYED_UNPROVEN | DISABLED | BOTH | QUAL-01 + GRAND-INSTALL-CONFIRM-01 Day-0 consume | NORMAL | Same condition as Grand: DISABLED under Council; legacy path iff `council_enabled=false` |
| Needle 16L | DEPLOYED_UNPROVEN | ENABLED | BOTH | QUAL-01 + Series-4 Council→Needle; GRAND-INSTALL-CONFIRM-01 rebrief | NORMAL | Consumes Council directive when Council on; strategic quality not PROVEN |
| Guardian Council | PROVEN | ENABLED | BOTH | FINAL-INTEGRATION-01 + Series-4 overnight | NORMAL | Effective strategy system when `council_enabled` / `PERSISTENT_COUNCIL_ENABLED=true` |
| Hierarchy integration | PROVEN | ENABLED | BOTH | GRAND-STAMP-CLOSE-01; Council path Series-4 | LOCKED | REAL_GRAND_INSTALL historical PROVEN; live hierarchy now Council→Needle. Phase 2 thaws (`ADR-V2_1-HIERARCHY-THAW-01`, `-02`) closed, re-locked 2026-09-28; commitments-act thaw `-03` closed, re-locked 2026-09-29 |
| Typed commitments (Phase 2) | KNOWN_GAP | DISABLED | BOTH | `v2_phase2/20260928_215715`; fix `v2_phase2_fix/20260928_231206` (live §7 FAIL on C7 route clause only) | LOCKED | `COMMITMENTS_ENABLED=false` default. Gap-only `ObjectiveCandidate` generator + fixed predicate registry (7 implemented, 6 blocked on missing readback), Council `CommitmentProposal` output (required when candidates exist; reasoning cap 2048; truncation → prior directive, no retry), idempotent materializer, audited `commitments` / `commitment_events` ledger, predicate monitor, bounded Needle lines. No intents, no RIMAPI. Fix live run: 9 commitments over 4/4 eligible calls, 0 truncated, 8 EXPIRED with evidence, 1 ACTIVE, 0 DONE (CER 0 — no execution owner), 0 silent drops. BLOCKED path offline only. Commitments act (`v2_commitments_act/20260929_105845`, `COMMITMENT_ACTIONS_ENABLED=false` default): actionability paths, Needle targets + validated `commitment_intent_links`, `NEEDLE_NO_ACTION` / `ACTION_PATH_INEFFECTIVE`; live (throughput-starved) 1 commitment, 0 linked, 0 DONE |
| MonitoringScheduler (Phase 2) | DEPLOYED_UNPROVEN | DISABLED | BOTH | `v2_phase2/20260928_215715`; fix `v2_phase2_fix/20260928_231206` | LOCKED | `MONITORING_ENABLED=false` default. 10 fixed obligations over cached observer data (0 RIMAPI requests; static guard), driven from observer fast polls + SSE `heartbeat` ticks; `monitoring_evaluations` / `monitoring_surfacing` / `request_counters` ledger rows; signal lines surfaced to Council packet + Needle context. Fix live run: 3,452 evaluations, coverage 1.0, fresh-slot 0.64, critical stale 0.44 (heartbeat slots between full polls), surfaced 1.0, 0 failures. `3281e09`: carry-forward with data age, STALE only when age > max_staleness (unchanged), per-slot critical stale rate (prior run re-scored 0.40; commitments-act run 0.0 under a slow game) |
| Council typed domains + pull detail (Phase 5) | DEPLOYED_UNPROVEN | DISABLED | OFFLINE | `artifacts/phase5_council/` (pilot 20 paid calls on frozen packets) | LOCKED | `COUNCIL_TYPED_DOMAINS_ENABLED=false` / `COUNCIL_PULL_DETAIL_ENABLED=false` default (ADR-V2_1-HIERARCHY-THAW-07). Typed 8-section reply, no prose, item-level deny-by-default reason codes, unchanged Phase 2 compiler / ledger; pull mode pushes the Phase 4 `StrategicDigest` and allows ≤2 read-only domain views, ≤2 provider calls. Flag-OFF bytes pinned. Ablation harness + protocol ready; full ablation needs a separate GO. Live smoke NOT_EXERCISED_MACHINE_STARVED (46 ticks/s pre-run, 2 attempts) |
| StrategicDigest + SceneGraph context (Phase 4) | DEPLOYED_UNPROVEN | DISABLED | OFFLINE | `artifacts/v2_phase4/20260930_000410/` (225-case corpus, measurement, ablation) | LOCKED | `STRATEGIC_DIGEST_ENABLED=false` / `SCENE_GRAPH_ENABLED=false` default (ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01). Read-only context for Council (optional packet fields) and Needle (optional sections); budget 2560 B; critical recall 236/236; SceneGraph NEAR + bed IN_ROOM built, 6 relation kinds BLOCKED_NEEDS_LIVE_PROBE. Flag-OFF bytes pinned. Live smoke NOT_EXERCISED_MACHINE_STARVED (46 ticks/s pre-run, 2 attempts) |
| Progress / stall detector | DEPLOYED_UNPROVEN | ENABLED | BOTH | `overnight_50d_debug_campaign_01/20260927_155205` (live FAIL); `stall_detector_bound_close_01/20260926_140616` (offline); Phase 1B `d8c7bd4` / `5eb1ed3` (offline) | NORMAL | T0+60/180 wired; shared global T0 deadline repaired in `lifecycle.py` (`52177ce`). Latest live: candidate 66.1s > 63s bound → `DETECTOR_CONTRACT=FAIL`; recovery `NOT_PROVEN`. Phase 1B: candidate from 1s memory-only timer + observer tick listener (RP2-002), `CANDIDATE_BOUND_VIOLATED` / `TOTAL_DEADLINE_BOUND_VIOLATED` separate; 70s strong-recovery reserve soft cycles cannot consume (RP2-003); paused + blocking window → `BLOCKING_DIALOG` hold (no restart). Gate B live: candidate 60.1/60.2/61.0/60.4s after last progress (4/4 ≤63s, `CANDIDATE_BOUND_VIOLATED=false`); strong recovery NOT_EXERCISED; hold-path terminal slipped past T0+180 in 3/4 (+0.21/+2.08/+2.64s) |
| Intelligence runtime | PROVEN | ENABLED | BOTH | P50-01 mutations=0 | NORMAL | GameLoop hooks |
| KnowledgeService (lexical KB) | PROVEN | ENABLED | OFFLINE | validate_kb 190/958 | NORMAL | kb_mode=SHADOW default (retrieve+record) |
| Lexical RAG shadow | DEPLOYED_UNPROVEN | ENABLED | BOTH | shadow retrieve+record; RAG tests | NORMAL | Wired; no ACTIVE inject; no removal decision |
| Grand RAG | DEPLOYED_UNPROVEN | ENABLED | BOTH | rag_grand=SHADOW | NORMAL | Layer shadow path |
| Commander RAG | DEPLOYED_UNPROVEN | ENABLED | BOTH | rag_commander=SHADOW | NORMAL | Layer shadow path |
| Needle RAG | NOT_PRODUCT | DISABLED | OFFLINE | rag_needle=OFF | NORMAL | Not product inject path |
| Semantic / vector RAG | NOT_PRODUCT | DISABLED | OFFLINE | rag_vector_enabled=False | LOCKED | ARCHIVE_CANDIDATE; stay off |
| Dashboard backend / HTTP / WS | PROVEN | ENABLED | BOTH | P50-04; WEBUI-AVAILABILITY-01 `20260924T160334Z` | NORMAL | SQLite projection truth; start via `python -m rimplayer dashboard` |
| Dashboard browser MCP truth | KNOWN_GAP | N/A | LIVE | LIVE_BROWSER_REPORT (no MCP) | NORMAL | Impact=no IDE MCP; workaround=HTTP/WS accepted |
| Blocking Dialog Manager | KNOWN_GAP | ENABLED | OFFLINE | `07_dialogs` reused | LOCKED | Impact=unknown pause stall; workaround=fail-closed offline. Phase 1B added read-only `BLOCKING_DIALOG` stall classification only; no dismissal/automation change. Gate B: 4/60 trials terminalized on an unhandled `Dialog_NodeTreeWithFactionInfo` (empty title/body via RIMAPI). Phase 1C: RIMAPI 1.10.0 exposes only `window_type` + `force_pause`; dialog title/body/options and option choice `MISSING` (interface gap; needs dialogs thaw ADR + separate GO) |
| Alerts (pipeline + home rail) | PROVEN | ENABLED | OFFLINE | ERROR_LOG §19; SeverityRail | NORMAL | Optional /alerts page separate gap |
| Meal bill capability | KNOWN_GAP | ENABLED | NONE | archived C-10 | NORMAL | Impact=Needle meal tools hidden; controller path (flag `food_thaw_02_enabled`, default OFF) live PASS on `v21_base_worktable` 2026-09-29; un-hide needs its own GO |
| Research selection safety | KNOWN_GAP | ENABLED | NONE | archived R-3 | NORMAL | Impact=free-form DefName; deferred validate |
| Observer SSE | DEPLOYED_UNPROVEN | ENABLED | OFFLINE | wired; often off in smokes; route live-probed Phase 1C `rimapi_build_contract/20260928_161738` | NORMAL | Unbounded reconnect (R-2). Phase 1C (harness client, not the Observer): `GET /api/v1/events` 200 `text/event-stream` for 300s; live types `connected`/`gameState`/`heartbeat`/`colonist_ate`/`message_received`; `letter_received` not yet observed |
| Pre50 qualifier | NOT_PRODUCT | N/A | BOTH | PRE50_READINESS_REPORT | NORMAL | Validation/readiness only |
| Gate 9B | NOT_PRODUCT | N/A | LIVE | Series-4 overnight `20260925_224826` | NORMAL | `GATE9B_ENGINEERING_BLOCKED`; not a product survival claim; separate operator decision |
| Soak runner | NOT_PRODUCT | N/A | NONE | SOAK50_PROPOSAL | NORMAL | Awaiting GO; PRE50_READY≠Gate9B GO |
| Benchmarks / smokes / strategy_eval | NOT_PRODUCT | N/A | OFFLINE | ACTIVE_VALIDATION | NORMAL | Not product runtime |
| Latency tooling | NOT_PRODUCT | N/A | NONE | Needle hist.; OpenRouter incomplete | NORMAL | Optional benches |
| Capability discovery | NOT_PRODUCT | N/A | BOTH | `capabilities` CLI; Phase 1C `rimapi_build_contract/20260928_161738` | NORMAL | Support/diagnostic. Pinned contract: `NORMALIZED_ENDPOINTS.json` (191 routes classified) + `CAPABILITY_MATRIX.json` (40 rows) |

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
| OPENROUTER_LIVE_TRANSCRIPT_CAPTURE | PROVEN | N/A | LIVE | `OPENROUTER-TRANSCRIPT-LIVE-CLOSE-01` `20260926_192932`: `FULL_PRODUCT_TRANSCRIPT=PASS` (1 real call; transport + parsed transcript PASS; secret scan clean). Minimize/detector stamps still `LIVE_CAPTURE=NOT_YET` (historical) |

## 5. CURRENT BLOCKERS

One blocker table only. Campaign soak has **no** engineering blocker for `PRE50_READY`; remaining soak gate is operator GO. Hierarchy stamp install blocker is **closed** (moved to §7 resolved register). Gate 9B product progress is **engineering-blocked** (stalls + detector candidate contract + recovery budget). Phase 1B deployed offline fixes for the stall / detector / budget rows; Gate B (2026-09-28) live-closed the detector candidate row (moved to §7) and left the recovery-budget and stall rows open (strong recovery not exercised; dialog terminals). Project is `PAUSED_BY_OPERATOR`: no row below is authorized for engineering until the matching V2.1 phase GO.

**Canonical hierarchy blocker:** none — `REAL_GRAND_INSTALL=PROVEN` (GRAND-STAMP-CLOSE-01). Live strategy path is Council.

| ID | STATUS | COMPONENT | IMPACT | USER_ACTION | ENGINEERING_ACTION | WORKAROUND | EVIDENCE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B-STALL-180-OVERRUN | DEPLOYED_UNPROVEN | lifecycle recovery budget (RP2-003) | Nested-timeout defect repaired (global T0 deadline fires). Soft-cycle starvation fix deployed offline in Phase 1B (`5eb1ed3`): 70s strong-recovery reserve + 2s terminalization reserve inside T0+180, escalate to strong when a 26s soft cycle no longer fits; hold incidents never escalate. Reserve sized from 2 live incidents (`INFERENCE_TO_TEST`). 180s ceiling **not PROVEN**. Gate B: strong restart/load NOT_EXERCISED in 60 trials (only dialog holds, `restart_attempted=false`); hold-path terminal finished +0.21/+2.08/+2.64s after T0+180 in runs 23/35/36 (soft `QUEUE_VERSION_PROBE` cycles ran to 3.4s remaining; 2s terminalization reserve not honored on hold path) | Operator review of Gate B hold-path slip; GO for any controlled no-progress qualification | Controlled no-progress → strong restart/load verifies tick advance inside T0+180 (not in Gate B design); hold-path terminalization reserve (no patch without GO) | None — clean engineering terminal within ~3s of deadline | `lifecycle.py` `_await_deadline_stage` (`52177ce`) + reserve (`5eb1ed3`); `tests/unit/test_recovery_reserve.py`; live pre-fix `overnight_50d_debug_campaign_01/20260927_155205` (terminal at `START_WAIT_PLAYABLE`, 173.0s production T0); `artifacts/v2_control_plane_close/20260927_220123/ASSESSMENT_1B-7_RP2-003.txt` |
| B-GATE9B-STALL | DEPLOYED_UNPROVEN | simulation stall / recovery | 7/12 Series-4 ENGINEERING_SIMULATION_STALLED. Phase 1A: `pauseOnLoad` pause reproduced; MajorThreat autopause INCONCLUSIVE; native force-pause naming dialog not cleared by `set_speed`. Phase 1B mitigations deployed offline: isolated Prefs pinned Never/False/True, `PauseCoordinator` owner, `BLOCKING_DIALOG` hold (no restart), paused action gating, structured terminal. Gate B (15-min micro-runs): 0/60 qualifying stalls (CP95 [0, 5.96%]) but 4/60 dialog terminals; recovery `NOT_PROVEN` (not exercised); multi-day horizon untested | Next-phase GO (see `B-NEXT-PHASE-GO`) | Dialog terminals via `B-DIALOG-TERMINAL`; recovery via `B-STALL-180-OVERRUN` | None | Overnight `20260925_224826`; natural incident `overnight_50d_debug_campaign_01/20260927_155205`; Phase 0.5 `v2_measure_first/20260927_204327`; Phase 1A `v2_pause_prefs_qual/20260927_210137`; Phase 1B `v2_control_plane_close/20260927_220123/CLOSEOUT.json`; Gate B `gate_b_reliability/20260927_234603/GATE_B_CLOSEOUT.json` |
| B-DIALOG-TERMINAL | BLOCKED_ENGINEERING | blocking dialog (dialogs `LOCKED`) | Gate B: 4/60 trials (6.7%, CP95 [1.8%, 16.2%]) ended `UNHANDLED_DIALOG` within 15 min on `Dialog_NodeTreeWithFactionInfo` (runs 14/23/35/36, ticks 411999/432999/573999/406999; RIMAPI title/body empty). Predeclared non-qualifying for the Gate B claim, but at this rate a multi-day run almost surely terminalizes. RP2-019 kill condition ("BLOCKING_DIALOG yields more terminals than restart path") cannot be judged without a restart-path counterfactual. Phase 1C: RIMAPI 1.10.0 can detect the dialog (`window_type` + `force_pause`) but cannot read title/body/options or choose an option (`MISSING`; no route among 191). 1C follow-up (2026-09-28): scoped thaw ADR-V2_1-DIALOGS-THAW-01 + allowlisted `close_faction_info_dialog` (`705eced`; sources `lifecycle`/`dialog_qualification`; not wired). Live close test **INCONCLUSIVE**: A (Autosave-2, tick 353k→712k) and C (Autosave-3 copy, 413k→657k) `NOT_REPRODUCED`; B (Autosave-3, dialog at tick 511801 = "Man in black" letter, options Close / Jump to location) `OPERATOR_INTERVENTION_OBSERVED` / `CONTROL_VALID=false` — operator closed it by hand, executor sent 0 POSTs; not evidence for or against `/ui/window/close`. Reproduction rare (1/3 saves; B dialog origin — letter auto-open vs operator click — unknown) | Operator: GO a hands-off close re-trial (nobody touches RimWorld while it runs), or keep hold/closeout (Phase 2 path), or companion read route (interface-gap path). Production wiring needs its own GO **after** a control-valid `VERIFIED_EFFECT` | On re-trial GO: same harness (`artifacts/dialog_thaw_probe/20260928_164121/scripts/dialog_probe.py`, desk-state sampling marks control validity), bounded budget, ≤2 close POSTs per save | None — clean `UNHANDLED_DIALOG` terminal | `gate_b_reliability/20260927_234603/run_{14,23,35,36}/RUN_CLOSEOUT.json` + `stall_incidents/`; `rimapi_build_contract/20260928_161738/INTERFACE_GAP_REPORT.json`; `dialog_thaw_probe/20260928_164121/DIALOG_CLOSE_RESULT.json` |
| B-NEXT-PHASE-GO | USER_ACTION_REQUIRED | V2.1 next phase after Phase 3A | **2026-09-28: Phase 2 PARTIAL and Phase 3A PASS (docs). Current decision: GO Phase 3B for `ADR-V2_1-STEWARD-UNFORBID-01` only, or Phase 2 follow-up, fire-domain ADR, or Phase 4 (`docs/adr/PHASE_3A_SUMMARY.md` §5).** Earlier context: Phase 1C, 1C follow-up and outcome fixes complete; no later phase authorized. Capability rows now (`outcome_fixes/20260928_203234/CAPABILITY_MATRIX_ADDENDUM.json` supersedes the dialog-probe rows for these): research VERIFIED_LIVE; unforbid VERIFIED_LIVE (LP-01); ranked work priority VERIFIED_LIVE on the manual-priorities save only (inert by game semantics in simple mode); work toggle and draft stay ROUTE_PRESENT_UNVERIFIED; bill update/suspend/remove fail loudly (LP-03); `draft_state_readback` MISSING; close_faction_info_dialog ROUTE_PRESENT_UNVERIFIED | Explicit operator decision: (a) SS-FIX-06/09 bill + DTO wire names; (b) fire-domain thaw ADR for a Firefighter reflex back-stop; (c) hands-off dialog close re-trial, then separate production-wiring GO; (d) **Phase 2** on current contract with dialogs on hold/closeout; (e) interface-gap companion read route | On GO: execute only the chosen item; do not wire dialog close into lifecycle/BLOCKING_DIALOG without GO | None — wait | `artifacts/outcome_fixes/20260928_203234/CLOSEOUT.json` (`operator_go_required=true`); `artifacts/dialog_thaw_probe/20260928_164121/CLOSEOUT.json`; `artifacts/rimapi_build_contract/20260928_161738/CLOSEOUT.json` |
| B-SILENT-SUCCESS | KNOWN_GAP | executor verifier / work-priority policy (emitters in food, temperature, fire, hierarchy `LOCKED`) | **2026-09-28 outcome fixes (`outcome_fixes/20260928_203234`, PASS): SS-FIX-01..05 implemented** (`15f2040` `1513765` `42b117b` `e413e42` `eebaa44` `0032304`). 15-min micro-runs vs Gate B per run: work-priority writes sent 2 (simple) / 9 (manual) vs 33.6, skipped 226 / 223 vs 243.0, `NO_EFFECT` 0, `VERIFIED_EFFECT` 0 / 7 vs 0; all rows `VERIFIED_EFFECT` 2 / 9 vs 0.0; food re-emit loop gone (3 rows, at most 1 per pair, vs 127.9 and 134 max). Residual: (1) Firefighter reflex (fire domain, LOCKED, pre-existing) re-emits every observation. It produced 214 / 218 rows vs Gate B 134.9, all skipped locally as `UNCHANGED`, with 1 sent per run vs 11.1, so no delivered no-effect loop; a back-stop needs its own ADR. (2) The first fresh-readback write before any strategic snapshot is labelled `SUBMITTED_UNVERIFIED`. (3) Work toggle not live-verified. (4) Bill shapes: fixed offline 2026-09-29, live success unproven; see `B-REQ-SHAPE-LATENT`. Before the fixes: read-only investigation `silent_success_investigation/20260928_175443`: ranked work priority is inert on this save (`PlaySettings.useWorkPriorities=false`; `GetPriority` returns 3 for any stored value >0; pawn 670 stores 1/2/4, reads 3). Gate B: `set_work_priority` = 16,596/30,149 intents; **1,918/1,923 delivered writes inert, 0 effective**; with 156 repeated `set_research` posts, **2,074/3,072 delivered gameplay mutations (67.5%) changed nothing**, all logged SUCCESS/`SUBMITTED_UNVERIFIED` (1 `VERIFIED_EFFECT` in 30,149). Work toggle works (RIMAPI omits rows ≤0; the harness misread absence). Forbid probe target (chunk) has no `CompForbiddable`; production unforbid effective (420/430 first submissions on forbidden items). Draft effective by replay, unverifiable. Food reflex guard (`== 1`) never fires, so it re-emits forever. 62 Needle intents carried invented work names (now rejected by SS-FIX-03) | Operator: decide whether the Firefighter back-stop (fire-domain ADR) is worth a GO | Remaining `PROPOSED_FIXES.json` items (SS-FIX-06..10) only under their own GO | None; residual rows are skipped locally | `artifacts/outcome_fixes/20260928_203234/{CLOSEOUT.json,LIVE_CHECKS.json,micro/MICRO_METRICS.json}`; `artifacts/silent_success_investigation/20260928_175443/{SILENT_SUCCESS_REPORT.md,MUTATION_ROOT_CAUSES.json,PROPOSED_FIXES.json}` |
| B-WORK-PRIORITY-MODE | KNOWN_GAP | RIMAPI interface (work priorities) | No RIMAPI 1.10.0 route reads or writes `PlaySettings.useWorkPriorities` (VERIFIED_BINARY); the stored rank is unobservable (readback reports effective `GetPriority`); incapable work types absent from readback, so reflexes hit `GAME_REJECTED` (Cooking 36, Growing 10). 2026-09-28: manual-priorities base save `v21_base_manualprio.rws` created (sha `6e487aef…`, record `artifacts/manualprio_prep/20260928_202324/`, local). Ranked writes are effective there: 7 `VERIFIED_EFFECT` in the manual micro-run. `gateb_frozen_base` stays simple. Mode-aware logic is deployed: SS-FIX-01 executor precheck and SS-FIX-04 food guard infer the mode from readback (`work_policy.infer_work_priority_mode`). The flag itself stays unreadable through RIMAPI. Incapable work types still reach the game once per pair as `GAME_REJECTED` (25414 Growing, both runs; never re-emitted) | None | LP-02 (incapable-work readback) under its own GO; companion read route only via interface-gap work | Mode inferred from readback: no row reading 1/2/4 means simple-equivalent | `outcome_fixes/20260928_203234/micro/`; `silent_success_investigation/20260928_175443/EVIDENCE/{il_game_pawn_worksettings.txt,il_game_scribe_defaults.txt,SAVE_SETTINGS_SCAN.json}` |
| B-REQ-SHAPE-LATENT | KNOWN_GAP | mutation DTOs vs RIMAPI 1.10.0 | RIMAPI `MissingMemberHandling=Ignore` drops misnamed fields silently. `stockpile_update` sends `allowed_item_*` (RIMAPI wants `add_item_*`/`remove_item_*`; filter is a silent no-op); `growing_zone_create` `name` dropped (verifier accepts any growing zone, so false ALREADY_SATISFIED is possible); bill update/suspend/remove send `load_id` (RIMAPI reads `building_id`+`bill_id` from the query). **LP-03 (2026-09-28, `outcome_fixes/20260928_203234/LIVE_CHECKS.json`) confirmed live: all three return `GAME_REJECTED` "Required parameter 'building_id' was not found or is empty"**. The success path was not tested (0 work tables on the save). 0 Gate B uses. **2026-09-29 offline fix (`bill_dto_fix/20260929_141421`): bill routes now allowlist query `building_id`+`bill_id` (`BillTargetQuery`), bodies trimmed to RIMAPI fields, `repeat_mode` restricted to the 3 core defNames; `stockpile_update` filter fields removed (fail locally).** Remaining: `growing_zone_create` name/verifier (fixed behind `food_thaw_02_enabled`, default OFF, `ADR-V2_1-FOOD-THAW-02`; LP-01 PASS live); bill writes stay `SUBMITTED_UNVERIFIED` (no bill readback; GET bills never exercised live) | Food thaw ADR for `growing_zone_create` | LP-03b on a save with a work table: bill add → update → suspend → remove, each read back and restored | Bill writes labelled `SUBMITTED_UNVERIFIED`; routes unused in Gate B | `silent_success_investigation/20260928_175443/EVIDENCE/DTO_SHAPE_SCAN.json`; `il_rimapi_misc_extracts.txt`; `bill_dto_fix/20260929_141421/{CLOSEOUT.json,EVIDENCE/}` |
| B-OPENROUTER-T2 | DEPLOYED_UNPROVEN | OpenRouter sample / OPENROUTER-CLOSE-01 | Formal fixture strategic-quality sample still optional/unrun | Optional: approve ≤$5 CLOSE-01 fixture budget | Optional CLOSE-01 fixtures on production clients | Live QUAL/CONFIRM provider calls already used real models | `artifacts/openrouter/current_model_validation.json` (stale blank-key claim); live confirm artifact supersedes key blocker |
| B-SOAK-GO | USER_ACTION_REQUIRED | soak50 | Cannot start 50-day colony | Explicit soak GO after review | On GO: fingerprint + ModsConfig revalidate → immutable `soak50_lock` → dashboard → ONE run | None — wait | `artifacts/soak50/READY_FOR_SOAK50.md`; PRE50_READY=true |
| B-PHASE5-LIVE | USER_ACTION_REQUIRED | RIMAPI live re-verify | Optional Phase 5 live short still blocked | Start RIMAPI + isolated save; re-run diagnose / intelligence-runtime | None until reachable | Rely on prior P50-01 LIVE_PASS | `artifacts/diagnostic/20260924T055715Z/`; ACTIVE_CORE_01_REPORT |
| B-BROWSER-MCP | KNOWN_GAP | dashboard browser | IDE browser MCP not used for P50-04 | Optional: re-run with browser MCP | None required | Accept HTTP/WS LIVE evidence | `artifacts/pre50/dashboard/LIVE_BROWSER_REPORT.md` |
| B-DIALOG-LIVE | KNOWN_GAP | blocking_dialog | No fresh live dialog PASS. Gate B saw 4 live dialogs classified/held, none handled (see `B-DIALOG-TERMINAL`) | Schedule live microcheck when desired | Keep offline fail-closed; no product claim upgrade until LIVE | Reused frozen `07_dialogs` | `artifacts/qualification/20260923T162001Z/07_dialogs` |
| B-COMBAT-POS | KNOWN_GAP | combat | No hostile distance/positioning | None while LOCKED | After thaw: implement/qualify positioning | Basic combat only | archived ERROR_LOG E-4 |
| B-C10 | KNOWN_GAP | production / bills | Meal bill_add building target gap. **2026-09-29 `ADR-V2_1-FOOD-THAW-02` (flag OFF by default):** router attaches a controller-selected `building_id` from `/map/work-tables` (never the model), recipe allowlisted to `CookMealSimple`; LP-03a/b + controller path PASS live (`378320f`). **2026-09-29 `ADR-V2_1-HIERARCHY-THAW-05`:** `increase_meal_production` offered to Needle behind `needle_meal_bill_enabled` (default OFF); live Needle choice `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE` (not retrieved in `MOOD`/`RESEARCH`) | — | Live Needle choice of the tool reaching `VERIFIED_EFFECT` (retrieval trigger landed offline, ADR §3.10 / §9.2), then GO for default ON | Flag OFF keeps the tool hidden | archived ERROR_LOG C-10; `artifacts/food_thaw_02/20260929_150226/CLOSEOUT.json`; `artifacts/needle_meal_unhide/20260929_180708/CLOSEOUT.json` |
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
| B-HIERARCHY-STAMP | Grand `same_material` / install | Was UNPROVEN Day-0 map_id stamp mismatch → applied dossier.map_id + same_stamp uses dossier map; GRAND-INSTALL-CONFIRM-01 PASS (moved from §5 blocker table 2026-09-27; outcome unchanged) | `artifacts/grand_stamp_repair_01/20260924T162342Z`; `artifacts/grand_install_confirm_01/20260924T163058Z` |
| T0-NESTED-TIMEOUT | lifecycle | Recovery stages bound to one shared global T0 deadline; terminal `GLOBAL_RECOVERY_DEADLINE_EXCEEDED` (code at `52177ce`). Residual recovery-budget starvation stays open as B-STALL-180-OVERRUN / RP2-003 | `src/rimplayer/lifecycle.py`; live terminal `artifacts/overnight_50d_debug_campaign_01/20260927_155205/CAMPAIGN_CLOSEOUT.json` |
| REG-SIM-STALLED | regressions / classify | `ENGINEERING_SIMULATION_STALLED` gained `simulation_stalled` regression scenario + classify signal (Phase 1B `bb3e8f5`); 3 of 4 pre-existing pytest failures pass with tests unmodified | `tests/unit/test_regressions.py`; `tests/unit/test_engineering_terminal.py` |
| B-DETECTOR-CANDIDATE | progress detector (RP2-002) | Was 66.1s candidate (pre-fix `DETECTOR_CONTRACT=FAIL`) → Phase 1B `d8c7bd4` due-time candidate; Gate B live 4/4 natural incidents at 60.1–61.0s after last progress, over-due 116–1019ms vs 3000ms tolerance, `CANDIDATE_BOUND_VIOLATED=false` (natural `BLOCKING_DIALOG` incidents, not a controlled injection; moved from §5 2026-09-28) | `artifacts/gate_b_reliability/20260927_234603/run_{14,23,35,36}/stall_incidents/*/INCIDENT.json` |
| B-GATE-B-GO | V2.1 Gate B | Operator GO given; frozen batch completed 2026-09-28, RESULT=PASS on the predeclared zero-failure rule (moved from §5 2026-09-28) | `artifacts/gate_b_reliability/20260927_234603/GATE_B_CLOSEOUT.json` |
| B-PHASE1C-GO | V2.1 Phase 1C (RP2-018) | Operator GO given; RIMAPI 1.10.0 build pinned (= Gate B freeze), live catalog identical to Gate B dump, capability matrix + interface-gap decision recorded, RESULT=PASS (moved from §5 2026-09-28) | `artifacts/rimapi_build_contract/20260928_161738/CLOSEOUT.json` |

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

Current baseline after V2.1 Phase 1B (source: `artifacts/v2_control_plane_close/20260927_220123/CLOSEOUT.json`):

| Check | Current (`main` @ 5eb1ed3) |
| --- | --- |
| ruff | FAIL — 30 pre-existing (unchanged; touched files clean) |
| mypy `src/rimplayer` | FAIL — 11 pre-existing (unchanged; touched modules clean) |
| pytest | 1 failed / 1354 passed / 2 skipped — only pre-existing `test_qualification_harness::test_faults_offline_suite_passes` (`commander_timeout` fault; hierarchy `LOCKED`, out of Phase 1B scope) |
| New Phase 1B test files | `test_isolated_prefs_policy`, `test_pause_coordinator`, `test_blocking_dialog_stall`, `test_engineering_terminal`, `test_paused_action_gating`, `test_mutation_outcome`, `test_window_focus_policy`, `test_detector_candidate_timing`, `test_recovery_reserve` |
| Live evidence for Phase 1B | Gate B `artifacts/gate_b_reliability/20260927_234603/` (60 trials, frozen `bea0a06`; no tests run during the frozen batch, no code changed) |

Pre-Phase-1B baseline on `main` (source: `docs/refactor/REFACTOR_CLOSEOUT.json`, identical before/after efficiency prune; 0 new failures):

| Check | Pre-Phase-1B (`main` @ 3898402) |
| --- | --- |
| ruff | FAIL — 30 pre-existing, all in `scripts/hierarchy_sim` (EXPERIMENTAL) |
| mypy `src/rimplayer` | FAIL — 11 pre-existing (`dashboard/projection.py` 9, `benchmark_runner.py` 1, `cli.py` 1) |
| pytest collect | 1260 (re-verified 2026-09-27) |
| pytest | 4 failed / 1254 passed / 2 skipped — pre-existing: `ENGINEERING_SIMULATION_STALLED` has no scenario in `rimplayer.regressions.SCENARIOS` (`test_qualification_harness::test_faults_offline_suite_passes`, `test_regression_smoke::test_regression_smoke_catalog_and_ai_outage`, `test_regressions::test_regression_catalog_matches_expected_classifications`, `test_regressions::test_every_engineering_failure_has_a_scenario`) |
| package build | PASS (wheel diff: `provenance.py` removed; `Provides-Extra planner` removed) |
| `scripts/check_project_state.py` | PASS after V2.1 Phase 0 (was FAIL on B-HIERARCHY-STAMP non-canonical `RESOLVED`; row moved to §7) |
| dashboard Vitest / build | not re-run by refactor (frontend untouched) |

Historical baseline:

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

Top-level (11, from `build_parser()`): `doctor`, `probe`, `observe`, `run`, `benchmark`, `report`, `dashboard`, `dashboard-check`, `qualify`, `diagnose`, `capabilities` (`discover` / `certify`). `smoke`, `planner-eval`, `latency`, `kb`, `rag` were removed from the product CLI in MINIMAL-CORE-02 (now under `tools/` / `research/`).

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
| food | Proven + locked after P50-03. **Re-locked 2026-09-28**: the scoped thaw `docs/adr/ADR-V2_1-FOOD-THAW-01.md` (SS-FIX-04 food reflex work-priority guard) is closed. It was implemented in `eebaa44` inside the ADR §4.5 file set. Re-evidence: offline tests plus one live micro-run per priority mode. Simple `gateb_frozen_base`: 3 food rows, at most 1 per pair, 0 repeats. Manual `v21_base_manualprio`: Hunting 3→1 `VERIFIED_EFFECT` reading 1. **2026-09-29:** scoped thaw `ADR-V2_1-FOOD-THAW-02` landed behind `food_thaw_02_enabled` (default OFF, §3.7 file set only); still LOCKED otherwise. | food + selective artifacts; ADR-V2_1-FOOD-THAW-01; `outcome_fixes/20260928_203234`; ADR-V2_1-FOOD-THAW-02 | Regression only with new live evidence; any further change needs a new thaw ADR |
| temperature | Proven + locked | temp artifacts | same |
| power | Proven + locked | power artifacts | same |
| actions_equip | Proven + locked. **Re-locked 2026-09-28**: the scoped thaw `docs/adr/ADR-V2_1-EQUIP-THAW-01.md` (SS-FIX-05, unforbid half of the hunting-equip path) is closed. It was implemented in `0032304`: targets are live rows with `is_forbidden is True`, never chunks or corpses, at most 3 per intent, and the path never forbids; the equip job is unchanged. Re-evidence: offline tests plus `LP-01` PASS (Leather_Pig unforbid + forbid, both `VERIFIED_EFFECT`, restored). | P006 equip readback; ADR-V2_1-EQUIP-THAW-01; `outcome_fixes/20260928_203234/LIVE_CHECKS.json` | same; any further change needs a new thaw ADR |
| dialogs | Locked; live still gap. **Scoped thaw** `docs/adr/ADR-V2_1-DIALOGS-THAW-01.md` (2026-09-28): only `Dialog_NodeTreeWithFactionInfo`, only close via `POST /api/v1/ui/window/close` (semantic `close_faction_info_dialog`, sources `lifecycle` / `dialog_qualification`, not exposed to Needle/cloud); authorizes probe + allowlist entry only, production wiring needs separate GO; generic `close_window` can no longer reach that dialog | qualify `07_dialogs`; ADR-V2_1-DIALOGS-THAW-01 | thaw + fresh live PASS to upgrade claim; everything outside the ADR scope stays LOCKED |
| hierarchy | Locked; deployed unproven. **2026-09-29:** scoped thaw `ADR-V2_1-HIERARCHY-THAW-05` (Needle meal-bill tool behind `needle_meal_bill_enabled`, default OFF) closed inside its §3.9 file set; re-locked. **2026-09-29:** scoped thaw `ADR-V2_1-HIERARCHY-THAW-07` (Phase 5A–5C typed, domain-sectioned, pull-based Council output behind `council_typed_domains_enabled` / `council_pull_detail_enabled`, default OFF) closed inside its §4 file set; re-locked. **2026-09-29:** scoped thaw `ADR-V2_1-HIERARCHY-THAW-06` (commitment-slot expansion skips pawns that cannot do the work type; `NO_CAPABLE_PAWN` reject + `BLOCKED`, behind `needle_commitment_schema_enabled`, default OFF) closed inside its §3 file set (`6b788dc`); re-locked; live rerun NOT_EXERCISED (machine starved) | hierarchy smoke artifact; ADR-V2_1-HIERARCHY-THAW-05; ADR-V2_1-HIERARCHY-THAW-06; ADR-V2_1-HIERARCHY-THAW-07 | thaw + stronger multi-day evidence |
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
- Root cause of Series-4 / diag `paused_unknown` (speed=0, `pause_owner=None`) — map vs dialog still unresolved; early diag screenshot minimized. Latest incident `stall_243471_97b75a2736` hypothesis (not decisive): RimWorld native auto-pause (`automaticPauseMode=MajorThreat`) on a new threat; to be tested in Phase 1A.
- Whether original stall `runInBackground` was true — minimize probe left RiB `UNKNOWN`.
- Cause of the unattributed window minimize in `20260927_155205` (no agent window calls).
- Whether strong recovery can complete inside T0+180 after soft cycles (deadline now fires in code; recovery-budget starvation RP2-003 `INFERENCE_TO_TEST`; Phase 1B reserve deployed offline, Gate B must measure).
- Whether pinned isolated Prefs (`automaticPauseMode=Never`) survive RimWorld runtime and remove natural `paused_unknown`; whether the RIMAPI queue drains with RimWorld unfocused across relaunch (Phase 1B stopped foregrounding under RiB=True).
- RIMAPI 1.10.0 interface gaps (pinned in Phase 1C `rimapi_build_contract/20260928_161738/CAPABILITY_MATRIX.json`): no game speed field (inferable from tick rate), no pause-cause field, no letters GET (SSE `letter_received` present in DLL, not yet observed live), no native dialog title/body/options or option-choose route, no manual-priorities-mode field, no per-mutation effect echo. Open unknowns U1–U9 in `UNKNOWN_CAPABILITIES.json` (e.g. `/ui/window/close` effect on NodeTree dialogs, `POST /camera/screenshot` side effects, why isolated `development_mode=true`).
- Gate B (2026-09-28) answered: pinned Prefs survive launch/play; RIMAPI drains while minimized with no foregrounding. Still unknown: whether strong recovery completes inside T0+180 (not exercised); cause of 5 transient unowned pauses at ticks ≡53079 mod 60000; why run 49 reported `living_colonists=0` on a Playing map for 301s (Phase 1C: not reproduced; `/game/state`, `/colonists`, creatures summary and SSE `gameState` all agreed on the same save); source of window iconic/foreground states (harness and controller issued 0 window calls); why runs 04/05 advanced only 108k/35k ticks vs ~327k median (game advancing, not a stall).
- Whether `Dialog_NodeTreeWithFactionInfo` terminals (4/60 in Gate B) are recoverable by the restart path (RP2-019 kill-condition counterfactual).
- Silent-success open inferences (`silent_success_investigation/20260928_175443`), each INFERENCE_TO_TEST:
  - no game-initiated undraft between draft posts;
  - 10 unforbid targets not forbidden at save time were forbidden when sent;
  - Cooking/Growing rejections come from RIMAPI's `WorkTypeIsDisabled` check;
  - bill routes fail loudly today;
  - which readback, if any, exposes incapable work types (LP-02);
  - with manual priorities on, the work-priority readback equals the stored rank (follows from the `GetPriority` IL, never observed live; the food thaw's manual-mode micro-run tests it);
  - unforbid on a forbiddable stack flips `is_forbidden` in the live readback (LP-01).
- Phase 3A open items (`docs/adr/PHASE_3A_SUMMARY.md`), each INFERENCE_TO_TEST: post-Day-0 forbidden-item accumulation rate; contested `(pawn, work)` write frequency in manual-priorities mode; whether Needle `set_research` repeats still reach RimWorld after SS-FIX-02. Fire domain `CHANGE_POLICY` is undefined: prose calls the Firefighter reflex LOCKED but §13 has no fire row (Phase 3A ADRs treat it as LOCKED until the operator decides).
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
| Natural incident 2026-09-27 | stamp `20260927_155205` · `stall_243471_97b75a2736` · `GLOBAL_RECOVERY_DEADLINE_EXCEEDED` at `START_WAIT_PLAYABLE` · exit 2 · wall ~462s · `DETECTOR_CONTRACT=FAIL` (66.1s candidate) · `AUTONOMOUS_RECOVERY=NOT_PROVEN` · `VISUAL_EVIDENCE=FAILED` · root cause **hypothesis** · does not explain Series-4 |
| OpenRouter physical transcript | `FULL_PRODUCT_TRANSCRIPT=PASS` on `openrouter_transcript_live_close_01/20260926_192932`; minimize/detector stamps were `LIVE_CAPTURE=NOT_YET` |
| T0+180 path | Nested-timeout defect (2026-09-26 record) repaired in code at `52177ce`: global deadline fires. Residual recovery-budget starvation `B-STALL-180-OVERRUN` / RP2-003; 180s ceiling **not PROVEN** |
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
| Natural stall 2026-09-27 | `…/overnight_50d_debug_campaign_01/20260927_155205/` | `DETECTOR_CONTRACT=FAIL` · recovery `NOT_PROVEN` · visual `FAILED` | LIVE | Global deadline terminalizes (173.0s production T0, slip 0ms); candidate 66.1s > 63s; soft cycles leave ~50s for strong | Pause root cause (hypothesis only); in-budget recovery; Series-4 explanation |
| T0+180 restart path | `lifecycle.py` code audit (`main`) | Stages bound to shared global deadline | CODE + one LIVE terminal | `_await_deadline_stage` bounds stop / cold_start / load / map-wait; `GLOBAL_RECOVERY_DEADLINE_EXCEEDED` fired live | Full-path ceiling PROVEN; successful strong recovery within budget |
| Detector unit tests | `test_progress_detector.py` | tautology at exclusion post-grace | OFFLINE | Tick reset / candidate@60 / deadline constant | Instant `should_diagnose` after grace (`False or True`) |
| Stall closeout lint | `OFFLINE_PROOF.json` | touched-module ruff/mypy/pytest | OFFLINE | Focused suites for stall modules | Full-repo ruff/mypy/pytest clean |
| V2.1 Phase 1B control-plane close | `artifacts/v2_control_plane_close/20260927_220123/CLOSEOUT.json` | 7/7 IMPLEMENTED; pytest 1F/1354P/2S; ruff 30 / mypy 11 unchanged | OFFLINE | Pause policy pin + lease, BLOCKING_DIALOG hold, structured terminal, paused gating, outcome labels, no-focus under RiB, due-time detector candidate, strong-recovery reserve — all by unit test with fake clocks/transports | Any live behavior; candidate ≤63s live; in-budget strong recovery; prefs honored by RimWorld |
| V2.1 Gate B reliability | `artifacts/gate_b_reliability/20260927_234603/GATE_B_CLOSEOUT.json` | PASS (narrow): 0/60 qualifying stalls, CP95 [0, 5.96%]; 56 budget / 4 dialog terminal / 1 start failure | LIVE | Prefs pin held; dialog hold + one closeout; candidate ≤63s (4/4 natural); paused gating (12 deferrals, 0 gated POSTs); minimized-window drain with 0 focus calls; `outcome_class` 100% populated; freeze + profile + bypass invariants | Strong recovery inside T0+180 (not exercised); hold-path terminal ≤T0+180 (3/4 slipped ≤2.64s); dialog handling (4/60 terminals); multi-day reliability; universal ≤5% claim |
| V2.1 Phase 1C RIMAPI build contract | `artifacts/rimapi_build_contract/20260928_161738/CLOSEOUT.json` | PASS: build = Gate B freeze; live catalog 191 routes, data sha identical to Gate B; 101 READ / 47 MUTATION / 40 DEV_ADMIN / 3 UNKNOWN; matrix 12 VERIFIED_LIVE / 19 ROUTE_PRESENT_UNVERIFIED / 2 READ_ONLY / 6 MISSING / 1 UNSAFE_DEV_ONLY | LIVE (read-only probes) | Pinned DLL identity; catalog stability across Gate B → 1C; read-route shapes; SSE route + 5 live event types; dialog content/choice absent from RIMAPI; only load/quit mutations, via ActionExecutor | Any unverified mutation effect; `letter_received` live; `/ui/window/close` on NodeTree dialogs; screenshot route behavior |
| Detector test tautology | `test_progress_detector.py` @ `5eb1ed3` | no `or True` / `or False` expression found | OFFLINE | Post-grace candidate timing pinned by exact due-time assertions in `test_detector_candidate_timing.py` | Live detector timing |
| OpenRouter transcript | `…/openrouter_transcript_live_close_01/20260926_192932/` | `FULL_PRODUCT_TRANSCRIPT=PASS` | LIVE | 1 real call: request at provider boundary + raw response pre-parse + parsed product result; secret scan clean | Transcript on minimize/detector stamps (`NOT_YET`); strategic quality |
| Council runtime | Series-4 + `loop.py` | ENABLED under Council | LIVE+CODE | Grand/Commander managers absent when `council_enabled` | Grand/Commander effective on Council runs |

## 17B. NEXT FULL PRODUCT RUN READINESS

| Field | Value |
| --- | --- |
| `NEXT_FULL_PRODUCT_RUN_TYPE` | **UNDECIDED** (repo does not name next product run; soak GO ≠ Gate 9B GO) |
| `READY_TO_START_NEXT_FULL_PRODUCT_RUN` | **NO** |

### Hard run-start blockers

| id | problem | evidence | exact close | code required | live evidence required |
| --- | --- | --- | --- | --- | --- |
| H-180-OVERRUN | Stage clipping repaired (global deadline fires); soft-cycle starvation (RP2-003) addressed offline by the Phase 1B strong-recovery reserve (`5eb1ed3`) | `lifecycle.py` @ `main`; `20260927_155205` terminal at `START_WAIT_PLAYABLE` (pre-fix); historical class A ~458s; Gate B `20260927_234603`: strong path not exercised, hold-path terminals at 178.4/180.2/182.1/182.6s | Live: strong restart/load inside T0+180 or clean terminal (still open after Gate B); retune reserve from Gate B stage distributions if needed | done offline; retune only if Gate B shows >70s strong path | **yes** — in-budget recovery or clean terminal |
| H-GATE9B-ENG | Series-4 verdict engineering-blocked; 7/12 stalled | overnight + stall stamps | Operator names run type + authorizes engineering track; stalls addressed | yes (after GO) | yes for Gate 9B-class run |
| H-RUN-TYPE | Next full product run type unset | this file | Operator sets soak vs Gate9B vs other | no | no |

### Product-proof blockers

| id | problem | evidence | exact close | code required | live evidence required |
| --- | --- | --- | --- | --- | --- |
| P-LIVE-STALL | Candidate timing live-proven in Gate B (4/4 natural dialog incidents ≤63s); controlled no-progress + recovery proof still `NOT_YET` | `gate_b_reliability/20260927_234603` incidents; pre-fix `20260927_155205/ANALYSIS/STALL_SCORES.json` | Controlled no-progress qualification with strong recovery (not part of Gate B design) | done offline (RP2-002, `d8c7bd4`) | **yes** (recovery only) |
| P-ATT0 | Att0 not autonomous recovery control | `HUMAN_INTERVENTION_OBSERVED` | Clean recovery control without popup ack | maybe | **yes** |
| P-ROOT-CAUSE | `pause_owner=None` / speed0 root unresolved; Phase 1A: `pauseOnLoad` pause reproduced, MajorThreat autopause INCONCLUSIVE, force-pause naming dialog observed | stall_216000; Series-4 cluster; `stall_243471_97b75a2736`; `v2_pause_prefs_qual/20260927_210137` | Phase 1B mitigation deployed (Prefs pin + `BLOCKING_DIALOG` hold + pause owner); Gate B measures residual `paused_unknown` | done offline (mitigation) | **yes** |
| P-OR-TRANSCRIPT | Closed for transcript capture: `FULL_PRODUCT_TRANSCRIPT=PASS` (minimize/detector stamps remain `NOT_YET`, historical) | `openrouter_transcript_live_close_01/20260926_192932` | — | no | done |

### Non-blocking known gaps

Dialog live microcheck; combat positioning; browser MCP; meal bills; research DefName; SSE reconnect; outcome taxonomy mislabel (Series-4 rows not rewritten); post-recovery play_speed=1 vs lock 3; detector test tautology (do not repair in this task).

## 17C. FULL PRODUCT RUN ENTRY CRITERIA

| Criterion | Status |
| --- | --- |
| Operator named `NEXT_FULL_PRODUCT_RUN_TYPE` | FAIL (`UNDECIDED`) |
| Explicit operator GO for that run type | FAIL |
| T0+180 end-to-end ceiling enforced through strong restart | UNPROVEN (deadline now terminalizes in code; no in-budget strong recovery; RP2-003) |
| No outstanding hard engineering block for chosen run | FAIL (`GATE9B_ENGINEERING_BLOCKED` / H-180 / `PAUSED_BY_OPERATOR`) |
| Isolated ModsConfig / BOT_DISPOSABLE_TEST session | PASS (invariant) |
| ActionExecutor sole mutator / deny-by-default | PASS (Series-4 + architecture) |
| Profile isolation | PASS |
| PRE50_READY (soak only) | PASS if soak chosen; NOT_REQUIRED for Gate 9B |
| OpenRouter key present | UNPROVEN for next run (prior live used key; no auto-start) |
| Live real-stall detector proof | Candidate PASS (Gate B 4/4 natural incidents ≤63s; pre-fix 2026-09-27 was 66.1s); controlled no-progress + recovery proof `NOT_YET` |
| Invented survival % gate | NOT_REQUIRED |

## 17D. FULL PRODUCT RUN SUCCESS CRITERIA

| Criterion | Status |
| --- | --- |
| Run type completed per lock (days/attempts) without unbounded livelock | UNPROVEN for next run; Series-4 had 0 unbounded |
| Engineering stalls within accepted budget for that run type | FAIL on Series-4 (7/12) |
| Zero ActionExecutor bypass | PASS (Series-4) |
| Zero normal-profile breach | PASS (Series-4) |
| Budget not exhausted (if OpenRouter capped) | PASS (Series-4) |
| Detector bound held end-to-end (≤180s unresolved) | FAIL / UNPROVEN (historical class A ~458s; 2026-09-27 terminal 173.0s production T0 but true-T0 ~180.2–181.5s, candidate 66.1s > 63s) |
| Gameplay survival rate claimed | NOT_REQUIRED (do not invent %) |
| Att0-style recovery as autonomous control | FAIL (`HUMAN_INTERVENTION_OBSERVED`) |

## 18. EXACT NEXT STEPS

1. **STOP for operator.** `PROJECT_POSTURE=PAUSED_BY_OPERATOR`; V2.1 Phases 0, 0.5, 1A, 1B, Gate B and 1C complete. No implementation, Cycle 3, Gate 9B, or soak auto-start.
2. Gate B result (2026-09-28, `artifacts/gate_b_reliability/20260927_234603/`): zero-failure claim PASS (0/60 qualifying stalls, CP95 [0, 5.96%]). Of the seven required live proofs: PROVEN — Prefs pin survives launch/play; dialog held as `BLOCKING_DIALOG` with one `UNHANDLED_DIALOG` closeout; candidate ≤63s (natural incidents); zero gated POSTs while `paused_unknown`; minimized RimWorld drains RIMAPI with no foregrounding; `outcome_class` on every action. NOT_EXERCISED — strong restart/load recovery inside T0+180. Open for operator review: 4/60 dialog terminals (`B-DIALOG-TERMINAL`), hold-path terminal slip ≤2.64s past T0+180 (`B-STALL-180-OVERRUN`), runner-aggregate gaps (missed finish-time deadline slip, log-grep counts `stall_candidate=0` / `paused_unknown=0` contradict 4 candidates / 12 deferrals, `ACTION_NO_EFFECT_LOOP` rows in runs 41/43/52 not aggregated).
3. Phase 1C result (2026-09-28, `artifacts/rimapi_build_contract/20260928_161738/`): RIMAPI 1.10.0 build pinned (= Gate B freeze), live catalog identical to Gate B, capability matrix + interface-gap report written. Only true gap: native dialog title/body/options + option choice. Recommendation `NO_BRIDGE` by default; no companion mod started.
4. **Operator decision (`B-NEXT-PHASE-GO`):** (a) GO Phase 2 — typed commitments + MonitoringScheduler on the current RIMAPI contract, dialogs stay `BLOCKING_DIALOG` hold/closeout; or (b) GO interface-gap/dialog work — dialogs-domain thaw ADR first, then a separately authorized minimal companion read route for dialog title/text/options (choice later). Optional, separately authorized: write probes to promote `ROUTE_PRESENT_UNVERIFIED` rows (work priority, research, forbidden, draft — readbacks now known live); passive SSE window to observe `letter_received` without injection.
4a. **1C follow-up result (2026-09-28, `artifacts/dialog_thaw_probe/20260928_164121/`, RESULT=PARTIAL):** scoped thaw ADR + allowlist committed (`705eced`); dialog close test INCONCLUSIVE (A/C not reproduced; B `OPERATOR_INTERVENTION_OBSERVED`, `CONTROL_VALID=false`, 0 close POSTs). Write probes: research VERIFIED_EFFECT (restore verified); ranked work priority / work toggle / forbid NO_EFFECT; draft SUBMITTED_UNVERIFIED (indirect `current_job` Wait_Combat). **Operator decision:** hands-off close re-trial GO (recommended before any production wiring) vs Phase 2 vs companion read route. Production wiring of dialog close is NOT authorized.
4b. **Silent-success investigation (2026-09-28, read-only, `artifacts/silent_success_investigation/20260928_175443/`):** root causes classified per mutation and ranked fixes proposed in `PROPOSED_FIXES.json`. Recommended next GO: SS-FIX-01..03 (verifier binary work-priority precheck, truthful readbacks, WorkTypeDef enum; no locked-module edits) plus live probe LP-01 (forbid/unforbid readback on a forbiddable stack). SS-FIX-04 (food guard) and SS-FIX-05 (equip path) need a thaw. Nothing implemented.
4c. **Operator decisions (2026-09-28):** scoped thaws approved and recorded as `docs/adr/ADR-V2_1-FOOD-THAW-01.md` (SS-FIX-04) and `docs/adr/ADR-V2_1-EQUIP-THAW-01.md` (SS-FIX-05). They authorize only the scoped code change + tests after a separate implementation GO ("GO outcome fixes"), then re-evidence before re-lock (food: offline tests + one live micro-run per priority mode; equip: offline tests + `LP-01`). Manual priorities will be enabled in a new base save (pending operator action; needed for the food manual-mode micro-run). Commits through `50ce962` are on `origin/main`.
4d. **Outcome fixes (2026-09-28, `artifacts/outcome_fixes/20260928_203234/`, RESULT=PASS):** SS-FIX-01..05 committed (`15f2040` `1513765` `42b117b` `e413e42` `eebaa44` `0032304`); LP-01 PASS; LP-03 recorded (bill routes fail loudly on `building_id`); both ADR micro-runs `COMPLETED_BUDGET` with no stall and no new loop. Food and actions_equip re-locked. Nothing pushed. **Operator decision (`B-NEXT-PHASE-GO`):** SS-FIX-06/09 bill + DTO fix, fire-domain ADR for a Firefighter reflex back-stop, hands-off dialog close re-trial, or Phase 2.
4e. **Phase 3A (2026-09-28, `V2_1-STEWARD-OWNERSHIP-ADR-01`, docs only, RESULT=PASS):** `docs/adr/STEWARD_OWNERSHIP_TABLE.md` + `ADR-V2_1-STEWARD-{RESEARCH,UNFORBID,WORKTOGGLE,WORKRANK,BILLS,DRAFT}-01.md` + `PHASE_3A_SUMMARY.md`. Admitted to 3B: unforbid hygiene only. Research DEFERRED (needs live research commitments → Phase 2 fix); bills DEFERRED; work toggle and ranked priorities DEFERRED_NEEDS_THAW (food / temperature / fire / hierarchy scopes named); draft REJECTED. `STEWARD_PRIORITY` stays LOW. **Operator decision:** GO Phase 3B (unforbid only, with source-scoped breaker), Phase 2 follow-up, fire-domain ADR, or Phase 4.
5. Deferred from Phase 1B (not authorized without GO): NO_EFFECT relabel on overdue pending reconcile; state-aware early escalation for stable `paused_unknown`; `commander_timeout` offline fault (hierarchy LOCKED); OPERATOR pause lease producer. `PROPOSED_FIX_0x` files under `20260927_155205/ANALYSIS/` remain proposals.
6. Soak remains independent: explicit soak **GO** only → fingerprint + ModsConfig → `soak50_lock` → ONE 50-day colony. Soak GO ≠ Gate 9B GO. V2.1 places 50-day runs last (Gate F).
7. Combat remains `CHANGE_POLICY=LOCKED`.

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
POSTURE:
  PROJECT_POSTURE=PAUSED_BY_OPERATOR
  LAST_COMPLETED_PHASE=V2_1-STEWARD-OWNERSHIP-ADR-01 (Phase 3A, docs only; docs/adr/PHASE_3A_SUMMARY.md; RESULT=PASS)
  NEXT_ENGINEERING_PHASE=Phase 3B for STEWARD-UNFORBID only, pending GO (alternatives: Phase 2 follow-up, fire-domain ADR, Phase 4)
  NO_AUTORUN=true
  IMPLEMENTATION_AUTHORIZED=false (every later phase needs explicit GO; do not chain phases)
  Plan: RIMPLAYER-V2_1-MEASURE-FIRST-RELIABILITY-01; order in "V2.1 POSTURE (PARKED) AND RESUMPTION ORDER".

PHASE 1B (V2_1-CONTROL-PLANE-CLOSE-01, offline only, no RimWorld launch):
  0506cb3 RP2-019 pause policy prefs pin + PauseCoordinator + BLOCKING_DIALOG classification
  bb3e8f5 RP2-005 structured engineering terminal + simulation_stalled regression scenario
  34e5233 RP2-006 paused action gating (DEFERRED_PAUSED_UNKNOWN)
  7e5dfec RP2-020 mutation outcome truth labels (actions.outcome_class)
  ce228f9 RP2-004 no window foregrounding under pinned RiB
  d8c7bd4 RP2-002 detector candidate when due (1s memory-only timer)
  5eb1ed3 RP2-003 70s strong-recovery reserve inside T0+180
  pytest 4F/1254P/2S -> 1F/1354P/2S (remaining: commander_timeout, hierarchy LOCKED); ruff 30 / mypy 11 unchanged.
  All Phase 1B behavior DEPLOYED_UNPROVEN until Gate B live evidence.

GATE B (V2_1-GATE-B-RELIABILITY-01/20260927_234603, frozen bea0a06, 2026-09-27/28):
  61 attempts / 60 trials, 900s wall each: 56 COMPLETED_BUDGET, 4 BLOCKING_DIALOG_TERMINAL (runs 14/23/35/36,
    Dialog_NodeTreeWithFactionInfo), 1 START_FAILURE (run 49, colonists=0 on load; not a trial).
  Qualifying engineering stalls 0/60; CP95 two-sided [0, 5.96%] (one-sided 4.87%); zero-failure claim PASS.
  Freeze intact (HEAD/src/.env/Prefs/DLL/ModsConfig/base save/normal profile re-hashed after batch); bypass 0; crashes 0.
  PROVEN live: prefs pin, dialog hold + one closeout, candidate <=63s (natural), paused gating, minimized drain, outcome_class.
  NOT_EXERCISED: strong recovery inside T0+180. Hold-path terminal slipped +0.21/+2.08/+2.64s past T0+180 (runs 23/35/36).
  Dialog terminals 4/60 (6.7%, CP95 [1.8%, 16.2%]) -> B-DIALOG-TERMINAL; Phase 1C input.

PHASE 1C (V2_1-RIMAPI-BUILD-CONTRACT-01/20260928_161738, RP2-018, 2026-09-28):
  Build pinned = Gate B freeze: RIMAPI 1.10.0 (RedEyeDev.RIMAPI), loaded 1.5/Assemblies/RIMAPI.dll
    sha256 daa5163cddef2521de391ada07ef63b3ebe03879774230ac97cb4d14e7387304; RimWorld 1.5.4063; exact 8-mod order.
  Live GET /api/v1/dev/endpoints once: 191 routes, data sha 9f527ab1... == Gate B dump.
  Classes: 101 READ / 47 MUTATION / 40 DEV_ADMIN / 3 UNKNOWN (+ manual SSE GET /api/v1/events).
  98 GET probes + 300s SSE; 0 non-GET probes; mutations = load_game + quit_game via ActionExecutor only.
  SSE live types: connected, gameState, heartbeat(~3s), colonist_ate, message_received (letter_received DLL-only).
  Matrix: 12 VERIFIED_LIVE / 19 ROUTE_PRESENT_UNVERIFIED / 2 READ_ONLY / 6 MISSING / 1 UNSAFE_DEV_ONLY.
  MISSING: pause cause, dialog title/body/options, dialog option choose, letters GET, speed level, manual priorities mode.
  Interface gap: only native dialog content + choice; pause cause + speed via deterministic inference; NO_BRIDGE default;
    no companion mod started. Normal profile ff3f6033... unchanged; base saves + RIMAPI tree unchanged; graceful quit.

PHASE 1C FOLLOW-UP (V2_1-DIALOGS-THAW-01/20260928_164121, 2026-09-28, RESULT=PARTIAL):
  705eced ADR-V2_1-DIALOGS-THAW-01 + close_faction_info_dialog allowlist (FactionInfoDialogCloseRequest extra=forbid,
    window_types=[Dialog_NodeTreeWithFactionInfo] only, sources lifecycle/dialog_qualification, not in Needle/cloud);
    generic close_window can no longer reach that dialog. pytest 1F/1397P/2S (+43). NOT wired into production.
  Live dialog close: INCONCLUSIVE. A NOT_REPRODUCED (353k->712k), C NOT_REPRODUCED (413k->657k),
    B dialog at tick 511801 ("Man in black" letter; Close / Jump to location) = OPERATOR_INTERVENTION_OBSERVED,
    CONTROL_VALID=false (operator closed it by hand; executor ALREADY_SATISFIED -> 0 close POSTs).
  Write probes on dialogprobe_W (ActionExecutor, restored): research VERIFIED_EFFECT; ranked work priority NO_EFFECT
    (all priorities read 3 -> manual priorities likely off); work toggle NO_EFFECT (row absent while 0, inference);
    forbid NO_EFFECT (accepted, is_forbidden unchanged); draft SUBMITTED_UNVERIFIED (no drafted field; job Wait_Combat).
  Guards: normal profile ff3f6033... unchanged; protected saves, RIMAPI DLL, bridge, ModsConfig, Prefs, src unchanged;
    game autosave rotation overwrote Autosave-1..5 (originals preserved as dialogprobe_A/B byte copies).

SILENT-SUCCESS FOLLOW-UP DECISIONS (2026-09-28, docs only):
  Investigation silent_success_investigation/20260928_175443 recorded in 50ce962 (pushed to origin/main).
  Operator approved scoped thaws: ADR-V2_1-FOOD-THAW-01 (SS-FIX-04 food reflex work-priority guard; correct in
    both useWorkPriorities modes; bounded emissions without arbiter TTL) and ADR-V2_1-EQUIP-THAW-01 (SS-FIX-05
    hunting-equip unforbid targets = live rows with is_forbidden strictly True, no chunks/corpses, never forbid).
  Both authorize code + tests only after a separate "GO outcome fixes"; nothing implemented.
  Re-lock: food after offline tests + live micro-run per mode (gateb_frozen_base copy + new manual save);
    equip after offline tests + LP-01.
  Manual priorities: operator will enable them in a new base save (pending operator action; RIMAPI cannot set it).

OUTCOME FIXES ("GO outcome fixes", artifacts/outcome_fixes/20260928_203234, 2026-09-28, RESULT=PASS):
  15f2040 SS-FIX-01 executor skips inert set_work_priority (mode-aware: INERT_SIMPLE_MODE / INERT_SAME_VALUE -> UNCHANGED)
  1513765 SS-FIX-02 fresh post-write readback for set_work_priority / set_forbidden / set_research
  42b117b SS-FIX-03 WorkTypeDef names only, priority 0-4, Needle schema enum
  e413e42 SS-FIX-01 follow-up: absent work row on a present colonist reads 0
  eebaa44 SS-FIX-04 food guard per ADR-V2_1-FOOD-THAW-01 (mode-aware, fail-open on unknown, foodcrit back-stop)
  0032304 SS-FIX-05 hunting-equip unforbid only is_forbidden True rows, no chunks/corpses (ADR-V2_1-EQUIP-THAW-01)
  pytest 1F/1397P/2S -> 1F/1525P/2S (same pre-existing failure); ruff 30 / mypy 11 identical.
  LP-01 PASS: Leather_Pig 20493 unforbid + forbid both VERIFIED_EFFECT, restored (cold-observer first pass labelled
    step 1 SUBMITTED_UNVERIFIED -> finding, not bug). LP-03: bill update/suspend/remove GAME_REJECTED (building_id).
  Micro-runs 900s, COMPLETED_BUDGET, 0 stalls: work-priority sent off 2 / on 9 (Gate B 33.6/run), NO_EFFECT 0,
    VERIFIED_EFFECT on 7; food rows 3/3 (Gate B 127.9/run), <=1 per pair. Food + actions_equip RE-LOCKED. 0 reverts.
  Residual: Firefighter reflex (fire LOCKED) 214/218 rows/run, skipped UNCHANGED, 1 sent -> needs fire ADR for back-stop.
  Binary ledgers local-only (sha256 in ARTIFACT_MANIFEST.json); JSON extracts committed. Not pushed.

PHASE 2 (V2_1-TYPED-COMMITMENTS-MONITORING-01, artifacts/v2_phase2/20260928_215715, RESULT=PARTIAL):
  Offline PASS; live flags-ON run: 0 typed proposals, 0 commitments; flags default OFF; hierarchy re-locked.

PHASE 3A (V2_1-STEWARD-OWNERSHIP-ADR-01, docs only, 2026-09-28, RESULT=PASS; operator GO with Phase 2 PARTIAL):
  docs/adr/STEWARD_OWNERSHIP_TABLE.md + ADR-V2_1-STEWARD-{RESEARCH,UNFORBID,WORKTOGGLE,WORKRANK,BILLS,DRAFT}-01.md
    + docs/adr/PHASE_3A_SUMMARY.md.
  APPROVED_FOR_3B: UNFORBID (post-Day-0; categories ResourcesRaw/Leathers/Manufactured/Medicine only; no food,
    weapons, apparel; radius around colonists; no hostiles; never forbid; P9; manual-touch lease; source-scoped breaker).
  DEFERRED: RESEARCH (Needle owns selection; needs live research commitment = Phase 2 fix; queue MISSING),
    BILLS (LP-03 GAME_REJECTED, no readback, no workbench; food thaw for meal bills).
  DEFERRED_NEEDS_THAW: WORKTOGGLE (unexercised live), WORKRANK (manual save only; spec 16 excludes).
  REJECTED: DRAFT (combat-owned, readback MISSING).
  Arbiter verified: lifecycle > P1 reflex > P2 combat > P3 medical > P4 fire/starve/temp > P5 infra > P6 day0 > P8 Needle.
    Mismatches vs spec: lifecycle above reflex; no operator tier; no commitment tier; pawn-scoped ownership only
    (manual-touch lease not implemented); per-kind breaker shared across sources; no cross-source target dedupe.
  STEWARD_PRIORITY=LOW (LLM chores 1.62%; deterministic repetition mostly removed by SS-FIX-01/04).
  Phase 2 fix is NOT a hard prerequisite for 3B-unforbid; it IS for STEWARD-RESEARCH.

CURRENT STATUS:
  Canonical branch main: through 50ce962 pushed to origin/main; food/equip thaw ADR docs, outcome fixes and closeout local on top (not pushed); rollback tag pre-refactor-20260927 -> 52177cee9d4ae999a90c3412b5a94a73c6e9b228.
  refactor/active-core-01 @ 83053d1 is historical (ancestor of main).
  Runtime architecture: Observer→GameLoop; P0/P1 Reflex∥Council→Directive→Needle→ActionIntent→ActionExecutor.
  Grand/Commander RUNTIME=DISABLED when council_enabled; legacy only if council_enabled=false.
  Series-4 COMPLETE → GATE9B_ENGINEERING_BLOCKED (7/12 STALLED; 5/12 day15; 111/180 days).
  Att0 recovery HUMAN_INTERVENTION_OBSERVED — not autonomous control.
  Stall diag stall_216000: pause unknown; strong recovered; root unresolved; minimized detect PNG.
  Minimize probe class A ~458s DETECTOR_BOUND_VIOLATED; minimize≠cause; RiB UNKNOWN.
  Latest natural stall 20260927_155205 / stall_243471_97b75a2736: GLOBAL_RECOVERY_DEADLINE_EXCEEDED at START_WAIT_PLAYABLE;
    DETECTOR_CONTRACT=FAIL (candidate 66.1s > 63s; PROPOSED_FIX_03 PROPOSED_ONLY); AUTONOMOUS_RECOVERY=NOT_PROVEN;
    VISUAL_EVIDENCE=FAILED (window iconic, unattributed); ROOT_CAUSE_EVIDENCE=hypothesis (native auto-pause, not observed).
  T0 nested-timeout defect REPAIRED in code (52177ce): global deadline fires. Recovery-budget starvation RP2-003
    addressed offline by Phase 1B reserve (5eb1ed3). 180s ceiling NOT PROVEN.
  OpenRouter transcript: FULL_PRODUCT_TRANSCRIPT=PASS on 20260926_192932.
  Offline baseline (after outcome fixes): extras openai|needle|rag|dev; CLI 11; pytest 1 failed / 1525 passed / 2 skipped
    (pre-existing commander_timeout fault); ruff 30 / mypy 11 pre-existing; check_project_state PASS.
  NEXT_FULL_PRODUCT_RUN_TYPE=UNDECIDED; READY_TO_START_NEXT_FULL_PRODUCT_RUN=NO.
  PRE50_READY=true ≠ Gate9B GO; B-SOAK-GO USER_ACTION_REQUIRED.
  CHANGE_POLICY=LOCKED: combat, food, temp, power, equip, dialogs, hierarchy, vector RAG off.
    Scoped thaws (ADR only): dialogs (close_faction_info_dialog). Food (SS-FIX-04) and equip (SS-FIX-05) thaws closed, re-locked 2026-09-28.

ACTIVE BLOCKERS:
  B-NEXT-PHASE-GO USER_ACTION_REQUIRED — operator decision: LP-03b bill live proof (SS-FIX-09 fixed offline) OR fire-reflex back-stop ADR OR
    hands-off dialog close re-trial (then production-wiring GO) OR Phase 2 OR interface-gap companion read route.
  B-SILENT-SUCCESS KNOWN_GAP — SS-FIX-01..05 done; residual Firefighter re-emit (fire LOCKED), cold-start label, toggle unverified.
  B-DIALOG-TERMINAL BLOCKED_ENGINEERING — 4/60 Gate B trials ended UNHANDLED_DIALOG; RIMAPI cannot read/choose dialog
    options (Phase 1C MISSING); scoped close thaw allowlisted but live close INCONCLUSIVE (no control-valid trial).
  B-STALL-180-OVERRUN DEPLOYED_UNPROVEN — strong recovery not exercised in Gate B; hold-path terminal slip <=2.64s.
  B-GATE9B-STALL DEPLOYED_UNPROVEN — 0/60 qualifying stalls at 15-min horizon; multi-day untested.
  B-SOAK-GO USER_ACTION_REQUIRED — independent soak track.
  (B-HIERARCHY-STAMP, B-DETECTOR-CANDIDATE, B-GATE-B-GO, B-PHASE1C-GO closed; see §7 resolved register.)

NEXT COMMAND/TASK:
  Wait for operator decision (Phase 3B unforbid-only GO vs Phase 2 follow-up vs fire ADR vs Phase 4). Do not implement. Do not launch RimWorld. Do not start soak / Gate 9B / Cycle 3.
  Do not wire close_faction_info_dialog into lifecycle/BLOCKING_DIALOG without a control-valid VERIFIED_EFFECT + explicit GO.
  Do not start a companion mod/bridge or dialog automation without dialogs thaw ADR + explicit GO.
  Do not implement SS-FIX-06..10 or edit food/equip again without a new GO (+ thaw ADR for locked domains).
  Do not push without explicit operator instruction.
  Read PROJECT_STATE.md V2.1 POSTURE, §§1, 3, 5, 17–17D, 18, 20.

DO NOT:
  Write soak50_lock / start 50-day / start Gate 9B without explicit GO.
  Start Steward code without a Phase 3B GO, or any Steward chore other than ADR-V2_1-STEWARD-UNFORBID-01.
  Enable typed commitments / start scene graph / Council ablations / memory / multi-day runs (not next).
  Apply PROPOSED_FIX_0x files as if authorized.
  Treat 5/12 as gameplay survival rate.
  Mark T0+180 end-to-end PROVEN or the pause root cause solved.
  Treat pytest tautologies as contract proof.
  Create new root STATUS/CHECKLIST/ERROR_LOG trackers.
  Fix code in a documentation-only task.
```