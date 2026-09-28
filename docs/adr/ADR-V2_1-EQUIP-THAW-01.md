# ADR-V2_1-EQUIP-THAW-01 — Scoped actions_equip thaw: forbid/unforbid only forbiddable things on the hunting-equip path (SS-FIX-05)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (operator-authorized, 2026-09-28) — scoped thaw; authorizes the SS-FIX-05 code change + tests only, and only after a separate implementation GO ("GO outcome fixes") |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), spec §38 ("a locked domain is modified without ADR" is a global stop) |
| Locked domain | `actions_equip` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13) — production hunting-equip path only |
| Blocker | `B-SILENT-SUCCESS` (`set_forbidden` row: GAME_SEMANTICS_EXPECTED + RIMAPI silent Ok) |
| Fix id | `SS-FIX-05` in `artifacts/silent_success_investigation/20260928_175443/PROPOSED_FIXES.json` |
| Live probe | `LP-01` (forbid/unforbid one `Leather_Pig` stack with `is_forbidden` readback) |
| Baseline | `main` @ `50ce962` (= `origin/main`) |

## 1. Context

`src/rimplayer/production.py` → `_hunting_equip_intents(state, tick)` runs from `production_intents`
when food pressure is active, `hunt_safe_animal` is feasible and the live "Hunter lacks suitable weapon"
alert names blocked hunters (`_weapon_alert_blocked_pawn_ids`). It does two things:

1. **Unforbid (in scope):** picks up to 3 rows from `_weapon_thing_rows(state)` (live `state.things`,
   def-name tokens `pistol/rifle/bow/revolver/gladius/knife/club`) whose `is_forbidden is True`, and
   emits one `set_forbidden` intent `{thing_ids, map_id, forbidden: False}` (source `production`,
   `Priority.P5_CRITICAL_INFRA`, `ActionClass.IMMEDIATE`,
   `idempotency_key=f"food-weapon-unforbid:{ids}"`, `claim_ownership=False`).
2. **Equip (out of scope):** one `equip_generic_job` per unarmed blocked hunter via
   `playbooks.crashlanded.nearest_weapon_id`.

The route is `POST /api/v1/things/set-forbidden` with `ForbiddenToggleRequest`
(`thing_ids: list[StrictInt]`, `map_id: StrictInt`, `forbidden: StrictBool`, `extra="forbid"`).
The verifier records any 2xx as SUCCESS (`verification._immediate_satisfied`; `mutation_outcome`
`set_forbidden: _IMMEDIATE_NONE`), so a no-op forbid/unforbid is never detected.

The silent-success investigation found (`MUTATION_ROOT_CAUSES.json`, `PRODUCTION_RELIANCE.json`):

- The Phase 1C write probe's forbid target (`ChunkMechanoidSlag`) had no `CompForbiddable`, so the
  forbid was a silent no-op that RIMAPI still answered with Ok.
- Production use was effective: 72 `set_forbidden` intents (day-0 60, production 12), all unforbid;
  420 of 430 first-per-run thing submissions hit things forbidden in the base save (production targets
  included `Gun_BoltActionRifle`, `Gun_Revolver` and in-run spawns). SS-FIX-05 is **defensive**: it
  makes "only forbiddable targets" an explicit, tested contract instead of an accident of the current
  filter.
- No existing unit test covers the unforbid half of `_hunting_equip_intents`.

## 2. Verified game semantics (not guessed)

Source precedence: RIMAPI 1.10.0 / Assembly-CSharp IL (`EVIDENCE/il_game_forbid.txt`,
`il_rimapi_services_forbid_workpriority.txt`), game Def XML, the Gate B base save
(`FORBID_SAVE_SCAN.json`) and the prior live probe (`dialog_thaw_probe/20260928_164121`).

| Fact | Evidence |
| --- | --- |
| `ThingsService.SetForbidden` calls `ForbidUtility.SetForbidden(t, value, warnOnFail:false)` and returns Ok (Partial only for ids not found) | VERIFIED_BINARY |
| `ForbidUtility.SetForbidden` returns silently when the thing is not `ThingWithComps` or has no `CompForbiddable` | VERIFIED_BINARY |
| Chunks (`ChunkBase`, thingClass `Thing`, no comps) can never be forbidden | VERIFIED_XML |
| `ThingDto.is_forbidden` = `ForbidUtility.IsForbidden(t, Faction.OfPlayer)`, which reads `CompForbiddable` | VERIFIED_BINARY |
| Therefore `is_forbidden == true` proves the thing has `CompForbiddable`; `is_forbidden == false` does **not** distinguish "forbiddable and allowed" from "not forbiddable" | derived from the two rows above |
| An unforbid on a forbiddable stack flips `is_forbidden` true → false in the live readback | **not yet observed live** → INFERENCE_TO_TEST; `LP-01` proves it |

