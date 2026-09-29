# ADR-V2_1-HIERARCHY-THAW-06 — Scoped hierarchy thaw: capable-pawn check for commitment-slot expansion

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29). Implemented behind the existing `needle_commitment_schema_enabled` flag (default OFF); live record §10 |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38, workspace rules "Single writer" / "No guessing API" / "Deny-by-default mutation" |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): the NEEDLE-SCHEMA-01 slot expansion (`planner/commitment_slots.py`) and its routing in `loop.py`, plus the THAW-03 commitment monitor wiring (`commitments/runtime.py`) |
| Issue | `ADR-V2_1-NEEDLE-SCHEMA-01` §15 item 3 (slot expansion targets a pawn whose work type is disabled) |
| Flag | `needle_commitment_schema_enabled` (existing; effective only with `commitments_enabled` + `commitment_actions_enabled`). No new flag |
| Evidence | `artifacts/night_run/20260929_220650/step1_commitments/` (rerun 2: `LINK_ROWS.json` ids 8 and 26, ledger `actions` rows at ticks 685426 and 1020003); `artifacts/manualprio_prep/20260928_202324/COLONISTS_DETAILED_PRE.json` (live `GET /api/v2/colonists/detailed` rows of the same save) |
| Baseline | `main` @ `7b5488a` |

## 1. Context

NEEDLE-SCHEMA-01 lets Needle pick `advance_commitment{target: Tn}`. The controller expands the bound
commitment into one existing routed proposal (`rebalance_work {emphasis: <work>}` or
`assign_backup_role {role: <work>}` for `workforce.work_type_covered`). The expanded proposal goes through
the unchanged `proposals_to_intents` → `capability_router._work_family`, which emits one P8
`set_work_priority` for every `state.living()` pawn. Neither the expansion nor the router asks whether the
pawn can do that work type.

