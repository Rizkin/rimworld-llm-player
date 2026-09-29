# ADR-V2_1-STEWARD-BILLS-02 — Steward stock target for the controller's simple-meal bill (scoped food thaw)

| Field | Value |
| --- | --- |
| Status | **REJECTED AT LIVE ACCEPTANCE** (2026-09-30, §9). Code stays behind flag `steward_bills_enabled`, default OFF, and is not part of the Phase 3B ablation ON arm. Was: ACCEPTED (operator GO 2026-09-29) subject to §7 |
| Supersedes | `ADR-V2_1-STEWARD-BILLS-01` (DEFERRED) for the one chore in §3 only; everything else in BILLS-01 stays DEFERRED |
| Rule id | `STEWARD-BILLS-02` |
| Parent rules | ADR-V2.1-004/005/006, spec §15 "Bills/stock", §16 A, §33, §38, §39; `STEWARD_OWNERSHIP_TABLE.md` §2.5 and §3 |
| Locked domain | `food` (`CHANGE_POLICY=LOCKED`). This ADR is the explicit scoped thaw BILLS-01 §5.3 asked for (§4). No locked module is edited: `food_thaw.py`, `production.py`, `playbooks/crashlanded.py` and `planner/*` are imported read-only |
| Flag | `steward_bills_enabled` (`Settings`, env `STEWARD_BILLS_ENABLED`), **default OFF** |
| Baseline | `main` @ `7b5488a` |

## 1. Context

- The controller creates exactly one kind of meal bill: `CookMealSimple`, `repeat_mode="Forever"`.
  Day-0 (`crashlanded.py` `day0:simple-meal`, when no bill is present) and Needle `increase_meal_production`
  (behind `needle_meal_bill_enabled` + `food_thaw_02_enabled`, only when no meal bill is present).
- Nobody ever edits it afterwards: there is no `bill_update` emitter in `src/rimplayer` (grep, `7b5488a`).
  A `Forever` bill keeps a cook at the stove whenever ingredients exist, regardless of how many meals are
  already stored, so meals pile up and spoil while that pawn could do other work.
- BILLS-01 §5 re-evaluation requirements and their status:
  1. SS-FIX-06/09 bill DTO wire names: **done** (`5216293`, query `building_id` + `bill_id`).
  2. Live add → update → suspend → remove, each `VERIFIED_EFFECT`: **done**, LP-03b `run_bill_174627`
     at 359.3 ticks/s (`artifacts/worktable_bill_probe/20260929_171829/RECORD.md` §3).
  3. Scope split / food thaw for meal-bill counts: **this ADR** (§4).
  4. Needle meal-bill building-target gap (B-C10): **done** behind `food_thaw_02_enabled` (FOOD-THAW-02,
     controller picks the table). This rule does not depend on that flag: it finds the bill from reads.

## 2. Verified facts (no guessing)

| Fact | Status | Evidence |
| --- | --- | --- |
| `PUT /api/v1/buildings/bill/update` with query `building_id`+`bill_id` changes the bill | **VERIFIED_LIVE** (`repeat_count` 1 → 2) | LP-03b, `EVIDENCE/LIVE_SHAPES.json` |
| Fresh `GET /api/v1/buildings/bills?building_id` returns the full `BillDto` incl. `repeat_mode`, `target_count`; the executor reads it before and after the write and the verifier matches `load_id == bill_id` | **VERIFIED_LIVE** | LP-03b; `verification.py` `_bill_target_effect`; `tests/unit/test_bill_target_readback.py` |
| `UpdateBill` → `ApplyRequestFields`: `repeat_mode` via `DefDatabase<BillRepeatModeDef>.GetNamed(name, false)` (a miss silently keeps the old mode); `targetCount` set when present | **VERIFIED_BINARY** | pinned DLL IL `BillService::ApplyRequestFields` IL_000F–IL_0069 |
| `"TargetCount"` / `"Forever"` / `"RepeatCount"` are the Core `BillRepeatModeDef` defNames; the DTO echoes the defName | VERIFIED_LIVE for `RepeatCount` (row read); `TargetCount` first proven live by §7 | LIVE_SHAPES rows; `BillUpdateRequest.repeat_mode` Literal (`5216293`) |
| `bill_update` is allowlisted (`BillUpdateRequest` + `BillTargetQuery`, `extra="forbid"`, integer ids) | code | `authorization.py` |

The body `{repeat_mode:"TargetCount", target_count:N}` uses only allowlisted fields. The verifier compares
both fields, so a silent `GetNamed` miss (mode unchanged) reads back `NO_EFFECT`, never success.

