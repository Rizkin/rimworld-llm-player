# ADR-V2_1-HIERARCHY-THAW-05 — Scoped hierarchy thaw: Needle meal-bill tool (`increase_meal_production`)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29). Implemented behind a default-OFF flag; live `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE` at 360.0 ticks/s (tool not retrieved: domain `MOOD`/`RESEARCH`, §9). §10 Q2 resolved 2026-09-29 (user decision): meal-bill retrieval trigger, §3.10 (offline only; live re-check pending, §9.2) |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38 (a locked domain modified without ADR is a global stop), workspace rule "Needle 3 and cloud/Commander planners may only propose semantic strategic intents", `ADR-V2_1-FOOD-THAW-02` §3.5 / §7 ("un-hiding the meal tool requires LP-03a/LP-03b PASS … plus a separate GO") |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): the native Needle catalogue, retrieval, validators and strategic routing. `food` is **not** re-thawed: the table selector, recipe allowlist and verifier stay exactly as FOOD-THAW-02 left them |
| Issues | `B-C10` (last step: Needle tool still `routed=False`); `ADR-V2_1-FOOD-THAW-02` §3.5 |
| Flag | `needle_meal_bill_enabled` (`Settings`, env `NEEDLE_MEAL_BILL_ENABLED`), **default OFF**, effective only with `food_thaw_02_enabled` |
| Evidence | `artifacts/worktable_bill_probe/20260929_171829/RECORD.md` (LP-03a / LP-03b / B-C10 controller path PASS, commits `35742d3`, `378320f`); `ADR-V2_1-FOOD-THAW-02` §8.1; live run of this ADR `artifacts/needle_meal_unhide/20260929_180708/` |
| Baseline | `main` @ `378320f` |

## 1. Context

FOOD-THAW-02 (commit `c3d4fd8`) made the controller, not the model, pick the work table for a meal bill:
`food_thaw.select_meal_bill_table` ranks `ElectricStove > FueledStove > Campfire`, lowest id wins, full
tables (`bills_count ≥ 15`) are skipped; `capability_router._increase_meal_production` attaches query
`building_id`; authorization allows only `recipe_def_name = CookMealSimple`. The Needle tools
`increase_meal_production` / `prioritize_food_infrastructure` stayed hidden (`routed=False`, §3.5) because
the work-table rows and the bill success path had never been seen live.

Both are now proven live on `v21_base_worktable` (sha `e37febb6…2c2f12`, one FueledStove id 35200):
LP-03a `WorkTableDto` row, LP-03b add / update / suspend / delete all `VERIFIED_EFFECT` (359.3 ticks/s), and
the controller meal path with the flag ON picked table 35200, `bill_add CookMealSimple` `VERIFIED_EFFECT`,
same key `ALREADY_SATISFIED` without a POST, `CookMealFine` refused locally (360.0 ticks/s). The user gave
the separate GO on 2026-09-29.

## 2. Naming: why HIERARCHY-THAW-05 and not FOOD-THAW-03

Every file this ADR touches is in the `hierarchy` domain (Needle catalogue, retrieval, validators, router
gate, Needle runtime construction). It changes the Needle catalogue hash, which HIERARCHY-THAW-04 and
NEEDLE-SCHEMA-01 treat as a hierarchy decision (§5 there). The food behaviour (selector, recipe allowlist,
verifier, bill DTOs) is reused unchanged, so a FOOD-THAW-03 would thaw a domain without changing it. The
precedent is THAW-04: a hierarchy thaw that narrows / widens what Needle may choose, answering a question
another domain's ADR left open (FIRE-DOMAIN-01 Q5 there, FOOD-THAW-02 §3.5 here).

## 3. Decision

Expose exactly one semantic tool, `increase_meal_production`, to Needle when the flag is effective.

### 3.1 What Needle sees and chooses

- Tool name and existing description ("Raise cooked-meal throughput when raw food outpaces cooking.").
  **No parameters** (`{"type":"object","properties":{},"required":[]}`). The spec in `SEMANTIC_REGISTRY` is
  unchanged (`routed=False`); presentation is decided by `is_presented_eligible` from the flag.
