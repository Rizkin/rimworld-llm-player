ARCHIVED TRACKER — current state is PROJECT_STATE.md

# Error log and possible issues

Review pass of 2026-09-21 19:10 (UTC+5:30) over CHECKLIST.md, IMPLEMENTATION_STATUS.md, all gates 0A–9B and all controllers under `src/rimplayer`.
Sections 0–7 are the audit as written. Section 8 records **Survival patch 1**. Section 9 records the hive follow-up and the passing day-1 smoke (2026-09-21 22:22–23:35). Section 10 records the command center, strategy cards, evidence certification, and the run-prepare step (2026-09-22). Section 11 records the Commander / Needle foundation. Section 12 records the passing 1-day live epoch. Section 13 records the offline Needle 3 latency baseline and the stopped 3-day attach. Section 14 records blocked/aborted 20v16 depth measurement. Section 15 records production Needle 16L optimization PASS. Section 16 records Grand Strategy offline landing (live smoke not run). Section 17 records incomplete OpenRouter latency (no REPORT.md). Section 18 records Blocking Dialog Manager offline landing (not live PASS). Section 19 records canonical alert pipeline offline PASS. Section 20 is the 2026-09-22 docs-sync verified snapshot. Original entries stay as history; a `Status:` line says what later work did.

Severity: **ERROR** = wrong behaviour or false claim with evidence. **ISSUE** = likely problem or fragility, not yet proven live. **INFO** = worth knowing, no action required.

## 0. Checks re-run for this pass

| Check | Result | Notes |
| --- | --- | --- |
| `python -m ruff check .` | PASS | |
| `python -m mypy src/rimplayer` | PASS | 63 source files |
| `python -m pytest -q` | PASS 178 | 177 test functions, one parametrized twice |
| `python -m ruff format --check .` | 61 files would be reformatted | Not a gate requirement; INFO only |
| Live gate re-runs (0A–9A) | NOT RE-RUN | At audit time RimWorld was owned by series 2. Series 2 is archived. Later live evidence is the hive smokes in §8.4 and §9, not a re-run of gates 0A–9A. |

## 1. Live controller defects observed during Gate 9B (series 2 archived; see Status lines and §8–§9)

### E-1 ERROR — colonists stay drafted until they starve/exhaust while any low-level threat persists
- Where: `src/rimplayer/combat.py` `CombatDirector.plan` / `_intents` (phases DRAFT/RALLY/ENGAGE draft every fighter; undraft only in THREAT_CLEAR/RECOVERY after 3 consecutive no-hostile polls). `src/rimplayer/state.py` `compute_derived` sets `hostile_presence` from `creatures/summary` `enemies_count + insectoids_count + mechanoids_count` and now also from `fresh_wounds` (wounds ≤ 2500 ticks).
- Evidence (live, series 2 attempt 1, tile 112216, ~tick 211k / day 3.5): `insectoids_count=2` (insects somewhere on the map), alerts `Starvation`, `Exhaustion`, `Medical treatment needed`, `Colonist needs rescue`, `Colonist left unburied`; 1 of 3 colonists alive, `hunger 0.0`, fresh bleeding `Cut` hediffs, ~40 unforbidden `MealSurvivalPack` on the map. Drafted pawns do not eat, sleep, or receive tending.
- Why: no maximum draft duration; no needs-based stand-down (hunger/rest/bleeding); `insectoids_count` counts passive hives anywhere on the map; `fresh_wounds` keeps `hostile_presence` true for an hour after any hit, which re-drafts a pawn who just got tended.
- Suggested fix: undraft when hunger/rest below threshold or bleeding and no enemy within N cells; cap continuous draft at ~1 in-game hour without engagement; do not treat `insectoids_count` alone as an active threat (require enemies_count, fresh wounds, or an alert such as a raid letter); make fresh-wound hostility expire after one poll cycle rather than 2500 ticks.
- Status: **FIXED in Survival patch 1 (section 8)** via C-1/C-2/C-3/C-14. Hive day-1 (§9) proved the passive-insect path live: 8 insectoids, 0 drafts, `NO_THREAT`, starving 0. Draft → stand-down → re-draft is still unproven (that tile never engaged). Fresh-wound hostility still lasts 2500 ticks on purpose: it is the only live signal for factionless manhunters; the draft cap and stand-down reflex bound its cost.

### E-2 ERROR — series 2 measures a controller with E-1, so its rates will mostly be starvation/exhaustion wipes
- Where: `artifacts/runs/benchmark_lock.json` (rng 386978557), running process started 18:56.
- Decision needed from the user: continue as a baseline, or archive as series 2 ABORTED (keep counted attempts) and start series 3 after E-1 is fixed.
- Resolved 20:47: user chose to stop the process and archive series 2 (1 counted attempt) under `artifacts/runs/series2_aborted/` without starting fixes. See C-21 for the counted attempt.

### E-3 ISSUE — `food_days` undercounts on a fresh start
- Where: `state.py` `_nutrition_from_resources` reads `resources/summary.critical_resources.food_summary.total_nutrition`.
- Evidence: live after unforbid, 12 `MealSurvivalPack` stacks present but `total_nutrition 5.2`, `meals_count 0` → `food_days 1.08` LOW. Colonists are not starving. Conservative, but LOW food triggers food-priority behaviour and shows a misleading number in reports.
- Suggested fix: derive nutrition from `state.things` food rows (stack_count × per-def nutrition from `/def/all` or a small table of vanilla food defs) and only fall back to `total_nutrition`.

### E-4 ISSUE — hostile detection has no notion of distance or engagement
- Where: `state.py` `hostiles_from_creatures`, `combat.py`.
- `creatures/summary` gives counts only; there is no live route in use that lists hostile pawns with positions. `/api/v1/map/pawns?map_id=0` returns 41 rows with `position` but no faction/hostility field. The director rallies fighters to `defense_rally_A` regardless of where the threat is.
- Suggested fix: find a documented route exposing hostile pawn positions (check `/api/v1/pawns/details` with a documented query, or RIMAPI source `MapHelper`), else use `/map/pawns` minus colonists/animals as an approximation, and only draft when a hostile is within range of the colony centre.

## 2. Documentation mismatches (CHECKLIST.md / IMPLEMENTATION_STATUS.md)

### D-1 ERROR — stale test counts
- `CHECKLIST.md` line 9: "Last offline suite: ruff + mypy + pytest **167 passed, 1 skipped**". Actual at audit time: 178 passed, 0 skipped.
- `IMPLEMENTATION_STATUS.md` line 107: "174 passed". Actual at audit time: 178 passed.
- Status: **CORRECTED 2026-09-21 23:35.** CHECKLIST line 9 and IMPLEMENTATION_STATUS `last_successful_command` now say pytest **205 passed**, mypy 65 files, ruff clean.

### D-2 ERROR — stale header fields in IMPLEMENTATION_STATUS.md
- line 4 `last_successful_command: python -m rimplayer smoke random` — later commands succeeded (`smoke day0 --days 1` at 18:53, `benchmark --runs 30 --random-tiles` start at 18:56).
- line 13 `verified_save: ...rimplayer_gate9a_extreme_cold_resource_poor.rws` — newer verified saves exist (`rimplayer_gate9b_00..03.rws`, `rimplayer_gate4_temperate.rws` 18:53).
- Status: **CORRECTED 2026-09-21 23:35.** Header is `GATE_9B_HIVE_DAY1_PASS_NO_ACTIVE_SERIES`. `last_successful_command` is the 205-passed pytest plus the passing day-1 smoke. `verified_save` is `rimplayer_gate5_targeted.rws`.

### D-3 ISSUE — series 1 wording survives as if current
- `IMPLEMENTATION_STATUS.md` line 102: "Gate 9B locked: artifacts/runs/benchmark_lock.json rng_seed 1147062267" — that lock now lives under `artifacts/runs/series1_aborted/`; the current lock is rng 386978557.
- line 103: "progress in artifacts/runs/benchmark_progress.json. Every attempt counts." — fine for series 2, but the surrounding "Counted so far" list (lines 104–106) is series 1 and should be labelled as such.
- Status: **CORRECTED 2026-09-21 23:35.** `implementation_notes` labels both series as archived and uses rng 1555710522 / 386978557. No lock is described as active.

### D-4 INFO — CHECKLIST "Last offline suite" line is a single global number
- It goes stale every gate. Suggested: record the count per gate row or drop the line and point to CI output.

## 3. Alerts (requested this pass)
- Before this pass, `/api/v1/ui/alerts` was polled every fast tick but never persisted; the planner saw only `str(alert)` containing "break". Now: `ledger.alerts` table (open/clear transitions), `AlertTracker` in `GameLoop` and `Day0StartRunner` (benchmark reuses it), `PlannerObservation.alerts` + `threats` include starvation, run rows carry `alerts` summary and `last_alive.alerts`.
- INFO: the running series 2 process started before this change, so its SQLite rows will not include alerts. First runs with alert history will be whatever starts next.
- Verified live read-only against the current colony: 10 active alerts captured with priorities `Critical/High/Medium` and target pawn ids.

## 4. Rules compliance audit (single writer, deny-by-default, retries, hardcoding, ModsConfig, planner boundary, devquick)