## 3. Decision

Thaw `actions_equip` for exactly one behaviour: which things the hunting-equip path may put in a
`set_forbidden` request.

### 3.1 Required target contract ("forbiddable target")

A thing id may appear in a `set_forbidden` intent emitted by `_hunting_equip_intents` only if all hold:

| Rule | Detail |
| --- | --- |
| Live source | the row comes from the latest live `GET /map/things` snapshot (`state.things`); stored/summary rows (for example `_stored_thing_rows`) never supply forbid targets |
| Proven forbiddable | the row's `is_forbidden` is the boolean `True` (strict; missing, `None`, `False` or a string are rejected). This is the only live proof of `CompForbiddable` (§2) |
| Not a never-forbid class | the row's categories do not start with the day-0 exclusion prefixes (`Chunks`, `StoneChunks`, `Corpses`; `playbooks.crashlanded.NEVER_UNFORBID_CATEGORY_PREFIXES`) |
| Weapon | still selected by the existing `_weapon_thing_rows` token match. A category-based weapon check may be added only if the category names are taken from a live `/map/things` readback on the pinned build |
| Valid id | integer, > 0, de-duplicated; at most 3 per intent (unchanged) |

### 3.2 Direction

- The hunting-equip path emits `forbidden: False` only. It never emits `forbidden: True`, because the
  readback cannot prove a currently-allowed thing is forbiddable (§2). A test pins this.
- If no row satisfies §3.1, no `set_forbidden` intent is emitted (equip intents are unaffected).

### 3.3 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/production.py` | the unforbid half of `_hunting_equip_intents`, `_weapon_thing_rows` (only to apply §3.1), and a new pure predicate (for example `forbiddable_unforbid_target(row)`) |
| Shared predicate location | may live in a `CHANGE_POLICY=NORMAL` module (for example next to `crashlanded.forbidden_supply_ids`) and import the existing exclusion prefixes; the day-0 path adopting it is normal change control, not this ADR |
| `tests/` | new `tests/unit/test_equip_thaw_forbiddable.py`; existing food/survival tests updated only if a fixture relied on a non-forbiddable forbid target |

**Not authorized (actions_equip stays LOCKED):** the equip half of `_hunting_equip_intents`,
`nearest_weapon_id` and equip target selection, `equip_generic_job` intents and their readback
(`pawn.equipment non-empty`), combat equip (`combat.py`, combat LOCKED), weapon-alert parsing, the
`set_forbidden` allowlist entry / `ForbiddenToggleRequest` DTO, and the idempotency key format. The
verifier readback for `set_forbidden` (SS-FIX-02, `verification.py` / `mutation_outcome.py`) and the
day-0 unforbid path (`playbooks/crashlanded.py`) are outside `actions_equip` and are not governed by
this ADR.

**This ADR authorizes the scoped code change and its tests only, after a separate implementation GO
("GO outcome fixes").** It does not authorize any other production behaviour change or any live action
beyond `LP-01` in §5.

## 4. Ownership (ADR-006 fields)

### Current owner

- `production._hunting_equip_intents` (source `production`) chooses unforbid targets with
  `_weapon_thing_rows` + `is_forbidden is True`. `ActionExecutor` is the only writer
  (`set_forbidden`, `POST /api/v1/things/set-forbidden`).
- Day-0 unforbid (`crashlanded._supplies_intents`, source `day0`) is a separate, non-locked owner.

### Proposed responsibility

- Same owner. Unforbid targets must satisfy the §3.1 contract through one named, tested predicate; the
  path never forbids.

### Arbitration priority

- Unchanged: `Priority.P5_CRITICAL_INFRA`, `ActionClass.IMMEDIATE`, `claim_ownership=False`, key
  `food-weapon-unforbid:{ids}`. Day-0 unforbid (P4, source `day0`, key `day0:unforbid:…`) keeps its own
  keys; an overlapping id is at worst an idempotent repeat on a proven-forbiddable thing.

