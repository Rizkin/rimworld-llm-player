# ADR-V2_1-STEWARD-UNFORBID-01 — Steward ownership of post-Day-0 unforbid hygiene

| Field | Value |
| --- | --- |
| Status | **ACCEPTED** (Phase 3B operator GO 2026-09-29; was APPROVED_FOR_3B): implemented exactly as §3 behind flag `steward_unforbid_enabled` (env `STEWARD_UNFORBID_ENABLED`), default OFF. Implementation and live record: §8 |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 ("unforbid/allow-item cleanup"), ADR-V2.1-006, spec §15 / §16 / §33 / §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.2, authority order §3 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | None. Routine hygiene does not need a commitment; `StewardDecision.owning_commitment_id=None` (§3.5). Phase 2 being PARTIAL does not block this chore |

## 1. Context

Who unforbids today (`cd96173`):

- **Day-0 playbook** `CrashlandedDay0._supplies_intents` (`src/rimplayer/playbooks/crashlanded.py:251-278`):
  every live `/map/things` row with `is_forbidden is True` that is not a corpse / chunk
  (`forbidden_supply_ids`, `crashlanded.py:37-49`), map-wide, no geometry or hostility check, batches of 64,
  source `day0`, `P4_FIRE_STARVE_TEMP`, key `day0:unforbid:{digest}:n{attempt}`, stuck handling after 2
  confirmations. It runs only while `collect_deterministic_intents` calls `day0.plan`, i.e. `day <= 0` or
  `storage_exists` / `supplies_accessible` not yet completed (`src/rimplayer/loop.py:115-121`).
- **Production hunting-equip** (`src/rimplayer/production.py:489-522`, `actions_equip` LOCKED,
  `ADR-V2_1-EQUIP-THAW-01`): weapons only, only under food pressure + "Hunter lacks suitable weapon".
- **Nobody** unforbids items that become forbidden after Day-0 has completed (raid drops, event rewards,
  in-run spawns). Gate B already saw 4 in-run spawned targets inside 15-minute runs
  (`SS/PRODUCTION_RELIANCE.json` `set_forbidden.targets.spawned_in_run`).

Volume: Series-4 30 `set_forbidden` actions, 0 LLM-originated (`MF/STEWARD_OPPORTUNITY_REPORT.json`);
Gate B 72 intents (Day-0 60, production 12), 420 of 430 first submissions hit things forbidden in the
save (`SS/PRODUCTION_RELIANCE.json`). This is a small, deterministic, ownerless gap — not LLM relief.

## 2. Verified facts (no guessing)

| Fact | Evidence |
| --- | --- |
| `POST /api/v1/things/set-forbidden` unforbid/forbid flips `is_forbidden` in the live readback on a forbiddable stack | **VERIFIED_LIVE**: LP-01 primed run, `Leather_Pig` 20493, both `VERIFIED_EFFECT`, no other thing changed (`OF/LIVE_CHECKS.json`, `OF/live/LP01_PRIMED_RESULTS.json`) |
| Day-0 `Leather` unforbid is `VERIFIED_EFFECT` on the product path | OF `CAPABILITY_MATRIX_ADDENDUM.json` (both micro-runs) |
| `is_forbidden == True` proves `CompForbiddable`; `SetForbidden` silently ignores non-forbiddable things | VERIFIED_BINARY (`ADR-V2_1-EQUIP-THAW-01` §2) |
| The executor takes a fresh post-write readback for `set_forbidden` | `src/rimplayer/verification.py:39`; `src/rimplayer/executor.py:215-222`; readback spec `src/rimplayer/mutation_outcome.py:82` |
| The first write before any strategic snapshot is labelled `SUBMITTED_UNVERIFIED` (no before-state) | OF `LIVE_CHECKS.json` LP-01 attempt 1 |
| `/map/things` rows carry `thing_id`, `def_name`, `categories`, `position`, `is_forbidden`, `stack_count`; no tainted / home-area field | `OF/live/READBACKS/lp01primed_things_before.json` (1,691 rows) |
| Category names observed live on the pinned build | same file: `StoneChunks`, `ResourcesRaw`, `Chunks`, `FoodMeals`, `Leathers`, `Medicine`, `Artifacts`, `WeaponsRanged`, `ApparelArmor`, `CorpsesHumanlike`, `ApparelMisc`, `NeurotrainersSkill`, `Manufactured`, `WeaponsMelee`, `ArmorHeadgear`, `Books`, `ItemsMisc` |