- Needle never sees a building id, bill id, coordinate, route, recipe or any DefName: the tool has no
  argument that could carry one, and the context lists tool names only (`TOOLS a|b|c`). A test pins that
  the prompt contains no table id, no `CookMeal` and no `/api/`.
- `NEEDLE_SYSTEM` is unchanged (flag OFF and ON). No prompt text is added to make Needle prefer the tool.
- `prioritize_food_infrastructure` (legacy, "one concept = one name") stays hidden.

### 3.2 What the controller resolves

Unchanged FOOD-THAW-02 path: `route_semantic_proposal` → `_increase_meal_production` → Cooking labour
(P8, as before) + `_meal_bill_intents` → `select_meal_bill_table` on the controller's own
`/map/work-tables` read → `bill_add {recipe_def_name: CookMealSimple, repeat_mode: Forever}`, query
`{building_id}`, key `strategy:meal-bill:<id>`, P8. Authorization: `BillAddMealRequest`
(`Literal["CookMealSimple"]`, `extra="forbid"`) + `BillAddQuery.building_id: StrictInt`. Executor, verifier
(per-building, `load_id` readback) and arbiter unchanged.

### 3.3 Deny-by-default validation (flag ON only)

`semantic_registry.meal_bill_issue(args, state)`, first failure wins:

| Rule | Reason |
| --- | --- |
| any argument at all (`recipe_def_name`, `building_id`, `bill_id`, coordinates, route, count, …) — **rejected, not stripped** | `invalid_args:increase_meal_production` |
| a `CookMealSimple` bill already on an allowlisted table | `meal_bill_already_present` |
| no allowlisted, non-full work table in the controller's read | `meal_bill_no_work_table` |

Applied in three places:

1. **Retrieval** (`tool_retrieval._strip_reason`, only when built from a `ColonyState`): the tool is not
   offered when there is no table (`no_meal_work_table`) or a meal bill exists (`meal_bill_present`).
2. **Validator** (`validate_decision`): the table above. Existing escalation semantics apply (hybrid →
   cloud; a cloud result with any issue is emptied).
3. **Router last line** (`route_semantic_proposal`): the same check returns no intent at all (no labour,
   no bill). Needed because NEEDLE-only mode routes proposals even when validation failed (`router.run_route`
   returns the Needle decision with its proposals).

The recipe is never a model choice; any other recipe on the wire still fails authorization
(`AUTHORIZATION_REJECTED`, FOOD-THAW-02 §3.4).

### 3.4 Bounds

| Bound | Mechanism |
| --- | --- |
| Bills per table | ≤ 1 controller meal bill per colony (so ≤ 1 per table): `meal_bill_present` stops routing, retrieval and validation once a `CookMealSimple` bill exists on any allowlisted table; tables at RIMAPI's 15-bill stack limit are never selected |
| Dedup | idempotency key `strategy:meal-bill:<building_id>`; arbiter answers `ALREADY_SATISFIED` for a repeated key (same cycle or later); the verifier precheck answers `ALREADY_SATISFIED` when the readback shows a `CookMealSimple` bill on that building (also after a restart) |
| Rate | the existing strategic cadence (Needle every `needle_interval_hours` / `planner_game_ticks_interval`, `planner_min_wall_interval_seconds`), idempotency TTL 60,000 ticks for this `IMMEDIATE` intent, per-kind breaker (5 failures → `CIRCUIT_OPEN`). At most one `bill_add` per proposal. Same as every other routed tool; no new limiter |

### 3.5 Flag choice: new `needle_meal_bill_enabled`, effective only with `food_thaw_02_enabled`

- `food_thaw_02_enabled` is a food flag whose default-ON is pending its own GO (LP-04, restart footprints,
  FOOD-THAW-02 §12.8). Riding on it would change the Needle catalogue hash the day food is flipped, mixing
  a hierarchy change into a food rollout.
- A separate flag gives independent rollback: turn the Needle tool off without touching growing zones.
- The composite rule follows NEEDLE-SCHEMA-01 (`needle_commitment_schema_enabled` effective only with
  its prerequisites): the router's `building_id` and recipe allowlist exist only under FOOD-THAW-02, so
  with food OFF the tool would route the HEAD body that authorization rejects. `cli._runtime` sets the
  process switch and logs one warning when the flag is requested without food.
- Kept `food_thaw_02_enabled` ON alone keeps the tool hidden (FOOD-THAW-02 test still pins it).

