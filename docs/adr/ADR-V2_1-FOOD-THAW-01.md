# ADR-V2_1-FOOD-THAW-01 — Scoped food thaw: food reflex work-priority guard (SS-FIX-04)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (operator-authorized, 2026-09-28) — scoped thaw; authorizes the SS-FIX-04 code change + tests only, and only after a separate implementation GO ("GO outcome fixes") |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), spec §38 ("a locked domain is modified without ADR" is a global stop) |
| Locked domain | `food` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13) |
| Blockers | `B-SILENT-SUCCESS` (amplifier `AMP-FOOD-GUARD`), interacts with `B-WORK-PRIORITY-MODE` |
| Fix id | `SS-FIX-04` in `artifacts/silent_success_investigation/20260928_175443/PROPOSED_FIXES.json` |
| Baseline | `main` @ `50ce962` (= `origin/main`) |

## 1. Context

The food reflex asks for food labour by writing work priority 1. Its "already done" guard lives in
`src/rimplayer/production.py` → `food_priority_works_for_pawn` → inner `allowed()`:

```text
# B024/B025: do not rewrite a priority already at the desired value.
if _work_priority_value(pawn, work) == 1:
    return False
```

`src/rimplayer/reflexes.py` → `reflex_intents` (food block) emits one `set_work_priority`
`{id, work, priority: 1}` per returned work, every observation while `food_pressure_active(state)` holds
(source `reflexes`, `Priority.P4_FIRE_STARVE_TEMP`, `idempotency_key=f"foodcrit:{pawn_id}:{work}"`,
`claim_ownership=False`).

The silent-success investigation (`silent_success_investigation/20260928_175443`, read-only) found:

- On the Gate B base save `PlaySettings.useWorkPriorities` is false (element absent, scribe default
  false). In that "simple" mode every present work row reads **3**, so the `== 1` guard can never fire.
- The reflex therefore re-emits `Hunting/Cooking/Hauling/Growing = 1` on every observation for as long as
  food pressure lasts. The only throttle is the arbiter idempotency key
  (`arbiter.DEFAULT_IDEMPOTENCY_TTL_TICKS = 60000`), which is not a game-state check.
- Gate B (61 ledgers): 14,514 `set_work_priority` intents (all sources, 15,651 of 16,596 intents came
  from reflexes) were suppressed as `UNCHANGED` by that key; the food reflex chain delivered **565**
  writes that changed nothing (Hunting 496, Growing 69), all logged SUCCESS / `SUBMITTED_UNVERIFIED`
  (`PRODUCTION_RELIANCE.json`).
- Absent rows are not always "disabled": RIMAPI also omits work types the pawn is incapable of, so
  posts to them are `GAME_REJECTED` (Cooking 36, Growing 10; `AMP-INCAPABLE-INVISIBLE`).

## 2. Verified game semantics (not guessed)

Source precedence: RIMAPI 1.10.0 / Assembly-CSharp IL (`EVIDENCE/il_game_pawn_worksettings.txt`,
`il_rimapi_pawnhelper_getworkpriorities.txt`, `il_game_scribe_defaults.txt`), the Gate B base save
(`SAVE_SETTINGS_SCAN.json`) and the prior live write probe (`dialog_thaw_probe/20260928_164121`).

| Fact | Evidence |
| --- | --- |
| `Pawn_WorkSettings.SetPriority` stores the raw value in both modes | VERIFIED_BINARY |
| `GetPriority` returns 3 for any stored value > 0 when the pawn is humanlike and `useWorkPriorities` is false; otherwise it returns the stored value | VERIFIED_BINARY |
| Job selection (`CacheWorkGiversInOrder`, `WorkIsActive`) uses `GetPriority`, so in simple mode ranks do not change behaviour; only 0 ↔ positive does | VERIFIED_BINARY |
| RIMAPI `PawnHelper.GetWorkPriorities` emits only rows with `GetPriority > 0`; an absent row is 0 **or** incapable | VERIFIED_BINARY + VERIFIED_LIVE_PRIOR |
| RIMAPI rejects priority ≠ 0 onto an incapable (`WorkTypeIsDisabled`) type and values outside 0..9 | VERIFIED_BINARY |
| No RIMAPI 1.10.0 route reads or writes `useWorkPriorities` | VERIFIED_BINARY (no reference in full IL) |
| Pawn 670 stores ranks 1/2/4 in `gateb_frozen_base`, every live row reads 3 | VERIFIED_SAVE + VERIFIED_LIVE_PRIOR |
| In manual mode the readback equals the stored rank (so writing 1 reads back 1) | Follows from the `GetPriority` branch (VERIFIED_BINARY) but **never observed live** → INFERENCE_TO_TEST; the manual-mode live micro-run in §6 is what proves it |