## 3. Decision (scope admitted to Phase 3B)

### 3.1 Activation preconditions (all deterministic)

1. Steward unforbid flag ON (new flag, default OFF; added in 3B).
2. Day-0 plan inactive: the exact complement of `loop.py:115-121` (`day > 0` and `storage_exists`
   and `supplies_accessible` completed). While Day-0 runs, Day-0 owns unforbid.
3. A strategic things snapshot exists this run (`state.things` is not `None` and has been refreshed
   at least once), so every write has a before-state.
4. No hostiles: `state.derived.hostile_presence` false and `state.derived.under_attack` false.
5. Normal executor gates apply unchanged (dialog hold, paused-unknown, allowlist).

### 3.2 Target predicate

A thing id may appear in a Steward unforbid intent only if all hold:

| Rule | Detail |
| --- | --- |
| Forbiddable | `forbiddable_unforbid_target(row)` returns the id (`crashlanded.py:52-68`: strict `is_forbidden is True`, not corpse / chunk, integer id > 0) |
| Category allowlist | **every** category of the row is in `{ResourcesRaw, Leathers, Manufactured, Medicine}` — names observed live (§2). A category not observed live on the pinned build is never allowlisted by guess |
| Excluded | `Food*` (food LOCKED), `Weapons*` (actions_equip LOCKED path), `Apparel*` / `Armor*` (tainted state unreadable), `Artifacts`, `Neurotrainers*`, `Books`, `ItemsMisc`, `Corpses*`, `Chunks`, `StoneChunks` |
| Geometry | `position` within a fixed Manhattan radius of the living-colonist centroid; initial constant 40 cells (the existing hunt radius, `src/rimplayer/planner/capability_router.py:205`) |
| Not leased | id not under a Steward manual-touch lease (§4.5) and not in the Steward stuck set |
| Not contested | id not in the `thing_ids` of any stronger `set_forbidden` intent in the same cycle |

### 3.3 Direction

Unforbid only (`forbidden: False`). The Steward never forbids. A test pins this.

### 3.4 Rate bounds

- At most 1 Steward unforbid intent per evaluation, at most 10 ids per intent.
- Evaluation at most once per 2,500 ticks; intent `cooldown_game_ticks=2500`.
- Per thing id: at most 2 unforbid submissions per run (second only after a no-flip confirmation);
  then the id joins the stuck set (same pattern as Day-0, `crashlanded.py:295-307`).

### 3.5 Intent and decision record

- `ActionIntent`: source `steward`, `Priority.P9_OPTIONAL`, kind / semantic `set_forbidden`,
  `ActionClass.IMMEDIATE`, no `target_pawn_ids`, key `steward:unforbid:{digest}:n{attempt}`.
  Goes through `ActionExecutor` only; Steward never imports transport.
- `StewardDecision(rule_id="STEWARD-UNFORBID-01", target=[thing ids], evidence={snapshot tick,
  categories, distance, is_forbidden}, desired_effect="is_forbidden false", owning_commitment_id=None)`,
  stored separately from Council prose.

## 4. Ownership (§33 questions / ADR-006 fields)

### 4.1 Who owns it today?
Day-0 (NORMAL) during Day-0; production hunting-equip (actions_equip LOCKED) for weapons under a weapon
alert; nobody after Day-0 for other items.

### 4.2 Is the domain locked?
Item hygiene is not a §13 locked domain. The two locked neighbours are excluded by scope: weapons
(`actions_equip`) and food stacks (`food`). No locked module is edited.

### 4.3 Can the Steward act?
Yes, only inside §3.

### 4.4 Who vetoes?
Every stronger tier (`STEWARD_OWNERSHIP_TABLE.md` §3.3): lifecycle holds and executor gates; any P1–P8
`set_forbidden` intent on an overlapping id in the same cycle (Day-0, equip); hostile presence; the
operator via the manual-touch lease; the Steward's own breaker.

### 4.5 How is override leased?
The arbiter has no target-scoped lease (table M5), so the lease is Steward-local:
- After a Steward unforbid of id X reads back `VERIFIED_EFFECT`, if any later snapshot shows X
  `is_forbidden True` again, the Steward records `STEWARD_MANUAL_TOUCH` (operator, game or another
  controller re-forbade it) and leases X for the rest of the run: X is never unforbidden again by the
  Steward.