### 3.6 Cloud / Commander

The existing pipeline shares the candidate list: in hybrid escalation, `router.run_route` passes the
same retrieval candidates to the cloud planner. Following the rule "validators must enforce the same
limits" when the catalogue is shared (and unlike NEEDLE-SCHEMA-01's slot tool, which is bound to one
Needle cycle), a cloud proposal of `increase_meal_production` goes through the same validator, router
last line, authorization and executor. Any issue empties the cloud result (existing behaviour). No cloud
schema, prompt or Commander doctrine changes; the Commander still writes doctrine only.

### 3.7 Heuristic fallback

Per NEEDLE-SCHEMA-01 §6 precedent: `HeuristicNeedleRuntime` removes the tool from its allowed set, so a
fallback cycle can never emit it. Live acceptance counts only `REAL_LOCAL_AI_16L` cycles.

### 3.8 Retrieval scoring

`tool_retrieval._score` uses `is_presented_eligible(item)` instead of `item.routed` for the "routed" bonus
(identical with the flag OFF: only eligible items are scored). The meal tool gets +3 when a table is
selectable, the same actionability bonus as `start_hunting` (huntable) and `expand_crops` (farming
possible). No other ranking change.

### 3.9 Permitted change set

| File | Change |
| --- | --- |
| `src/rimplayer/config.py` | `needle_meal_bill_enabled: bool = False` |
| `src/rimplayer/planner/semantic_registry.py` | `MEAL_BILL_*` constants, flag helpers, `meal_bill_issue`, flag-aware `is_presented_eligible`, `needle_catalogue_definitions(meal_bill=)` |
| `src/rimplayer/planner/validators.py` | one flag-gated `meal_bill_issue` check |
| `src/rimplayer/planner/capability_router.py` | routed gate via `is_presented_eligible`; flag-gated last-line check |
| `src/rimplayer/planner/tool_retrieval.py` | flag-gated facts / strip reasons; score as §3.8 |
| `src/rimplayer/planner/needle.py` | `CactusNeedleRuntime(meal_bill=)`, `load_needle_runtime` passes it when effective, metadata flag, heuristic exclusion |
| `src/rimplayer/cli.py` | `_runtime` sets the switch (+ one warning) |
| `tests/unit/test_needle_meal_bill.py` (new) | §6 |

Added by the Q2 resolution (§3.10, user decision 2026-09-29):

| File | Change |
| --- | --- |
| `src/rimplayer/config.py` | `needle_meal_bill_trigger_food_days: float = 3.0` |
| `src/rimplayer/planner/semantic_registry.py` | `MEAL_TRIGGER_FOOD_DAYS_DEFAULT`, `MEAL_TOOL_*` reason codes, threshold switch |
| `src/rimplayer/planner/tool_retrieval.py` | `ToolRetrievalResult.meal_tool_reason`; flag-gated trigger after the normal selection |
| `src/rimplayer/planner/router.py` | one log line + `raw["meal_tool"]` when the reason is set; `with_priority_tools` keeps a shown meal tool |
| `src/rimplayer/loop.py` | `_record_strategy` copies `raw["meal_tool"]` into `planner_decisions.proposal_json` when set |
| `src/rimplayer/cli.py` | `_runtime` sets the threshold switch |
| `tests/unit/test_needle_meal_trigger.py` (new) | §3.10 tests |

**Not authorized:** `food_thaw.py`, `authorization.py`, `models.py`, `verification.py`, `executor.py`,
`arbiter.py`, `observer.py`, `ledger.py` (no schema change), `graph.py`, `prompts.py`, `needle_context.py`,
`capability_router.py` beyond §3.3, any other tool spec or parameter, Council / Commander / Grand Strategy,
any RIMAPI or bridge route, DTO or `AllowedMutation`. An edit outside §3.9 stops the item.

### 3.10 Meal-bill retrieval trigger (§10 Q2, user decision 2026-09-29)

**Rule.** With the flag effective and retrieval built from a `ColonyState`, after the normal
domain → strip → rank → META selection, `increase_meal_production` is put into that cycle's candidates when

`food_days < needle_meal_bill_trigger_food_days` **OR** (a selectable meal table exists **AND** no meal bill exists)

