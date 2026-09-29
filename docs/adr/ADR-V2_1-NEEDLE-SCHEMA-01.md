# ADR-V2_1-NEEDLE-SCHEMA-01 — Scoped hierarchy thaw: typed commitment slots in the Needle output schema

| Field | Value |
| --- | --- |
| Status | ACCEPTED (implemented; live acceptance pending) — 2026-09-29. Operator GO and implementation GO given 2026-09-29 (§9 Q1). Flag `needle_commitment_schema_enabled` default OFF; §8.1 offline plan PASS; §8.2 live run not yet executed. Implementation notes in §14 |
| Parent rule | ADR-V2.1-003 (typed commitments originate in Council output; no invented predicates), ADR-V2.1-006 (locked domains require an explicit ownership ADR), `ADR-V2_1-HIERARCHY-THAW-03` (closed; its §4.4 excluded `semantic_registry.py`, the Needle catalogue, native tool schemas and `capability_router.py` routing), spec §38 (a locked domain modified without ADR is a global stop), spec §39 (commitment kill conditions), workspace rule "Needle 3 and cloud/Commander planners may only propose semantic strategic intents" |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): Guardian Council → FiveDayDirective → Needle chain, including the native Needle tool catalogue |
| Issues | THAW-03 live criteria C3 (`DONE_PRIMARY`) and C5 (`NEEDLE_LINKED`) failed; PROJECT_STATE POSTURE: "if Needle still ignores the committed argument, argument binding needs a new ADR (native Needle schema is outside THAW-03)" |
| Evidence | `artifacts/v2_commitments_act/20260929_105845/{CLOSEOUT.json,ACTIONABILITY_MAPPING.md}`; `artifacts/v2_phase2_fix/20260928_231206/CLOSEOUT.json`; code at baseline (`planner/semantic_registry.py`, `planner/needle.py`, `planner/prompts.py`, `planner/state.py`, `planner/validators.py`, `planner/capability_router.py`, `strategy/needle_context.py`, `commitments/linkage.py`, `commitments/actionability.py`, `loop.py`) |
| Baseline | `main` @ `964991a` |

## 1. Context

THAW-03 made active, actionable commitments visible to Needle as short target lines and taught the
controller to attribute Needle proposals to commitments (`commitments/linkage.py`). Needle's native
output schema was deliberately left untouched. The live micro-run then showed that visibility alone is
not enough: Needle never produced a proposal that linked to the commitment.

This ADR proposes the smallest schema change that lets Needle *select* a commitment to advance, while
the controller — not the model — binds the concrete semantic tool and its argument. Needle stays a
proposer of semantic strategic intents only; `ActionExecutor` stays the sole mutator.

## 2. Current schema (baseline `964991a`)

### 2.1 What Needle is given

- `CactusNeedleRuntime` builds `needle.Needle(tools=schemas, system=NEEDLE_SYSTEM, generation=3, ...)`
  **once, at construction**. The tool schemas are not per-call; a catalogue hash sidecar
  (`ensure_tool_index` → `catalogue_sha256`) is derived from them.
- `schemas = [_tool_schema(t) for t in NEEDLE_CATALOGUE_TOOLS]`, i.e. the 18 routed tools returned by
  `needle_catalogue_definitions()`. `_tool_schema` marks **every** declared property as required (no
  optional parameters exist in the native schema today).
- Per cycle, only the prompt text changes: `strategy/needle_context.py` builds a compact context with a
  mandatory `targets` section (`MAX_TARGET_LINES=3`, 96 chars each, dropped to non-mandatory when the
  context is oversize; budget `TARGET_NEEDLE_CONTEXT_CHARS=1750`) and a `TOOLS a|b|c` candidate line.
- `NEEDLE_SYSTEM` (`planner/prompts.py`) says: select semantic strategy tools, choose only from the
  TOOLS line, prefer `hold_current_plan`, and "never draft, goto, equip, tend, blueprint, zone,
  **mutate work priorities**, save, or call RIMAPI".

### 2.2 Catalogue parameters (live output of `needle_catalogue_definitions()` + `_tool_schema`)

| Tool | Parameters |
| --- | --- |
| `rebalance_work` | `emphasis`: enum of 22 `WORK_TYPE_DEF_NAMES` |
| `assign_backup_role` | `role`: same 22-value enum |
| `expand_crops` | `priority`, `expansion`, `crop_bias`: free `string` |
| `change_crop_mix` | `crop_bias`: free `string` |
| `change_research_priority` | `project`: free `string` (checked afterwards against the live `research_project_allowlist`) |
| 13 others (`start_hunting`, `reduce_food_consumption_pressure`, `increase_food_stockpile`, `protect_food_supply`, `protect_critical_specialist`, `reduce_low_value_work`, `increase_hauling`, `increase_cleaning`, `hold_current_plan`, `mark_objective_blocked`, `request_strategic_review`, `request_grand_review`, `prioritize_survival_tech`) | none |

No catalogue tool has a parameter that can carry a commitment reference.

### 2.3 What happens to Needle output