Rerun 2 of night-run step 1 (`20260929_220650`, HEAD `45331d4`): population dropped 2 → 1 at tick 448249,
leaving Winnie (670). The Council committed `workforce.work_type_covered:Doctor` twice (ticks 684159 and
1000427). 16L chose `advance_commitment{target: T1}` both times; both expansions were EXPLICIT-linked and
wrote `{"id": 670, "work": "Doctor", "priority": 2}`; RIMAPI refused both ("Cannot set priority for disabled
work type Doctor on pawn Winnie", `GAME_REJECTED`). N3 failed on these two rows.

### 1.1 The existing reflex check, and why it alone does not catch this case

The reflexes' incapable-pawn check is `reflexes._work_blocked` (`src/rimplayer/reflexes.py:76`), a thin
wrapper over `work_policy.work_type_blocked` (`src/rimplayer/work_policy.py:126`, CTRL-001). It reads
`disabled_work_types`, `incapabilities` / `incapable_of` / `disabled_work`, and work rows with
`is_totally_disabled`.

Replaying it on the live detailed rows of the same save (`COLONISTS_DETAILED_PRE.json`, flattened by the
observer's `flatten_colonist_rows`) gives `work_type_blocked(Winnie, "Doctor") = False`:

- The live row has none of the incapability keys the check reads.
- RIMAPI's `PawnHelper.GetWorkPriorities` adds a `WorkPriorityDto` only when
  `Pawn_WorkSettings.GetPriority(def) > 0` (VERIFIED_BINARY, `runtime/scratch_night/rimapi_il_all.txt`
  `PawnHelper::GetWorkPriorities`). A disabled work type has priority 0, so it never appears as a row, and
  `is_totally_disabled` is never `true` on a listed row.

The same blind spot is why the Council candidate generator (`commitments/candidates._capable`, which also
calls `work_type_blocked`) offered the Doctor objective with one living pawn who cannot do it.

What the live row *does* carry is the skill record: `skills.Medicine = {totally_disabled: true,
permanently_disabled: true}` for Winnie (and `Construction`, `Mining`, `Cooking`, `Plants`, `Crafting` for
Speedy). RIMAPI fills `SkillDto.TotallyDisabled` from `SkillRecord.TotallyDisabled` and
`SkillDto.PermanentlyDisabled` from `SkillRecord.PermanentlyDisabled` (VERIFIED_BINARY, same IL dump). The
two pawns' work lists match these flags exactly: every work type whose only relevant skill is totally
disabled is missing from the list, and the game refused Doctor for Winnie live.

## 2. Decision

Scope: slot expansion and its routing only, behind `needle_commitment_schema_enabled`.

### 2.1 Capable pawn = reflex check + skill evidence

`commitment_slots.pawn_cannot_do(pawn, work)` is **true** when

1. `work_policy.work_type_blocked(pawn, work)` is true (the reflex check, reused unchanged), **or**
2. any skill in `WORK_TYPE_SKILLS[work]` has `totally_disabled` or `permanently_disabled` true on the
   pawn's `skills` row.

`WORK_TYPE_SKILLS` is the `relevantSkills` list of each WorkTypeDef in the installed game data
(RimWorld 1.5.4063: `Data/Core/Defs/WorkTypeDefs/WorkTypes.xml`, Biotech `Childcare`, Anomaly `DarkStudy`).
Work types without relevant skills (`Firefighter`, `Patient`, `PatientBedRest`, `BasicWorker`, `Hauling`,
`Cleaning`) use rule 1 only. A work type not in the table uses rule 1 only.

Direction of the error: rule 2 can only *remove* pawns. A wrong "cannot" costs one skipped P8 write (and,
at worst, a `NO_CAPABLE_PAWN` block that clears when the evidence changes, §2.3); it can never cause a
write. That is the deny-by-default side.

`work_policy.py`, `reflexes.py`, `production.py`, `temperature_safety.py` and `commitments/candidates.py`
are **not** changed: the skill clause is not added to `work_type_blocked` itself, so every existing caller
(and flag-OFF behaviour) is byte-identical. Folding rule 2 into CTRL-001 for reflexes and candidate
generation is a separate decision (§9 Q1).

### 2.2 Skip incapable pawns (routing)

`commitment_slots.capable_pawn_ids(state, work)`: ids of `state.living()` pawns with a positive id and
`pawn_cannot_do` false, in `state.pawns` order.

In `GameLoop._commitment_routed`, for a verdict that came from a slot (`via_slot` set; slot verdicts exist
only when the flag is effective), the routed intents pass through `commitment_slots.capable_intents`: a
`set_work_priority` intent is kept only when its `body.id` is in `capable_pawn_ids(snapshot, body.work)`.
Any other intent kind is kept unchanged. The intent objects (kind, args, priority, idempotency key, source)
are the router's own; nothing is rewritten. Dead pawns (`dead` / `is_dead`) and pawns missing from the
snapshot are never in `state.living()`, so they are never targeted (consistent with `45331d4`: a successful
empty `/colonists` read means 0 living colonists).

`capability_router.py` is unchanged; the filter runs after it, so `PATH_MATCH` and unlinked Needle
proposals route exactly as before (§9 Q2).

### 2.3 No capable pawn: reject the slot and block the commitment

`commitment_slots.capability_block(commitment, state)` returns
`NO_CAPABLE_PAWN: no living colonist can do <work>` for a `workforce.work_type_covered` commitment when
`capable_pawn_ids(state, work)` is empty, else `None`. Other predicates return `None`.

- **Expansion (V6).** `expand` applies it after the Firefighter reservation (THAW-04 wins) and after the
  path match, so the reason order is: no verified path → reserved work type → no capable pawn. The outcome
  is rejected with that reason, and `_slot_verdicts` writes the usual `REJECTED` / `EXPLICIT` link row with
  `via_slot`, `commitment_id` and the reason. No intent is routed.
- **State.** On such a rejection the loop calls `CommitmentRuntime.block_for_capability`, which moves the
  commitment to the existing `BLOCKED` status with a `BLOCKED` event (`reason` = `block_reason` = the
  string above, evidence `{"work", "living", "capable": 0}`) through `CommitmentLedger.transition`, the
  same call the THAW-03 `ACTION_PATH_INEFFECTIVE` block uses. No new status or event kind. A commitment
  already `BLOCKED` with the same reason is not transitioned again. `BLOCKED` is not in
  `ACTIVE_STATUSES`, so the commitment is not bound to a slot and not a `PATH_MATCH` target on later cycles.
- **Monitor.** With the flag effective, `CommitmentRuntime(capability_check=capability_block)` makes the
  monitor's THAW-03 path check `path_block(...) or capability_block(...)`. The monitor therefore blocks
  a no-capable commitment on its next pass even before Needle picks it (so it is not offered as a slot),
  keeps it blocked with the same reason (no event churn), and unblocks it through the existing
  `BLOCKED → ACTIVE` (`UNBLOCKED`) transition when a capable pawn appears. The block is not sticky
  (`STICKY_BLOCK_PREFIXES` unchanged). Expiry at the due tick is unchanged.

### 2.4 What does not change

- No new route, DTO, `AllowedMutation` or allowlist entry; only `ActionExecutor` mutates.
- Needle sees nothing new: no pawn, id, DefName, reason or capability data is added to the prompt, tools or
  context. `NEEDLE_SYSTEM`, `NEEDLE_SYSTEM_COMMITMENT_SLOTS`, the context builder and every catalogue hash
  are unchanged.
- Firefighter stays reserved (`5265c85`, THAW-04): a Firefighter commitment is still rejected with
  `firefighter_reserved_for_reflex`, never `NO_CAPABLE_PAWN`, and never writes.
- Flag OFF: `expand` / `_slot_verdicts` are unreachable, no verdict carries `via_slot`, and
  `CommitmentRuntime` is built with `capability_check=None`, so the monitor, linker, router and link rows
  are identical to `7b5488a`.

## 3. Permitted change set

| File | Change |
| --- | --- |
| `src/rimplayer/planner/commitment_slots.py` | `NO_CAPABLE_PAWN`, `WORK_TYPE_SKILLS`, `pawn_cannot_do`, `capable_pawn_ids`, `capability_block`, `capable_intents`; `expand` applies `capability_block` |
| `src/rimplayer/commitments/runtime.py` | optional `capability_check` (monitor path check); `block_for_capability` |
| `src/rimplayer/loop.py` | pass `capability_check` when the flag is effective; block on a `NO_CAPABLE_PAWN` slot rejection; filter slot-routed intents with `capable_intents` |
| `tests/unit/test_hierarchy_thaw_06.py` (new) | §6 |

**Not authorized:** `work_policy.py`, `reflexes.py`, `capability_router.py`, `commitments/actionability.py`,
`commitments/candidates.py`, `commitments/monitor.py`, `commitments/linkage.py`, validators, prompts,
context, catalogue, `authorization.py`, `models.py`, `executor.py`, `observer.py`, any route / DTO /
allowlist entry, Council / Commander / Grand Strategy. An edit outside §3 stops the item.

## 4. Ownership (ADR-006 fields)

| Field | Value |
| --- | --- |
| Owner | Needle proposes `advance_commitment{target}` only; the controller binds the commitment, expands, filters pawns and emits `ActionIntent` (P8) via the unchanged router; `ActionExecutor` is the single writer |
| Mutations | `set_work_priority` (already allowlisted, already routed for these tools). No new route |
| Effect proof | unchanged (`READBACK_FRESH` work-priority readback) |
| Model exposure | unchanged: slot tokens `T1..T3` only |
| Arbitration | unchanged: P8, P0–P6 outrank it |

## 5. Catalogue and prompt hashes

No change. Flag OFF catalogue `964182b4…31ca2` (18 tools), flag ON with commitment slots `df5f90ba…f8371`
(19), `NEEDLE_SYSTEM` `a195405a…6a7f`, context fixture `0d136f4e…ae78`. The existing pins in
`test_needle_commitment_slots.py`, `test_firefighter_reserved.py` and `test_needle_meal_bill.py` are
unchanged and still pass.

## 6. Tests (`tests/unit/test_hierarchy_thaw_06.py`, offline)

- the reused check: `work_type_blocked` alone misses Winnie's Doctor on the recorded live row;
  `pawn_cannot_do` catches it; `WORK_TYPE_SKILLS` matches the game data table;
- an incapable pawn is skipped and a capable one chosen (routed intents target only the capable pawn, same
  kind / args / key / priority as the router's own intent for that pawn);
- no capable pawn → `REJECTED` link row with `NO_CAPABLE_PAWN…`, no intent, commitment `BLOCKED` with the
  same reason and a `BLOCKED` event; a repeat does not add another event; the monitor keeps it blocked and
  unblocks it when a capable pawn appears;
- a dead or absent pawn is never targeted (dead row, missing row, empty colonist list);
- rerun-2 replay: Winnie's live detailed row alone + the recorded Doctor commitment + `T1` → rejected
  `NO_CAPABLE_PAWN`, 0 `set_work_priority` to 670, commitment blocked; the same flow for Construction still
  writes to 670;
- flag OFF identical: no `capability_check`, monitor transitions and link rows unchanged, catalogue /
  system / context pins unchanged;
- Firefighter still reserved (reason `firefighter_reserved_for_reflex`, never `NO_CAPABLE_PAWN`, no write).

## 7. Rollback

`NEEDLE_COMMITMENT_SCHEMA_ENABLED=false` (default) removes the slot path entirely. Code rollback: revert the
commit. No ledger schema, DTO or allowlist change; a `BLOCKED` commitment left by this rule clears through
the normal monitor transition or expires at its due tick.

## 8. Re-lock condition

`hierarchy` returns to `LOCKED` when this commit lands with offline tests passing (flag default OFF).
Default-ON stays under NEEDLE-SCHEMA-01 §12. Any edit outside §3 needs a new ADR.

## 9. Open questions

1. **CTRL-001 blind spot.** `work_type_blocked` cannot see disabled work types on live RIMAPI rows (§1.1).
   Reflexes (Firefighter, food, temperature) and Council candidate generation still use it alone. Adding the
   skill clause there changes flag-OFF behaviour in locked domains; needs its own GO.
2. **Non-slot Needle proposals.** `PATH_MATCH` / unlinked `rebalance_work` / `assign_backup_role` still go to
   every living pawn (outside this scope); a disabled work type there is still `GAME_REJECTED`, bounded by the
   per-kind breaker.

## 10. Live record

**Implementation** `6b788dc` (inside §3). `tests/unit/test_hierarchy_thaw_06.py` +23 tests. Gates at the
commit: ruff 0; mypy 11 errors in 3 files (baseline 11, none in the touched files); pytest 2265 passed,
2 skipped, 0 failed; `scripts/check_project_state.py` PASS.

**Night-run step 1, rerun 1** (`artifacts/night_run/20260929_235546`, HEAD `6b788dc`, wrapped in
`runtime/LIVE_RUN.lock` as task `thaw06_step1_rerun1`): **NOT_EXERCISED_MACHINE_STARVED**. Step 0 launch /
load OK (RIMAPI 1.10.0, ModsConfig order exact, Prefs pinned, base save SHA unchanged, disposable deleted),
but the TPS gate measured **45.8 ticks/s** over 82.46 s (segments 45.6–46.0, `set_speed` SUCCESS) against the
300 floor, so the orchestrator aborted before step 1 launched the controller. No commitment, slot link or
`set_work_priority` from this rule was produced. The game stopped gracefully (`exited_gracefully`,
`pids_after` empty); global checks after: profile, env, src tree, git HEAD, RIMAPI DLL, base saves and
ModsConfig unchanged; lock released.

The starvation was machine-wide, not caused by this change: the three night runs earlier the same day
measured 360.0 ticks/s, and every live launch by other tasks from about 23:56 to at least 01:31 local
measured 45.6–46.4 ticks/s (Phase 4 and Phase 5 live smokes, steward_3b TPS diagnostics, including a run
with Windows power-throttling opted out). Rerun 2 was **not spent**: other tasks held `LIVE_RUN.lock`
almost continuously for about 100 minutes, and no launch in that window recovered the 300 floor.

**Status:** live acceptance of §2 is **open**. The next step 1 rerun needs a machine that passes the step 0
TPS gate. PASS criteria unchanged: N3 (an EXPLICIT slot link whose intent reaches a satisfied outcome) plus
N4 (a DONE commitment with evidence); for this ADR additionally no `set_work_priority` to a pawn whose work
type is disabled, and any Doctor-class slot with no capable colonist rejected `NO_CAPABLE_PAWN` with the
commitment `BLOCKED`.
