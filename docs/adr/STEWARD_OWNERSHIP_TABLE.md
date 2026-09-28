# Steward ownership table — Phase 3A (`V2_1-STEWARD-OWNERSHIP-ADR-01`)

| Field | Value |
| --- | --- |
| Phase | V2.1 Phase 3A — change-policy / control-ownership ADRs (spec §15, §33) |
| Scope | Docs only. No Steward code, no src/tests/config edits, no RimWorld, no API calls |
| Baseline | `main` @ `cd96173` (code references below are line numbers at this commit) |
| Parent rules | ADR-V2.1-004 (interface gate), ADR-V2.1-005 (narrow v1), ADR-V2.1-006 (locked domains need ownership ADR), spec §16 admission rule, §39 Steward kill conditions |
| Phase 2 dependency | Phase 2 (typed commitments) is **PARTIAL**: offline PASS, live FAIL, 0 commitments materialized, `COMMITMENTS_ENABLED=false`, hierarchy re-locked (`artifacts/v2_phase2/20260928_215715/CLOSEOUT.json`). The operator chose to proceed with 3A anyway. Any chore that needs `owning_commitment_id` pointing at a live commitment is blocked by this |

Evidence shorthand used below:

| Tag | Artifact |
| --- | --- |
| MF | `artifacts/v2_measure_first/20260927_204327/` (Phase 0.5; `STEWARD_OPPORTUNITY_REPORT.json`, `MEASURE_FIRST_CLOSEOUT.json`) |
| SS | `artifacts/silent_success_investigation/20260928_175443/` (`PRODUCTION_RELIANCE.json`, `MUTATION_ROOT_CAUSES.json`) |
| 1C | `artifacts/rimapi_build_contract/20260928_161738/CAPABILITY_MATRIX.json` |
| DP | `artifacts/dialog_thaw_probe/20260928_164121/CAPABILITY_MATRIX_ADDENDUM.json` |
| OF | `artifacts/outcome_fixes/20260928_203234/` (`CAPABILITY_MATRIX_ADDENDUM.json` supersedes DP rows for ranked priority / unforbid; `LIVE_CHECKS.json`; `live/READBACKS/`) |
| P2 | `artifacts/v2_phase2/20260928_215715/` (`CLOSEOUT.json`, `PREDICATE_REGISTRY.json`) |

## 1. Admission rule (spec §16) applied

A chore reaches Phase 3B only if all five hold on current evidence:
`CAPABILITY=VERIFIED_LIVE`, `CHANGE_POLICY` explicitly allowed, `READBACK` available,
`PRECONDITIONS` deterministic, `OWNER` unambiguous.

| Chore | ADR | CAPABILITY | CHANGE_POLICY | READBACK | PRECONDITIONS | OWNER | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Research target / queue | `ADR-V2_1-STEWARD-RESEARCH-01` | target yes; queue MISSING | yes (not locked) | yes (name) | no deterministic target source | **no** (Needle chooses) | **DEFERRED** |
| Unforbid / allow-item hygiene | `ADR-V2_1-STEWARD-UNFORBID-01` | yes | yes (scoped) | yes | yes | yes (post-day-0 gap) | **APPROVED_FOR_3B** (narrow) |
| Work type on/off | `ADR-V2_1-STEWARD-WORKTOGGLE-01` | **no** (toggle unexercised) | no (food/temp/fire/hierarchy writers) | yes | partly | **no** | **DEFERRED_NEEDS_THAW** |
| Ranked work priorities | `ADR-V2_1-STEWARD-WORKRANK-01` | manual save only | no (food/temp/fire/hierarchy writers; spec §16 excludes) | manual save only | mode inferred, fail-closed | **no** (5 emitters) | **DEFERRED_NEEDS_THAW** |
| Bills / stock targets | `ADR-V2_1-STEWARD-BILLS-01` | **no** (GAME_REJECTED) | food for meal bills | **no** (never read) | **no** (no workbench) | day0 / Needle | **DEFERRED** |
| Draft | `ADR-V2_1-STEWARD-DRAFT-01` | **no** | combat LOCKED | **MISSING** | n/a | combat / reflex / medical | **REJECTED** |

Only `STEWARD-UNFORBID` is admitted to 3B. Admission is a safety decision, not a value claim:
see `PHASE_3A_SUMMARY.md` §3 (value is LOW on current evidence).

## 2. Per-chore rows (§15 fields)

### 2.1 Research target / queue