## 3. Interaction with the operator's manual-priorities decision

The operator decided (2026-09-28) to turn on manual priorities (`useWorkPriorities=true`) in a **new base
save** (pending operator action in the RimWorld UI; RIMAPI cannot set it). After that:

- Ranked writes start taking effect. Stored ranks already in a save become live (latent drift, e.g. pawn
  670's 1/2/4).
- On the manual save the `== 1` guard is *correct* for present rows; on the simple save it never fires.
- The wording of SS-FIX-04 in `PROPOSED_FIXES.json` ("row present = satisfied") is correct only in simple
  mode. Applied on a manual save it would never raise a rank-3 hunter to 1. **This ADR supersedes that
  wording:** the fix must be correct in both modes, and the Gate B base save (simple) stays in use for
  comparison, so both modes will coexist.

## 4. Decision

Thaw `food` for exactly one behaviour: the "does this food work still need a write?" decision used by
the food reflex.

### 4.1 Required guard semantics

`needs_write(pawn, work)` is evaluated after the existing `refused_works` and `work_type_blocked`
checks, which keep precedence and are unchanged.

| Readback for (pawn, work) | Simple-equivalent | Manual-observed |
| --- | --- | --- |
| Row absent (0 or incapable) | write 1 (enable). An incapable type is `GAME_REJECTED` once and then refused through the existing `refused`/`blocked` path | same |
| Row present, reads 1 | satisfied, no write | satisfied, no write |
| Row present, reads 2–4 | impossible in simple mode on a humanlike pawn (it would itself prove manual mode) | write 1 (raise the rank) |
| Row present, reads 3 | satisfied, no write (writing a rank is inert) | write 1 (raise the rank) |

A satisfied work falls through to the next step of the existing chain (cook + haul → hunt → grow),
exactly as today. The chain order, the food-pressure trigger and the availability predicates are
unchanged.

### 4.2 Mode determination (no guessing)

- **Manual-observed** only when, in the current observation, at least one *present* work row of a
  humanlike free colonist reads a value other than 3. In simple mode `GetPriority` cannot return
  anything but 3 for a present row on a humanlike pawn (VERIFIED_BINARY), so such a row proves manual
  mode. Rows from pawns that the readback cannot establish as humanlike colonists are not evidence.
- **Simple-equivalent** otherwise (all present rows read 3, or no rows). On a real manual save where
  every rank is still 3 this is lossy (food does not raise to 1), but it never loops and never lowers a
  rank. Once any rank becomes non-3 (for example after the day-0 policy writes its ranks) the guard
  switches to manual semantics.
- No other mode source is authorized: no save-name or config heuristics, no operator flag, no probe
  write to discover the mode, no new RIMAPI route and no bridge route. Reading or writing
  `useWorkPriorities` remains an interface gap (`B-WORK-PRIORITY-MODE`).

### 4.3 Bounded emissions (independent of the arbiter)

- In both correctly identified modes the reflex terminates by state convergence: an effective write
  makes the next readback satisfy the guard (simple: absent → reads 3; manual: r → reads 1).
- Back-stop for a mis-inference or an unexpected no-op: when a delivered food write leaves the readback
  unchanged once the colonist snapshot has refreshed, that (pawn, work) pair must not be emitted again
  for the rest of the food-pressure episode. Termination must not depend on
  `DEFAULT_IDEMPOTENCY_TTL_TICKS`. The back-stop is deterministic, is fed through the existing
  `refused` / `blocked` input of `reflex_intents` (or an equivalent pure input), and never bypasses
  `ActionExecutor`.

### 4.4 Feasibility semantics preserved

`food_candidate_feasibility` uses `food_priority_works_for_pawn` to decide
`blocked` / `FOOD_BLOCKED_NO_FEASIBLE_SOURCE`. "Work already satisfied" must not become "no feasible food
labour". Its outputs must stay the same as before the fix for any observation where a capable food work
type exists (present or absent), which means feasibility uses a "capable food labour exists" predicate
separate from `needs_write`.

### 4.5 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/production.py` | `food_priority_works_for_pawn` (inner guard), `_work_priority_value` (may return richer row info), new private pure helpers for mode inference / `needs_write`, `food_candidate_feasibility` only to preserve §4.4 |
| `src/rimplayer/reflexes.py` | food block of `reflex_intents` only, to pass the mode / back-stop inputs; intent `source`, `priority`, `kind`, `semantic`, body shape, `idempotency_key` format and `claim_ownership` unchanged |
| Back-stop feed (`loop.py` / `playbooks/crashlanded.py` `note_result`, both `CHANGE_POLICY=NORMAL`) | only what §4.3 needs |
| `tests/` | new `tests/unit/test_food_thaw_guard.py`; update tests in `tests/unit/test_scenario_food.py` only where they pin the old `== 1` simple-mode behaviour |

**Not authorized (food stays LOCKED):** `food_pressure_active`, the chain order, `cooking_infrastructure_available`,
`hunting_labour_available`, `growing_labour_available`, harvest / hunt / expand-crop intents,
`growing_zone_create` (SS-FIX-06), `_hunting_equip_intents` (governed by `ADR-V2_1-EQUIP-THAW-01`),
bills, food qualification scenarios, and any change to `verification.py`, `mutation_outcome.py`,
`authorization.py` or `models.py`. SS-FIX-01..03 are separate, non-locked fixes. Note: SS-FIX-01's
proposed binary precheck ("positive value onto a present row = `ALREADY_SATISFIED`") has the same
manual-mode flaw and must be mode-aware under its own GO; this ADR does not authorize it.

**This ADR authorizes the scoped code change and its tests only, after a separate implementation GO
("GO outcome fixes").** It does not authorize any other production behaviour change, any live run
beyond the re-evidence in §6, or any change to how other emitters (fire reflex, day-0 policy, medical,
Needle, temperature) write work priorities.

## 5. Ownership (ADR-006 fields)

### Current owner

- Decision: `production.food_priority_works_for_pawn` (guard `_work_priority_value(...) == 1`).
- Emitter: `reflexes.reflex_intents` food block (source `reflexes`); intents reach RimWorld only via
  `ActionExecutor` (`set_work_priority`, `POST /api/v1/colonist/work-priority`, `WorkPriorityRequest`).
- Also consumed by `production.food_candidate_feasibility` (blocker) and the food qualification scenario.

### Proposed responsibility

- Same owner and emitter. The guard decides `needs_write` per §4.1–§4.3, so the reflex emits a food
  write only when the readback shows it will change something under the effective mode, and at most once
  per unchanged pair per food-pressure episode.

### Arbitration priority

- Unchanged: `Priority.P4_FIRE_STARVE_TEMP`, `claim_ownership=False`, key `foodcrit:{pawn_id}:{work}`
  with the arbiter's 60,000-tick TTL. P3 medical still outranks P4 food (`test_24`). The fix only reduces
  how many intents are proposed; it does not reorder anything.

### Override semantics

- `refused_works` / `work_type_blocked` keep precedence over the guard.
- Other emitters are unaffected: Needle / Council (hierarchy LOCKED), medical, day-0 policy and fire
  reflex keep their own paths. The food guard never blocks or rewrites their intents.
- No new semantic, route, DTO or allowlist entry. Not exposed to Needle, cloud tools, Council or Grand.
- Operator override: none. To disable, roll back.

### Rollback

- Revert the implementation commit(s): restores the `== 1` guard and the old tests. No ledger migration,
  schema or config change is involved.
- Trigger rollback if any §6 criterion fails, if `food_candidate_feasibility` output changes for an
  observation with a capable food work type, or if a food write is observed onto a pair that already
  satisfied the guard.

### Tests

Offline (all required before any live run):

- `tests/unit/test_food_thaw_guard.py`:
  - simple-equivalent: all present rows read 3 → no food write for present works; absent capable →
    exactly one write of 1;
  - absent incapable: one `GAME_REJECTED`, then refused, never re-emitted;
  - manual-observed: Hunting 3 with another row ≠ 3 → write Hunting 1; Hunting 1 → skip and fall through
    (existing `test_29` semantics kept);
  - mode inference: one non-3 row on a humanlike colonist flips to manual; all-3 stays simple; rows from
    non-humanlike / unknown pawns are ignored;
  - **no re-emit loop**: 1,000 consecutive observations under sustained food pressure, readback updated
    per mode (simple 1 → reads 3, manual 1 → reads 1) → at most one emission per (pawn, work) in **each**
    `useWorkPriorities` mode;
  - **bounded emissions**: readback frozen (write has no effect) in manual-observed mode → emissions per
    pair bounded by a constant independent of the number of observations, asserted on `reflex_intents`
    directly (no arbiter);
  - feasibility preserved: `food_candidate_feasibility` `blocked` / `blocker` identical to the pre-fix
    output on simple, manual and no-capable-labour fixtures;
  - intent shape preserved: source, priority, key format, `claim_ownership=False`.
- Existing suites: `tests/unit/test_scenario_food.py` (incl. `test_24`, `test_25`, `test_29`),
  `tests/survival/test_p50_03_survival_closure.py`.
- Offline replay: run the new guard over the recorded base-save readback
  (`dialog_thaw_probe/20260928_164121/READBACKS/write_draft_full_readbacks.json`, same save sha as Gate B)
  → 0 food writes onto present rows.
- Gate: `ruff check .`, `mypy src/rimplayer`, `pytest -q` with no new failure against the baseline;
  the diff touches only the §4.5 files.

Live re-evidence: see §6.

### Re-lock condition

`food` returns to fully `LOCKED` (PROJECT_STATE §13 row updated, thaw closed) when any of:

1. the implementation is merged, all offline tests pass and both live micro-runs in §6 PASS → re-lock
   with the new evidence recorded;
2. any §6 criterion fails → roll back, then re-lock, and record the failure under `B-SILENT-SUCCESS`;
3. the operator declines or withdraws the implementation GO → re-lock with no code change;
4. RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before re-evidence;
5. the fix turns out to need an edit outside §4.5 → stop; a new ADR or an amendment is required.

## 6. Live re-evidence required before re-lock

One live micro-run per mode, each on a disposable copy, isolated profile and exact 8-mod order,
`ActionExecutor` as the only writer, hands-off (no operator input during the run), ≤ 15 min wall each:

| Run | Save | Mode |
| --- | --- | --- |
| M-SIMPLE | copy of `gateb_frozen_base` (sha `af6a572e…`) | simple (useWorkPriorities absent) |
| M-MANUAL | copy of the operator's new manual-priorities base save (sha recorded at creation) | manual |

PASS criteria per run:

- food pressure was actually observed; otherwise the run is `NOT_EXERCISED`, not PASS;
- every `foodcrit:` intent is justified by the readback at emission time (the pair failed the guard
  under the effective mode);
- no `foodcrit:` intent is emitted for a pair after its readback satisfies the guard (no ledger row for
  that pair, including rows suppressed as `UNCHANGED`);
- at most one delivered food write per (pawn, work) per food-pressure episode;
- M-MANUAL additionally: at least one food work raised from rank 2–4 to 1 reads 1 afterwards. This
  closes the §2 manual-readback inference. If no such case arises naturally, the manual-mode half is
  `NOT_EXERCISED` and the domain stays thawed-unverified (no re-lock claim of PASS);
- global stops (spec §38) clean: normal-profile hash unchanged, 0 `ActionExecutor` bypass, pinned RIMAPI
  build, no other locked domain touched.

Artifacts: `artifacts/food_thaw_evidence/<stamp>/` with per-run ledger extracts and a `CLOSEOUT.json`.

## 7. Consequences

- `food` stays `CHANGE_POLICY=LOCKED` for everything outside §4.5.
- `B-SILENT-SUCCESS` food amplifier (`AMP-FOOD-GUARD`) closes only after §6 PASS.
- `B-WORK-PRIORITY-MODE` stays open: the mode is still unreadable through RIMAPI; this ADR only infers
  it from readback evidence.
- The manual-priorities base save makes ranked writes from other emitters (fire reflex Firefighter = 1,
  day-0 ranks, medical, Needle) effective as well. Those behaviour changes are outside this ADR and are
  not re-evidenced by it.