## 3. Decision (scope admitted to Phase 3B)

### 3.1 Target

Exactly one bill per evaluation: on the meal work tables of the controller's own `/map/work-tables` read
(`ElectricStove > FueledStove > Campfire`, lowest id — the FOOD-THAW-02 order), the first table whose bills
were read, its `CookMealSimple` row with the lowest `load_id`.

### 3.2 Ownership test (the Steward only edits what the controller wrote)

| Row state | Steward action |
| --- | --- |
| `repeat_mode == "Forever"` and never written by the Steward this run (controller default) | may convert (§3.3) |
| `repeat_mode == "TargetCount"` and `target_count` equals the Steward's last verified write | may re-target when the colonist count changed (§3.4) |
| written by the Steward, now anything else | `STEWARD_MANUAL_TOUCH`: bill leased for the run, never touched again |
| anything else (`RepeatCount`, a foreign `TargetCount`, another recipe, `suspended`) | never touched |

State is per controller process: after a restart a Steward-written `TargetCount` bill is "foreign" and left alone.

### 3.3 Desired effect

`{repeat_mode: "TargetCount", target_count: N}`, `N = clamp(4 × living_colonists, 4, 40)`.
Design constant (not a game fact): about two game days of simple meals. Only `bill_update`; the Steward never
adds, deletes or suspends a bill, never changes recipe, store mode, ingredients or pawn restriction.

### 3.4 Preconditions (all deterministic, from cached reads)

1. Flag ON.
2. No hostiles (`hostile_presence` and `under_attack` false).
3. No food pressure (`production.food_pressure_active(state)` false). Under food pressure the Steward yields:
   it writes nothing. A `TargetCount` bill still cooks whenever stock is below `N`.
4. Work-table read and a bills read of the chosen table exist; `living_colonists ≥ 1`.
5. Not contested: no stronger same-cycle `bill_*` intent on the same building.
6. Re-target only: the colonist count is the same at two consecutive evaluations.

### 3.5 Loop prevention

- Evaluation ≤ once per 2,500 ticks; intent `cooldown_game_ticks=2500`.
- Per bill: ≥ 7,500 ticks between writes; ≤ 4 writes per run.
- Per (bill, N): ≤ 2 sent-but-unverified attempts, then the bill is `STEWARD_STUCK` for the run.
- Oscillation: a target equal to a value written within the last 60,000 ticks is not written.
- Rule breaker: 3 consecutive sent-but-not-verified results → rule off for the run.
- Arbiter breaker is source-scoped (`steward:bill_update`), so Steward failures never block Day-0 / Needle.

### 3.6 Intent and decision record

- `ActionIntent`: source `steward`, `P9_OPTIONAL`, kind / semantic `bill_update`, `IMMEDIATE`, no
  `target_pawn_ids`, key `steward:bill-target:{building_id}:{bill_id}:{N}:n{attempt}`.
- `StewardDecision(rule_id="STEWARD-BILLS-02", target={building_id, bill_id}, evidence={repeat_mode,
  target_count, living_colonists, food_days, owned}, desired_effect="repeat_mode TargetCount, target_count N",
  owning_commitment_id=None)` in the additive `steward_decisions` table; result and outcome class are written
  back after execution.

## 4. Scoped food thaw

`food` stays LOCKED except for this one clause:

> The Steward may issue `bill_update` with body `{repeat_mode: "TargetCount", target_count: N}` on the
> controller-created `CookMealSimple` bill, under §3.2–§3.5. No other food behaviour changes: the food
> reflex, the production food chain, Day-0 meal bill creation, FOOD-THAW-01/02 and Needle food tools are
> untouched, and none of their modules is edited.

## 5. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Nobody edits a meal bill after creation |
| Is the domain locked? | Yes (`food`); scoped thaw §4 |
| Can the Steward act? | Only inside §3 |
| Who vetoes? | Every stronger emitter (P9); same-cycle `bill_*` on the table; food pressure; hostiles; the operator via the manual-touch lease; the rule breaker |
| How is override leased? | Steward-local `(building_id, bill_id)` lease (arbiter has no target lease, table M5) |
| What readback proves effect? | Fresh `GET /buildings/bills?building_id` row `load_id == bill_id` with `repeat_mode == "TargetCount"` and `target_count == N` → `VERIFIED_EFFECT` |
| What causes rollback? | §6 |

## 6. Rollback triggers