| Field | Value |
| --- | --- |
| CHORE | Keep a research project selected; choose the next project; queue projects |
| CURRENT_OWNER | Needle via `capability_router._research` (source `planner:needle`, `Priority.P8_STRATEGIC`, key `strategy:research:{project}`, validated against `research_project_allowlist`) `src/rimplayer/planner/capability_router.py:108-127`; Day-0 `RecurveBow` while the day-0 plan runs and research progress is empty (source `day0`, `P6_DAY0`, key `day0:research:RecurveBow`) `src/rimplayer/playbooks/crashlanded.py:235-246`. Gate B: 749 `set_research` intents, all Needle; 216 delivered, 156 identical inert repeats (SS `per_semantic.set_research`) |
| CHANGE_POLICY | Research is not a §13 locked domain. The Needle emitter sits inside `hierarchy` (LOCKED, re-locked after Phase 2); any change to Needle's research emission needs a hierarchy thaw |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/research/target` (+ `POST /api/v1/research/stop`), readback `GET /api/v1/research/progress`. No queue route among the 191 pinned routes (1C) |
| VERIFIED? | Target: **VERIFIED_LIVE** (DP restore probe `ColoredLights`; OF Needle `RecurveBow` `VERIFIED_EFFECT` with fresh readback in both micro-runs). Queue: **MISSING**. Completion readback: not proven (`research.project_completed` blocked, P2 `PREDICATE_REGISTRY.json`: progress stayed 0.0) |
| STEWARD_PROPOSED? | Only "keep the committed target active" — requires a live research commitment (`owning_commitment_id`) |
| ARBITRATION | No pawn targets, so the arbiter's pawn ownership never applies (`src/rimplayer/arbiter.py:118-121`); last writer in `sort_intents` order wins inside a cycle (`arbiter.py:178-179`) |
| OVERRIDE_LEASE | Not implemented for research; would need a Steward-local target lease (see §3) |
| ROLLBACK | n/a (not admitted) |
| TEST | n/a (not admitted); readback test exists for `set_research` fresh readback (SS-FIX-02, `src/rimplayer/verification.py:39`) |
| DECISION | **DEFERRED** — missing OWNER (Needle owns selection; a Steward pick would be a second strategic chooser) and deterministic target source (needs a materialized research commitment; Phase 2 live produced 0) |

### 2.2 Unforbid / allow-item hygiene

| Field | Value |
| --- | --- |
| CHORE | Unforbid forbidden, forbiddable resource stacks near the colony after Day-0 has finished |
| CURRENT_OWNER | Day-0 `_supplies_intents` (source `day0`, `P4_FIRE_STARVE_TEMP`, map-wide, no geometry filter) `crashlanded.py:251-278`, active only while `collect_deterministic_intents` still calls `day0.plan` (`day <= 0` or `storage_exists` / `supplies_accessible` incomplete) `src/rimplayer/loop.py:115-121`. Production hunting-equip unforbid for weapons (source `production`, `P5_CRITICAL_INFRA`, `actions_equip` LOCKED) `src/rimplayer/production.py:489-522`. **After Day-0 completes nobody owns newly forbidden non-weapon items** |
| CHANGE_POLICY | General item hygiene is not locked. Weapons belong to the locked `actions_equip` path; food stacks touch the locked `food` domain — both excluded from v1 scope |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/things/set-forbidden` (`ForbiddenToggleRequest`, `authorization.py:400-407`); readback `GET /api/v1/map/things` `is_forbidden`, `categories`, `position` |
| VERIFIED? | **VERIFIED_LIVE** (OF: LP-01 `Leather_Pig` 20493 unforbid + forbid both `VERIFIED_EFFECT`, no other thing changed; Day-0 `Leather` unforbid `VERIFIED_EFFECT` in both micro-runs). Caveat: first write before any strategic snapshot is labelled `SUBMITTED_UNVERIFIED` |
| STEWARD_PROPOSED? | **Yes**, narrow scope (ADR §3) |
| ARBITRATION | Steward rank `P9_OPTIONAL` (unused in production today). Same-direction only (never forbids), so it cannot oscillate against Day-0 / equip. Active only when Day-0 plan is inactive. Must use a source-scoped breaker key (see §3, M6) |
| OVERRIDE_LEASE | Steward-local, target-scoped: a thing re-forbidden after a Steward `VERIFIED_EFFECT` unforbid is treated as a higher-authority touch and never touched again this run |
| ROLLBACK | Disable flag (default OFF) → no Steward intents; revert the 3B commits; no schema migration |
| TEST | Offline predicate/lease/breaker tests + one live micro-run (ADR §6) |
| DECISION | **APPROVED_FOR_3B** (narrow) |

### 2.3 Work type on/off (priority 0 ↔ >0)

| Field | Value |
| --- | --- |
| CHORE | Enable / disable a work type for a colonist |
| CURRENT_OWNER | Every `set_work_priority` writer toggles "on" as a side effect when the type is disabled: fire reflex Firefighter=1 (`P4`, claims ownership) `src/rimplayer/reflexes.py:86-102`; food reflex Cooking/Hauling/Hunting/Growing=1 (`P4`, `claim_ownership=False`) `reflexes.py:115-138`; temperature Construction boost (`P4`, `claim_ownership=False`) `src/rimplayer/temperature_safety.py:585-594`; medical Doctor / Patient=1 (`P3`) `src/rimplayer/medical.py:55-68,103-114`; Day-0 `DAY0_PRIORITIES` (`P6`) `crashlanded.py:353-377`; Needle work families incl. arbitrary `rebalance/backup/legacy:{work}` (`P8`) `capability_router.py:83-104,231-256`. Nobody writes 0 today |
| CHANGE_POLICY | Overlaps `food` (LOCKED), `temperature` (LOCKED), fire reflex (referred to as LOCKED in PROJECT_STATE prose but **no §13 row** — flagged), `hierarchy` (LOCKED, Needle families). Medical and Day-0 are NORMAL |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/colonist/work-priority` (priority 0 = off); readback `GET /api/v1/colonists/detailed` `work_priorities` (absent row on a present colonist = 0, `e413e42`) |
| VERIFIED? | **ROUTE_PRESENT_UNVERIFIED** (OF: `NOT_EXERCISED`, no 0↔n write in either micro-run; DP: indirect only). Readback VERIFIED_LIVE (1C `work_priority_readback`) |
| STEWARD_PROPOSED? | Not in v1 |
| ARBITRATION | Pawn-scoped ownership only; many reflex writes use `claim_ownership=False`, which releases weaker owners instead of leasing the target (`arbiter.py:131-136`) |
| OVERRIDE_LEASE | None target-scoped today |
| ROLLBACK / TEST | n/a (not admitted) |
| DECISION | **DEFERRED_NEEDS_THAW** — missing CAPABILITY (live toggle proof), OWNER, CHANGE_POLICY (thaw scope in ADR §5) |