and the §3.3 eligibility gates still pass. The gates win: no allowlisted non-full table, or a
`CookMealSimple` bill already present, keeps the tool out whatever the food level. So in practice either arm
needs a table without a meal bill; the food arm only changes the reason code (below), not the outcome. This is
the user's decision taken literally: a low-food colony with no stove is still not shown a tool the router
could never resolve.

**Threshold.** `Settings.needle_meal_bill_trigger_food_days` (env `NEEDLE_MEAL_BILL_TRIGGER_FOOD_DAYS`),
default **3.0** days. `cli._runtime` sets the process switch (`set_meal_bill_trigger_food_days`), same pattern
as the flag. 3.0 sits above the `FOOD` primary-domain cut (1.5) and the `FOOD` score bonus (2.0), so the band
1.5–3.0 days, where retrieval picks a non-food domain but food is not comfortable, is covered.

**Placement: alongside the domain, not replacing it.** The primary domain, its secondaries, the ranking and
the `DOMAIN` line of the context are unchanged. The tool is appended via the existing `_ensure` helper: if the
set is below its limit it is a pure addition; if it is full (usual case, 8), the lowest-ranked non-META domain
tool makes room. Why not switch the domain to `FOOD`: that would replace the goal / dependency lines and five
domain tools to surface one tool, and hide the real concern (mood, research) the scorer found. Why not grow
past the limit: the 4–8 / ≤10 bound and the context budget stay as they are (the `TOOLS` line shows at most
10 names). META reservations (`hold_current_plan`, `mark_objective_blocked`, `request_strategic_review`) are
never displaced. `router.with_priority_tools` (THAW-03 commitment tools first) skips a shown meal tool when
it trims trailing tools; if it still has to go, the reason becomes `hidden:no_slot`.

**Reason codes** (`ToolRetrievalResult.meal_tool_reason`, `None` whenever the flag is not effective):

| Code | Meaning |
| --- | --- |
| `shown:domain` | normal domain retrieval already selected it (e.g. `FOOD` primary / secondary) |
| `shown:trigger_food_low` | added by the trigger; `food_days` below the threshold |
| `shown:trigger_table_no_bill` | added by the trigger; food at or above the threshold, table without meal bill |
| `hidden:meal_bill_present` | gate: a `CookMealSimple` bill exists on an allowlisted table |
| `hidden:no_meal_work_table` | gate: no allowlisted, non-full work table |
| `hidden:<strip>` | any other existing strip reason (none applies to this tool today) |
| `hidden:no_colony_state` | retrieval without a `ColonyState` (qualification / reports); trigger not evaluated |
| `hidden:no_slot` | every slot held by META or commitment tools |

Recorded per cycle: `router.run_route` logs `needle meal tool tick=… domain=… food_days=… presented=…
reason=…` for every planning cycle (also stale ones) and sets `needle_decision.raw["meal_tool"]`;
`GameLoop._record_strategy` adds `"meal_tool": <code>` to the `planner_decisions.proposal_json` row (written
for non-stale cycles). No ledger schema change. With the flag OFF none of these keys or lines exist.

**Bounds and determinism.** Pure function of the flag, the threshold, `observation.food_days` and the
controller's own `/map/work-tables` + bills read. At most one tool added per cycle; the set size never
grows; no new request, no prompt text (`NEEDLE_SYSTEM` unchanged), no new parameter. Needle still sees only
the tool name. The heuristic fallback still removes the tool from its allowed set (§3.7), so a shown tool can
never be emitted by a fallback cycle. Validators, router last line, authorization and executor unchanged.

## 4. Ownership (ADR-006 fields)

| Field | Value |
| --- | --- |
| Owner | Needle (and hybrid cloud) propose the semantic tool only; `capability_router` emits `ActionIntent` (P8); `ActionExecutor` is the single writer |
| Mutations | `POST /api/v1/buildings/bills/add` (`bill_add`, already allowlisted), `set_work_priority` Cooking (already routed for this tool). No new route |
| Effect proof | bill `load_id` ↔ `GET /buildings/bills?building_id` (FOOD-THAW-02 §3.4, LP-03b fix) |
| Model exposure | tool name only; no ids, coordinates, routes, recipes or DefNames |
| Arbitration | unchanged: P8, key `strategy:meal-bill:<id>`; P0–P6 outrank it |