Flag OFF, then revert, on any of:
1. a Steward write lands on a bill §3.2 does not allow (not controller-created, leased, other recipe);
2. oscillation: the same bill changes more than 4 times in a run, or a leased bill is re-touched;
3. any Steward `bill_update` with `NO_EFFECT` / `SUBMITTED_UNVERIFIED` after preconditions hold;
4. a non-Steward `bill_*` reaches `CIRCUIT_OPEN` after Steward failures;
5. a survival-critical food regression attributable to the target (for example starvation with raw food
   stored and a satisfied `TargetCount` bill);
6. the chore needs any route or field not verified live.

## 7. Live acceptance (one bounded micro-run)

Disposable `v21_base_worktable` copy, flag ON, ActionExecutor only, hands-off, ≤ 15 min controller budget:
- the controller's meal bill (Day-0 `Forever`) is read; the Steward converts it → `SUCCESS` +
  `VERIFIED_EFFECT` with `repeat_mode == "TargetCount"`, `target_count == N` in the fresh readback;
- no further Steward write on that bill while the colonist count is unchanged; 0 Steward `NO_EFFECT`;
- guards clean (normal profile hash, pinned DLL, base sha unchanged), ticks/s recorded (< 300 = weak).

If `TargetCount` does not read back (`GetNamed` miss or DTO mismatch) the chore is REJECTED and removed.

## 8. Tests

`tests/unit/test_steward_bills.py` (ownership, target, yields, contest, bounds, lease, stuck, oscillation,
executor path with live row shapes) and `tests/unit/test_steward_core.py` (flag default OFF, loop hook guarded,
source-scoped breaker, architecture guard, ADR registry, decision store).

## 9. Live acceptance record (2026-09-30): REJECTED

Two bounded runs on disposable `v21_base_worktable` copies (base sha verified, isolated profile, flag ON,
hands-off, 15-min controller budget, clean stop, guards clean). Environment: the machine was throttled to
~46 ticks/s for every agent from about 23:55 local (displays asleep), so both runs are **weak evidence**
(< 300 ticks/s); the rejection does not depend on speed.

| Run (`artifacts/steward_3b/…`) | Ticks/s | Result |
| --- | --- | --- |
| `20260930_004228_accept_bills` (§7 as written) | pre 46.0, in-run 41.9 | No `CookMealSimple` bill ever existed (stove 35200 `bills: []` at the end); 0 Steward rows |
| `20260930_010853_accept_bills_probe` (harness creates the bill) | pre 46.0, in-run 57.9 | Harness `bill_add` Forever on 35200 read back (`load_id` 0, `Forever`, `target_count` 10); 0 Steward rows in 300 s; harness deleted the bill (`VERIFIED_EFFECT`) |

Findings:

1. **No managed object in the default configuration.** Day-0 (`crashlanded.py` l.205–235) and Needle
   `_increase_meal_production` look for the stove with `b.get("def_name")` on `state.buildings`, but live
   `/api/v1/map/buildings` rows carry `def` / `type` (the observer stores them unchanged). The Day-0
   `day0:simple-meal` bill is therefore never emitted live; no controller-created `bill_add` exists in any
   ledger on disk. Only the FOOD-THAW-02 path (flag-gated, Needle choice under food pressure) can create it.
   §1 "The controller creates exactly one kind of meal bill" is true in code, false in live play.
2. **Precondition never met on the pinned scenario.** With a bill present, the rule stood down every
   evaluation on §3.4.3: RimWorld's `Low food` alert ("Days worth of food in storage: 0") was active the whole
   run, so `food_pressure_active` is true. The colony in `v21_base_worktable` is permanently in that state
   over a 15-min horizon, so the chore can never act there.
3. **Ownership signal is weak.** "`Forever` + not written this run" also matches a player-made bill; with no
   controller path creating the bill (finding 1), every `Forever` bill seen live would be a foreign one.

§16 admission therefore fails on PRECONDITIONS (never satisfiable on the evaluation scenario) and OWNER
(managed object not created by the controller). `TargetCount` readback remains **unproven live** (§2 row 4).

Re-admission needs: a thaw of the Day-0 / Needle stove lookup (`def` key; HIERARCHY-THAW-05 item 4 /
FOOD-THAW-02 OQ-3), a controller-side record of the bills it created (so ownership is not inferred from
`repeat_mode`), and a scenario without standing food pressure. Harness for a re-run:
`scripts/steward_3b/bill_target_probe.py` (`run_steward.py --mode accept-bills`).

Side observation (not acted on): the harness `bill_add` classified `NO_EFFECT` although an independent GET
right after showed the bill; `bill_add` is not in the observer's `BILL_READBACK_SEMANTICS`, so its readback is
not bill-specific.