- A Steward write that does not flip is confirmed twice, then X is stuck for the run.

### 4.6 What readback proves effect?
Fresh post-write `GET /api/v1/map/things` row for each id with `is_forbidden false` →
`outcome_class=VERIFIED_EFFECT`. `SUBMITTED_UNVERIFIED` or `NO_EFFECT` counts against §4.7.

### 4.7 What causes rollback?
Disable the chore (flag OFF) on any of (§39):
1. a Steward write lands on an excluded category or outside the radius (predicate bug);
2. any id flips more than once because of the Steward (oscillation), or the Steward re-touches a leased id;
3. Steward `NO_EFFECT` share above 10% of its delivered writes in a run, or any Steward
   `SUBMITTED_UNVERIFIED` after preconditions hold (no-effect rate rises);
4. a non-Steward `set_forbidden` reaches `CIRCUIT_OPEN` after Steward failures (fights Day-0 / equip);
5. a survival-critical regression attributable to hauling triggered by Steward unforbid;
6. the chore needs any route, field or category not verified live (guessed endpoint).

Rollback = flag OFF, then revert the 3B commits. No schema migration; Steward decision rows stay as history.

## 5. Arbitration requirements for 3B

- Rank `P9_OPTIONAL` (unused in production today, so no existing emitter changes rank).
- Same-direction only, so no oscillation against Day-0 / equip is possible from the Steward side.
- **Breaker isolation (table M6):** the arbiter breaker is per kind and shared across sources
  (`src/rimplayer/arbiter.py:9-17,109-111`). 3B must key Steward breakers by source (for example
  `steward:set_forbidden`) so Steward failures can never open `CIRCUIT_OPEN` for Day-0 / equip. This is an
  `arbiter.py` change under NORMAL change control and needs its own test.

## 6. Tests required in Phase 3B

Offline:
- predicate: forbiddable + allowlisted + in radius → included; each exclusion (food, weapons, apparel,
  armor, artifacts, books, misc, chunks, corpses, unknown category, `is_forbidden` False / None / "true",
  non-int / ≤0 id, out of radius) → excluded;
- activation: no intent while Day-0 plan is active, while hostiles are present, or before the first
  things snapshot;
- direction: every body has `forbidden: False`;
- bounds: ≤10 ids, ≤1 intent per 2,500 ticks, ≤2 submissions per id;
- lease: re-forbidden after `VERIFIED_EFFECT` → never re-emitted; stuck after 2 no-flip confirmations;
- contest: overlap with a same-cycle Day-0 / equip intent → id dropped;
- breaker: 5 Steward failures do not change `decide()` for a Day-0 / production `set_forbidden`;
- architecture guard: Steward package banned from transport / observer-write imports; flag default OFF
  gives byte-identical intent lists.

Live (one bounded micro-run, disposable `gateb_frozen_base` copy, ActionExecutor only, hands-off):
- after Day-0 completes, the harness forbids one `Leathers` stack near the colony via ActionExecutor
  (the LP-01 forbid, an allowlisted semantic) → the Steward unforbids it → `VERIFIED_EFFECT`;
- the harness re-forbids it → the Steward records `STEWARD_MANUAL_TOUCH` and does not unforbid again;
- restore; guards (normal profile hash, 0 bypass, pinned build) clean.

## 7. Consequences

- Admission is about safety, not value: expected volume is a few writes per game-day
  (`PHASE_3A_SUMMARY.md` §3). The operator may reasonably choose not to build it.
- Food-stack and weapon unforbid stay with their locked owners. Extending the Steward to them needs:
  a food thaw (scope: Steward unforbid of `Food*` categories, interplay with the food reflex and
  `logistics.no_forbidden_food`) and an actions_equip thaw (scope: Steward unforbid of `Weapons*`
  outside the hunting-equip trigger).
- Re-lock / withdrawal: this approval lapses if the RIMAPI build identity changes from the pinned
  1.10.0 DLL (sha `daa5163c…7304`), if a Day-0 change makes Day-0 unforbid run after Day-0, or if the
  operator requires every `StewardDecision` to carry a live commitment.