### 2.4 Ranked work priorities (1–4, manual-priorities mode)

| Field | Value |
| --- | --- |
| CHORE | Maintain ranked priorities per colonist / work type |
| CURRENT_OWNER | Same five emitters as 2.3. Gate B `set_work_priority` = 16,596 / 30,149 intents (55.05%): Reflex 15,651, Day-0 780, Needle 141, medical 24 (SS). Phase 0.5: 15,070 / 20,644 attributed actions (73%): reflexes 14,324, Day-0 305, Needle 279, medical 162 (SS `phase_0_5_corroboration`) |
| CHANGE_POLICY | As 2.3 (food, temperature, fire, hierarchy writers). Spec §16 lists "ranked work priority" under "Deferred until bridge or better API" and forbids "ranked priority imitation" |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/colonist/work-priority`; readback `GET /api/v1/colonists/detailed`; `PlaySettings.useWorkPriorities` read/write — **MISSING** (1C `manual_priorities_mode`; `B-WORK-PRIORITY-MODE`) |
| VERIFIED? | **VERIFIED_LIVE on the manual-priorities save only** (`v21_base_manualprio`, sha `6e487aef…`): 7 `VERIFIED_EFFECT` in `MICRO_RUN_manualprio_on` (OF addendum). Inert by game semantics on simple-mode saves (`gateb_frozen_base`): 216 writes skipped locally as `WORK_PRIORITY_INERT_SIMPLE_MODE` |
| STEWARD_PROPOSED? | Not in v1 |
| ARBITRATION / OVERRIDE_LEASE | As 2.3 |
| ROLLBACK / TEST | n/a |
| DECISION | **DEFERRED_NEEDS_THAW** — the ADR-V2.1-005 "not assumed available" premise changes only for the manual save; OWNER and CHANGE_POLICY still fail; spec amendment needed for §16 |

### 2.5 Bills / stock targets

| Field | Value |
| --- | --- |
| CHORE | Add / adjust / suspend production bills; maintain stock targets |
| CURRENT_OWNER | Day-0 `CookMealSimple` `bill_add` with `building_id` query when a stove exists (`P6`) `crashlanded.py:204-234`; Needle `_increase_meal_production` `bill_add` **without** a `building_id` query (`P8`, C-10) `capability_router.py:168-186`. No bill/stock mutation in Series-4 or Gate B history (MF, SS) |
| CHANGE_POLICY | Meal bills / food stock targets are `food` (LOCKED). Non-food bills are NORMAL but unproven |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/buildings/bills/add`, `PUT .../bill/update`, `PUT .../bill/suspend`, `DELETE .../bill/remove` (`authorization.py:254-287`); readback `GET /api/v1/buildings/bills?building_id` |
| VERIFIED? | **No.** LP-03: update/suspend/remove `GAME_REJECTED` "building_id not found" (OF `LIVE_CHECKS.json`, `B-REQ-SHAPE-LATENT`); bill GET never exercised (0 work tables on the save, 1C); `stockpile_update` sends ignored field names (silent no-op, SS) |
| STEWARD_PROPOSED? | No |
| ROLLBACK / TEST | n/a |
| DECISION | **DEFERRED** — missing CAPABILITY, READBACK, PRECONDITIONS; food thaw named for meal bills |