Clean areas, verified by reading the cited lines:
- Single writer: the only gameplay mutation path is `executor.py:125` (`_execute_locked` after `authorize()`); lifecycle/saves/cli mutate via `executor.execute`; every direct `transport.request` elsewhere is `GET`; observer SSE is `GET`; planner/* import neither executor nor transport; `brain.py` does not exist.
- `FORBIDDEN_ROUTES` (`authorization.py:67–102`) covers pawn edit health/needs/skills/traits/basic/inventory/apparel/position/faction, pawn/item spawn, incident trigger, weather change, goodwill, builder paste/copy, destroy/repair, droppod, dev console/stuff/atlas, mods configure, devquick, forced interactions/relations, item image, lords/create; `FORBIDDEN_STATUS_FIELDS` blocks kill/resurrect/health/needs/stats/skills in bodies. Allowlist (`authorization.py:122–388`) contains no god-mode route.
- Hardcoded literals (`backgammon`, 99924, 89802, 5407, 11285, 51792, 100781): zero hits in `src/rimplayer`; present only in docs, artifacts and test fixtures.
- ModsConfig: `launcher.py:27–34` order is exactly Harmony, Core, Royalty, Ideology, Biotech, Anomaly, RIMAPI; writer at 148–189 rewrites on drift; `launcher.py:19–21,138,182,214,264–270` refuse the Ludeon user-profile path.
- Planner boundary: `graph.py` ends at `final_proposals`; `router.py:93–132` converts to `list[ActionIntent]`; `prompts.py` forbids raw HTTP/routes/coordinates; observation carries names and aggregates only.
- Devquick: only in `FORBIDDEN_ROUTES`; never posted.

### R-1 ERROR — allowlisted DTO with string IDs
- `models.py:375–377` `BuildingPowerQuery.buildingId: StrictStr`, `powerOn: StrictStr` (used by `toggle_building_power`, `authorization.py:337–345`). Rule: IDs must be integers.
- Suggested fix: `buildingId: StrictInt`; `powerOn` as `StrictBool` serialised to the documented query form, or confirm from the RIMAPI source what the query parser expects before changing.

### R-2 ISSUE — unbounded SSE reconnect loop
- `observer.py:205–223`: `while True` reconnect with `sleep(2.0)`, no max attempts or deadline; exits only on task cancel. Rule: no unbounded retry loops. SSE is optional and off in every gate, so impact is low.
- Suggested fix: cap attempts or back off to a ceiling and stop after N failures, flagging `sse_connected=false`.

### R-3 ISSUE — planners can propose unrestricted research DefNames
- `planner/tools.py:7–9` `choose_research_goal.project` is free-form; `planner/validators.py:19–22` only checks non-empty string; `planner/router.py:100–112` passes it straight into `set_research` query `name`. Rule: no unrestricted DefNames to Needle/cloud.
- Live impact is bounded (RIMAPI rejects unknown projects), but it violates the deny-by-default intent.
- Suggested fix: validate `project` against live `GET /api/v1/research/summary` (or `/def/all` ResearchProjectDefs) and reject anything not in the set.

### R-4 INFO — main AFK loop has no wall-clock bound when `--max-days` is omitted
- `loop.py:121–193` breaks on population 0 or `max_days`; that is a control loop, not a retry loop, so it is acceptable, but unattended runs should always pass `--max-days` or a wall limit.

## 5. Documentation vs repository / artifacts audit

Verified clean: every module, class, CLI suite and save name cited in both docs exists (saves listed under `runtime/rimworld_data/Saves`); gates 0A, 2, 6, 7A, 7B, 8, 9A artifacts (`endpoints.json`, `observer_day.json`, `combat.json`, `planner.json`, `cloud.json`, `regression.json`, `random.json`) agree with the checklist wording; all 23 `EngineeringFailure` and 3 `GameplayOutcome` members are covered by `regressions.py` (35 scenarios); versions (RimWorld 1.5.4063, RIMAPI 1.10.0, openai 2.30.0) match.

### D-5 ERROR — series 1 rng seed is wrong in both docs
- `CHECKLIST.md` line 33 "Series 1 (rng 1147062267)" and `IMPLEMENTATION_STATUS.md` line 102 "rng_seed 1147062267". Archived `artifacts/runs/series1_aborted/benchmark_lock.json` and `benchmark_progress.json` both say `rng_seed 1555710522` (locked 09:25:56Z). 1147062267 appears in no series-1 artifact.
- Suggested fix: replace with 1555710522 and cite the archived lock.
- Status: **CORRECTED 2026-09-21 23:35.** CHECKLIST row 9B and IMPLEMENTATION_STATUS `implementation_notes` use rng 1555710522.

### D-6 ERROR — Gate 9B PASS source does not exist yet
- Both docs point to `artifacts/rimapi_live/benchmark.json`; the file is only written when a series completes. Acceptable as a forward reference, but the wording should say "will be written".

### D-7 ERROR — IMPLEMENTATION_STATUS narrates series 1 as the active lock
- lines 102–106 (`implementation_notes`): "Gate 9B locked: artifacts/runs/benchmark_lock.json rng_seed ..." and "Counted so far: 0 temperate 55433 ..." describe series 1 while `next_exact_step` (line 84) and the live lock describe series 2 (rng 386978557, first tile 112216). Also line 97 "no set_forbidden intent is ever emitted" is present tense but fixed (line 89 and live `day0.json` `set-forbidden=1`). Line 99 "will count OTHER_CLASSIFIED if series 1 is resumed" is moot; series 1 is archived. Line 106 "series stopped 18:40" vs `ABORTED.json` `aborted_at 18:47:40` (stop was 18:40, archive 18:47; say both).
- Status: **CORRECTED 2026-09-21 23:35.** `implementation_notes` is current. The series-1 defect is under `gate9b_root_cause_historical_series1` in past tense. Stop 18:40 and archive 18:47 are both stated.

### D-8 ERROR — Gate 4 temperate tile 89802 has no live artifact
- `CHECKLIST.md` line 25 "Temperate 89802" and `IMPLEMENTATION_STATUS.md` line 64 "temperate_day0: PASS tile 89802 ticks 1784->62266". No JSON under `artifacts/` contains 89802; `day0_temperate.json` holds only arid/cold/resource_constrained rows and the current `day0.json` temperate tile is 100781 (today's fix check, which overwrote it).
- Suggested fix: keep gate artifacts per run (timestamped) instead of overwriting `day0.json`; either restore the 89802 evidence from `artifacts/runs/<run_id>/` if present or mark the temperate Gate 4 row as re-verified on 100781.

### D-9 ISSUE — cited artifacts disagree with PASS wording because later runs overwrote them
- Gate 1: `gate1_cycle.json` has `status BLOCKED_LIVE_TEMPORARILY`, `restart_launch FAIL`; the PASS evidence is `colony_config.json` (`configuration_accepted=true`) and the later `--cycles` runs. The checklist should name the artifact that proves PASS.
- Gate 3: current `replay.json` has `stockpile_posts 0` (stockpile pre-existing, `ALREADY_SATISFIED`); the "1 stockpile POST then 0" evidence is `replay_create.json`.
- Gate 5: canonical `gate5.json` contains only `arid`; temperate and cold numbers come from `gate5_temperate_pass_arid_start_fail.json` and `gate5_arid_fail_cold_pass.json`. No single artifact shows all three PASS.
- Gate 7C: `hybrid.json` reject route shows `validation_failure`, 0 intents, 0 mutations, but does not contain the phrase "draft pawn" quoted in the checklist.
- Gate 9A: "this planet max 22.1°C" is not stored in `random.json`.
- Suggested fix: each gate row should cite exactly one artifact path that contains every number quoted; stop overwriting suite artifacts (write `<suite>_<timestamp>.json` and a `latest` pointer).

### D-10 ISSUE — naming drift
- `CHECKLIST.md` C13 "LifecycleExclusiveMode" — no such class; the mechanism is the boolean `transport.lifecycle_exclusive`.
- Save `rimplayer_gate9b_02.rws` does not exist (attempt 2 was the external-shutdown crash, so no save was possible); docs only cite `_03`, which is fine, but a reader expecting `_00.._03` will look for it.

### D-11 ISSUE — stale header fields (duplicate of D-2, confirmed by the audit)
- `last_successful_command` predates `smoke day0` (18:53) and the series-2 start (18:56); `verified_save` is Gate 9A while a newer verified save `rimplayer_gate4_temperate.rws` (18:53) exists.

## 6. Controller logic audit (all controllers under `src/rimplayer`)

Every file listed in the review request was read in full (`brain.py` does not exist; the planner lives in `planner/*`). Items marked **verified** were re-read line by line by me after the audit; the rest are the auditor's findings with line references and should be re-checked when picked up. Nothing was changed.

### C-1 ERROR (verified) — passive insectoids count as hostiles; root cause of E-1
- `observer.py:69-75` `hostiles_from_creatures` sums `enemies_count + insectoids_count + mechanoids_count`. Live `insectoids_count` counts insects anywhere on the map (hives), so `state.hostiles` is non-empty for the whole run and `derived.hostile_presence` never clears. Conversely manhunters report `enemies_count 0`, so real animal attacks are not hostiles.
- Suggested fix: combat uses `enemies_count` + `mechanoids_count` only; insectoids become an alert-level warning; derive manhunter/predator presence from alerts (`Manhunter pack`, `Predator hunting`).
- Status: **FIXED (patch 1)**. `hostiles_from_creatures` sums `enemies_count + mechanoids_count`; `DerivedMetrics.insectoid_count` is a warning; `hostile_presence = hostile_count > 0 or under_attack (fresh wounds) or threat_alerts > 0` where threat alerts come from `alert_kinds.classify_label` (manhunter/predator labels are substring hints, not yet seen live). Test `test_c1_*`.

### C-2 ERROR (verified) — CombatDirector has no stand-down path other than "no hostiles for 3 polls"
- `combat.py:61-73` ENGAGE persists while any hostile signal exists; `137-152` undraft is emitted only in THREAT_CLEAR/RECOVERY (two plan calls), nothing in NO_THREAT. If an undraft is DEFERRED/REJECTED/CIRCUIT_OPEN the pawn stays drafted forever. No needs check (hunger/rest/bleeding), no time cap, no distance check, no attack job in ENGAGE (drafted pawns idle).
- Suggested fix: undraft any `is_drafted` pawn in NO_THREAT unconditionally; needs-based stand-down at P1; cap continuous draft; time out ENGAGE when no hostile is nearby.
- Status: **FIXED (patch 1)**. Undraft in THREAT_CLEAR/RECOVERY/NO_THREAT; `fighters()` excludes lethal-needs alert targets unless `under_attack`; `MAX_DRAFT_WITHOUT_CONTACT_TICKS=2500` forces THREAT_CLEAR and a `STANDDOWN_COOLDOWN_TICKS=5000` during which count/alert-only signals cannot re-draft (fresh wounds override). Downed pawns are dropped from `_known_drafted`. Still no attack job in ENGAGE and no distance check (E-4 open). Tests `test_c2_*`.

### C-3 ERROR (verified) — draft idempotency keys have no wave/tick component
- `combat.py:107,150` `draft:{pid}:on` / `draft:{pid}:off`; `arbiter.py:55-57` returns ALREADY_SATISFIED for any repeated key and the map never expires. After the first threat wave no draft or undraft is ever posted again; `note_draft_result` treats ALREADY_SATISFIED as accepted so `_known_drafted` diverges from the game. Same pattern: `reflexes.py:39,54,74` (`firefight:{pid}`, `temp-construction-boost`, `foodcrit:{pid}:{work}`), `medical.py` `bedrest:{pid}` / `patient-prio:{pid}`, `router.py:129` `strategy:labour:{pid}:{work}`, `production.py` `harvest-cell` / `hunt:{id}`, `crashlanded.py:226-236` unforbid batch digest.
- Suggested fix: include a wave counter or `tick // N` in keys, or clear keys on phase change; give the arbiter idempotency map a TTL.
- Status: **FIXED (patch 1)** for combat/reflex/medical keys: `draft:{pid}:on|off:w{wave}`, `rally:{pid}:w{wave}`, `standdown:{pid}:{kind}:{tick//600}`, `medundraft:{pid}:{tick//600}`, `tend/bedrest:{pid}:{tick//2500}`, `rescue-doctor:{pid}:{tick//2500}`. Arbiter idempotency entries now carry the submit tick and expire after `DEFAULT_IDEMPOTENCY_TTL_TICKS=60000`; `forget_prefix()` added. Other permanent keys (production `hunt:{id}`, `harvest-cell`, router labour, day0 unforbid digest) now simply age out after a day. Test `test_c3_*`.

### C-4 ERROR (verified) — pawn ownership is only ever released for source `combat`
- `arbiter.py:31-44,64-69` grants ownership on every accepted pawn-targeted intent; `release_source` is called only by `loop.py:59-68` `release_combat_if_idle`, which itself needs `not any(is_drafted)` and so never fires while `_known_drafted` is stale (C-3). `decide` line 58-61 defers any lower-priority intent on an owned pawn. Consequence: after one `medical_tend` (P3) or `firefight` (P4) those pawns are owned for the rest of the run and day0 work policy / equip / planner labour intents are DEFERRED forever; with combat at P2 every reflex/medical intent is deferred during the permanent ENGAGE of C-1.
- Suggested fix: per-source release when the source's plan emits nothing for that pawn, or a TTL on ownership.
- Status: **FIXED (patch 1)**. `Ownership.granted_tick` + `DEFAULT_OWNERSHIP_TTL_TICKS=2500` (renewed by each accepted intent from the owner); `ActionIntent.claim_ownership=False` makes an accepted intent release the pawn from any owner at or below its own priority instead of claiming it (used by the P1 stand-down and P3 medical undrafts). `release_pawn()` / `owner_of()` added. Test `test_c4_c14_*`, `test_c3_arbiter_*`.

### C-5 ERROR (verified) — medical care is suppressed exactly when needed
- `medical.py:13-14` returns nothing while `hostile_presence`, which is permanent under C-1 and true for 2500 ticks after any bite via `fresh_wounds`. `medical.py:24` reads top-level `bleeding/downed/needs_tending`, which live flat rows lack (bleeding lives in `colonist_medical_info.hediffs`, which `state._has_bleed` already knows). Never undrafts doctor/patient, never rescues downed pawns, doctor selection reads `skills` present only in detailed rows.
- Suggested fix: suppress tending only if a hostile is adjacent; use `_has_bleed` and alert targets (`Medical treatment needed`, `Colonist needs rescue`); emit `set_draft(false)` for doctor and patient before `medical_tend`.
- Status: **FIXED (patch 1)**. `medical_intents(state, is_drafted)` pauses only while `under_attack`; patients = hediff bleed / downed / `needs_tending` / alert targets of MEDICAL_REQUIRED + RESCUE_REQUIRED; doctor = best Medicine skill else any able non-patient pawn without `Caring` incapability; P3 `set_draft(false)` (claim_ownership=False) for drafted doctor and patient precede the tend; RESCUE_REQUIRED adds Doctor=1 for the doctor and bed_rest for the target. No `Rescue` job is posted: it is not an allowlisted job def and its live contract is unverified, so the game's own rescue AI is relied on once pawns are undrafted. Tests `test_c5_*`.

### C-6 ERROR — `poll_fast` overwrites detailed pawn rows on every executed intent
- `observer.py:294` replaces `state.pawns` with flat `/colonists` rows; `543-546` `poll_strategic` replaces them with detailed rows. `executor.execute` calls `observe()` twice per intent (`cli.py:146-151`), so skills, `work_info`, hediffs (`fresh_wounds`, `_has_bleed`, `doctor_candidates`) exist only for the single planning pass right after a strategic refresh (>= 3000 ticks). All hediff/skill-based logic is effectively blind.
- Suggested fix: merge detailed fields into fast rows by pawn id instead of replacing.
- Status: **FIXED (patch 1)**. `Observer` keeps `_fast_pawns` / `_detailed_pawns`; `merge_pawn_rows()` overlays fast fields on the last detailed row per id in both `poll_fast` and `poll_strategic`; `invalidate()` clears both. Test `test_c6_*`.

### C-7 ERROR (verified) — `stale()` compares a state to itself
- `loop.py:126,151-153,192` `poll_fast()` returns the observer's single mutable `state`; `_previous_state = state` aliases it, so `stale(...)` can only fire on the tick check. Also `loop.py:143-176` the `state` object is mutated under the intent loop by executor re-polls, so later intents and `release_combat_if_idle` see different data than the planners did. Same in `day0_start.py:324-329`.
- Suggested fix: keep a `model_copy()` or a small derived snapshot for `previous`; plan on a copy.
- Status: **PARTIALLY FIXED (patch 1)**. `loop.py` snapshots (`model_copy()`) before `graph_plan`, re-polls after it, and compares the fresh state to the snapshot; `_previous_state` is a copy. Planning on a copy inside the intent loop (state mutated by executor re-polls) is still open.

### C-8 ERROR (verified) — `tick_stalled` can never fire after the first tick
- `day0_start.py:365-371` refreshes `last_advance` whenever `latest_tick > start_tick`, which is always true after the first advance. A frozen sim runs until `wall_limit` (`317`, assumes 60 ticks/s at speed 3, so up to hours). Related: `watchdog.py:55-56,74-75` `zero_population` is latched and never cleared after a reload; `watchdog.py:71-73` `tick_frozen >= 40` also fires for legitimate pauses (dialogs), and `unexpected_pause` is counted but unused.
- Suggested fix: compare against the previous cycle's tick.
- Status: **FIXED (patch 1)** in `day0_start.py` (`last_advance` refreshes only when the tick moved since the previous cycle). Watchdog items unchanged.

### C-9 ERROR (verified) — verification is advisory
- `verification.py:107,116` `_accepted` for `equip` and `blueprint_place` ends in `or True`; `139` `blueprint_place` is "completed" if any non-blueprint building exists (ruins, ship chunks); `141-142` `medical_tend` completes when `not patient.get("bleeding")`, a field live rows lack. `set_draft` is unverifiable so every draft goes FAILED_VERIFIED → upgraded to SUCCESS by `executor.py:178-183`. ACCEPTED_PENDING rows (`executor.py:199-209`) are never re-verified, completed or expired outside `replay.py`.
- Suggested fix: remove the `or True`s, verify draft via a detailed row poll, and add a pending-actions sweep to the loop.

### C-10 ERROR — meal bill can never be created
- `crashlanded.py:180-197` `bill_add` passes `query.building_id`; `authorization.py:230-237` `/buildings/bills/add` has no query model, so `authorize` rejects it every cycle (`456-457`). `production.py:47,57-69` posts `bill_add` with no target building at all. Authorization REJECTED skips `arbiter.mark_failure` (`executor.py:114-118`), so the intent is retried and a warning logged every cycle forever; `meal_production` never completes; no cooked food ever. Also `crashlanded.py:210-211` marks `construction_resources` and `food_strategy` complete unconditionally, and `156-160` marks `work_policy` complete on emission not result.
- Suggested fix: confirm the live bill-add contract (Bruno collection / RIMAPI source) and add the building id to the DTO and allowlist; authorization rejections should trip the breaker.

### C-11 ERROR — per-kind circuit breaker blocks undraft after failed drafts
- `executor.py:155,197` + `arbiter.py:49-51,71-75`: five failed `set_draft(true)` (e.g. on downed pawns, since `fighters()` relies on `downed`/`critically_ill` absent from flat rows) open the breaker for `set_draft(false)` too, and it never resets without a success.
- Suggested fix: key breakers by kind + direction, or exempt undraft.
- Status: **OPEN.** §9 exempts benign API refusals ("disabled work type", "Thing N not found") so those do not open the breaker. A failed `set_draft(true)` still blocks `set_draft(false)` of the same kind.

### C-12 ERROR (verified) — save-load idempotency key restarts per call
- `saves.py:231` `load:{name}:{attempts}` where `attempts` restarts at 1 each call; the second recovery of the same save in a run is ALREADY_SATISFIED without posting; `lifecycle.py:548,602` ignores the return and `_wait_map_loaded` times out (180 s) → LifecycleError. `saves.py:167-181` `save()` is verified by `existing_save_path` + stable size, so a pre-existing file of the same name (previous benchmark run) yields a false VERIFIED_SAVE.
- Suggested fix: include a monotonic counter or tick in the key; require mtime >= request time.

### C-13 ERROR — rally point and shelter drift with the pawn centroid
- `map_analyst.py:89-95,106-118` recompute every candidate each cycle from the current centroid; `combat.py:111-135` keys the rally Goto on the cell so a fresh Goto 12 cells west of wherever the pawns are is issued every cycle; no map-bounds clamping (negative cells near an edge → API errors → breakers). `crashlanded.py:341-343` bed at `rel_z=5` with rotation 0 overlaps the north wall row (`z in {0,6}`), so the third bed cannot be placed. `crashlanded.py:314-322` `nearest_weapon_id` is the first matching row for every pawn (no distance, no `is_forbidden`), read from `resources.stored` which is stockpiled items, not ground debris.
- Suggested fix: freeze rally/shelter at THREAT_DETECTED / first placement; clamp to map size; fix the blueprint layout.
- Status: **SHELTER CLOSED IN §9; the rest stays open.** Rally cell was already frozen per wave in patch 1. §9 freezes the shelter anchor on the first rectangle and moves beds to (2,1), (4,1), (2,3) so rotation 0 does not cover the north wall. The day-1 smoke posted one blueprint. Map-bounds clamping and `nearest_weapon_id` are unchanged.

### C-14 ISSUE — reflexes cannot help a drafted or owned pawn
- `reflexes.py:22-77` only handles fire (Firefighter=1), temperature (Construction=1 for `living[0]`, nothing concrete for cold) and CRITICAL food via work priorities; no reflex for starvation with food accessible, exhaustion, rescue, downed, manhunters. All at P4 with `target_pawn_ids`, so deferred behind combat P2 / medical P3 (C-4). Work priorities are irrelevant to a drafted pawn.
- Suggested fix: a P1 needs stand-down reflex (undraft + release ownership) driven by `Starvation`/`Exhaustion` alert targets.
- Status: **FIXED (patch 1)**. `reflexes.stand_down_intents(state, is_drafted)`: for every drafted pawn named by a STARVATION / EXHAUSTION / MEDICAL_REQUIRED / RESCUE_REQUIRED alert (untargeted alert = all living), emit P1 `set_draft(false)` with `claim_ownership=False`; RESCUE_REQUIRED releases every drafted colonist so one can rescue. Suppressed entirely while `under_attack`. Test `test_c14_*`, `test_series2_cycle_*`.

### C-15 ISSUE — state and derived-metric fragilities
- `state.py:283` `bed_capacity` counts blueprints/frames with "bed" in `def_name`, so `sleeping_capacity`/`enclosed_shelter` complete when the blueprint is placed. `state.py:271-278` `food_days` from `total_nutrition` includes hay/kibble/rotting/unreachable (see E-3). `state.py:289-290` weather field names unverified; default 21 °C hides a missing field. `crashlanded.py:78-104` + `map_analyst.py:17,34` `NO_PRACTICAL_FARMING` from instantaneous outdoor temperature (one cold night ≤ −15 °C permanently completes `growing_zone`); `crashlanded.py:94` `Plant_Potato` regardless of biome; `crashlanded.py:198-209` research blocked if `/research/progress` is a non-empty dict with no active project; `crashlanded.py:32-44` unforbids every non-corpse/chunk thing including hostile gear and spoiled goods.

### C-16 ISSUE — poll cadence and cross-attempt state
- `observer.py:257-310` `poll_fast` is 8 GETs, called once per cycle plus twice per executed intent → 150–300 GETs per 2 s cycle with 10–20 intents; `executor.py:84` deep-copies the whole `ColonyState` (~1.3k `things` rows) per intent; `observer.py:570-591` one bills GET per work table per strategic poll. `observer.invalidate()` is never called between benchmark attempts, and `saves._verified`, `lifecycle.relaunch_attempts` (bounded at 3 for the whole benchmark), `watchdog` and `observer.state` carry over (`benchmark_runner.py:78-80,334-338`, `day0_start.py:87,101,240-241`). `benchmark_runner.py:107` and `regression_smoke.py:176-178` mutate the global `Settings` for the rest of the process.

### C-17 ISSUE — classification and benchmark bookkeeping
- `benchmark_runner.py:365` `wall_timeout` → LIFECYCLE_BLOCK (a slow-but-alive sim is misreported); `379` `day = max(state.day, ticks // ticks_per_day)` wrong if the sim did not start at tick 0; `404-419` COLONY_WIPE rows drop the `failure` label; `executor.py:69-70` `mutation_attempts` increments for DEFERRED/ALREADY_SATISFIED/CIRCUIT_OPEN, inflating the metric. `classify.py:191-207` STARVATION ranks above COMBAT_FAILURE even when drafting caused the starvation (hides the controller root cause; series 2 rows will read STARVATION). `regression_smoke.py:190` `ticks_advanced = game_tick >= start_tick` is true on a frozen game. `tile_select.py:64-73` `is_land_tile` does not exclude faction settlements (a burned locked attempt); `372,377` the any-land fallback is labelled `relative` like the real relative match.

### C-18 ISSUE — production and farm heuristics unverified against live payloads
- `production.py:70-104` `/map/plants` is intentionally not polled and `stored.plants` is not a wild-plant list; `_harvestable_wild` returns True for grass/trees at growth ≥ 0.95 and `harvest` on a tree is not a chop; `110` `predator/manhunter/dangerous` field names unverified against `/map/animals` (hunting a boomalope is possible); nothing runs above CRITICAL/LOW food band. `farm.py:76-84` `cell_growable` is True for any terrain missing from the fertility lookup; `73` `_blocking_terrain` misses Sand/SoftSand/Mud/bridges; `177-193` a read-only `check-zone` is routed through the executor and counted as a mutation. `work_policy.py:12-23` omits PlantCutting (wood for the shelter), Hunting, BasicWorker, Cleaning, and Construction=3 behind Hauling/Growing/Cooking=2; `121-137` returns `{}` in the `GameLoop` path when `/def/all` is absent from `raw_strategic`, so no priorities are ever set there.

### C-19 ISSUE — planner boundary details (extends R-3)
- `router.py:100-131` passes `project` and `work` from the model straight into `set_research` / `WorkPriorityRequest`; `validators.py:14-32` has no DefName allowlist and no bound on `days`. `needle.py:46` 8 s and `cloud.py:51-61` 20 s awaits run inline in the 1.5 s poll loop (the game advances ~2900 / ~7000 ticks at speed 3 meanwhile). `cloud.py:137-143` parse errors surface as `cloud_unavailable` rather than a validation failure; `confidence` unvalidated in both. `graph.py:52-71` `compile_graph` builds an unused two-node graph (`plan()` bypasses it). `loop.py:146-148` `needs_planning` is False under `hostile_presence`, so with C-1 the planner never runs; `loop.py:149` always passes empty recent/suppressed lists.

### C-20 ISSUE — dialogs and lifecycle edge cases
- `dialogs.py:42-51` any force-pause `Dialog_*` other than NamePlayerSettlement is "block" and nothing handles it during play (quests pause the game until the watchdog relaunches); `dialogs.py:84` key `close-windows:{tick}:{types}` while paused is constant, so a failed close is never retried. `loop.py:181-187` when `should_relaunch` and no verified save exists the loop keeps polling a frozen game with no bound; after `lifecycle.recover()` the combat director, day0 progress and arbiter keys are not reset to the rolled-back world. `saves.py:124-129` glob `{name}*.rws` picks the lexicographically first match, not the newest.

### C-21 ERROR (live, series 2 attempt 1) — external game shutdown is counted as COLONY_WIPE and the series marches on
- Evidence: `artifacts/runs/benchmark_progress.json` row 0 (temperate 112216): `reason stale_pid`, `end_tick 333645` (day 5), `last_alive.population 1`, `combat_phase ENGAGE`, `fire true`, `end_population 0`, `outcome RIMWORLD_CRASH`, `classified_outcome COLONY_WIPE`, `COLONY_WIPE_rate 1.0`, `engineering_failure_rate 0.0`. RimWorld `Player-prev.log` 20:37:04 shows "Shutting down API server..." (clean exit, not a crash) at the moment the benchmark terminal was closed by the user; the python process (24068) survived, relaunched RimWorld at 20:39:28 (`restarts 1`) and started attempt 2 (tropical 12188).
- Problems: (a) a process that ended with a colonist alive is aggregated into `COLONY_WIPE_rate` because `end_population` is read from the dead API as 0 while `last_alive.population` is 1; the row's own `outcome RIMWORLD_CRASH` is not what the rate counters use (extends C-17). (b) a clean external shutdown is indistinguishable from a crash (`stale_pid`), so a user stopping the game burns a locked attempt as RIMWORLD_CRASH instead of pausing the series. (c) closing the benchmark terminal does not stop the benchmark; the controller keeps mutating the game with nobody watching.
- Also confirms E-1/C-1..C-5 on a second tile: day 5, 1 of 3 alive, `hostiles true`, phase ENGAGE, 2025 DEFERRED and 3118 ALREADY_SATISFIED out of 5356 attempts, only 24 SUCCESS; `/api/v1/pawn/job` posted 181 times (rally Goto churn, C-13) and refused once with a null reference.
- Suggested fix: when `stale_pid` and `last_alive.population > 0`, classify as engineering (RIMWORLD_CRASH or, if the exit was clean, OTHER_CLASSIFIED) and exclude from gameplay rates; give the benchmark a stop file / signal handler so closing the terminal pauses the series after the current attempt instead of orphaning it.

## 7. Priority order if the user decides to fix before series 3

1. C-1 + C-2 + C-3 (hostile signal, stand-down, tick-less keys) — the series 2 wipe. **Done, patch 1.**
2. C-4 + C-14 (ownership release, P1 needs reflex) — lets anything else help a pawn. **Done, patch 1.**
3. C-5 + C-6 (medical gate, detailed row merge) — tending actually happens. **Done, patch 1.**
4. C-10 (bill_add contract) — first cooked food.
5. C-9 + C-11 (verification `or True`, breaker direction).
6. C-7 + C-8 + C-12 (stale alias, tick_stalled, save-load keys) — benchmark reliability. **C-8 done, C-7 partial (patch 1).**
7. D-5, D-7, D-1/D-2 docs corrections — **corrected 2026-09-21 23:35.** D-8 (Gate 4 tile 89802 artifact), R-1 (string IDs), and R-3/C-19 (DefName allowlist) stay open.

## 8. Survival patch 1 (2026-09-21, before any Gate 9B series 3)

Scope given by the user: alerts as first-class deterministic state; C-1, C-2, C-3, C-4/C-14, C-5/C-6; regression fixtures; ruff/mypy/pytest; one targeted live smoke. No benchmark series was started.

### 8.1 Alert normalization layer (strengthens the existing tracker, no second system)
- `src/rimplayer/alert_kinds.py` (new, dependency-free): `AlertKind` {STARVATION, EXHAUSTION, MEDICAL_REQUIRED, RESCUE_REQUIRED, ACTIVE_EXTERNAL_THREAT, ACTIVE_LOCAL_THREAT, FIRE, LOW_FOOD, TEMPERATURE, BREAK_RISK, IDLE, UNBURIED, OTHER}; `classify_label()` by lower-cased substring, first match wins. Labels verified live on RIMAPI 1.10.0: `Starvation`, `Exhaustion`, `Medical treatment needed`, `Colonist needs rescue`, `Colonist left unburied`, `Need warm clothes`, `N colonists idle`. Manhunter / predator / raid / fire / low food / hypothermia / break-risk patterns are **hints not yet seen live**; they raise `threat_alerts` (combat evidence) but combat also needs `enemies_count`, `mechanoids_count` or fresh wounds for anything stronger than a first wave, and the draft cap bounds a false positive to one hour.
- `state.compute_derived` fuses: `hostile_count` (enemies+mechanoids), `insectoid_count` (warning only), `threat_alerts`, `under_attack` (fresh attack-wound hediff ≤ 2500 ticks), `lethal_needs_pawns`, and `hostile_presence = hostile_count>0 or under_attack or threat_alerts>0`.
- Deterministic urgency mapping (same alert, different priority by context):
  - STARVATION / EXHAUSTION → P4 work-priority reflexes as before; **P1 stand-down** if the target is drafted and nobody is under attack.
  - MEDICAL_REQUIRED → P3 tend (doctor/patient undrafted first at P3).
  - RESCUE_REQUIRED → P1 release of every drafted colonist (not under attack) + P3 Doctor=1 + bed_rest.
  - ACTIVE_EXTERNAL_THREAT / ACTIVE_LOCAL_THREAT → hostile evidence for the P2 CombatDirector.
  - FIRE → existing P4 fire reflex (label substring already used).
- SQLite `alerts` now stores: run_id, timeline_id, **map_id**, label, **normalized_kind**, priority, explanation, targets_json, first_seen_tick, first_seen_day, last_seen_tick, cleared_tick, **active**, **first_seen_wall_time**, **last_seen_wall_time**, **raw_payload_json** (≤ 4000 chars). Lifecycle stays OPEN → touched on target change → CLEARED (no row per poll). Older databases are migrated in place with `ALTER TABLE ADD COLUMN` (`Ledger._migrate_alerts`). `alert_events` table not added (enhancement).
- Planner input: `AlertTracker.planner_view(state)` → `{"active_alerts": [{kind, priority, targets, age_ticks}] (≤12), "recent_alert_transitions": [{kind, event, ticks_ago}] (≤8, 15000-tick window)}` carried as `PlannerObservation.active_alerts` / `recent_alert_transitions`; `defenses` gains `enemy_count`, `insectoids_on_map`, `under_attack`; `threats` gains `insectoids_warning`. Planners still end at `list[ActionIntent]`; nothing raw is exposed.

### 8.2 Controller changes
- `combat.py`: see C-1/C-2/C-3/C-13 status lines. `CombatDirector.wave`, `stand_downs`, `last_threat_reason` are reported (`day0` rows: `combat_waves`, `combat_stand_downs`, `insectoids_on_map`, `hostile_count`; `last_alive` carries the same plus `combat_phase`, `under_attack`, `lethal_needs_pawns`).
- `reflexes.py`: `stand_down_intents` (C-14). `medical.py`: rewritten (C-5). `observer.py`: `merge_pawn_rows` (C-6). `arbiter.py`: TTLs, `claim_ownership`, `release_pawn`, `forget_prefix` (C-3/C-4). `intents.py`: `claim_ownership` field. `loop.py`: passes `combat.is_drafted` to reflexes/medical, planner snapshot + re-poll (C-7 partial). `combat_smoke.py`: the Gate 6 drill no longer calls `CombatDirector.plan` while it is drafting for the drill (the director now undrafts in NO_THREAT).
- `day0_start.py` / `cli.py`: `smoke day0 --tile <id>` replays one specific start from the loaded world's grid (autopilot on) for targeted development smokes; artifact `artifacts/rimapi_live/targeted_<tile>.json`. `tick_stalled` fixed (C-8).
- Left open by patch 1: C-9, C-10, C-11, C-12, C-13 shelter layout, C-15..C-21, E-3, E-4, R-*, D-8, D-9..D-11. §9 closes the shelter layout, the vanished-thing unforbid, and the hive-tile starvation for that one day.

### 8.3 Offline checks
| Check | Result |
| --- | --- |
| `python -m ruff check .` | PASS |
| `python -m mypy src/rimplayer` | PASS (64 source files) |
| `python -m pytest -q` | PASS 196 passed |
| New fixtures | `tests/unit/test_survival_standdown.py` (series-2 reproduction: 3 drafted pawns, `insectoids_count 2`, Starvation/Exhaustion/Medical alerts, 12 unforbidden meals); `tests/unit/test_alerts.py` extended (kinds, ledger columns, migration, planner view). |
| Follow-up | `production.py` hunt path had undefined `_colonist_centroid` / `_huntable_animals` (broke 8 tests). Restored as conservative helpers: skip manhunter/predator/dangerous/boom, require a home centroid, cap range 40. |

### 8.4 Targeted live smoke
- Command: `python -m rimplayer smoke day0 --tile 112216 --days 3` (world `backgammon`, the series-2 attempt-1 hive tile; AI none; speed 3). Log `artifacts/runs/targeted_112216.log`, report `artifacts/rimapi_live/targeted_112216.json`. Started 21:24, elapsed 605 s, run_id `b8acf2df-dee4-41e6-8bc6-2f48d70fa13c`, save `rimplayer_gate5_targeted.rws`.
- **C-1 proven live (the series-2 wipe path is gone).** `insectoids_on_map=7`, `enemies_count`/`hostile_count=0`, `threat_alerts=0`, `under_attack=false`, `combat_phase=NO_THREAT`, `combat_waves=0`, `combat_stand_downs=0`. `route_counts` has **no** `/pawn/edit/status` and **no** `/pawn/job` (series 2 posted 4 drafts + 181 Goto). Population 3→3 over ticks 2034→190364 (188330 observed, target 180000). `pid_bound=true`, `parser_errors=0`, unforbid POSTs 9, food stacks all accessible (`forbidden_food_stacks=0`, `accessible_food_stacks=7`).
- **Suite `ok=false`, reason `day0_climate_failed`.** `supplies_accessible` never completed: `forbidden_supplies_remaining=1`. Log at 21:28:40–55: four `POST /things/set-forbidden` refusals `Thing 46095 not found` (vanished id kept in the playbook batch; C-15 leftover-forbidden fail). `CIRCUIT_OPEN=58` (overlapping shelter blueprints, C-13). `REJECTED=15` (disabled work types: Jenni Cooking/Hauling, Chef Growing).
- **Starvation still happened, but not from drafting.** End state: `starving=2`, `lethal_needs_pawns=2`, `food_band=CRITICAL` despite `food_days=3.68` and 7 unforbidden meal stacks; `fire=true`; Starvation alert opened twice, `active_ticks=42547`. Pawns were **not** drafted. Sensor fusion did not panic on `Low food` alone into combat. The remaining failure is undrafted pawns who cannot eat (path/jobs/fire/walls), not E-1.
- **Not proven (no real threat on this tile).** Draft → starvation/exhaustion/medical alert → P1 stand-down → recover → re-draft for a second wave. That cycle needs a manhunter/raid or a fixture; this hive tile never produced `ACTIVE_EXTERNAL_THREAT` / wounds.
- Live incident/letter read (RIMAPI 1.10.0, not assumed): `GET /api/v1/incidents?map_id=0` → `{incidents: []}`; `GET /api/v1/incidents/top` is a weighted-def forecast, not events; `GET /api/v1/quests?map_id=0` → `{active_quests, historical_quests}`; bare `/incidents` and `/quests` 404; `/incident/chance` live 500 NRE. Letters/messages have no GET in the 191-endpoint dump (only POST send/letter, POST ui/message).
- Superseded by §9. The shelter, vanished-thing, and undrafted-starvation items on this tile were the next code, and the day-1 smoke is suite-ok. The combat+needs smoke is still the next live check. Series 3 stays unregistered.

## 9. Hive follow-up (2026-09-21 22:05–23:35)

Code after the §8.4 failure. No benchmark series was started.

### 9.1 What changed
- Shelter: beds at (2,1), (4,1), (2,3), rotation 0. Bed rotation 0 is 1×2 extending +z; the old third bed at rel_z=5 covered wall z=6. The shelter anchor freezes on the first rectangle and is not re-posted after SUCCESS / ACCEPTED_PENDING / ALREADY_SATISFIED / PARTIAL.
- Unforbid: idempotency key `day0:unforbid:{digest}:n{attempt}`. A `Thing N not found` id is recorded in `vanished_things` and dropped. A thing still forbidden after 2 confirmations 3000 ticks apart is `stuck_forbidden` and does not fail the day. A SUCCESS inside that window is in-flight and is not counted as remaining. Day-0 `ok` accepts `supplies_accessible` completed, or things loaded with remaining forbidden ids 0.
- Breaker: `_benign_api_refusal` treats "disabled work type" and "Thing N not found" as REJECTED without `mark_failure`, so they do not open the per-kind circuit breaker. C-11 (draft direction) stays open.
- Reflexes: food work skips types already in `playbook.unavailable`. The loop passes that set into `reflex_intents`.

### 9.2 Same-tile day-1 attempts before the pass
All `smoke day0 --tile 112216 --days 1`. Each exit 2 is historical; the artifact file was overwritten by the pass.

| When | run_id | Result |
| --- | --- | --- |
| 22:05 | (log only) | exit 2. Blueprint posts 1, CIRCUIT_OPEN 0, starving 0, pop 3, `forbidden_supplies_remaining=1`. Live GET: InsectJelly 46052 still forbidden after ledger SUCCESS. A stable key never retried. |
| 22:13 | `00137634` | exit 2. Unforbid SUCCESS at tick 60604, run ended 61943, inside the 3000-tick window, so the snapshot still showed the thing. A later GET showed no non-corpse forbidden things. |
| 22:18 | `dd2de183` | exit 2. `forbidden_supplies_remaining` 0, but `supplies_accessible` was absent from `completed_steps`, so `ok` stayed false. |
| 22:22 | `94b9ea25-7085-4baf-ad44-5196e7b88cfa` | exit 0, `ok=true`. See 9.3. |

### 9.3 Passing day-1 smoke
- Command: `python -m rimplayer smoke day0 --tile 112216 --days 1`. Artifact `artifacts/rimapi_live/targeted_112216.json` (`ok: true`). Save `runtime/rimworld_data/Saves/rimplayer_gate5_targeted.rws`.
- run `94b9ea25-7085-4baf-ad44-5196e7b88cfa`, ticks 1606→62377, pop 3→3, starving 0, `food_days` ~3.71 STABLE, `forbidden_supplies_remaining` 0, `accessible_food_stacks` 12, blueprint posts 1, stockpile 1, set-forbidden 4, one REJECTED (`Thing 46180 not found`, dropped), combat `NO_THREAT`, `insectoids_on_map` 8, `hostile_count` 0, draft posts 0.
- "Need colonist beds" stayed active because the beds are blueprints, not built furniture. `food_days` still undercounts survival meals (E-3). Farm check-zone on this mountainous tile can complete `growing_zone` without a growing POST.
- Draft → stand-down → re-draft was not exercised. This tile produced no real threat.

### 9.4 Offline after the follow-up
| Check | Result |
| --- | --- |
| `python -m ruff check .` | PASS |
| `python -m mypy src/rimplayer` | PASS (65 source files) |
| `python -m pytest -q` | PASS 205 (2026-09-21 23:35; the runner printed no skipped tests) |

### 9.5 Capability catalogue (classification, not certification)
`python -m rimplayer capabilities discover` wrote `artifacts/capabilities/action_catalog.json`, `observation_catalog.json`, `certification.json`, and `CAPABILITY_MATRIX.md` from the saved 191-endpoint dump. READ 105, PLAYER_ACTION 32, ADMIN_FORBIDDEN 33, UNKNOWN 21. Every player action is `NOT_TESTABLE`. `capabilities certify` refuses without `--safe-only` and does not POST.

### 9.6 Still open, and the next live check
Open: C-9, C-10, C-11 draft direction, C-12, C-13 bounds/`nearest_weapon_id`, C-15..C-21, E-3, E-4, R-1, R-2, R-3, D-8, D-9..D-11. UNKNOWN writes (camera, schedule, bulk work-priority, bill reorder) need a typed DTO before they become player actions.

Next live check, still with series 3 unregistered: a combat+needs smoke that drafts, stands down, and re-drafts. After that, 4–6 random 5-day qualification runs, then pre-register Gate 9B as 12×15-day. Devquick stays forbidden.

The product order after this section is §10: the 2-day hybrid demo comes before that combat smoke and before any new Gate 9B series.

## 10. Command center, strategy cards, evidence certification, run prepare (2026-09-22)

### 10.1 Offline suite
| Check | Result |
| --- | --- |
| `python -m ruff check .` | PASS |
| `python -m mypy src/rimplayer` | PASS, 75 source files |
| `python -m pytest -q` | PASS 220 |

### 10.2 INFO — evidence certification is not a staged pass
- Command: `python -m rimplayer capabilities certify --safe-only` (does not POST). File: `artifacts/capabilities/certification.json` generated 2026-09-21T18:53:01Z.
- OBSERVED (a saved report's `route_counts` integer was > 0): `set_work_priority`, `stockpile_create`, `growing_zone_create`, `blueprint_place`, `designate_area`, `safe_hunt`, `tree_harvest`, `save_game`, `set_forbidden`.
- `designate_area`, `safe_hunt`, and `tree_harvest` share the designate route. One counted designate POST marks all three OBSERVED. That does not prove hunt or tree harvest on their own.
- `set_draft`, medical tend, `set_research`, pause, and `set_speed` stay `NOT_TESTABLE` in this file. Gate 6 still recorded a live draft SUCCESS; `combat.json` has no `route_counts`, so the scanner correctly left `set_draft` as `NOT_TESTABLE`.
- `CAPABILITY_MATRIX.md` is still the discover stub: every player-action row there is `NOT_TESTABLE`. The evidence file is `certification.json`.
- Status: none of these are PASS. A staged arrange/read/act/verify pass has not been run.

### 10.3 INFO — strategy cards do not act
- Library: `knowledge/strategies`, `knowledge/pawn_profiles`, `knowledge/scenarios`, `knowledge/sources.yaml`. Loaded by `GameLoop` and selected into `PlannerObservation.strategy_cards` (max 8).
- Mood card confidence is 0.55. The mood wiki page was blocked, so that card states no recreation or beauty numbers.
- A live hybrid planner decision has not stored `strategy_card_ids` yet.
- Cards never emit `ActionIntent` and never call RIMAPI.

### 10.4 INFO — command center reads the ledger only
- `python -m rimplayer dashboard` binds `127.0.0.1:8787`. GET routes and `/ws/live` only. No POST. The process does not import `ActionExecutor` or the RIMAPI transport.
- Offline: projection, architecture, and API tests are in the 220. A browser session read the hive run from SQLite. Colonist cards were empty because that run predates `dashboard_snapshots`.
- Status: not live-tested against a colony that is playing.

### 10.5 ISSUE — `run` used to poll with no colony
- Where: `cli.cmd_run` called `GameLoop.run` immediately. `GameLoop.run` starts a ledger row and polls. It does not launch RimWorld or call `start_new_colony`.
- Fix in this section: `ensure_playing_colony` in `src/rimplayer/demo_start.py`. `run` refuses without `BOT_DISPOSABLE_TEST`. If the map is playable and `living_colonists > 0`, it sets speed 3 and continues. Otherwise it loads `rimplayer_A` when the menu is up, picks the temperate tile from `GET /api/v1/world/grid`, calls `Lifecycle.start_new_colony`, and sets speed 3. The loop result is written to `artifacts/rimapi_live/ai_demo_2day.json`.
- `GameLoop` treats `max_days` as days forward from the first observation. The first launch attached a day-10 colony (`rimplayer_A`, tick ~613842, pop 3) and would have stopped immediately under the old `day >= max_days` check. That process was stopped before it wrote `ai_demo_2day.json`.
- Status: **finished.** See §10.6. The earlier process `81ac8ca2-c22e-4446-934d-6b38b4dbf4e9` was stopped before the day-bound fix.

### 10.6 Attached hybrid run finished (2026-09-22 00:56)
- Command: `python -m rimplayer run --hybrid-ai --max-days 2`. Exit 0. Elapsed 1312 s. Artifact `artifacts/rimapi_live/ai_demo_2day.json`.
- Run `0162cef1-5de6-40cb-8649-244a4b36ce3c`. Attached to the playing colony (save `rimplayer_A`), start day 10 tick ~631003 pop 3, end day 12 pop 1, `food_days` 0.0.
- Alerts that stayed open a long time: Starvation, Low food, Need meal source, and Low medicine, each `active_ticks` 84354. Break risk and a medical emergency also opened. Population fell 3→2 early, then to 1.
- Actions: 1260. Mostly `set_work_priority` ALREADY_SATISFIED (882) and `tree_harvest` ALREADY_SATISFIED (156). Real changes included work-priority SUCCESS 43, medical tend SUCCESS 9, bed rest ACCEPTED_PENDING 7, blueprint SUCCESS 1, `set_draft` SUCCESS 3 and DEFERRED 1. That is not a proven draft → stand-down → re-draft cycle.
- Planner: one decision, at tick 726472, route `cloud`, title `Food buffer and simple meals`, card ids `food_buffer`, `respect_incapabilities`, `trait_work_and_shooting`, `skill_to_work`, `scenario_arid`, `scenario_cold`, `recruitment_later`, `scenario_resource_poor`. `needs_planning` stays false while `hostile_presence` is true, so cards were not recorded during the threat.
- The sim sat at speed 0 on tick 666000 for several polls, then ticks advanced again through day 12.
- This is not a fresh Crashlanded demo and not a survival pass. Series 3 stays unregistered. Devquick stays forbidden.

## 11. Commander / Needle foundation (2026-09-22)

Offline only. The attached hybrid run in §10.6 is the baseline demo, not a test of this hierarchy.

- Models, presets, regime detector, policy validator, and conservative Commander fallback live in `src/rimplayer/strategy/`. They do not import the executor or the RIMAPI transport.
- Needle 3 is installed. See the smoke below. `HeuristicNeedleRuntime` remains the fallback and still classifies as `HEURISTIC`.

### 11.1 Needle 3 local smoke (2026-09-22)
- Package: `cactus-needle` 3.0.4. Engine cache `~\.cache\cactus-needle\v3\3.0.1\libneedle.dll`. Weights `runtime/models/needle3.cact` (35,335,380 bytes). Telemetry env `NEEDLE_TELEMETRY=0` and `DO_NOT_TRACK=1`.
- Import: `import needle` printed Needle import PASS.
- One-turn `complete()` with a single `choose_priority` tool, food critically low: `function_calls` `[{name: choose_priority, arguments: {priority: food}}]`, confidence 0.9246, elapsed 0.492 s. The call was not executed. No RIMAPI tool was offered.
- Planner corpus `artifacts/planner_eval/needle3_corpus.json`: 12 snapshots, 11 returned a legal semantic tool, 1 (`weak_defense`) was an empty call and escalated. Validator issues were empty. Several calls chose `prioritize_defenses` where the heuristic expected a different tool. That corpus is not the Gate 7A tool-correct bar. The offline eval still uses `HeuristicNeedleRuntime`.
- `NEEDLE_RUNTIME=REAL_LOCAL_AI` applies to `CactusNeedleRuntime` after this load. A failed import still returns the heuristic.
- Dashboard `PUT /api/dashboard/config/strategy-profile` writes a profile JSON file. It does not draft, build, or change game speed.
- GameLoop does not yet pause at an epoch boundary or call the Commander provider. The futuristic command-center layout is not built.
- Status: **SUPERSEDED for epoch/UI.** Live 1-day Commander/Needle epoch PASS is §12. Production Needle is 16L (§15). Operations-deck UI redesign offline PASS is §20 / `UI_REDESIGN_NOTES.md`. This section remains the foundation landing record.
- Offline: ruff clean, mypy 83 source files, pytest 235 passed and 1 skipped.

## 12. Live 1-day epoch with real Needle 3 (2026-09-22)

PASS. Artifact `artifacts/rimapi_live/strategic_epoch_real_needle_1day.json`, `final_status=PASS`.

Run `174c4605-0f97-4252-9e33-206b5d810ddb`. The previous isolated colonist was already gone, so prepare started a temperate Crashlanded colony on tile 100781, world seed `backgammon`. No devquick.

- Tick 480 → 180605, day 0 → 3, population 3 → 3, food_days 0 → 1.08. Elapsed about 3702 s.
- Commander reviews: 3, failures 0. Epochs started 3, completed 2. Pause failures 0, resume failures 0, duplicate reviews 0.
- Needle: `REAL_LOCAL_AI`, 6 calls, 0 heuristic fallbacks, 0 empty calls, 0 policy rejections. Persisted plans `epoch-14ebf91525f3` (tick 480), `epoch-46575502f222` (tick 60665), `epoch-8c76f68a64b5` (tick 121946).
- The live `GET /api/v1/game/state` payload has no `speed` field. The loop log prints `spd=1` from that fallback while ticks were advancing. Resume treats “unpaused, speed not reported” as verified.
- `.env` `NEEDLE_ENABLED` is true so hybrid runs load `CactusNeedleRuntime`. A failed load still falls back to the heuristic and must not be labeled `REAL_LOCAL_AI`.
- An earlier attempt the same night stalled at speed 0 with a Commander connection error and a reused fallback epoch id. That attempt is not this PASS. Gate 7A-H stays the historical heuristic eval. The futuristic UI was not changed. The dashboard on port 8787 was not checked in a browser during this colony. Gate 9B was not started.
- Offline after the live fixes: ruff clean, mypy 85 source files, pytest 247 passed.

## 13. Offline Needle 3 latency baseline (2026-09-22)

INFO. The 3-day live attach was stopped so this measurement could run alone. It is not a 3-day epoch PASS.

The attach had reached tick 483064, day 8, population 4, then a population shock and an existential review. The log showed `completed=2` from those early closes, one Commander `TimeoutError` (`commander=DEGRADED` on that review, then `commander=OK` on the next), and population 1. No scheduled 3-day boundary was finished. RimWorld was not running during the benchmark (`rimworld_process_running=false`).

Command: `python -m rimplayer latency needle --requests 500 --warmup 20 --seed 42`.

Artifact: `artifacts/latency/needle3/20260922T064815Z/` (`REPORT.md`, `summary.json`, `raw.csv`, `config.json`). Pointer: `artifacts/latency/needle3/latest.json`.

- 500 measured requests through `CactusNeedleRuntime.complete()`, 20 warmups excluded, 0 model errors, concurrency 1. Categories of 100: SIMPLE, NORMAL_RIMWORLD, LARGE_RIMWORLD, TOOL_STRESS, CORPUS_REALISTIC. Order shuffled with seed 42.
- Successful `needle_wall_ms`: mean 2620.0, median 2341.9, P90 4907.0, P95 5424.9, P99 6447.5, max 8447.8. No call was under 750 ms. 54 calls (10.8%) were 750–1000 ms, 173 (34.6%) were 1–2 s, 225 (45.0%) were 2–5 s, 48 (9.6%) were over 5 s.
- NORMAL_RIMWORLD median 1913.2 ms, P95 4053.7. LARGE_RIMWORLD median 3845.8 ms, P95 6462.2. SIMPLE median 933.7 ms. TOOL_STRESS median 2827.5 ms. CORPUS_REALISTIC median 1497.8 ms.
- Prompt chars vs wall Pearson r = 0.8. `<2K` median 1525.7 ms (n=299); `5–10K` median 4259.0 ms (n=54). No prompt reached 10K chars.
- Prefill median 522.2 tok/s (P10 303.3, P90 589.5). Decode median 197.2 tok/s (P10 128.3, P90 221.6). The response exposed `prefill_tps` and `decode_tps` on all 500 calls. Token counts and time-to-first-token were absent, so prefill/decode milliseconds were not derived. Prefill throughput correlates more strongly with wall time (r=-0.5) than decode throughput (r=-0.1).
- Python wrapper median overhead 1.1 ms (0.05% of the Needle wall). Reset median 0.9 ms, prompt build median 0.1 ms. A separate 50-call raw `complete()` vs adapter comparison measured the same 1.1 ms overhead. Raw median 2549.7 ms, adapter wall median 2165.0 ms on that extra sample.
- Cold path, excluded from the 500: import 6.2 ms, constructor 711.1 ms, first complete 1118.5 ms. Quintile means stayed 2532.8–2686.4 ms.
- Semantic validation issues: 0. Empty calls: 0. Escalations (`request_strategic_review`): 35 (25 of them in TOOL_STRESS).
- Machine at start: Windows 11, Python 3.13.3, cactus-needle 3.0.4, 16 logical CPUs, 16200 MB RAM, 1183 MB available. Weights `runtime/models/needle3.cact`, 35335380 bytes, sha256 `c9d915eca282ed42d1a09b143b592adb4cc6744ffe2d294adf5cfc5548170c38`. psutil was not installed, so RSS and CPU frequency were not recorded.
- OpenRouter was not benchmarked. Dialog manager, dashboard redesign, and Gate 9B were not started.
- Offline before the benchmark: ruff clean, mypy 90 source files, pytest 252 passed, 1 skipped.

## 14. Needle 20-layer vs 16-layer benchmark blocked (2026-09-22)

INFO. The paired depth harness is `python -m rimplayer latency needle-depth --layers 20 16 --cases 100 --warmup 20 --seed 42`. It writes cases once and runs each weights file in its own child process. At the time of this abort, production `CactusNeedleRuntime` still defaulted to `runtime/models/needle3.cact`. That file was not replaced and was not copied to `needle3_20L.cact`.

Status: **A/B aborted / not completed.** Production later switched to 16L (§15). Do not treat this section as a depth A/B PASS.

The paired measurement did not run. Installed `needle build` (cactus-needle 3.0.4) has `--layers` and does not have `--bits`. A `--layers 16` export from this CLI writes 4-bit weights (`WEIGHT_BITS = 4` in the installed package). The production archive is the published 20-layer file: 35,335,380 bytes, sha256 `c9d915eca282ed42d1a09b143b592adb4cc6744ffe2d294adf5cfc5548170c38`, header layers 20, CQ tensor bit counts 2-bit 115 and 4-bit 7. No `runtime/models/needle3_16L.cact` was created. Available RAM at the attempt was about 2717 MB; the command printed a warning and continued to the quantization stop. Exit code 2.

Offline after the harness: ruff clean, mypy 100 source files, pytest 263 passed, 1 skipped. RimWorld was not started. RIMAPI was not called. The in-progress OpenRouter latency process was not killed and its report was not rewritten.

## 15. Production Needle optimization PASS (2026-09-22)

PASS. Production now selects Needle 3 16L with compact operational context. Artifacts: `artifacts/needle/optimization/20260922T112613Z/`.

- Weights: `runtime/models/needle3_16L.cact` (28,942,164 bytes, sha256 `3ca3b4096b13d31c82cfaf1dd00bd08d151e3f92c1511bfc590dd97c36619094`, layers 16, CQ 2-bit 92 + 4-bit 7). Built earlier by ladder-slice from the published 20L archive (preserves 2-bit CQ). `runtime/models/needle3.cact` (20L) was not deleted.
- Runtime labels: `REAL_LOCAL_AI_16L` (production), `REAL_LOCAL_AI_20L_FALLBACK`, `HEURISTIC_FALLBACK`. No in-process hot-swap.
- Context: NeedleContextBuilder, max 2000 chars (median ~511 on the 100-case NORMAL set, max 560). Mean reduction vs full observation JSON ~69.4%. Hard constraints preserved. Tool schemas are not embedded in prompt text; `needle_tool_index_path` + catalogue sha256 sidecar. `max_new_tokens` default 128.
- 100 NORMAL_RIMWORLD with 16L + <2K + 128 tokens: median wall **739.3 ms**, P95 **1051.4 ms** (prior NORMAL 20L median 1913.2 / P95 4053.7). schema/semantic/policy valid rates 1.0. No schemas in prompt.
- RimWorld LoRA: **DEFERRED** (recorded only; not started). Gate 9B and dialog manager not started. RimWorld and OpenRouter not run for this task.
- Offline suite: ruff clean, mypy 109 source files, pytest 281 passed, 1 skipped.

## 16. Grand Strategy layer landed offline (2026-09-22)

INFO. The Grand Strategist is in `src/rimplayer/grand_strategy/`. It writes doctrine only. It does not emit `ActionIntent` and it does not call RIMAPI. The Commander model was not changed (`deepseek/deepseek-flash-latest`). This landing did not alter production Needle selection; production already points at 16L (§15) and the 20L archive was not deleted. LoRA was not trained.

- Cadence default was historically 120 days (`7_200_000` ticks). **Production default is now 10 days (`600_000` ticks)** with Strategist 2d and Needle 6h. `python -m rimplayer run --grand-strategy-days` uses 10; `--grand-strategy-days 2 --strategic-epoch-days 1` is the compressed smoke shape. A shared boundary uses one pause owned by `PauseOwner.GRAND_STRATEGY_REVIEW`: grand review, then Commander, then the Needle brief, then one resume.
- Fallback: day 0 with no doctrine installs `BASELINE_GRAND_DOCTRINE`. A later provider failure keeps the previous doctrine, status `GRAND_STRATEGY_DEGRADED`, and the Commander continues. One schema validation retry, then fallback. The game is not left paused.
- Persistence: `grand_strategy_cycles`, `grand_strategy_objectives`, `grand_strategy_reviews`, `grand_strategy_requests`. Old rows are kept. `strategic_epochs.grand_strategy_id` links a Commander epoch to the doctrine. A future cycle does not govern a restored earlier tick.
- Live 3-day acceptance was **not** run. RimWorld was not started or restarted. Needle and OpenRouter latency benches were not part of this task. RimWorld LoRA remains DEFERRED.
- Offline: ruff clean, mypy 119 source files, pytest 300 passed, 1 skipped.

## 17. OpenRouter Commander latency incomplete (2026-09-22)

INFO. Harness code exists (`src/rimplayer/latency/openrouter_runner.py`, `openrouter_stats.py`, `openrouter_report.py`). A live run was started: `python -u -m rimplayer latency openrouter --requests 300 --warmup 20 --seed 42 --max-cost-usd 5` (terminal pid 46464). Progress reached about measured **230/300** after warmups. The process is no longer running. There is **no** `artifacts/latency/openrouter/` directory and **no** `REPORT.md` / `summary.json` from this run.

Do not invent OpenRouter latency numbers. Status: stopped / not fully recorded. Needle 3 latency baseline (§13) remains the only completed latency REPORT. Production Needle 16L optimization (§15) and Grand Strategy offline landing (§16) stand independently of this bench. Gate 9B was not started by this measurement. Blocking Dialog Manager was not part of this measurement; its later offline landing is §18.

## 18. Blocking Dialog Manager offline (2026-09-22)

INFO. Not a live PASS. RimWorld was not started. OpenRouter and Needle latency benches were not run. No screenshot or click automation.

- Module `src/rimplayer/blocking_dialog/`. The play loop order is immediate survival, then the dialog manager, then Grand/Commander/Needle. An unresolved blocking dialog sets `blocks_planning`. Escalation sets `PauseOwner.BLOCKING_DIALOG` and pauses once. Retries are 1–3 close attempts, then escalate. No infinite retry.
- Safe dismiss is an `ActionIntent` with semantic `close_window`. `ActionExecutor` posts the allowlisted `POST /api/v1/ui/window/close` body `WindowCloseRequest` (`window_types`, `force_pause_only`). Evidence: `artifacts/rimapi_live/endpoints.json` description for that route, and the existing allowlist in `authorization.py`. The manager does not import httpx or the transport.
- `submit_name` is not allowlisted. `WindowCloseRequest` has no name field. The manager records the attempt with error `route not allowlisted` and does not invent a POST body. Generated names are ledger-only: `Colony-001`, `Site-001`, `Outpost-001`, stable per run and fingerprint in `blocking_dialog_names`. The colony-name popup is still dismissed with `close_window`, which the endpoint text documents for that popup. The in-game name string is whatever RimWorld applies on close.
- ERROR, UNKNOWN, QUEST, SAVE_LOAD, destructive confirmations, and risky mod prompts are not auto-confirmed. They escalate, log, alert, and block planning.
- Ledger tables: `blocking_dialog_events`, `blocking_dialog_attempts`, `blocking_dialog_resolutions`, plus `blocking_dialog_names`. Alerts: "Blocking dialog detected", "Naming dialog auto-resolved", "Unknown dialog escalated". Run report `blocking_dialogs` comes from those tables.
- Dashboard: existing `DialogPanel` is filled from those rows (title, class, first seen, retries, last action, escalation). Timeline events use category `dialog`. `GET /api/dashboard/runs/{run_id}/dialogs` is read-only. Empty runs stay `NOT_INSTRUMENTED`. The operations-deck shell was not rewritten in this landing.
- Status: **Still not a live PASS.** UI emission of `UI_BLOCKER` / `BLOCKING_DIALOG` into the alert ledger may be wired; there is no live RimWorld resolver evidence. The `/dialogs` card is a spectator for ledger rows, not the manager. Operations-deck visual redesign later landed offline (§20); it does not complete BDM.
- Offline: ruff clean, mypy 124 source files, pytest 312 passed, 1 skipped.

## 19. Canonical alert pipeline offline (2026-09-22)

INFO. Not a live PASS. RimWorld was not started. No RIMAPI calls. No dashboard mutation endpoints. No `alerts_v2`.

- Extended existing `AlertTracker` / `ledger.alerts` into `src/rimplayer/alerts/`: `CanonicalAlert` (`extra=forbid`), `AlertNormalizer`, severity escalation, fingerprint identity, lifecycle NEW/ACTIVE/ESCALATED/DEESCALATED/RESOLVED/REOPENED, `AlertRoutingDecision`, Needle/Commander/Grand summaries.
- Persistence: ALTER TABLE columns on `alerts` (category, severity, fingerprint, lifecycle_state, source_*, …) plus new `alert_events` for meaningful transitions only. 100 identical polls → 1 active row. Timeline rollback deactivates abandoned-timeline actives; history stays readable.
- Unknown labels → `UNKNOWN_RIMWORLD_ALERT`, persisted and visible. Controllers use kinds, not raw prose.
- Integrations: Reflex/medical kinds updated; Needle gets ≤5 compact ALERT lines inside the 2K budget; EpochDossier and Grand `alert_history` get counts/durations/lessons; regime enrichment uses sustained starvation/medical fractions; BDM writes `UI_BLOCKER`/`BLOCKING_DIALOG` (manager still resolves).
- Dashboard read-only: `alert_panel` on live state; `GET /api/dashboard/alerts`, `/alerts/active`, `/alerts/{id}`, existing `/runs/{id}/alerts`. SeverityRail shows CRITICAL/WARNING/WATCH or ALERTS CLEAR. Report CLI prints `alert_stats`.
- Offline: ruff clean, mypy 130 source files, pytest 321 passed, 1 skipped.
- Roadmap note: Needle 16L PASS (§15); OpenRouter incomplete (§17); alert architecture this section; BDM pending live (§18); UI redesign later confirmed offline PASS (§20); Grand offline PASS live smoke pending (§16); optional `/alerts` page not built; Gate 9B later. **next_exact_step** remains live compressed Grand Strategy smoke.

## 20. Docs sync — verified project snapshot (2026-09-22)

INFO. Status-bearing markdown reconciled against the tree. RimWorld was **not** started for this sync. No API keys recorded.

### Disk verification
- Needle 16L optimization PASS: `artifacts/needle/optimization/20260922T112613Z/` (`QUALITY_SAMPLE.md`, `latency_summary.json`, …). Production weights `runtime/models/needle3_16L.cact`; 20L `needle3.cact` retained as fallback.
- Needle 3 latency baseline PASS: `artifacts/latency/needle3/20260922T064815Z/REPORT.md` (median wall 2341.9 ms, P95 5424.9; NORMAL_RIMWORLD 1913.2 / 4053.7).
- OpenRouter latency: harness under `src/rimplayer/latency/openrouter_*.py`; **no** `artifacts/latency/openrouter/` directory and **no** REPORT.md. Incomplete — do not invent numbers.
- Needle 20v16 A/B: aborted / not completed (§14).
- Grand Strategy: code under `src/rimplayer/grand_strategy/` (doctrine only). Live compressed / 3-day Grand smoke **not** run.
- Alerts: `src/rimplayer/alerts/` present. BDM: `src/rimplayer/blocking_dialog/` present; live resolver **pending**.

### Offline suite re-verify (this sync)
| Check | Result |
| --- | --- |
| `python -m pytest -q` | **321 passed, 1 skipped** (34.89s) |
| Dashboard pytest collect | 11 tests (`test_dashboard_*`) |
| Vitest cases in `dashboard/src/deck.test.tsx` | 7 `it(...)` blocks (historical redesign claim; not re-run this sync) |

### PASS vs pending (current)
| Item | Status |
| --- | --- |
| Needle 16L production opt | PASS (offline artifacts) |
| Needle 3 latency baseline | PASS |
| Needle 20v16 A/B | aborted / not completed |
| OpenRouter Commander latency | incomplete (no REPORT) |
| Grand Strategy layer | offline PASS; live smoke **not** PASS |
| Command center UI redesign | offline PASS (read-only ops deck) |
| Canonical alert pipeline | offline PASS |
| Blocking Dialog Manager | pending live (offline code only) |
| Optional `/alerts` page | gap (AlertStack + SeverityRail cover home) |
| 1-day strategic epoch | PASS historically |
| 3-day attach | STOPPED — not PASS |
| Gate 9B series 3 | not started |

### Hierarchy
User → Grand (`openai/gpt-5.6-sol-pro`, **10d**) → Strategist/Commander (`deepseek/deepseek-flash-latest`, **2d**) → Needle 16L (**6h** async, no pause) → Reflexes → ActionExecutor → RimWorld. Historical production cadence was 120d/20d.

### next_exact_step
`python -m rimplayer run --grand-strategy-days 2 --strategic-epoch-days 1`

Production defaults are now Grand 10d / Strategist 2d / Needle 6h; compressed smoke still uses shorter CLI overrides. Do not invent PASS without the artifact. Do not start Gate 9B series 3. RimWorld LoRA DEFERRED. Devquick forbidden.

---

## 21. Production cadence 10d/2d/6h + dashboard controller-config (offline)

INFO. Production AI cadence changed from historical Grand 120d / Strategist 20d to **Grand 10d (600_000 ticks) / Strategist 2d (120_000 ticks) / Needle 6h (15_000 ticks)**. Needle remains async and does not pause. Dashboard `/strategy` gained AI PERSONALITY + AI CADENCE panels. Config mutations go through durable `controller_config_requests` (PENDING→APPLIED by GameLoop only). Dashboard still cannot call RIMAPI/ActionExecutor. Offline gates: ruff clean, mypy 132 files, pytest **338 passed**, Vitest 7, `dashboard npm run build` OK. Live Grand smoke was **not** started in this landing. The later live attempt is §22 and is **FAIL**.

## 22. Compressed all-layer live smoke FAIL (2026-09-22)

FAIL. Not a PASS. Gate 9B was not started. No commit.

Command: `python -u -m rimplayer run --grand-strategy-days 2 --strategic-epoch-days 1`. The process was stopped after the Day 2 grand boundary was missed and the loop had already continued into day 3. The command has no `--max-days`, so `GameLoop.run` does not return and did **not** rewrite `artifacts/rimapi_live/ai_demo_2day.json` (that file’s mtime stayed 2026-09-22 19:18, before this run).

- run_id `cab98cb4-f00a-4de1-9927-3a23ce270643`
- timeline `ff623cde-b4a5-4202-85b7-0123bba6efd9`
- Ledger `runtime/data/rimplayer.sqlite3`
- Controller log `runtime/logs/rimplayer.log` (this run starts at 2026-09-22 19:35:23)
- Isolated savedata `D:\Rim_worldplayer\runtime\rimworld_data`. ModsConfig stayed Harmony, Core, Royalty, Ideology, Biotech, Anomaly, `redeyedev.rimapi`. The normal Ludeon `ModsConfig.xml` mtime stayed 2026-09-20 17:36:38.
- RimWorld was started with the isolated launcher (`RimWorldWin64.exe -savedatafolder=...`, pid 59880). RIMAPI `http://localhost:8765` returned 1.10.0 / RimWorld 1.5.4063. Prepare then started a temperate Crashlanded colony on tile 100781, world seed `backgammon`, population 3. No devquick.
- `.env` `AI_MODE=none` was left as-is. The command does not pass `--hybrid-ai`.

### Day 0
Pause `SUCCESS` at tick 7483, resume `set_speed` `SUCCESS` at tick 7751. One pause, then ticks moved (log `t8224` and later). Grand cycle `grand-a3e66458dc3c` persisted, status `DEGRADED`, fallback `BASELINE_GRAND_DOCTRINE`, thesis “Moderate baseline: survive first, then follow the personality.”, start tick 7196, planned end 127196. Model field `openai/gpt-5.6-sol-pro`, provider openrouter. Both calls failed before any tokens: `APIConnectionError: Connection error.` (latency about 5054 ms, then 649 ms). Reviews `grev-a443cbb7a9b2`, `grev-3f3676b872b7`. Commander epoch `epoch-45b709cb16fe` persisted OPEN then later CLOSED, start day 0, planned end day 1, `commander=OK`, stored model `~deepseek/deepseek-flash-latest`. Needle weights loaded `REAL_LOCAL_AI_16L` (`needle3_16L.cact`, 16 layers, sha256 `3ca3b4096b13d31c82cfaf1dd00bd08d151e3f92c1511bfc590dd97c36619094`). `planner_decisions` for this run: **0**. Loop lines stayed `route=none needle=None ai=none`. The nested review’s needle callback discards the brief and does not call `CactusNeedleRuntime.complete()`.

### Day 1
Commander-only pause tick 67636, resume tick 67922. Log `started=2 completed=1 commander=DEGRADED pause_failures=0 resume_failures=0`. Cause: `APITimeoutError: Request timed out.` New epoch `epoch-5ba64bae7ae2`, start day 1.0, planned end day 2.0, later CLOSED at tick 129162. Stored commander model on that fallback epoch is `deepseek/deepseek-flash-latest` (no tilde). Needle calls remained 0. Ticks resumed.

### Day 2
The grand planned end tick 127196 was crossed with **no** second grand cycle and **no** further `grand_strategy_reviews` rows. `scheduled_boundaries` marks a later grand due only when `elapsed % grand_ticks == 0`. `_next_grand_tick` stays unset after day 0, so a poll that jumps over that exact tick never opens a grand review. The commander epoch uses `tick >= planned_end_tick`, so it did fire. Pause tick 128848, resume tick 129162. Log `started=3 completed=2 commander=DEGRADED`. The model returned JSON that failed `StrategicEpochPlan` validation (`previous_epoch_review.scores` missing, extra `epoch_id`/`lessons`, `grand_hard_constraints` objects where strings are required). Doctrine was not updated. This was not one shared Grand+Strategist pause and one resume. Epoch `epoch-507ac5b510ab` covers day 2.0 and was closed later at tick 190216.

The unbounded loop then did another commander review: pause 189896, resume 190216, opening epoch `epoch-030dfa9f4a3b` at day 3.0. That is continuation after the miss, not a Day 2 grand handoff. The controller was then stopped. RimWorld pid 59880 was left running on the isolated save.

### Other live facts
- Alerts: 58 rows (idle counts, plus one each of Blocking dialog detected, Unknown dialog escalated, Low food, Need meal source, Need colonist beds, Need defenses, Low medicine, Hunter lacks suitable weapon, Need recreation variety).
- Actions: 213. Concerns on `GET /api/dashboard/live` included Fire (critical) and Unknown dialog escalated.
- One `blocking_dialog_events` row. At 19:42:44 the manager logged `BLOCKING_DIALOG` category `UNKNOWN`, empty title, escalated `unsafe dialog`. Pause and resume are both tick 116550. The next loop line was already `spd=1` at tick 116995. Not a permanent pause. `pause_failures=0`, `resume_failures=0` on the logged strategic reviews.
- Dashboard `http://127.0.0.1:8787` was already up and serving `dashboard/dist/assets/index-CKIBJm3n.js` (built 19:27, after the personality/cadence UI). No rebuild. Live JSON for this run showed `needle_runtime=REAL_LOCAL_AI_16L`, `grand_strategy_phase=DEGRADED`, `commander_status=DEGRADED`, `ai_mode=none`. Badge `GAME_DISCONNECTED` was the stale-sample rule (`snapshot_age_seconds` about 27, fresh window 20) while that sample still had `paused=false` and tick 187402.

### next_exact_step
Do not rerun this command until two gaps are closed: later grand boundaries must still fire when the poll skips the exact tick, and this smoke must actually call Needle 16L (`AI_MODE=none` plus the no-op brief does not). Day 0 Grand `APIConnectionError` and the Day 2 Commander schema rejection also have to be handled before a PASS is possible. Do not start Gate 9B. Do not invent PASS. Devquick stays forbidden.

### Offline repair record (opened before behavior changes)
Run `cab98cb4-f00a-4de1-9927-3a23ce270643`, timeline
`ff623cde-b4a5-4202-85b7-0123bba6efd9`, remains historical **FAIL**:
Day-2 shared Grand boundary missed. Additional defects recorded from the same run are
Grand `APIConnectionError`, Commander timeout, Commander schema rejection, Needle never
called because effective `AI_MODE=none`, and an unbounded generic `run`. This repair is
offline only; it does not rewrite the run's artifacts, does not call it PASS, does not
rerun live smoke, and does not start Gate 9B.

---

## 23. Failed hierarchy live-run offline repair PASS (2026-09-22)

OFFLINE PASS only. Historical run `cab98cb4-f00a-4de1-9927-3a23ce270643`
and timeline `ff623cde-b4a5-4202-85b7-0123bba6efd9` remain **FAIL**; no
historical artifact was rewritten. Live smoke was not rerun and Gate 9B was not started.

Repairs: overdue Grand/Strategist/Needle rails use explicit next-due ticks, `>=`,
one catch-up review, scheduled-boundary advancement, missed-boundary counts, and one
shared review transaction. `run --ai-mode hybrid` overrides `.env`; generic run supports
bounded days and Needle cadence. `smoke hierarchy` is fresh, hybrid, 2d/1d/6h, bounded
to three days, cloud-preflight-gated, and writes `hierarchy_smoke_<run_id>.json` in
`finally`. Grand and Commander use latency-sorted OpenRouter routing, bounded split
timeouts, reusable pooled clients, and the OS SSL context. Commander uses exact strict
schema output plus one object-only repair. Unknown forced-pause dialogs require a fresh
window absence and an empty competing pause-owner stack before resume. The dashboard
uses a five-second wall-clock controller heartbeat and distinguishes live, AI/dialog/
lifecycle pause, alive-with-stale-state, and disconnected.

Offline gates: `ruff` PASS; `mypy` PASS (135 source files); `pytest` **347 passed,
1 skipped**; dashboard Vitest **7 passed**; dashboard production build PASS.

`next_exact_step`: cloud preflight, then `python -m rimplayer smoke hierarchy`.

---

## 24. Survival-pack REPAIR-04 complete — combat FROZEN (2026-09-23)

FINAL-SURVIVAL-REPAIR-04 Track E: one live pack only; no second pack; Gate 9B not started; normal Ludeon profile not touched.

- Artifact: `artifacts/scenarios/20260923T121015Z/survival-pack/`
- Summary: `REPAIR04_SUMMARY.md`; freeze: `FROZEN.md`
- Offline: ruff PASS; mypy 206 files; pytest **598** passed; bridge Release rebuild + isolated restart
- Microchecks M001–M005 PASS (M003 live WoodFired create/cut/destroy)
- Runner: **PASS** 4/4 resets
- Combat: functional **PASS** (w1+w2 draft/stand-down) — **FROZEN** (do not edit `combat.py` / combat-waves for further pack work)
- Food: FAIL `FOOD_NO_EFFECT` / `FOOD_ACTION_SPAM_NO_JOB` (priorities ≠ productive job)
- Temperature: FAIL `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` (honest no safer cell)
- Power: FAIL `POWER_DETECTION_TIMEOUT` (WoodFired flick setup ok; margin/alert detect miss)

Prior immutable packs: FIX-02 `20260923T104651Z`, BLOCKERS-03 `20260923T111509Z`, REPAIR-01 `20260923T095438Z`.

`next_exact_step`: isolate one open subsystem (power detect / food plants / temp shelter). Do not start Gate 9B. Do not auto-rerun survival-pack.

---

## 25. COLONY-INTELLIGENCE-01 COMPLETE — WAVE 0–6 (2026-09-23)

Pre-soak read-only colony intelligence layer. No Gate 9B, no 50-day soak, no survival-pack rewrite, no combat thaw.

| Wave | Result |
| --- | --- |
| 0 | INFORMATION_CAPABILITY_MATRIX — 155/155 concepts classified |
| 1 | WORLD / LOCAL_MAP+RESOURCES / WILDLIFE / PAWNS / COLONY_SYSTEMS+ECONOMY / DLC collectors |
| 2 | HUMAN_CAPITAL / construction+defense+calendar / IntelligenceStore+refresh+deltas |
| 3 | StrategicSynthesis + lexical RAG queries + Grand/Commander/Needle briefs |
| 4 | Dashboard Strategy intelligence panels + `/api/dashboard/intelligence` (honest UNKNOWN/NO_DATA) |
| 5 | Offline M001–M503 + metamorphic + §56 security — **PASS** (pytest **1086** / 1 skipped; mypy 305; Vitest 20) |
| 6 | Live `python -m rimplayer qualify intelligence` — **LIVE_PASS**; mutations=0; LIV001–LIV009+LIV011 PASS; LIV010 PARTIAL (SQLite→panel only, browser not opened) |

Evidence:
- Report: `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`
- Live probe: `artifacts/intelligence/LIVE_CAPABILITY_PROBE.json`
- Working RIMAPI: `http://localhost:8765` (`127.0.0.1:8765` unreachable); session `BOT_DISPOSABLE_TEST`; tick 233000 pop 3

Remaining non-blocking: GameLoop→IntelligenceStore (SCR-J), Observer WORLD bag (SCR-B), optional browser LIV010. Combat remains FROZEN. Survival food/temp/power remain OPEN (§24).

`next_exact_step`: resume survival-pack stream — isolate one open subsystem. Do not start Gate 9B from this section.

---

## 26. P50 closure COMPLETE through SOAK50 proposal — STOP for GO (2026-09-23/24)

Five-track pre-soak closure. Combat FROZEN. Gate 9B untouched. No `soak50_lock.json`. No 50-day run.

| Track | Result |
| --- | --- |
| P50-CONTRACT-00 | Baseline `c32b925`; worktrees `p50-01`..`04` + `p50/integration` |
| P50-01 | LIVE_PASS — `qualify intelligence-runtime`; GameLoop hooks; mutations=0 |
| P50-02 | OFFLINE_PASS Tier-1 (25 Grand + 30 Commander); Tier-2 NOT_RUN (no API key) |
| P50-03 | LIVE_PASS — power detect+recovery; food/temp EFFECT (reuse + selective); equip inventory readback; survival-open 3/3 |
| P50-04 | LIVE_PASS — DB match; HTTP/WS/`dashboard-check`; dashboard-only restart; no IDE browser MCP |
| Integration offline | pytest **1141** / 1 skipped; mypy 320; Vitest 22 |
| P50-05 | `qualify pre50` → **PRE50_READY=true**; proposal issued |

Artifacts: `artifacts/pre50/FROZEN.json`, `PRE50_READINESS_REPORT.md`, `artifacts/soak50/SOAK50_PROPOSAL.json`, `READY_FOR_SOAK50.md`.

Proposed soak (not started): seed `backgammon`, tile `101923`, Randy/Medium, hybrid, Grand 10d / Commander 2d / Needle 6h, RAG G+C SHADOW / Needle+vector OFF.

`next_exact_step`: **STOP** — awaiting explicit operator GO. On GO: revalidate fingerprints → refuse on drift → immutable lock → dashboard → ONE colony. Do not start Gate 9B from this section.