## 5. Catalogue hash

| | Flag OFF (unchanged) | Flag ON |
| --- | --- | --- |
| `catalogue_sha256` (meal flag only) | `964182b4e6cf731ba34a5d292c50b5b538b2537b02bcfda44d8c82850d131ca2` (18 tools) | `cb28cb5a0f7acafe1e05671dd56a0443eaf78d0a7e568094df339eddb35dd1d8` (19 tools; tool at registry position 3) |
| with `needle_commitment_schema_enabled` also effective | `df5f90ba…f8371` (19, NEEDLE-SCHEMA-01) | `f65a3879083fff055729f9af587d0aa510197ee741006a2a3b27740e78bdec9f` (20) |
| `NEEDLE_SYSTEM` sha256 | `a195405a…6a7f` | unchanged |
| Needle context (NEEDLE-SCHEMA-01 fixture) | `0d136f4e…ae78` | unchanged for the same candidates; the `TOOLS` line lists the tool only when retrieval offers it |
| §3.10 trigger (Q2) | no change to any pin above | native catalogue hashes unchanged (the trigger only changes per-cycle candidates, not `tools=`); `NEEDLE_SYSTEM` unchanged; with the trigger true the per-cycle `TOOLS` line gains `increase_meal_production` and loses the lowest-ranked domain tool when full, so the context string differs from the pre-Q2 flag-ON context for the same state (intended); trigger false → identical to pre-Q2 flag ON |

- Flag OFF is byte-identical: the existing pins in `test_needle_commitment_slots.py` stay as they are, and
  the new tests re-check them with the meal flag requested but food OFF, and food ON but meal OFF.
- Flag ON: `ensure_tool_index` sees the new hash at the first start, discards a stale on-disk index and
  rewrites the sidecar once (existing behaviour, as in THAW-04 §5). The live run points the sidecar at a
  scratch path so the production sidecar is not rewritten.

## 6. Tests

`tests/unit/test_needle_meal_bill.py` (35 tests, mocked Needle runtime and transport):

- flag default OFF; effective only with `food_thaw_02_enabled` (4 combinations);
- flag OFF byte identity (3 combinations): catalogue hash, `NEEDLE_SYSTEM`, context fixture,
  presented count, retrieval strips `:unrouted`, router returns `[]`, validator adds nothing; runtime
  construction and `load_needle_runtime` pass `meal_bill` only when effective;
- flag ON: catalogue 19 tools with the pinned hash, no parameters, legacy tool still hidden; runtime
  metadata; retrieval offers the tool, strips it without a table / with a meal bill;
- Needle proposal → `run_route` (NEEDLE) → validation clean → router resolves stove 35200 → `bill_add`
  query `building_id` → `authorize` passes → mocked executor `SUCCESS` + `VERIFIED_EFFECT`; prompt carries
  no id / recipe / route; ElectricStove > FueledStove > Campfire, lowest id, full table skipped;
- no table → `meal_bill_no_work_table`, router `[]`;
- seven model-argument shapes (incl. `CookMealFine`, `building_id`, coordinates) → `invalid_args`, router
  `[]`; `CookMealFine` / `CookMealLavish` / other recipes → `AuthorizationError`;
- dedup: two proposals in one cycle → one POST, second `ALREADY_SATISFIED`; then
  `meal_bill_already_present`; same key after restart → `ALREADY_SATISFIED` from readback, no POST;
- hybrid cloud sees the shared candidate and is emptied on an argument;
- heuristic fallback never emits the tool;
- Firefighter still reserved (catalogue, validator, router) with the flag ON (`5265c85` not regressed).

`tests/unit/test_needle_meal_trigger.py` (53 tests, §3.10, mocked Needle runtime):

- threshold default 3.0 (config and module), env-configurable, switch moves the food arm;
- low food (1.0 days) → shown in six non-food domains (`shown:trigger_food_low`), domain unchanged;
- table without meal bill at 5.0 days → shown in the same domains (`shown:trigger_table_no_bill`);
  `FOOD` primary → `shown:domain`;