### 2.6 Draft

| Field | Value |
| --- | --- |
| CHORE | Draft / undraft colonists |
| CURRENT_OWNER | Combat director (`P2`, claims ownership, key per wave) `src/rimplayer/combat.py:269-279`; reflex stand-down (`P1`, `claim_ownership=False`) `reflexes.py:22-68`; medical undraft (`P3`, `claim_ownership=False`) `medical.py:118-129`. Separate breaker keys for draft on/off (`arbiter.py:9-17`) |
| CHANGE_POLICY | `combat` LOCKED |
| REQUIRED_RIMAPI_CAPABILITY | `POST /api/v1/pawn/edit/status` (`FORBIDDEN_STATUS_FIELDS` guard); drafted-state readback |
| VERIFIED? | Draft `ROUTE_PRESENT_UNVERIFIED`; `draft_state_readback` **MISSING** (DP; no drafted field in 101 GET routes). Effective by replay only (SS) |
| STEWARD_PROPOSED? | No |
| DECISION | **REJECTED** — not a routine chore; owned by safety tiers; no readback |

## 3. Arbitration authority order — as implemented (verified in code at `cd96173`)

### 3.1 What the code does

Evaluation order for one intent:

1. **Loop-level lifecycle holds.** While a blocking dialog blocks planning, the main cycle's deterministic intent list is emptied, P1 reflexes included (`loop.py:1093-1098`). P1/P4 intents run early in `_execute_immediate` before a Council / Grand boundary pause and are then filtered from the main cycle (`loop.py:125-130,1099-1100,1838-1848`).
2. **ActionExecutor pre-arbiter gates** (`src/rimplayer/executor.py:149-203`), in order: `CAPABILITY_MISSING` → paused-unknown gate (`DEFERRED_PAUSED_UNKNOWN` for DESIGNATION/JOB/LONG_RUNNING, any priority) → `arbiter.decide` → verifier `ALREADY_SATISFIED` precheck (incl. SS-FIX-01 inert work-priority skip) → `authorize()` (allowlist, per-semantic source sets) → pause/speed gate.
3. **`IntentArbiter.decide`** (`arbiter.py:105-122`): intent expiry → per-kind circuit breaker (≥5 failures → `CIRCUIT_OPEN`) → per-key cooldown → per-key idempotency (TTL 60,000 ticks for IMMEDIATE/JOB, run-long otherwise) → **pawn** ownership (`DEFERRED` if an owner with a numerically lower priority holds any target pawn).
4. **Priority ranks** (`src/rimplayer/models.py:53-76`, lower = stronger): P0 lifecycle · P1 lethal (reflex stand-down) · P2 combat · P3 medical · P4 fire/starve/temp (fire, food and temperature reflexes; also Day-0 unforbid) · P5 critical infra (production harvest/hunt/equip/power) · P6 Day-0 · P7 maintenance (CLI/qualification paths only) · P8 strategic (Needle / cloud via `capability_router`) · P9 optional (unused in production).
5. **Execution order in a cycle:** `sort_intents` by `(priority, created_game_tick)` (`arbiter.py:178-179`, `loop.py:1290`).
6. **Ownership mechanics** (`arbiter.py:61-64,124-136`): `claim_ownership=True` claims each target pawn at the intent's priority if not weaker than the current owner; ownership lapses 2,500 ticks after grant; `claim_ownership=False` releases owners of equal or weaker priority.
7. **Council precedence** is a text constraint ("P0/P1 reflexes preempt council") plus override bookkeeping (`loop.py:1277-1289`), not arbiter enforcement.