### Override semantics

- No planner, Council, Needle, Commander, Grand, cloud model or playbook gains or loses access to
  `set_forbidden` through this ADR; exposure is unchanged.
- `ActionExecutor.authorize()` and the DTO are unchanged; the predicate is an emitter-side guard, not
  an executor bypass or relaxation.
- Operator override: none. To disable, roll back.

### Rollback

- Revert the implementation commit(s): restores the current inline filter. No ledger migration, schema
  or config change.
- Trigger rollback if `LP-01` fails, if a Gate-B-valid target (forbidden weapon row from live
  `/map/things`) is dropped by the predicate, or if any equip behaviour changes.

### Tests

Offline (all required before `LP-01`):

- `tests/unit/test_equip_thaw_forbiddable.py`:
  - weapon row from `state.things` with `is_forbidden: True` → included;
  - `is_forbidden` `False`, missing, `None` or `"true"` → excluded;
  - chunk / stone-chunk / corpse categories excluded even when `is_forbidden: True`;
  - non-integer, ≤ 0 and duplicate ids excluded; at most 3 ids per intent;
  - rows only present in stored/summary data never become forbid targets;
  - every emitted `set_forbidden` body has `forbidden: False`; no intent when no row qualifies;
  - idempotency key stable across repeated identical observations (arbiter-dedupable, no growing set);
  - equip intents (`equip_generic_job`) identical before and after for the same fixtures.
- Offline replay: the Gate B production unforbid targets resolved in `FORBID_SAVE_SCAN.json`
  (`Gun_BoltActionRifle`, `Gun_Revolver`) still pass the predicate; a chunk row shaped like the
  Phase 1C probe target (`ChunkMechanoidSlag`) fails it.
- Existing suites: `tests/unit/test_scenario_food.py` (weapon-alert tests incl. `test_30`),
  `tests/survival/test_p50_03_survival_closure.py`, `tests/integration/test_playbooks.py`.
- Gate: `ruff check .`, `mypy src/rimplayer`, `pytest -q` with no new failure against the baseline;
  the diff touches only the §3.3 files.

Live re-evidence: see §5.

### Re-lock condition

`actions_equip` returns to fully `LOCKED` (PROJECT_STATE §13 row updated, thaw closed) when any of:

1. the implementation is merged, all offline tests pass and `LP-01` PASSES → re-lock with the new
   evidence recorded;
2. `LP-01` fails (an unforbid or forbid on a forbiddable stack does not flip `is_forbidden`) → roll
   back, re-lock, and open a finding under `B-SILENT-SUCCESS`;
3. the operator declines or withdraws the implementation GO → re-lock with no code change;
4. RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before re-evidence;
5. the fix turns out to need an edit outside §3.3 → stop; a new ADR or an amendment is required.

## 5. Live re-evidence required before re-lock (`LP-01`)

- Save: disposable copy of `gateb_frozen_base` (sha `af6a572e…`), isolated profile, exact 8-mod order,
  pinned RIMAPI build; hands-off.
- Target: one `Leather_Pig` stack that reads `is_forbidden: true` in the base save (forbiddable by §2).
- Sequence, through `ActionExecutor` only, 2 POSTs: unforbid → read `is_forbidden` for that thing id
  after the things snapshot refreshes (expect `false`) → forbid → read again (expect `true`, which
  restores the save state).
- PASS: both transitions observed in the readback; no other thing changes state; response
  status/body recorded for each POST. A readback that never refreshes is `INCONCLUSIVE`, not PASS.
- Global stops (spec §38) clean: normal-profile hash unchanged, 0 `ActionExecutor` bypass, pinned
  RIMAPI build, no other locked domain touched.
- Artifacts: `artifacts/equip_thaw_evidence/<stamp>/` with the readbacks, ledger extract and a
  `CLOSEOUT.json`. The same `LP-01` result may also serve SS-FIX-02 (forbid readback), which is out of
  scope here.

A natural hunter-weapon-alert episode is not required. If one occurs in another authorized live run,
its unforbid targets are recorded as supporting evidence only.

## 6. Consequences

- `actions_equip` stays `CHANGE_POLICY=LOCKED` for everything outside §3.3.
- The Phase 1C write-probe `NO_EFFECT` on forbid stays explained (invalid chunk target), not "fixed"; the
  capability row for unforbid is promoted only by `LP-01`.
- Needle / cloud surfaces are unchanged.