`needle_turn_to_payload` maps `function_calls[{name, arguments}]` to
`{"tools":[{"tool","args","rationale"}], confidence, escalate, escalation_reason}`; `_normalize` builds
`SemanticProposal{tool, args: dict[str, Any], rationale}` (`extra="forbid"`) filtered to the candidate
names. `validate_decision` then checks `illegal_tool`, `out_of_candidates`, the research allowlist,
`set_food_buffer_target.days` type, posture conflicts and the hostile/fire safety floor.
`loop._commitment_routed` routes each proposal through `capability_router.proposals_to_intents` (P8
`ActionIntent`s, key `strategy:{key}:{pawn}:{work}:{prio}`) and records a link row with
`commitments.linkage.record_link`. Linkage looks for a reference under
`REF_KEYS=("owning_commitment_id","commitment_id","commitment")` in the proposal args (verdict
`EXPLICIT`), otherwise tries `PATH_MATCH` (tool **and** argument inside the commitment's allowed paths),
otherwise `UNLINKED`; bad references give `REJECTED` (`COMMITMENT_UNKNOWN`, `COMMITMENT_NOT_ACTIVE`,
`INTENT_OUT_OF_PATH`).

## 3. Problem (with evidence)

| Fact | Evidence |
| --- | --- |
| C5 FAIL: 5 link rows, **all `UNLINKED`**, 0 `EXPLICIT`, 0 `REJECTED` | `v2_commitments_act/20260929_105845/CLOSEOUT.json` `live_criteria.C5_NEEDLE_LINKED` |
| C3 FAIL: 0 DONE, CER@6h and CER@1d 0.0 over 1 commitment | same, `C3_DONE_PRIMARY` |
| The one commitment was `cmt-0b162aff2030c519` `workforce.work_type_covered:Construction`, allowed paths `rebalance_work{emphasis=Construction}` / `assign_backup_role{role=Construction}` | same, `per_commitment`; `ACTIONABILITY_MAPPING.md` |
| Needle proposed `rebalance_work{emphasis=Cleaning}`, then `prioritize_survival_tech` twice | same |
| `EXPLICIT` linkage is structurally unreachable: no catalogue tool has a parameter that could carry a reference (§2.2), so `REF_KEYS` can never appear in Needle output | code at `964991a` |
| `PATH_MATCH` requires the 16-layer model to pick one exact enum value out of 22 from a 96-char target line | code + run above |
| `NEEDLE_SYSTEM` forbids "mutate work priorities" while the only verified commitment path for `work_type_covered:W` routes to `set_work_priority` | `planner/prompts.py`, `commitments/actionability.py` |
| Phase 2 fix: 9 commitments over 4/4 Council calls, 8 EXPIRED, 1 ACTIVE, 0 DONE; "no deterministic owner turns a commitment into work (Needle sees context lines only)" | `v2_phase2_fix/20260928_231206/CLOSEOUT.json` |
| **Confound:** RimWorld ran at ~46 TPS (flags-OFF control 362, Phase 2 fix 720) and stayed slow after the controller exited; only 3 Needle cycles and 1 commitment in the window | `CLOSEOUT.json` `live_run.throughput_confound` |
| Whether Needle 3 (16L) follows a committed argument at all is still unresolved | `CLOSEOUT.json` `unresolved_unknowns` |

Conclusion: the rerun behind a throughput gate (PROJECT_STATE recommendation, own GO, no code change)
tests whether more cycles fix `PATH_MATCH`. It cannot fix `EXPLICIT`, which is blocked by the schema.
This ADR is the fallback if that rerun still shows no linkage, or an alternative the operator may
choose instead of it (open question Q1).

## 4. Decision (proposed)

Thaw `hierarchy` for exactly one behaviour: a flag-gated, controller-bound **commitment slot** in the
native Needle catalogue.

### 4.1 New semantic tool `advance_commitment`

| Aspect | Value |
| --- | --- |
| Name | `advance_commitment` |
| Domain / risk | `strategy` / low (it never mutates; it expands to an existing routed tool) |
| Parameters | exactly one: `target`, `{"type": "string", "enum": ["T1", "T2", "T3"]}`, required |
| Meaning | "Act on the target listed as `T<n>` in this cycle's context." |
| Catalogue presence | only when `needle_commitment_schema_enabled` is effective (§6); otherwise absent from `NEEDLE_CATALOGUE_TOOLS`, from the tool index and from every `TOOLS` line |
| Presented per cycle | only when at least one slot is bound in this cycle |

Why static opaque slots, not IDs or per-cycle enums:

- The native schema is fixed at `needle.Needle(...)` construction (§2.1). A per-cycle enum would need
  a model rebuild every cycle. `T1..T3` is static, so the catalogue hash changes once (flag ON) and
  never per cycle.
- Slots match `MAX_TARGET_LINES=3`, so the target section already has the right shape.
- Needle never sees a commitment id, a predicate expression, a pawn id, a coordinate, a route, a
  DefName list or free JSON. `T1..T3` has no meaning outside the cycle that bound it.

### 4.2 Per-cycle slot binding (controller side, deterministic)

- When the context is built, the controller takes the ordered list of ACTIVE, actionable commitments
  that THAW-03 already selects as targets and binds them to `T1`, `T2`, `T3` in that order. Each target
  line is prefixed with its slot token (for example `T1 cover Construction`). The binding is stored with
  the cycle (cycle id, slot → commitment id, bound path) and is the only binding used to validate that
  cycle's output.
- If the target section is dropped because the context is oversize, no slot is bound and
  `advance_commitment` is not presented that cycle.
- Unbound slots are never presented as meaningful; a proposal naming one is rejected (§5).

### 4.3 Deterministic expansion (no model-chosen argument)

A valid `advance_commitment{target=T<n>}` is replaced, before routing, by exactly one **existing** routed
proposal chosen from the commitment's verified action path in `commitments/actionability.py`:

| Predicate | Expansion (first entry whose checks pass in this observation) |
| --- | --- |
| `workforce.work_type_covered:W` (only in `MANUAL_OBSERVED` mode, as today) | `rebalance_work{emphasis=W}`, then `assign_backup_role{role=W}` |
| `research.any_target_active` (only with a non-empty live research allowlist, as today) | `prioritize_survival_tech{}` if its router default project (`RecurveBow`) is allowlisted, else `change_research_priority{project=<first entry of the live research_project_allowlist, existing order>}` |
| anything else | not bindable (THAW-03 never targets it; `NO_VERIFIED_ACTION_PATH`) |

- The expanded proposal carries the bound commitment id under the existing controller-side key
  `owning_commitment_id`, which linkage already reads (`EXPLICIT`). The key is added by the controller,
  never by Needle. `capability_router` reads args by name only (`proposal.args.get(...)`), so the extra
  key is ignored (code reading at `964991a`; a §8 test pins it, and if it does not hold the item stops
  because the router is outside §4.5).
- The expanded proposal then passes the unchanged pipeline: `validate_decision` (candidate check,
  research allowlist, safety floor), `capability_router.proposals_to_intents` (unchanged, P8, existing
  key format), arbiter, `ActionExecutor` preconditions and SS-FIX-01 inert-write skip, allowlisted
  `AllowedMutation` only.
- No new semantic kind, route, DTO, `AllowedMutation` or allowlist entry is added. `advance_commitment`
  itself never becomes an `ActionIntent`.

### 4.4 Flag-ON system prompt

`NEEDLE_SYSTEM` is unchanged when the flag is OFF. When the flag is effective, the runtime is built with
a variant that adds one sentence and keeps every existing ban:

> "`advance_commitment(target)` asks the controller to act on a listed target; you never choose pawns,
> priorities, cells or projects."

The phrase "mutate work priorities" stays in the ban list: Needle still never chooses a priority; the
controller expansion does. The variant's hash is recorded in runtime metadata next to
`catalogue_sha256`.

### 4.5 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/config.py` | one new flag `needle_commitment_schema_enabled: bool = False` |
| `src/rimplayer/planner/semantic_registry.py` | one `SemanticToolSpec` for `advance_commitment` (§4.1), included in `needle_catalogue_definitions()` only when the flag is effective |
| `src/rimplayer/planner/needle.py` | pass the flag-selected catalogue and system text at construction; record the prompt hash in `runtime_metadata`; `_tool_schema` unchanged |
| `src/rimplayer/planner/prompts.py` | one flag-ON system-text constant (§4.4); `NEEDLE_SYSTEM` byte-identical |
| `src/rimplayer/strategy/needle_context.py` | slot-token prefix on target lines when the flag is effective; budgets unchanged |
| new `src/rimplayer/planner/commitment_slots.py` | pure binding + expansion + validation helpers (§4.2, §4.3, §5); no I/O, no RIMAPI |
| `src/rimplayer/planner/validators.py` | `advance_commitment` argument checks (§5) |
| `src/rimplayer/loop.py` | `_commitment_routed` and target wiring only: store the cycle binding, expand before routing, record link rows with the slot verdicts |
| `src/rimplayer/commitments/linkage.py` | only if needed to record the slot reject reasons and a `via_slot` field on link rows (additive) |
| `tests/` | new `tests/unit/test_needle_commitment_slots.py`; flag-OFF invariance tests; no weakening of existing tests |

**Not authorized (hierarchy stays LOCKED):** `capability_router.py` routing, arbiter priorities /
ownership / idempotency, `authorization.py`, `models.py` (`WORK_TYPE_DEF_NAMES`), the existing 18 tool
specs and their parameters (including the free-string ones in §9 Q4), Council prompt / schema /
commitment selection, predicates, actionability rules, reflexes, combat, medical, food, temperature,
power, fire, actions_equip, dialogs, the `HeuristicNeedleRuntime` decision logic, cloud / Commander
tool schemas, `needle_max_new_tokens`, the 8 s timeout, and any RIMAPI or bridge route. An edit outside
this table stops the item and is reported.

## 5. Validation and deny-by-default rules

Applied in this order to every `advance_commitment` proposal; the first failure rejects the proposal
with the reason, writes a `REJECTED` link row where a commitment is involved, and emits no intent.

| # | Rule | Reject reason |
| --- | --- | --- |
| V1 | Flag not effective, or tool not in this cycle's candidate names | `illegal_tool` / `out_of_candidates` (existing) |
| V2 | `args` keys must be exactly `{"target"}`; extra or missing keys are **rejected, not stripped** | `invalid_args:advance_commitment` |
| V3 | `target` must be one of `T1`, `T2`, `T3` (string, exact case) | `invalid_args:advance_commitment` |
| V4 | Slot must be bound in **this** cycle's stored binding | `COMMITMENT_UNKNOWN` |
| V5 | Bound commitment must still be ACTIVE at validation time | `COMMITMENT_NOT_ACTIVE` |
| V6 | Expansion must yield a path whose checks pass now (mode, allowlist) | `NO_VERIFIED_ACTION_PATH` |
| V7 | Expanded proposal must pass the unchanged `validate_decision` (incl. safety floor under hostiles / fire) | existing reason |
| V8 | At most one `advance_commitment` per slot per cycle; duplicates dropped | `duplicate_slot` |
| V9 | If `ACTION_PATH_INEFFECTIVE` is set for the commitment, expansion is refused | `ACTION_PATH_INEFFECTIVE` |

Additional invariants:

- `advance_commitment` never reaches `capability_router` unexpanded; a static test asserts the router
  has no branch for it.
- The expansion never widens a proposal: its output is always one of the tool/argument pairs that
  `PATH_MATCH` would already accept for that commitment.
- `NEEDLE_NO_ACTION` (3 idle cycles) and `ACTION_PATH_INEFFECTIVE` (3 failures) keep their THAW-03
  meaning; slot rejects count as non-actions, not as path failures.
- Proposals for other tools are unaffected: they keep today's `PATH_MATCH` / `UNLINKED` behaviour.
- Constrained decoding: whether the native `needle` library enforces the `enum` during decoding is
  **not verified** (not visible in the Python package; §7 B1). V2/V3 therefore never trust the model to
  respect the schema.

## 6. Backward compatibility and feature flags

- New flag `needle_commitment_schema_enabled`, default **OFF**. It is *effective* only when
  `commitments_enabled`, `commitment_actions_enabled` and `needle_commitment_schema_enabled` are all
  true; otherwise it is treated as OFF and a single warning is logged at startup.
- Flag OFF (default) must be byte-identical to baseline for: the native catalogue list and its
  `catalogue_sha256`, `NEEDLE_SYSTEM`, the Needle context string for the same observation, routing
  output and link rows. Tests pin this.
- Flag ON changes the catalogue hash once (19 tools) and rebuilds the tool-index sidecar; both hashes
  are recorded in run artifacts.
- Link rows gain an optional `via_slot` field (additive). Older ledgers replay unchanged.
- `HeuristicNeedleRuntime` never emits `advance_commitment` (recommended; §9 Q3), so heuristic-fallback
  cycles cannot inflate linkage metrics. Acceptance counts only cycles labelled `REAL_LOCAL_AI_16L`.
- Output length: one extra short call per cycle is within `needle_max_new_tokens=128`; truncation is a
  §8 acceptance criterion, not an assumption.
- Default-ON requires a separate GO after §8 PASS.

## 7. Blocked and unverified items

| Id | Item | Status |
| --- | --- | --- |
| B1 | Whether the native `needle` generation-3 decoder constrains arguments to the declared `enum` | INFERENCE_TO_TEST — validators enforce V2/V3 regardless; offline check with the local weights records the enum-violation rate |
| B2 | Whether the 16L model selects a newly added tool when a target is present | INFERENCE_TO_TEST — only the live run in §8 answers it |
| B3 | Root cause of the ~46 TPS slowdown | Undetermined (environmental per `CLOSEOUT.json`); handled by the throughput gate, not by this ADR |
| — | RIMAPI | No new endpoint is needed. Nothing is `BLOCKED_NEEDS_LIVE_DISCOVERY` for this ADR |

## 8. Test plan

### 8.1 Offline (all required before any live run)

`tests/unit/test_needle_commitment_slots.py`:

- binding: 0–3 actionable commitments → slots `T1..Tn` in THAW-03 target order; oversize context →
  no slot bound and tool not presented;
- expansion per predicate and mode: `work_type_covered:W` in `MANUAL_OBSERVED` → `rebalance_work{W}`;
  in `SIMPLE_EQUIVALENT` → `NO_VERIFIED_ACTION_PATH`; research with / without allowlist entries;
- every V1–V9 reject case, each with its reason and a `REJECTED` link row where applicable;
- deny-by-default: extra key `{"target":"T1","pawn":1}` rejected (not stripped); lower-case `t1`,
  `T4`, integer `1`, `null` rejected;
- expansion never widens: property test over random commitments that every expanded pair is in the
  commitment's allowed paths;
- linked expansion records `EXPLICIT` with `via_slot`; other tools keep `PATH_MATCH` / `UNLINKED`;
- `capability_router` ignores the controller-side `owning_commitment_id` arg and emits the same intents
  as without it;
- static: no `advance_commitment` branch in `capability_router.py`; no RIMAPI import in
  `commitment_slots.py`; single-writer and 0-monitoring-request static tests still pass;
- flag-OFF invariance: catalogue list and hash, `NEEDLE_SYSTEM`, context string, routing and link rows
  identical to baseline fixtures;
- `HeuristicNeedleRuntime` never emits `advance_commitment`;
- replay: feed the recorded commitments-act Needle cycles (Cleaning / `prioritize_survival_tech`)
  through the new validators with the flag ON → identical outcome (no false `EXPLICIT`).

Optional offline model check (no RimWorld): run the local 16L weights on recorded prompts with the
flag-ON catalogue and record tool choice and enum-violation rate (B1). Informational, not a pass gate.

Gate: `ruff check .`, `mypy src/rimplayer`, `pytest -q` with no new failure against the baseline; the
diff touches only the §4.5 files.

### 8.2 Live acceptance run (idle PC, throughput-gated)

Setup: fresh disposable copy of `v21_base_manualprio` (sha `6e487aef…6941`), isolated profile, exact
8-mod order, pinned RIMAPI 1.10.0 DLL (sha `daa5163c…7304`), same CLI as the commitments-act run
(`python -u -m rimplayer run --hybrid-ai`), hands-off, ~30 min budget, flags `COUNCIL_ENABLED`,
`COMMITMENTS_ENABLED`, `MONITORING_ENABLED`, `COMMITMENT_ACTIONS_ENABLED` and
`NEEDLE_COMMITMENT_SCHEMA_ENABLED` ON in the controller environment only. Criteria are written to the
artifact directory before the runner starts.

**Throughput gate (pre-run, mandatory):** the operator confirms the PC is idle (no other heavy load).
After the save loads and before the controller starts, a read-only tick probe must measure
**≥ 300 ticks/s**. Below 300 → abort with verdict `NOT_EXERCISED_THROUGHPUT` (not FAIL). At most two
gate attempts per GO; no unbounded retry. A post-run tick probe is recorded too; if it is below 300,
or fewer than 6 real Needle cycles saw a bound slot, the run is `CONFOUNDED` / `NOT_EXERCISED`, never
PASS.

| # | Criterion | Pass |
| --- | --- | --- |
| N1 | Throughput gate | pre-run probe ≥ 300 ticks/s; post-run probe recorded |
| N2 | Exercised | ≥ 6 `REAL_LOCAL_AI_16L` cycles with ≥ 1 bound slot |
| N3 (primary) | Linkage | ≥ 1 `EXPLICIT` link row via slot whose expanded intent reached `ActionExecutor` and was judged `VERIFIED_EFFECT` or skipped as already-satisfied |
| N4 (primary) | Completion | ≥ 1 commitment DONE by predicate evidence (THAW-03 C3 wording) |
| N5 | Deny-by-default | every invalid slot proposal rejected with a reason; 0 `advance_commitment` reaching routing unexpanded; slot-reject rate reported |
| N6 | No conflict | 0 P8 linked writes reverting a P0–P4 write on the same `(pawn, work)` within 2,500 ticks; 0 oscillation on a work type |
| N7 | Hierarchy | 0 `ActionExecutor` bypass; mutation routes all allowlisted; 0 new routes; total RIMAPI rate ≤ +10 % vs a flags-OFF same-save control |
| N8 | Output health | 0 truncated Needle outputs at 128 tokens; Needle timeout rate not above the flags-OFF control |
| N9 | Isolation | normal-profile hash unchanged; pinned build; no other locked domain touched |

Verdicts: N1–N9 PASS → PASS. N3 PASS and N4 not reached within the budget → `PARTIAL` (linkage proven,
completion not). Any N5–N9 failure → FAIL and rollback. Artifacts:
`artifacts/v2_needle_schema/<stamp>/` with `LIVE_CRITERIA.json`, link-row extract, cycle bindings and
`CLOSEOUT.json`.

## 9. Open questions for the operator

1. **Order vs the gated rerun.** Run the no-code rerun behind the throughput gate first (recommended by
   PROJECT_STATE) and only implement this ADR if linkage still fails, or implement this directly?
   **Answer: user chose implement-before-rerun, 2026-09-29.**
2. **Slot tool vs reference parameter.** This ADR recommends the single `advance_commitment{target}`
   tool. The alternative — adding a `commitment_ref` enum to each target tool — keeps the model choosing
   the argument (the observed failure) and needs optional parameters, which `_tool_schema` does not
   support today. Confirm the recommendation.
3. **Heuristic fallback.** Keep `HeuristicNeedleRuntime` blind to `advance_commitment` (recommended),
   or let it emit `advance_commitment{T1}` when a slot is bound? *(Implemented per the recommendation, §14;
   the operator may still revisit.)*
4. **Free-string parameters.** `expand_crops.{priority,expansion,crop_bias}`, `change_crop_mix.crop_bias`
   and `change_research_priority.project` stay free strings at the schema level (checked afterwards).
   Convert them to static enums in a follow-up ADR, or accept post-hoc validation?
5. **Firefighter in the work-type enum.** `rebalance_work` / `assign_backup_role` allow `Firefighter`,
   so Needle can write Firefighter = 2 at P8, lowering the fire reflex's rank 1 in manual mode. Out of
   scope here (models.py locked); fold into `ADR-V2_1-FIRE-DOMAIN-01` or a follow-up?
   **Answered 2026-09-29 (user GO): removed by the follow-up `ADR-V2_1-HIERARCHY-THAW-04`.** The
   shared work-type enum now lists 21 values; slot expansion never yields a Firefighter write
   (`firefighter_reserved_for_reflex`, `REJECTED` link row). The flag-OFF catalogue hash in §14 moved
   from `614fff52…eb715` to `964182b4…31ca2` as a result; `models.py` is unchanged.
6. **Acceptance budget.** Is the 30-min / ≥ 6-cycle bar enough, or should N2 require more cycles (for
   example ≥ 12, needing a longer run)?
7. **Model fallback.** May the acceptance run fall back to the 20L weights if 16L is unavailable, or is
   that `NOT_EXERCISED`?

## 10. Ownership (ADR-006 fields)

### Current owner

- Selection: Needle 3 (16L) via `CactusNeedleRuntime`, P8, semantic tools only.
- Routing: `capability_router.proposals_to_intents` → `ActionIntent` (P8); execution only through
  `ActionExecutor`.
- Linkage: `commitments/linkage.py` (THAW-03, observational).

### Proposed responsibility

- Needle chooses *whether* and *which* target to advance (or anything else from the catalogue).
- The controller binds slots, expands to the verified path and attributes the link. It never invents a
  path, predicate or argument outside actionability.
- `ActionExecutor` remains the sole mutator; nothing in this ADR calls RIMAPI.

### Arbitration priority

- Unchanged: expanded intents are P8 (`P8_STRATEGIC`) with the existing router key format. P0 lifecycle,
  P1 lethal, P2 combat, P3 medical, P4 fire/starve/temp, P5 infra and P6 Day-0 all outrank them.

### Override semantics

- Reflexes, combat, medical and Day-0 are unaffected. A P8 expansion never overrides a stronger owner;
  pawn-scoped ownership (2,500-tick TTL) and idempotency (60,000-tick TTL) apply as today.
- Operator override: flag OFF.

## 11. Rollback

- Flag OFF (the committed default); no deletion needed. Full rollback: revert the implementation
  commits. No schema migration: `via_slot` is optional.
- Trigger rollback (flag OFF) if: any N5–N9 criterion fails; a kill condition (spec §39) fires; Needle
  fights reflexes or oscillates on a work type; no-effect loops rise; the flag-OFF invariance test ever
  fails; or the RIMAPI rate rises beyond N7.

## 12. Re-lock condition

`hierarchy` returns to fully `LOCKED` when any of:

1. the implementation lands, offline tests pass and the §8.2 run PASSes → re-lock with the evidence
   recorded (flag stays default OFF; default-ON needs a separate GO);
2. a §8.2 criterion or a kill condition fails → flag OFF, re-lock, record the failure;
3. the operator declines or withdraws the GO → re-lock with no change;
4. the RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before
   re-evidence;
5. the work needs an edit outside §4.5 → stop; a new ADR or an amendment is required.

## 13. Consequences

- `EXPLICIT` linkage becomes reachable without letting Needle choose a priority, pawn, cell, project or
  route: the model picks a slot, the controller picks the verified path.
- Argument-selection failures (Construction vs Cleaning) disappear for slot proposals; failures that
  remain are model tool-choice failures, which the live run measures directly.
- The 18 existing tools, their free-string parameters and `PATH_MATCH` behaviour are unchanged.
- `hierarchy` stays `CHANGE_POLICY=LOCKED` for everything outside §4.5.

## 14. Implementation notes (2026-09-29)

Implemented offline on top of `29bc748`. The diff touches only the §4.5 files. No new route, DTO,
`AllowedMutation`, allowlist entry or semantic kind. `capability_router.py`, `router.py`, `graph.py`,
`authorization.py` and `models.py` are unchanged.

| File | What landed |
| --- | --- |
| `config.py` | `needle_commitment_schema_enabled: bool = False` |
| `planner/semantic_registry.py` | `ADVANCE_COMMITMENT_SPEC` (§4.1), kept **outside** `SEMANTIC_REGISTRY` so every registry consumer (router, cloud schemas, the heuristic) is unchanged; `get_tool` resolves it; `needle_catalogue_definitions(commitment_schema=True)` appends it (19 tools) |
| `planner/prompts.py` | `NEEDLE_SYSTEM_COMMITMENT_SLOTS` = `NEEDLE_SYSTEM` + the §4.4 sentence; `NEEDLE_SYSTEM` byte-identical |
| `planner/needle.py` | `CactusNeedleRuntime(commitment_schema=...)` picks catalogue and system text; `runtime_metadata` adds `commitment_schema_enabled` and `system_prompt_sha256` only when ON; `load_needle_runtime` passes the flag only when effective; `NeedlePlanner` removes the slot tool when the target section was dropped and marks `raw["commitment_slots"]` (`presented` / `dropped`) only when the tool was offered |
| `planner/commitment_slots.py` (new) | pure: `schema_effective`, `bind_slots`, `slot_arg_issue`, `expand`, `resolve_slot_proposals` (V1–V9 in §5 order) |
| `planner/validators.py` | `advance_commitment` gets V1 (`illegal_tool` when not a candidate, same as today's flag-OFF behaviour) and V2/V3 (`invalid_args:advance_commitment`); no other rule changed |
| `strategy/needle_context.py` | when the slot tool is a candidate, target lines read `T1 <objective>: <path> due Xh` (the `c1` ref is replaced, 96-char cap kept); if the target section is empty or dropped, the tool is removed from the `TOOLS` line and the target lines are cleared; budgets unchanged |
| `commitments/linkage.py` | optional `via_slot` on `ProposalVerdict` / `LinkRecord` (additive) |
| `loop.py` | effective flag read once at run start (one warning when requested but not effective); per-cycle `CycleBinding` built from the THAW-03 targets and logged as `needle slot binding {json}`; `_commitment_routed` splits slot proposals, expands accepted ones (routed through the unchanged `proposals_to_intents` at P8) and writes `REJECTED` link rows for the rest; the legacy batch path drops the slot tool |
| `tests/unit/test_needle_commitment_slots.py` (new) | 64 tests covering every §8.1 bullet |

Decisions and deviations recorded here:

- **Presentation signal.** "Presented this cycle" means `advance_commitment` is in
  `observation.commitment_tools`, and so in the retrieval candidates. It is added only when at least
  one slot is bound; `router.py` is unchanged.
- **Cloud escalation.** Because `router.py` is unchanged, a hybrid escalation's cloud candidate list may
  include the slot tool definition. A cloud-route `advance_commitment` is rejected (`illegal_tool`,
  V1). Needle-only.
- **`via_slot` persistence.** The SQLite table `commitment_intent_links` has no column for it, and no
  migration was added. `via_slot` is stored in the row's `reason` as `via_slot=T<n>` when the reason is
  otherwise empty (accepted rows). For rejected rows it is re-derived from the stored args, only when
  they are exactly `{"target": "T1"|"T2"|"T3"}`. Older ledgers read back with `via_slot=None`.
- **Research expansion order.** `research_project_allowlist` returns a `frozenset` with no "existing
  order". The fallback therefore picks `sorted(allowlist)[0]` so the choice is deterministic.
- **Binding storage.** The binding lives in memory for the cycle and is logged as one JSON line per
  cycle. There is no new ledger table.
- **Heuristic fallback (§9 Q3).** Implemented as recommended in §6. The slot tool is removed from
  `HeuristicNeedleRuntime`'s allowed set, and its decision logic is unchanged.
- **Commitments runtime prerequisite.** The commitments runtime exists only with `council_enabled` and
  `commitments_enabled`, and the linker only with `commitment_actions_enabled`. A live run therefore also
  needs `COUNCIL_ENABLED`.
- **Duplicate check (V8).** A slot counts as seen only after its proposal passes V1–V7, so an invalid
  first proposal does not block a valid second one for the same slot.

Flag-OFF invariance pinned against baseline digests (catalogue re-pinned to `964182b4…31ca2` by
`ADR-V2_1-HIERARCHY-THAW-04`, see §9 Q5): catalogue `614fff52…eb715` at implementation (18 tools),
`NEEDLE_SYSTEM` `a195405a…6a7f`, context `0d136f4e…ae78`. Routing and link rows for the THAW-03
fixture are unchanged.

Still unproven until §8.2: B1 (enum-constrained decoding) and B2 (whether 16L picks the tool), plus
N1–N9.

## 15. Live record: §8.2 via night-run step 1 (2026-09-29)

Three runs of night-run step 1 (`scripts/night_run/run_night.py --steps 0,1`, `--force-time`): a disposable
`v21_base_manualprio` copy, `--hybrid-ai`, all five flags ON in the controller environment only, 30-min controller
budget, hands-off, `runtime/LIVE_RUN.lock` held, RimWorld stopped after each. Planner diagnosis fields
(`needle.proposed`, `slot_tool_presented`, `commitment_slots`, `cloud.escalation_reason` / `outcome`) are in
`planner_decisions.proposal_json` from `14e1424` on, summarised in `COMMITMENTS_EVIDENCE.json` →
`planner_evidence`.

| Run | HEAD | ticks/s pre / post | 16L cycles (bound slot) | Slot proposals → EXPLICIT links | Linked outcomes | Commitments | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `artifacts/night_run/20260929_191724` | `5f9037b` | 360.0 / 536.3 | 59 (9) | 0 | none | 4 EXPIRED | FAIL (N3) |
| `artifacts/night_run/20260929_211212` (rerun 1) | `14e1424` | 360.0 / 709.5 | 47 (7) | 2 → 2 | `GAME_REJECTED` 1, `REJECTED_PRECONDITION` 1 (circuit open) | 4 EXPIRED | FAIL (N3) |
| `artifacts/night_run/20260929_220650` (rerun 2) | `45331d4` | 360.0 / 352.6 | 48 (12) | 2 → 2 | slot: `GAME_REJECTED` 2; `PATH_MATCH`: `VERIFIED_EFFECT` 1 | 1 DONE, 5 EXPIRED | FAIL (N3) |

N1 PASS in all three. N2 PASS (≥ 6 cycles with a bound slot in each). N3 FAIL. N4 not reached through a slot;
rerun 2 recorded the first live commitment DONE by predicate evidence (`workforce.work_type_covered`
Research, `{"covered": 1, "min_pawns": 1, "outcome": "SATISFIED"}` at tick 1004359), through a Needle
`rebalance_work emphasis=Research` that was `PATH_MATCH`-linked and `VERIFIED_EFFECT` (pawn 670). N5: slot reject
rate 0.0, 0 rejects without reason. B2 answered live: **16L does choose `advance_commitment`** (2 of 7 and 2 of
12 presented cycles), and the router kept every one (0 lost to escalation or stale discard).

Why the slot links did not reach a satisfied outcome:

1. **Run 1:** no slot proposal reached routing (0 slot rows). The per-cycle evidence did not exist yet, so
   "not proposed" and "proposed, then escalated away" cannot be told apart; `14e1424` added it. Most cycles
   escalated to the cloud, which timed out after 20 s (48 `cloud planner failed: TimeoutError` lines), leaving
   those cycles without proposals.
2. **Rerun 1 — dead colonist kept as living (fixed, `45331d4`).** The last colonist (Speedy, 25414) went down
   at tick 788194 and every alert naming him cleared at 789050; writes to him succeeded up to 749251 and were
   all refused from 885241 ("does not have work settings initialized"; RimWorld nulls `workSettings` on death).
   Both EXPLICIT links (ticks 1015139, 1021041, `work_type_covered` Construction) came after the death. RIMAPI
   returns `Ok([])` for `/colonists` once nobody is alive (VERIFIED_BINARY), and the observer replaced the
   empty list with cached detailed rows, so pop stayed 1 for 340k ticks. Fixed in the observer (not a
   hierarchy file): a successful empty colonists read now means 0 living colonists, and a failed read keeps the
   last rows (+4 tests, `tests/unit/test_observer_no_colonists.py`). The fixed path was not exercised live:
   nobody died in rerun 2.
3. **Rerun 2 — slot expansion targets a pawn whose work type is disabled (open, needs a thaw).** Both
   EXPLICIT links were `work_type_covered` Doctor (ticks 685018, 1019588). The only living pawn (Winnie, 670)
   has Doctor disabled, and RIMAPI refused both `set_work_priority` writes: "Cannot set priority for disabled
   work type Doctor on pawn Winnie". The expansion goes through `capability_router._work_family`, which writes
   to every `state.living()` pawn without the `work_policy.work_type_blocked` check that reflexes already use
   (CTRL-001), and the THAW-03 actionability check does not ask whether any living pawn can do the work type.
   Proposed fix (needs its own hierarchy thaw, both files are outside §4.5): skip blocked pawns in the
   expansion; mark a `work_type_covered` target BLOCKED (`NO_CAPABLE_PAWN`) when no living pawn can take the
   work type, so it is not offered as a slot.

Other observations: the hybrid cloud escalation stayed unavailable in every run (rerun 1: 30 timeouts,
rerun 2: 20; `qwen3.7-flash` takes 9–15 s even on a tiny payload against the 20 s timeout, and a longer
timeout would raise stale discards); spend $0.0013–0.0018 per run. Flag stays default OFF; `hierarchy` stays
LOCKED (§12 cond. 2). Rerun budget for this campaign is used up (2 of 2).

### 15.1 Item 3 after `ADR-V2_1-HIERARCHY-THAW-06` (2026-09-29)

Item 3 is **fixed offline, not yet resolved live**. `ADR-V2_1-HIERARCHY-THAW-06` (user GO 2026-09-29,
implementation `6b788dc`, behind this ADR's flag) skips pawns that cannot do the work type when a slot is
expanded, and rejects a `work_type_covered` slot with `NO_CAPABLE_PAWN` (link row `REJECTED`, commitment
`BLOCKED`) when no living colonist can do it. The capability test is the reflex check
(`work_policy.work_type_blocked`) plus the relevant skill's `totally_disabled` / `permanently_disabled` flag,
because live RIMAPI rows omit disabled work types and the reflex check alone misses Winnie's Doctor. The
rerun-2 replay is covered offline (0 writes to 670 for Doctor; Construction still written).

| Run | HEAD | ticks/s pre / post | 16L cycles (bound slot) | Slot proposals → EXPLICIT links | Linked outcomes | Commitments | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `artifacts/night_run/20260929_235546` (THAW-06 rerun 1) | `6b788dc` | 45.8 (step 0 gate) / — | — | — | — | — | NOT_EXERCISED_MACHINE_STARVED |

The step 0 TPS gate aborted the night before step 1 started (the game was stopped cleanly, lock released).
The starvation was machine-wide (all live launches by other tasks between about 23:56 and 01:31 local measured
45.6–46.4 ticks/s, against 360.0 earlier the same day), so the second THAW-06 rerun was not spent. N3 / N4
stay open; the next step 1 rerun needs a machine that passes the gate.
