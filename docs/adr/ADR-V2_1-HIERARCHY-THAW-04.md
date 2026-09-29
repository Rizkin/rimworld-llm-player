# ADR-V2_1-HIERARCHY-THAW-04 — Scoped hierarchy thaw: Firefighter reserved for the fire reflex

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29). Implemented offline; §4.3 lists the only authorized changes. Answers `ADR-V2_1-FIRE-DOMAIN-01` Q5 and `ADR-V2_1-NEEDLE-SCHEMA-01` Q5 |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38 (locked domain modified without ADR is a global stop), workspace rule "Needle 3 and cloud/Commander planners may only propose semantic strategic intents", `ADR-V2_1-HIERARCHY-THAW-03` (closed), `ADR-V2_1-NEEDLE-SCHEMA-01` (accepted; its §4.5 excluded `capability_router.py` and the existing tool specs) |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): Guardian Council → FiveDayDirective → Needle chain, including the native Needle catalogue and strategic routing. `fire` is **not** thawed by this ADR |
| Issues | `ADR-V2_1-FIRE-DOMAIN-01` R6 / Q5; `ADR-V2_1-NEEDLE-SCHEMA-01` Q5 |
| Evidence | Code at baseline: `planner/semantic_registry.py` (`_WORK_TYPE_PARAM` = all 22 `WORK_TYPE_DEF_NAMES`, shared by `rebalance_work.emphasis`, `assign_backup_role.role` and legacy `set_labour_emphasis.work`), `planner/capability_router.py` (those three route to P8 `set_work_priority` with the model-chosen work at rank 2), `reflexes.py` (P4 `Firefighter = 1`), `work_policy.py` (`SAFE_FLOOR` / `DAY0_PRIORITIES` set `Firefighter = 1`) |
| Baseline | `main` @ `433d7e1` |

## 1. Context

Firefighting is owned by the P4 fire reflex (`reflexes.reflex_intents`, `Firefighter = 1` per capable
colonist during a fire episode) and by the deterministic floors (`SAFE_FLOOR`, `DAY0_PRIORITIES`, both
`Firefighter = 1`). The strategic planners (Needle, and the cloud planner in hybrid escalation) share
one work-type enum with all 22 WorkTypeDefs, `Firefighter` included. A strategic Firefighter write
routes at P8 to rank **2**, so the only effect Needle can have on Firefighter is to *lower* it in
manual mode.

Today the P4 reflex claims pawn ownership for 2,500 ticks, which masks some of this.
`ADR-V2_1-FIRE-DOMAIN-01` §4.4 proposes `claim_ownership=False`, which would expose the P8 write
directly. The Needle commitment slots (`ADR-V2_1-NEEDLE-SCHEMA-01`) add a second route: a commitment
path could in principle expand to a Firefighter write. Council candidates never offer a Firefighter
commitment today (`commitments/candidates.py` `SURVIVAL_WORK` / `DOMAIN_WORK`), so that route is
closed only by convention.

## 2. Current owner (unchanged by this ADR)

- Fire response: reflex `reflexes.reflex_intents` fire block (P4, source `reflexes`). Unchanged.
- Deterministic floors: `work_policy.SAFE_FLOOR`, `work_policy.DAY0_PRIORITIES`. Unchanged.
- Strategic proposals: Needle 3 (`CactusNeedleRuntime`) and the cloud planner propose semantic tools;
  `capability_router` maps them to P8 `ActionIntent`s; `IntentArbiter` + `ActionExecutor` remain the
  only path to RIMAPI.
- `WorkPriorityRequest` / authorization keep all 22 WorkTypeDefs (the reflex needs `Firefighter`).

## 3. Decision

Thaw `hierarchy` for exactly one behaviour: **strategic planners can never select `Firefighter`**.
Deny-by-default, in four layers:

1. **Schema.** A reserved set `STRATEGIC_RESERVED_WORK_TYPES = {"Firefighter"}` lives in
   `semantic_registry.py`. The shared work-type parameter enumerates
   `STRATEGIC_WORK_TYPE_DEF_NAMES = WORK_TYPE_DEF_NAMES − reserved` (21 values). Every consumer of the
   registry schemas inherits it: the native Needle catalogue (flag OFF and flag ON), cloud tool
   definitions (`SEMANTIC_TOOLS`, retrieval candidates), and legacy `set_labour_emphasis`.
2. **Validator.** `validate_decision` adds `firefighter_reserved_for_reflex` for any proposal whose
   `emphasis`, `role` or `work` argument names a reserved work type (case- and space-insensitive), so a
   hallucinated `"Firefighter"` fails locally with a reason. Existing escalation semantics apply
   (hybrid → cloud; the cloud result is emptied on any issue).
3. **Commitment slots.** `commitment_slots.expand` skips any expansion whose arguments name a reserved
   work type. If no other path remains, the slot is rejected at V6 with
   `firefighter_reserved_for_reflex` and a `REJECTED` link row (commitment id and `via_slot` kept).
4. **Routing boundary.** In `loop._commitment_routed`, a routable verdict whose proposal names a
   reserved work type becomes `REJECTED` with `firefighter_reserved_for_reflex`, keeping the linker's
   commitment id and link method, and is not routed. The legacy batch path (commitment actions OFF)
   drops such proposals with a log line. As a last line, `capability_router` returns no intent for
   `rebalance_work` / `assign_backup_role` / legacy labour tools when the resolved work type is
   reserved.

`needle_context.py` needs no change: it renders no work-type enum. The `TOOLS` line lists tool names
only, and commitment target lines are built from commitments, which never carry Firefighter (§1).

### 3.1 Arbitration priority

Unchanged. The fire reflex stays P4; strategic intents stay P8 with the existing key format. The
arbiter, ownership TTL, idempotency window and breaker are untouched.