## 8. Phase 3B implementation record

- Code: `src/rimplayer/steward/unforbid.py` (`UnforbidRule`, rule id `STEWARD-UNFORBID-01`), orchestration
  `steward/runtime.py` (`Steward`, `build_steward`, `day0_plan_active` = exact complement of the loop's Day-0
  condition), core `steward/core.py` (`StewardDecision`, `RuleGuard` cadence + per-rule breaker at 3
  consecutive sent-but-unverified results, telemetry). Loop hook: Steward intents are appended after every
  other emitter of the cycle and before `sort_intents`; `note_result` after each execute. Both guarded by
  `self.steward is not None` (flag OFF → no Steward object).
- §5 breaker isolation: `arbiter.breaker_key` returns `steward:{kind}` for source `steward`.
- Decision store: additive `steward_decisions` table (ledger), `result` / `outcome_class` written back.
- Lease detail: an id is "verified" after a `VERIFIED_EFFECT` result or when a later snapshot reads it
  `False`; a verified id read `True` again → `STEWARD_MANUAL_TOUCH` + lease. A sent id still `True`
  ≥ 3,000 ticks after the write is one no-flip confirmation; after 2 submissions it is `STEWARD_STUCK`.
- Tests: `tests/unit/test_steward_unforbid.py`, `tests/unit/test_steward_core.py`.
- Live acceptance: `artifacts/steward_3b/` (see `PHASE_3B_SUMMARY.md`).

### 8.1 Live acceptance (2026-09-30): **PASS_WEAK_TPS**

Scenario `v21_base_worktable` (the ablation save, not `gateb_frozen_base`: it is the pinned 3B scenario),
disposable copy, flag ON (bills OFF), hands-off controller 15 min, harness `scripts/steward_3b/forbid_probe.py`
(own ledger, source `steward_accept_probe`, ActionExecutor only). Guards before/after all true (profile, .env,
src tree, git head, pinned DLL, base saves, ModsConfig order). Machine throttled: TPS gate 46.3 (re-measure),
in-run 49.0 ticks/s → **weak evidence**; upgrade to PASS needs one re-run at ≥ 300 ticks/s.

Run `artifacts/steward_3b/20260930_020637_accept_unforbid` (controller at `177e5ae`):

| Tick | Event |
| --- | --- |
| 443608 | Steward stands down: `day0_active` (Day-0 unforbid of 7 ids at 444340, `VERIFIED_EFFECT`) |
| 455881 | `RULE_ACTIVE` (Day-0 plan complete, no hostiles) |
| — | harness forbids `Silver` ×500 (`ResourcesRaw`, 16 cells from the colonist centroid), `VERIFIED_EFFECT` |
| 458701 | Steward `PROPOSED` `set_forbidden` `[11286]` `forbidden:false` → executed at 459529 `SUCCESS` / `VERIFIED_EFFECT`; independent read `is_forbidden: false` |
| — | harness re-forbids (simulated player), `VERIFIED_EFFECT` |
| 461701 | `STEWARD_MANUAL_TOUCH` `[11286]`; no further Steward proposal for the id in the 90-s observation (1 → 1); still forbidden |
| — | harness restores (unforbid), `VERIFIED_EFFECT` |

Steward totals: 2 evaluations, 1 proposed, 1 sent, 1 verified, 0 no-effect, 0 rejected, 0 stuck, breaker
not tripped.

Earlier attempts, same scenario (kept for the record, not failures of the rule):
`20260930_012830_accept_unforbid` — Day-0 plan active ~6.5 controller-minutes, then a hostile stayed on the
map for the rest of the run (both designed stand-downs), `STEWARD_NOT_ACTIVE`;
`20260930_014732_accept_unforbid` — `RULE_ACTIVE` at 461799, but the harness's "Day-0 quiet" check also
counted Day-0 `equip` retries and timed out one second later (harness fixed in `177e5ae`); the Steward made
0 writes afterwards because nothing eligible was forbidden (correct).

Observation relevant to value: on this save the Day-0 plan stays active for 6–10 controller-minutes at
~46 ticks/s (≈ 11–25k ticks) and performs the only unforbids needed; the Steward acted only on the
harness-forbidden stack. Expected volume on this scenario is ≈ 0 writes per run unless something is
forbidden after Day-0.