- set size unchanged and ≤ limit (4 / 8 / 10), META kept, only the lowest-ranked non-META tool displaced;
- `run_route` in the live-run domains `MOOD` and `RESEARCH` at 5.0 days: tool retrieved, prompt lists it and
  carries no id / recipe / DefName / route, `raw["meal_tool"]` and the log line carry the code;
- meal bill present → `hidden:meal_bill_present` (low and comfortable food, `FOOD` too); no table / only a
  butcher table / full stove → `hidden:no_meal_work_table` even at 0.5 days; no colony → `hidden:no_colony_state`;
- flag ON, trigger false → candidate list identical to flag OFF in six domains;
- reason code lands in `planner_decisions.proposal_json` (absent when not set);
- flag OFF (3 combinations, threshold forced to 99): no reason, no tool, catalogue / `NEEDLE_SYSTEM` / context
  pins unchanged, no `meal_tool` key in `run_route` raw; flag-ON catalogue hash unchanged;
- commitment priority tools keep a shown tool; `hidden:no_slot` when it must go;
- Firefighter still reserved with the trigger firing (`5265c85`); heuristic fallback never emits the tool
  although it is retrieved.

## 7. Rollback

`NEEDLE_MEAL_BILL_ENABLED=false` (default) → catalogue, retrieval, validator and router identical to
`378320f`. The §3.10 trigger alone: revert its commit (flag ON then behaves as before Q2); setting
`NEEDLE_MEAL_BILL_TRIGGER_FOOD_DAYS=0` removes only the food arm's reason code, not the table arm. Full
rollback: revert the commit. No ledger schema, DTO or allowlist change. A meal bill the
tool already created stays in the game (the player or `bill_delete` can remove it).

Trigger rollback if: a meal bill lands on a non-allowlisted table or with another recipe; more than one
controller meal bill appears; the flag-OFF hash test fails; Needle picks the tool in a loop that produces
`GAME_REJECTED` / `CIRCUIT_OPEN` rows.

## 8. Re-lock condition

`hierarchy` returns to `LOCKED` when this commit lands with offline tests passing (flag default OFF).
Default-ON needs its own GO, after `food_thaw_02_enabled` is default ON. Any edit outside §3.9 needs a new
ADR.

## 9. Live evidence

### 9.1 Run `artifacts/needle_meal_unhide/20260929_180708/run_181001/` — `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE`

| Item | Value |
| --- | --- |
| Save | disposable copy `night_nm_20260929_180708` of `v21_base_worktable` (sha `e37febb6…2f12` before and after; copy deleted) |
| Profile | `BOT_DISPOSABLE_TEST` (`runtime/rimworld_data`); ModsConfig exact 8-mod order and prefs (`Never` / `False` / `True`) before and after; normal profile hash unchanged |
| Lock | `runtime/LIVE_RUN.lock` held by another task at start; waited 60 s, acquired, released after the game exited |
| Speed | 360.0 ticks/s (60.4 s window), 360.1 at stop — strong evidence |
| Flags | `food_thaw_02_enabled=true`, `needle_meal_bill_enabled=true`, `AI_MODE=needle`, cloud off |
| Needle | `REAL_LOCAL_AI_16L`, 19-tool catalogue, `catalogue_sha256=cb28cb5a…d1d8` (= §5 flag ON), `meal_bill_tool_enabled=true` |
| Colony | 2 colonists, `food_days` 5.06 → 4.50, table 35200 `FueledStove` `bills_count=0`, selector picked 35200, no meal bill present |
| Cycles | 8 real Needle calls (~1.2–1.7 s each), 0 POSTs |
| Wall-clock | 239.8 s after lock (budget 600 s) |

Retrieval domain was `MOOD` (cycles 0–1) then `RESEARCH` (cycles 2–7). Neither has `FOOD` as primary or
secondary, so `increase_meal_production` was **never in the presented list** (`meal_tool_presented=false`
every cycle). Needle proposed `increase_hauling` / `mark_objective_blocked` / `increase_cleaning` or an empty
call. So the controller path (resolution → authorization → `VERIFIED_EFFECT`) was not reached live by a
Needle choice; it stays proven offline (§6) and by the controller-driven B-C10 PASS (`378320f`). No prompt,
retrieval or context change was made to force the choice (§3.9). Live Needle selection is open under §10 Q2.

### 9.2 After §3.10 — live re-check (pre-night checks 2026-09-29): trigger PASS, `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE`