### 3.2 Override semantics

The fire reflex, `SAFE_FLOOR` and `DAY0_PRIORITIES` remain the only writers of `Firefighter`. The
strategic path never blocks or rewrites them; it simply cannot emit a Firefighter write.

### 3.3 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/planner/semantic_registry.py` | reserved set, strategic work-type set, `FIREFIGHTER_RESERVED` reason, `reserved_work_issue()`, shared enum uses the strategic set |
| `src/rimplayer/planner/validators.py` | one `firefighter_reserved_for_reflex` issue |
| `src/rimplayer/planner/commitment_slots.py` | `expand` skips reserved expansions (reason as above) |
| `src/rimplayer/planner/capability_router.py` | return no intent for a reserved work type in the three model-parameterised work branches only |
| `src/rimplayer/loop.py` | reserved-work verdict → `REJECTED` in `_commitment_routed`; drop + log on the legacy batch path |
| `tests/` | new `tests/unit/test_firefighter_reserved.py`; deliberate updates of the pinned enum and catalogue-hash assertions (§5) |

**Not authorized (hierarchy stays LOCKED; fire stays LOCKED):** `reflexes.py`, `work_policy.py`
(`SAFE_FLOOR`, `DAY0_PRIORITIES`), `models.py` (`WORK_TYPE_DEF_NAMES`), `authorization.py` /
`WorkPriorityRequest`, `alerts/*`, `state.py`, arbiter, executor, Council prompt / schema /
candidates, actionability rules, `needle_context.py`, `prompts.py`, any other tool spec or
parameter, any RIMAPI or bridge route. No feature flag: this is a deny-by-default narrowing.

## 4. Rollback

- Revert the implementation commit. There is no flag, ledger migration or config change. Link rows
  with reason `firefighter_reserved_for_reflex` stay readable as ordinary `REJECTED` rows.
- Trigger rollback if a strategic tool can no longer reach a work type it legitimately needs (only
  Firefighter is removed), or if any fire-reflex / floor Firefighter write changes.

## 5. Catalogue hash (deliberate change)

Removing `Firefighter` from the shared enum changes the native Needle catalogue schemas of
`rebalance_work` and `assign_backup_role`, so the **flag-OFF** catalogue hash changes. This is
expected for this ADR:

| | Before (`433d7e1`) | After |
| --- | --- | --- |
| Flag-OFF `catalogue_sha256` (18 tools) | `614fff525b457f0e684de62d1f40dcb36736ac6fb35a229d8b5843f2eaeeb715` | `964182b4e6cf731ba34a5d292c50b5b538b2537b02bcfda44d8c82850d131ca2` |
| `NEEDLE_SYSTEM` sha256 | `a195405a…6a7f` | unchanged |
| Needle context (NEEDLE-SCHEMA-01 fixture) sha256 | `0d136f4e…ae78` | unchanged |
| Tool count | 18 (19 with the slot flag) | unchanged |

- `tests/unit/test_needle_commitment_slots.py` `BASELINE_CATALOGUE_SHA256` is re-pinned to the new
  value, with the old value kept in a comment. The flag-OFF invariance test of NEEDLE-SCHEMA-01 now
  means "identical to post-THAW-04 baseline".
- `tests/unit/test_work_type_validation.py::test_needle_schema_enumerates_work_types` now expects
  `WORK_TYPE_DEF_NAMES − {"Firefighter"}`.
- At the first Needle start after this change, `ensure_tool_index` sees the new hash, discards a
  stale on-disk tool index and rewrites the sidecar once (existing behaviour, no code change).

## 6. Tests

`tests/unit/test_firefighter_reserved.py` (62 tests):

- the reserved set is exactly `{"Firefighter"}`; `WORK_TYPE_DEF_NAMES` and `WorkPriorityRequest`
  still accept it;
- every work-type enum (`rebalance_work`, `assign_backup_role`, `set_labour_emphasis`) excludes it;
  no Needle catalogue schema (flag OFF and ON) and no registry / cloud tool definition mentions it;
- the validator rejects it on every work-type arg key in four spellings with
  `firefighter_reserved_for_reflex`, and still accepts all 21 other work types;
- the router emits no Firefighter write for any routed tool × any work-type value × any arg key;
- `advance_commitment` expansion never produces a Firefighter write; a slot bound to a Firefighter
  commitment is rejected with the reason and a `REJECTED` link row; a `PATH_MATCH`ed Firefighter
  proposal becomes `REJECTED` with the commitment id kept; the legacy batch path drops it;
- the fire reflex Firefighter intent (source, P4, kind, semantic, body, key) is unchanged and still
  authorizes; `SAFE_FLOOR` / `DAY0_PRIORITIES` still set Firefighter = 1.

Gate: `ruff check .`, `mypy src/rimplayer`, `pytest -q` with no new failure against 1 failed
(pre-existing `test_faults_offline_suite_passes`) / 1817 passed / 2 skipped.

## 7. Live re-evidence

No dedicated run. The next live run with Needle active records: 0 strategic (`planner:*`)
`set_work_priority` intents with `work=Firefighter`; any Needle Firefighter proposal appears as a
`firefighter_reserved_for_reflex` rejection; fire-reflex rows unchanged in shape.

## 8. Re-lock condition

`hierarchy` returns to fully `LOCKED` when any of:

1. the commit lands and offline tests pass → re-lock with the evidence recorded (this ADR has no
   flag, so the narrowing stays in force);
2. a live run shows a strategic Firefighter write or a changed reflex write → revert, re-lock, record
   the failure;
3. the operator withdraws the GO → revert, re-lock;
4. the work needs an edit outside §3.3 → stop; a new ADR or amendment is required.