Effective order: **Lifecycle safety (P0 + executor gates + dialog hold) > P1 lethal reflex > P2 combat > P3 medical > P4 fire/starve/temp reflexes > P5 production infra > P6 Day-0 > P8 Needle > (P9 free)**. No operator tier, no commitment tier.

### 3.2 Mismatches with the spec's proposed order

Spec §15 proposes: `P0/P1 Reflex > Lifecycle safety > operator explicit override > active commitment / Needle > Steward routine policy`.

| # | Mismatch | Evidence | Consequence for Steward |
| --- | --- | --- | --- |
| M1 | Lifecycle safety outranks reflexes, not the reverse: P0 = `LIFECYCLE`; dialog hold empties the whole deterministic list; paused-unknown gate defers JOB/DESIGNATION regardless of priority | `models.py:54`, `loop.py:1093-1098`, `executor.py:159-162` | Steward sits below both; no change proposed (changing it is a lifecycle/dialogs decision, dialogs LOCKED) |
| M2 | No operator override tier. `LeaseOwner.OPERATOR` exists for pause leases only and nothing acquires it | `src/rimplayer/pause_coordinator.py:24,141-151`; only acquirer `loop.py:2169` (controller labels) | Operator intent can only be inferred (manual-touch detection); ADRs define a Steward-local lease for that |
| M3 | No active-commitment tier. Commitments never emit intents; flags OFF; 0 live commitments | P2 `CLOSEOUT.json` | Commitment-driven chores (research) cannot claim authority; blocks `ADR-…-RESEARCH-01` |
| M4 | Six intermediate tiers (P2–P7) exist between "reflex" and "Needle" | `models.py:53-76` | Steward must be placed explicitly: **P9_OPTIONAL** (below Needle, as the spec intends; P9 is unused so no existing emitter changes rank) |
| M5 | Ownership is pawn-scoped, not target-scoped; targets without pawn ids (research, forbid, bills, zones) have no arbitration. `claim_ownership=False` writes (food, temperature, medical rescue, production) release weaker owners instead of leasing the target, so a weaker writer can re-write the same `(pawn, work)` on the next cycle under a different key | `arbiter.py:118-121,131-136`; `reflexes.py:136`; `temperature_safety.py:594` | The spec's manual-touch / controller-touch lease principle is **not implemented**. Each admitted chore must carry a Steward-local target lease |
| M6 | Circuit breaker is keyed by kind, shared across sources (only draft on/off is split): 5 failures from any source open `CIRCUIT_OPEN` for every source until a success | `arbiter.py:9-17,109-111,138-148` | Steward failures could starve Day-0 / equip / reflex writes of the same kind. 3B must key Steward breakers by source (e.g. `steward:set_forbidden`) — an `arbiter.py` change under NORMAL change control, with a test |
| M7 | Idempotency is per key and keys are per source; no cross-source dedupe by target | `arbiter.py:115-117`; keys e.g. `firefight:{pawn}`, `foodcrit:{pawn}:{work}`, `strategy:{key}:{pawn}:{work}:{prio}` | Oscillation between two owners of one target is possible today for work priorities; another reason work chores are not admitted |

### 3.3 Order adopted for Steward chores (binding for 3B)

```text
Lifecycle safety (P0, executor gates, BLOCKING_DIALOG hold)
> P1 lethal reflex
> P2 combat > P3 medical > P4 fire/starve/temp reflexes (+ Day-0 unforbid) > P5 production infra
> operator explicit override          (NOT IMPLEMENTED; approximated by Steward-local manual-touch lease)
> active commitment (NOT LIVE) / P6 Day-0 / P8 Needle
> P9 Steward routine policy
```

The Steward yields to every existing emitter. A Steward write is suppressed when, in the same cycle,
any stronger intent targets the same target, or when the target is under a Steward-local lease.

## 4. Discrepancies flagged for the operator (no change made here)

- **Fire domain has no §13 row.** PROJECT_STATE prose (`B-SILENT-SUCCESS`, outcome-fixes handoff) calls the Firefighter reflex "fire domain, LOCKED", while `SS/PRODUCTION_RELIANCE.json` records `reflexes.py` fire as `locked: false` and §13 lists only combat, food, temperature, power, actions_equip, dialogs, hierarchy, vector RAG. These ADRs treat fire as LOCKED (conservative) until the operator adds or denies a §13 row.
- **Day-0 unforbid runs at `P4_FIRE_STARVE_TEMP`**, not `P6_DAY0` (`crashlanded.py:269`). Harmless for unforbid (same direction), recorded for completeness.