Runs `artifacts/pre_night_checks/20260929_185231/run1_zone_meal/` (8 cycles, 359.5 ticks/s) and
`run1c_zone_notclear/` (3 cycles, 360.0 ticks/s); both `EVIDENCE_SUMMARY.json` → `meal`. Disposable copies of
`v21_base_worktable` (sha unchanged, copies deleted), `BOT_DISPOSABLE_TEST`, lock taken and released, game
stopped cleanly. Real `GameLoop` (`python -m rimplayer run --local-ai`), `food_thaw_02_enabled` +
`needle_meal_bill_enabled` ON, real Needle `REAL_LOCAL_AI_16L`, cloud off. The same runs carried the
FOOD-THAW-02 §14 test (an `expand_crops` proposal appended after the planner); that injection did not touch
the Needle prompt, retrieval or the meal tool.

| Check | Result |
| --- | --- |
| Log `needle meal tool … presented=True reason=shown:trigger_table_no_bill` | 11 / 11 cycles |
| `increase_meal_production` in `retrieved_tools` | 11 / 11 (domain `RESEARCH` in run 1, `MOOD` in run 1c) |
| Tool name in the prompt's `TOOLS` line (captured prompt text) | 11 / 11 |
| `35200`, `CookMealSimple`, `FueledStove`, `building_id`, `recipe_def_name`, `bill_id` in the prompt | none |
| `planner_decisions.proposal_json` with `"meal_tool": "shown:trigger_table_no_bill"` | 11 / 11 rows |
| Native catalogue hash (tool-index sidecar written by the run) | `cb28cb5a…d1d8` = §5 flag ON |
| Needle chose the tool | no: `increase_cleaning` (7) or nothing (1) in run 1, `mark_objective_blocked` / `increase_hauling` in run 1c; 0 `bill_add` rows |

Verdict: the §3.10 trigger works live (presented every cycle); the Needle choice stays
`NOT_EXERCISED_MODEL_DID_NOT_CHOOSE`. No prompt was changed to force it. So the flip to
`hidden:meal_bill_present` was not reached live either.

Expectation written before the run:

On `v21_base_worktable` (FueledStove 35200, `bills_count=0`, food ~4.5–5.1 days, domain `MOOD` / `RESEARCH`)
the trigger's table arm is true, so a re-run with the same flags should show, every Needle cycle until a
meal bill exists: log `needle meal tool … presented=True reason=shown:trigger_table_no_bill`,
`increase_meal_production` in `retrieved_tools` and in the prompt's `TOOLS` line, `"meal_tool"` in each
`planner_decisions.proposal_json`, the same native catalogue hash `cb28cb5a…d1d8`, and no id / DefName in the
prompt. If Needle picks it: one `bill_add CookMealSimple` on 35200 `VERIFIED_EFFECT`, after which the reason
flips to `hidden:meal_bill_present` and the tool leaves the candidates. If Needle still does not pick it, the
verdict is `NOT_EXERCISED_MODEL_DID_NOT_CHOOSE` with `presented=True` (a model choice, no longer retrieval).

## 10. Open questions

1. **Cooking labour side effect.** The tool also emits the pre-existing Cooking priority-1 writes for every
   living colonist (FOOD-THAW-02 "labour as before"). Keep, or make the Needle tool bill-only?
2. **Retrieval domain.** ~~The tool is ranked in the `FOOD` domain (primary when `food_days < 1.5`) and as a
   secondary in `GENERAL` / `LABOUR` / `RECRUITMENT` / `TRADE` / `PRODUCTION`. With food comfortable and a
   `RESEARCH` primary it is not offered. Accept, or add a meal-specific retrieval trigger?~~ **RESOLVED
   2026-09-29 (user decision):** show the tool when food is low (< 3.0 days) OR a usable work table exists
   with no meal bill; implemented as §3.10 (flag-gated, alongside the domain, reason code per cycle).
3. **More than one meal bill.** One `CookMealSimple` bill per colony is the cap. Larger colonies may want
   one per stove or a `TargetCount` bill; both need a new ADR (repeat mode / count are fixed today).
4. **Day-0 bill (FOOD-THAW-02 OQ-3).** Day-0 still picks its stove from `/map/buildings`; unify with the
   selector?
