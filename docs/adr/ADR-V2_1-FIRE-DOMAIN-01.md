# ADR-V2_1-FIRE-DOMAIN-01 — Scoped fire thaw: fire detection, Firefighter guard and back-stop

| Field | Value |
| --- | --- |
| Status | **ACCEPTED (2026-09-29): implemented, live L1 PASS and L2 PASS.** §4.1 detection shipped unflagged in `29bc748` (Q4). §4.2–§4.5 (guard, back-stop, `claim_ownership=False`, `fire_thaw_enabled`) are implemented in `39e9573` behind `fire_thaw_enabled`, default **OFF**. Default-ON needs a separate GO (§9). Live evidence covers F1, F2, F5, F6 and F7. The guard write path, the back-stop and the ownership change were not exercised live, because no Firefighter write was needed (§13.3). Operator answers are in §12, and the implementation and live record are in §13 |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), ADR-V2.1-005 ("explicitly not assumed available: … firefighting control"), spec §16 ("deferred until bridge or better API: … firefighting micro"), spec §34 (no guessed fire endpoints), spec §38 (locked domain modified without ADR / live test needing an unverified endpoint are global stops) |
| Locked domain | `fire` — **no PROJECT_STATE §13 row**. PROJECT_STATE prose and `STEWARD_OWNERSHIP_TABLE.md` §4 treat it as LOCKED (conservative); `PRODUCTION_RELIANCE.json` records the fire reflex as `locked: false`. This ADR treats it as LOCKED. On acceptance the coordinator adds the §13 row (this ADR does not edit PROJECT_STATE) |
| Blockers | `B-SILENT-SUCCESS` residual (1): "Firefighter reflex re-emits every observation … a back-stop needs its own ADR"; `B-NEXT-PHASE-GO` option (b) "fire-domain thaw ADR for a Firefighter reflex back-stop"; `B-WORK-PRIORITY-MODE` (interacts) |
| Evidence | `artifacts/outcome_fixes/20260928_203234/micro/FIREFIGHTER_COMPARISON.json`; `artifacts/silent_success_investigation/20260928_175443/PRODUCTION_RELIANCE.json`; `artifacts/rimapi_build_contract/20260928_161738/{NORMALIZED_ENDPOINTS.json,work/PROBE_RESULTS.json}`; `artifacts/v2_phase2/20260928_215715/LIVE_VALIDATION.json`; `artifacts/scenarios/20260923T070906Z/fire/`; code at baseline (`reflexes.py`, `state.py`, `observer.py`, `alerts/normalizer.py`, `arbiter.py`, `work_policy.py`, `monitoring/obligations.py`, `strategy/needle_context.py`, `planner/validators.py`, `qualification/scenarios/fire_*.py`) |
| Baseline | `main` @ `964991a` |

## 1. Current state

### 1.1 Owner and emitter

`src/rimplayer/reflexes.py` → `reflex_intents`, fire block (lines 86–102):

```text
if state.derived.fire_emergency:
    for pawn in state.living():
        skip if _work_blocked(pawn, "Firefighter") or "work:{pawn_id}:Firefighter" in refused
        intent(source="reflexes", priority=P4_FIRE_STARVE_TEMP, kind="set_work_priority",
               semantic="set_work_priority", args={"body": {"id": pawn_id, "work": "Firefighter", "priority": 1}},
               target_pawn_ids=[pawn_id], idempotency_key=f"firefight:{pawn_id}")
```

- `claim_ownership` is left at its default **True** (`intents.py`), unlike the food, medical,
  temperature and P1 stand-down emitters, which pass `False`. On submission the arbiter grants the fire
  reflex P4 ownership of the pawn for 2,500 ticks (`arbiter.DEFAULT_OWNERSHIP_TTL_TICKS`), which defers
  every weaker (P5–P9) pawn-scoped intent on that pawn in that window (`arbiter.decide`).
- There is no readback guard and no back-stop. The only throttles are the arbiter idempotency key
  (60,000-tick TTL) and the SS-FIX-01 executor precheck (inert write → skipped as `UNCHANGED`).
- `work_policy.SAFE_FLOOR` and `DAY0_PRIORITIES` both already set `Firefighter = 1`, so on most saves
  the reflex's write is already satisfied ("Firefighter already enabled for both pawns",
  `PRODUCTION_RELIANCE.json`).

### 1.2 Detection

`src/rimplayer/state.py` derive (lines 512–514):

```text
fire = bool(state.fires) or any("fire" in str(alert).lower() for alert in state.alerts)
```

- `state.alerts` holds the raw `GET /api/v1/ui/alerts` rows (`observer.py` line 469), each a dict with
  `label`, `explanation`, `priority`, `targets`, `cells`. `str(alert)` therefore searches the
  **explanation text** too.
- `state.fires` is only filled when `GET /map/things` returns a row with def `Fire` (`observer.py`
  lines 704–713), which it does not on the live build ("Live Fire rows are omitted from GET
  /map/things (verified)"), or by the qualification list-fires overlay. In production the flag
  therefore comes from alerts alone.
- `alerts/normalizer.py` already classifies by **label** (`AlertKind.FIRE_ACTIVE` for labels containing
  "fire"); that path is not used by the derive above.

### 1.3 Consumers of `fire_emergency`

| Consumer | Effect when true |
| --- | --- |
| `reflexes.py` fire block | P4 `Firefighter = 1` per living pawn, claims ownership |
| `monitoring/obligations.py` `_fire` (obligation `fire.alert`, 2,500/2,500, CRITICAL) | CRITICAL monitoring signal |
| `strategy/needle_context.py` `critical_regime` | `fire` flag in every Needle context |
| `planner/validators.py` safety floor | rejects `prioritize_base_expansion` / `expand_shelter` |
| `planner/router.py` `stale()` | new fire forces a replan |
| `classify.py`, `day0_start.py`, dashboard sampler / projection | reporting |

### 1.4 Verified facts and inferences

| Fact | Evidence |
| --- | --- |
| The saved RIMAPI 1.10.0 catalogue (191 routes) has **no** fire, extinguish or home-area route | `NORMALIZED_ENDPOINTS.json` (VERIFIED_CATALOG) |
| `POST /api/v1/order/designate/area` accepts only harvest / hunt / mine / deconstruct; `POST /api/v1/game/select-area` is a UI route and not allowlisted | `authorization.py` allowlist + catalogue |
| `POST /api/v1/pawn/job` is allowlisted only for `ALLOWED_DIRECT_JOBS = {Goto, Equip, AttackMelee, AttackStatic, Wait_Combat}` | `authorization.py` |
| `set_work_priority` → `POST /api/v1/colonist/work-priority`, `WorkPriorityRequest{id: StrictInt, work: WorkTypeDef enum incl. "Firefighter", priority 0..4}` is allowlisted; ranked writes are VERIFIED_EFFECT on the manual-priorities save; the 0→n enable sub-case is ROUTE_PRESENT_UNVERIFIED | `authorization.py`; `outcome_fixes/20260928_203234/CAPABILITY_MATRIX_ADDENDUM.json` |
| `/map/weather/change`, `/incident/trigger`, spawns, `/map/destroy/*`, `/map/repair/*` and the `rimplayer-test` fire / extinguish routes are forbidden for `ActionExecutor` | `authorization.py` `FORBIDDEN_ROUTES` |
| `GET /map/things` omits Fire rows | `observer.py` note (VERIFIED_LIVE_PRIOR), `fire_contract.py` live fact |
| Live `/ui/alerts` on the pinned build returned `label: "Need meal source"` with explanation "… Build a stove, **campfire**, or nutrient dispenser. …" | `rimapi_build_contract/20260928_161738/work/PROBE_RESULTS.json` line ~2110 (VERIFIED_LIVE) |
| The derive in §1.2 turns that alert into `fire_emergency = True` | follows from the code (substring "fire" in "campfire") |
| This false positive explains the persistent CRITICAL `fire_alert` in Phase 2 and the Firefighter reflex rows on almost every observation (214 / 218 rows per run, 1 sent; Gate B mean 134.9, max 200) | INFERENCE_TO_TEST — strongly consistent (`v2_phase2/…/LIVE_VALIDATION.json` "CRITICAL fire_alert (persistent …)", `FIREFIGHTER_COMPARISON.json`), but no run ledger records the alert list next to the flag; the §7 replay proves or disproves it |
| RimWorld raises the fire alert only for fires inside the Home area | INFERENCE (prior harness note "Fresh Home area is often empty so Alert_Fire never raises", `fire_contract.py`); not re-verified on the pinned build |
| The exact label / `targets` / `cells` of the fire alert on the pinned build | **never observed** (the 2026-09-23 scenario recorded `fire_alerts: []` before and after) |
| Prior live fire scenario (2026-09-23, before the build pin) PASSed only on `capable_pawn_moved_to_fire`; fire count 0 before and after, alert false | `artifacts/scenarios/20260923T070906Z/fire/{REPORT.md,effect_verification.json}` — weak evidence, predates the pinned build |

## 2. Risks

| # | Risk | Today | After this ADR |
| --- | --- | --- | --- |
| R1 | **False-positive fire** from explanation text (for example "campfire") | persistent CRITICAL signal, `fire` flag in every Needle context, expansion tools blocked by the safety floor, reflex re-emits each observation | removed by label-based detection (§4.1) |
| R2 | **False negative**: a real fire whose alert label does not contain "fire", or a fire outside the Home area that raises no alert | partly masked today by R1 | real risk; mitigated by `SAFE_FLOOR` / Day-0 already setting Firefighter = 1, so pawns fight fires without the reflex; the label is verified live before re-lock (§7.2) |
| R3 | **Silent success / noise**: re-emission every observation, inert writes | 214 / 218 rows per run, all but 1 skipped as `UNCHANGED` | at most one emission per `(pawn, Firefighter)` per fire episode (§4.2, §4.3) |
| R4 | **Ownership deferral**: each fire submission claims the pawn at P4 for 2,500 ticks and defers P5 production, P6 Day-0 and P8 Needle writes on it | happens on the first (false-positive) submission per idempotency window | `claim_ownership=False` (§4.4), like the other P4 reflexes |
| R5 | **Mode confusion**: in simple mode ranks are inert, only 0 ↔ positive matters | reflex writes 1 regardless | mode-aware guard reused from the food thaw semantics (§4.2) |
| R6 | **Rank lowering by another writer**: Needle `rebalance_work` / `assign_backup_role` accept `Firefighter` and route to rank 2 at P8, lowering rank 1 in manual mode | possible | unchanged by this ADR (hierarchy locked); the guard raises it back at most once per episode; see Q5 and `ADR-V2_1-NEEDLE-SCHEMA-01` Q5 |
| R7 | **Live test needs a fire**: RIMAPI has no documented ignite; the only deterministic path is the qualification `rimplayer-test` extension, a spawn-class write that `ActionExecutor` must never make | — | operator decision (Q2); natural fire otherwise, possibly `NOT_EXERCISED` |
| R8 | Behaviour shift for all consumers once the false positive stops (Needle no longer sees `fire`; expansion tools no longer blocked) | — | intended; measured in §7.2 L1 |

## 3. Explicitly out of scope

- **No god-mode:** no extinguish-by-API, no fire destroy, no repair, no instant anything, no health /
  need edits for burning pawns.
- **No weather or spawn changes:** no rain via `/map/weather/change`, no `/incident/trigger`, no item /
  pawn / thing spawn, no firefoam spawn.
- **No arbitrary coordinates:** no goto / job to a fire cell, no Home-area painting, no blueprints (fire
  breaks, firefoam poppers), no zones, even when the alert's `cells` would supply a location.
- No draft / undraft, no combat or medical changes (rescue of burning or downed pawns stays with medical,
  LOCKED / NORMAL as today), no temperature changes.
- No Needle, Council, Commander or Grand tools for fire; fire is not exposed to any model.
- No new RIMAPI route, bridge route, semantic kind, DTO, `AllowedMutation` or allowlist entry.
- No use of the `rimplayer-test` routes by the controller in any mode. The qualification harness keeps
  its existing BOT_DISPOSABLE + scenario-mode boundary; whether the §7.2 run may use it is Q2.

## 4. Proposed scope

Thaw `fire` for exactly four behaviours. Only one semantic action exists and it is already allowlisted.

| Semantic action | Kind / semantic | Allowlisted mutation (must already exist) | Status |
| --- | --- | --- | --- |
| Ensure Firefighter work is enabled (and, in manual mode, ranked 1) for capable living colonists during a fire episode | `set_work_priority` / `set_work_priority` | `POST /api/v1/colonist/work-priority`, `WorkPriorityRequest{id, work="Firefighter", priority=1}` | exists; ranked VERIFIED_EFFECT (manual save); enable 0→n ROUTE_PRESENT_UNVERIFIED |

### 4.1 Detection from alert labels, not explanation text

`fire_emergency` = `state.fires` non-empty **or** at least one current alert whose **label** the existing
normalizer classifies as `AlertKind.FIRE_ACTIVE`. Explanation text, `priority`, `targets` and `cells`
are never searched for "fire". Consumers (§1.3) are unchanged; they simply stop receiving the false
positive.

### 4.2 Mode-aware Firefighter guard

Evaluated after the existing `_work_blocked` / `refused` checks, which keep precedence. Mode comes from
`work_policy.infer_work_priority_mode` (no new mode source; `useWorkPriorities` stays unreadable).

| Readback for `(pawn, Firefighter)` | Simple-equivalent | Manual-observed |
| --- | --- | --- |
| Row absent (0 or incapable) | write 1 (enable); incapable → `GAME_REJECTED` once, then refused | same |
| Row present, reads 1 | satisfied, no write | satisfied, no write |
| Row present, reads 2–4 | cannot occur on a humanlike pawn in simple mode | write 1 (raise) |
| Row present, reads 3 | satisfied (rank is inert) | write 1 (raise) |

### 4.3 Back-stop per fire episode

A fire episode is a maximal run of observations with `fire_emergency` true. When a delivered Firefighter
write leaves the readback unchanged after the colonist snapshot refreshes, that pair is not emitted again
for the rest of the episode. Termination never depends on the 60,000-tick idempotency TTL. The back-stop
is a pure input to `reflex_intents` (like the food back-stop) and never bypasses `ActionExecutor`.

### 4.4 Ownership claim

The fire intent sets `claim_ownership=False`. A work-priority write is a standing setting, not a job
that drives the pawn, so it must not defer Day-0, production or Needle intents on that pawn for 2,500
ticks. Priority stays `P4_FIRE_STARVE_TEMP`; source, kind, semantic, body shape and the
`firefight:{pawn_id}` key format stay unchanged.

### 4.5 Flag

All four behaviours sit behind `fire_thaw_enabled: bool = False` until §7.2 L1 PASSes; default-ON needs
a separate GO (Q4). Flag OFF must be byte-identical to baseline behaviour.

### 4.6 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/config.py` | one flag `fire_thaw_enabled` |
| `src/rimplayer/state.py` | the `fire` expression in the derive only (§4.1), flag-gated |
| `src/rimplayer/reflexes.py` | fire block of `reflex_intents` only: guard (§4.2), back-stop input (§4.3), `claim_ownership=False` (§4.4) |
| `src/rimplayer/work_policy.py` | reuse existing helpers; new private pure helpers only if needed |
| Back-stop feed in `loop.py` (`CHANGE_POLICY=NORMAL`) | only what §4.3 needs |
| `tests/` | new `tests/unit/test_fire_thaw.py`; update `tests/unit/test_autopilot.py::test_fire_reflex_skips_disabled_firefighter` and fire cases in `test_work_policy.py` / `test_monitoring_scheduler.py` only where they pin the old substring or ownership behaviour |

**Not authorized (fire stays LOCKED):** `alerts/normalizer.py` label table, `observer.py` fire overlay,
`monitoring/obligations.py`, `strategy/needle_context.py`, `planner/*`, `arbiter.py`, `authorization.py`,
`models.py`, `verification.py`, `mutation_outcome.py`, `qualification/scenarios/fire_*.py`, the food /
temperature / medical / Day-0 emitters, and any RIMAPI or bridge route. An edit outside §4.6 stops the
item and is reported.

### 4.7 BLOCKED_NEEDS_LIVE_DISCOVERY

None of these is needed for §4.1–§4.4. They are listed so nobody builds on them by guessing.

| Capability | Why blocked |
| --- | --- |
| Fire location / count read | No fire route in the saved catalogue; `GET /map/things` omits Fire; whether `GET /api/v1/map/things-at`, `GET /api/v1/map/things/radius` or the fire alert's `targets` / `cells` expose fires on the pinned build is undocumented and unprobed |
| Home-area read or edit | No home-area route in the saved catalogue; `/order/designate/area` types do not include home; `/game/select-area` is UI only |
| Direct firefighting job (beat / extinguish) | Not in `ALLOWED_DIRECT_JOBS`; RIMAPI `POST /pawn/job` semantics for a Fire target are undocumented; would also need a fire location (above) |
| Deterministic ignition for tests on the pinned 8-mod profile | Not in the 191-route catalogue; the `rimplayer-test` fire routes are qualification-only, spawn-class and forbidden for `ActionExecutor`; their presence on the pinned profile is unprobed |
| Fire alert label / shape on the pinned build | Not an endpoint gap but a live fact never observed (§1.4); required before re-lock (§7.2 L2) |

## 5. Ownership (ADR-006 fields)

### Current owner

- Reflex `reflexes.reflex_intents` fire block (source `reflexes`, P4, claims ownership); decision input
  `state.derived.fire_emergency` (§1.2). No steward. Writes reach RimWorld only via `ActionExecutor`.

### Proposed responsibility

- **Reflex, not steward.** Same owner and emitter. Fire response is a survival reflex with a single
  allowlisted lever; a steward layer adds nothing (`STEWARD_PRIORITY=LOW`, Phase 3A).
- Detection correctness (§4.1) lives with the state derive; the reflex only consumes the flag.

### Arbitration priority vs P0 / P1 and the rest

- Stays `P4_FIRE_STARVE_TEMP`. P0 lifecycle (and executor gates / dialog hold), P1 lethal stand-down,
  P2 combat and P3 medical outrank it; it outranks P5 infra, P6 Day-0 and P8 Needle.
- P1 lethal and P2 combat intents already free or claim pawns independently; a fire work-priority write
  never competes with them for the pawn because it no longer claims ownership (§4.4).
- Ties at P4 with the food and temperature reflexes are on different `(pawn, work)` targets
  (Firefighter vs Cooking / Hauling / Hunting / Growing / Construction), so no ordering change is needed.

### Override semantics

- `_work_blocked` / `refused` keep precedence over the guard.
- Other writers of Firefighter (Day-0 `DAY0_PRIORITIES`, `SAFE_FLOOR`, Needle work families) keep their
  paths. The fire guard never blocks or rewrites their intents.
- Operator override: flag OFF.

## 6. Acceptance criteria

| # | Criterion | Pass |
| --- | --- | --- |
| F1 | No false positive | Replay of every recorded `/ui/alerts` sample (incl. "Need meal source") → `fire_emergency` false; live L1 run: 0 `fire.alert` CRITICAL readings and 0 `firefight:` rows while no fire-labelled alert is present |
| F2 | True positive | Synthetic fire-labelled alert or non-empty `state.fires` → true (offline); live L2: flag true within one observation of a fire-labelled alert |
| F3 | Justified writes | Every `firefight:` intent is justified by the readback under the effective mode at emission time |
| F4 | Bounded | ≤ 1 delivered write per `(pawn, Firefighter)` per fire episode; 0 rows for a pair after its readback satisfies the guard (including rows skipped as `UNCHANGED`) |
| F5 | No ownership deferral | 0 P5–P8 intents `DEFERRED` because of a fire-reflex owner |
| F6 | Effect, not acceptance | L2 only: fire alert clears or fire count falls with no harness firefighting; priority acceptance alone is not PASS (same rule as the qualification harness) |
| F7 | Hierarchy / isolation | 0 `ActionExecutor` bypass; only allowlisted routes; 0 new routes; normal-profile hash unchanged; pinned RIMAPI build; no other locked domain touched |

## 7. Test plan

### 7.1 Offline (all required before any live run)

`tests/unit/test_fire_thaw.py`:

- detection: "Need meal source" / "campfire" explanation → false; label-classified fire alert → true;
  `state.fires` non-empty → true; flag OFF → today's substring behaviour (invariance);
- replay over every recorded `/ui/alerts` payload in the repo (build-contract probe, dialog probe,
  outcome-fixes ledgers) → count of flips from true to false reported, 0 flips from false to true;
- guard per mode (table §4.2), incl. incapable → one `GAME_REJECTED` then refused, never re-emitted;
- no re-emit loop: 1,000 observations with sustained fire, readback updated per mode → ≤ 1 emission per
  pair in each mode;
- bounded: readback frozen in manual mode → emissions per pair bounded by a constant, asserted on
  `reflex_intents` directly (no arbiter);
- ownership: fire intent has `claim_ownership=False`; a P8 intent on the same pawn is not deferred;
- intent shape: source, priority, kind, semantic, body, key format unchanged;
- consumers: obligation `fire.alert`, `critical_regime`, safety floor follow the new flag.

Existing suites: `tests/unit/test_scenario_fire.py`, `test_autopilot.py`, `test_work_policy.py`,
`test_monitoring_scheduler.py`, `test_day0_start.py`. Gate: `ruff check .`, `mypy src/rimplayer`,
`pytest -q` with no new failure against the baseline; the diff touches only §4.6 files.

### 7.2 Live (after offline PASS, each on a disposable copy, isolated profile, exact 8-mod order, pinned build, `ActionExecutor` as only writer, hands-off, ≤ 30 min wall)

Pre-run: same read-only tick-probe gate as `ADR-V2_1-NEEDLE-SCHEMA-01` (≥ 300 ticks/s after load, idle
PC, at most two attempts); below it → `NOT_EXERCISED_THROUGHPUT`.

| Run | Purpose | Save | Pass |
| --- | --- | --- | --- |
| L1 no-fire soak (mandatory) | prove F1, F3–F5, F7 and measure R8 | a save on which live `/ui/alerts` shows "Need meal source" at start (for example a pre-stove copy; sha recorded) | F1, F3, F4, F5, F7. If "Need meal source" never appears, F1 live is `NOT_EXERCISED` |
| L2 real fire (required before re-lock claims PASS) | prove F2, F6 and record the fire alert label / shape | natural fire, or harness ignition only if the operator approves Q2 | F2, F3, F4, F6, F7. No fire → `NOT_EXERCISED`; the domain stays thawed-unverified |

Artifacts: `artifacts/fire_thaw_evidence/<stamp>/` with `LIVE_CRITERIA.json` (written before the run),
alert extracts, `firefight:` ledger rows and `CLOSEOUT.json`.

## 8. Rollback

- Flag OFF (the committed default). Full rollback: revert the implementation commits; no ledger, schema
  or config migration.
- Trigger rollback if any F-criterion fails; a real fire is observed with the flag false (F2 miss); a
  Firefighter write lands on a pair that already satisfied the guard; any P5–P8 deferral traces to the
  fire reflex; or a kill condition (spec §39) fires.

## 9. Re-lock condition

`fire` returns to fully `LOCKED` (§13 row added by the coordinator, thaw closed) when any of:

1. the implementation lands, offline tests pass, L1 PASSes and L2 PASSes → re-lock with the evidence
   recorded (default-ON needs a separate GO);
2. any criterion fails → flag OFF, roll back, re-lock, record the failure under `B-SILENT-SUCCESS`;
3. the operator declines or withdraws the GO → re-lock with no change;
4. the RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before
   re-evidence;
5. the work needs an edit outside §4.6, or any §4.7 capability → stop; a new ADR (and live discovery)
   is required.

## 10. Open questions for the operator

1. **§13 row.** Confirm `fire` as `CHANGE_POLICY=LOCKED` with owner "reflexes (P4)" so the coordinator
   can add the row.
2. **Ignition for L2.** May L2 use the qualification-only `rimplayer-test` ignite (BOT_DISPOSABLE,
   scenario mode, never `ActionExecutor`, presence on the pinned profile to be probed first), or only a
   natural fire (likely `NOT_EXERCISED` for a long time)? **Answered 2026-09-29, see §12.**
3. **Ownership claim.** Accept `claim_ownership=False` for the fire reflex (recommended), or keep the
   P4 claim for 2,500 ticks as a deliberate "fire first" lease?
4. **Flag.** Gate the detection fix behind `fire_thaw_enabled` (recommended for rollback), or ship
   detection unflagged as a correctness fix and flag only the reflex changes? **Answered 2026-09-29:
   detection shipped unflagged (`29bc748`), see §12.**
5. **Needle writing Firefighter.** Remove `Firefighter` from the Needle work-type enum (a hierarchy /
   `models.py` change, not in this ADR) or accept that Needle may lower it to rank 2 in manual mode?
   **Answered 2026-09-29 (user GO): remove it.** Implemented by `ADR-V2_1-HIERARCHY-THAW-04`
   (strategic planners cannot select `Firefighter`; `WORK_TYPE_DEF_NAMES`, the reflex and the floors
   are unchanged). R6 no longer applies to Needle.
6. **Scope growth.** If live discovery later finds a fire read route, should a follow-up ADR add a
   read-only fire slice (count / location for verification only), still with no coordinate-based
   actions?

## 11. Consequences

- The persistent false-positive fire (inference to test) disappears from monitoring, Needle context and
  the planner safety floor; the Firefighter reflex emits only when a write would change something.
- Firefighting remains "make sure capable colonists do Firefighter work"; RimWorld's own AI does the
  fighting. Firefighting micro stays deferred (spec §16) until a verified route exists.
- `fire` stays `CHANGE_POLICY=LOCKED` for everything outside §4.6.

## 12. Operator answers (2026-09-29)

### 12.1 Detection fix: shipped unflagged (Q4)

- Commit `29bc748` `fix(state): derive fire_emergency from alert labels only`. It changes only the
  `fire` expression in `state.py` derive:
  `fire = bool(state.fires) or AlertKind.FIRE_ACTIVE in alert_kinds_present(state.alerts)`. The label
  is classified by the existing normalizer, and explanation text, `priority`, `targets` and `cells` are
  no longer searched. The change is not flag-gated, and `fire_thaw_enabled` does not exist.
- Evidence (`tests/unit/test_fire_detection.py`). The replay covered 187 saved alert lists from 110 repo
  artifacts (build-contract probe, dialog-thaw readbacks, outcome-fixes live checks, scenarios). The
  old substring rule flagged fire in 127 of them and the new rule in 0: 127 true→false flips and 0
  false→true flips. No sample carried a fire-classified label. The saved live "Need meal source" alert,
  which mentions "campfire" only in its explanation, tripped the old rule and does not trip the new one.
  The same test file failed on the old code (7 failed) and passes on the fix.
- True positive: `"Fire"` (the vanilla `Alert_Fire` label) is still detected. That label is
  **UNVERIFIED**: it has never been captured live on the pinned build (§1.4). L2 must record it.
- Not done, still PROPOSED: guard (§4.2), back-stop (§4.3), `claim_ownership=False` (§4.4), flag
  (§4.5), `test_fire_thaw.py`.
- Residual outside §4.6, not changed: `intelligence/analyzers/defense.py` still uses a `"fire" in
  str(alert)` substring for its own `fire_alert_observed` evidence. It does not feed
  `fire_emergency`.

### 12.2 L2 ignition (Q2)

- L2 may use the test-only `rimplayer-test` ignite harness. If the harness cannot ignite on the
  pinned profile, the operator may start a fire with RimWorld dev tools.
- Ignition happens **only** in the test harness or operator setup. It must never become an allowlisted
  controller mutation, never pass through `ActionExecutor`, and never be exposed to Needle, Council,
  Commander or any cloud model. `FORBIDDEN_ROUTES` and §3 are unchanged.

### 12.3 Still open

- Q1 and Q6 unresolved. Q3 answered by the 2026-09-29 GO for the rest of the ADR (`claim_ownership=False`,
  §13).
- Q5 answered 2026-09-29 (later GO): `Firefighter` removed from the strategic work-type choices by
  `ADR-V2_1-HIERARCHY-THAW-04`. That is a hierarchy change; nothing in this fire ADR's §4.6 changed.

## 13. Implementation and live record (2026-09-29)

### 13.1 Implementation (`39e9573`, §4.6 files only)

- `config.py`: `fire_thaw_enabled: bool = False` (env `FIRE_THAW_ENABLED`). No committed `.env` enables it.
- `reflexes.py` (`reflex_intents(..., *, fire_thaw=False)`), fire block only. With the flag ON, the reflex
  infers the work-priority mode once per observation (`infer_work_priority_mode`). For each capable pawn
  it then applies these checks in order:
  1. `_work_blocked` / `refused` keep precedence.
  2. The §4.3 back-stop skips the pawn if `firefight:{pawn}` is in `blocked`.
  3. The §4.2 guard skips it when `work_priority_readback` already satisfies
     `work_priority_already_effective(current, 1, mode)`. In simple mode any present row counts; in
     manual mode only a value of 1 counts. An unknown readback does not satisfy the guard, and the
     back-stop bounds it.
  4. §4.4: the intent is emitted with `claim_ownership=False`.

  With the flag OFF the block is unchanged, including `claim_ownership=True`.
- `loop.py`: `FIRE_BACKSTOP_PREFIX`, `note_fire_backstop`, and a `fire_backstop` set on `GameLoop`,
  created only when the flag is True. A delivered `reflexes` `set_work_priority` result on a
  `firefight:` key adds the key. Results that are not delivered (`DEFERRED`, `DEFERRED_PAUSED_UNKNOWN`,
  `CIRCUIT_OPEN`, `CAPABILITY_MISSING`, `REJECTED`) do not, the same skip set as the food back-stop.
  A `REJECTED` write still becomes `work:{pawn}:Firefighter` refused through Day-0. The set clears when
  `fire_emergency` goes false, which ends the episode. `collect_deterministic_intents(...,
  fire_backstop=)` joins it into `blocked` and passes `fire_thaw`. Both loop call sites (main tick and
  `_execute_immediate`) are wired.
- Not wired: `day0_start.py`, the qualification driver and regression scripts call
  `collect_deterministic_intents` without `fire_backstop` and keep the flag-OFF behaviour.
- No new route, DTO, allowlist entry, semantic or priority. The reflex emits only the existing
  `set_work_priority` intent, and `ActionExecutor` stays the only writer.
- Tests: `tests/unit/test_fire_thaw.py`, 57 tests covering every item in §7.1:
  - flag default and flag-OFF invariance;
  - the guard table per mode;
  - the incapable path: one `REJECTED`, then refused;
  - 1,000 observations give at most 1 emission per pair in both modes;
  - a frozen readback stays bounded;
  - back-stop feed, skip set and episode reset;
  - `claim_ownership=False`, with a P8 intent on the same pawn not deferred (it is `DEFERRED` with the
    flag OFF);
  - intent shape and consumers.

### 13.2 Live runs (`artifacts/fire_thaw/20260929_145322/`)

Both runs used:
- a disposable copy of `v21_base_manualprio` (sha `6e487aef…4941`) in the isolated `BOT_DISPOSABLE_TEST`
  profile;
- the exact 8-mod order and the pinned RIMAPI 1.10.0;
- prefs `automaticPauseMode=Never`, `pauseOnLoad=False`, `runInBackground=True`;
- `LIVE_RUN.lock` held for the whole run;
- the controller `python -m rimplayer run --no-ai` with `FIRE_THAW_ENABLED=true`, as the only writer.

After both runs the normal profile hash and the base saves were unchanged, and the disposables were
deleted. Harness: `scripts/fire_live.py`.

| Run | Wall | Ticks/s (pre / in-run / post) | Verdict |
| --- | --- | --- | --- |
| L1 no fire | 483 s (controller 367 s) | 360.0 / 394.2 / 60.0 (post-quit probe) | **PASS** |
| L2 real fire, attempt 4 | 171 s | 360.0 / 352.5 / 456.0 | **PASS** |

- **L1.** "Need meal source" (whose explanation mentions "campfire") was present throughout. The results:
  - 0 fire-classified alerts;
  - 0 `firefight:` rows;
  - 0 P5–P8 `DEFERRED` rows;
  - the derived-flag replay of the 36 live alert samples gave `fire_emergency` false in 36 of 36;
  - only allowlisted mutation routes were used, and there were 0 test routes on the controller.
  
  F1's `fire.alert` monitoring sub-criterion is **NOT_EXERCISED**, because `MonitoringRuntime` exists
  only when `council_enabled` is set. `--no-ai` therefore produced 0 readings, not 0 false readings.
- **L2 ignition** was operator test setup only. The harness made one POST to the RimPlayerBridge test
  route `/api/extensions/rimplayer-test/fire`. It never went through `ActionExecutor`, and no model saw
  it. There were 0 extinguish calls. Plant cells came from one read-only `GET /api/v1/map/plants`
  (7,179 rows) made by the harness before the controller started.
- **L2 attempt 4** lit `Plant_Bush` at (126, 114) with size 1.0 at tick ≈ 393493:
  - the controller ledger recorded `Fire!` as `FIRE_ACTIVE` at tick 393686 (F2 for the classifier);
  - the fire grew to 1.25;
  - colonist 670 ran `BeatFire`;
  - the fire count reached 0 by tick 394317 and stayed 0 (F6).

  F3, F4, F5 and F7 held, with 0 `firefight:` rows (see §13.3).
- **Earlier L2 attempts** are kept as evidence and judged under the same stricter rule. Fire going out is
  not enough: the rule also needs a controller observation and a firefighting job.

  | Attempt | Cell | Outcome | Verdict |
  | --- | --- | --- | --- |
  | 1 | bare soil | no fuel; out within one sample; no job | `PARTIAL_FIRE_OUT_UNFOUGHT` |
  | 2 | `Plant_Grass`, size 0.5 | controller saw `Fire!`; burned out in under 800 ticks; no job | `PARTIAL_FIRE_OUT_UNFOUGHT` |
  | 3 | bush, size 1.0 | `BeatFire`, fire out, but the controller loop did not observe the roughly 800-tick fire | `PARTIAL` |

### 13.3 Live facts and what stays unproven

- Fire alert on the pinned build: label **`Fire!`**, explanation `"There is a fire in the home area."`,
  `priority "Critical"`, `targets [<fire thing id>]`, `cells []`. The existing normalizer classifies it
  as `FIRE_ACTIVE`. This closes the §1.4 / §12.1 UNVERIFIED label.
- Test route `GET rimplayer-test/fires` row: `{thing_id: "Fire<id>", x, z, size}`.
- Firefighting is RimWorld's own AI (`BeatFire`), as §11 says.
- Not exercised live: the guard's write path, the back-stop and `claim_ownership=False`. On this manual
  save Day-0 sets Firefighter=1 for both colonists before any fire, so the guard correctly emitted
  nothing: 0 rows, and F4 and F5 held trivially. These paths are proven offline only. Exercising them
  live needs a save where a capable colonist's Firefighter is not 1 during a fire, which Day-0 on these
  saves prevents. **Write path since exercised live: §13.4.**
- F2's "flag true" is inferred, not logged. The controller classified the alert as `FIRE_ACTIVE`, and
  `fire_emergency` derives from that kind (§12.1). The flag itself is not logged.
- Re-lock (§9) still needs Q1: the coordinator's §13 row with `CHANGE_POLICY=LOCKED`. Default-ON needs a
  separate GO.

### 13.4 Guard write path live (pre-night checks 2026-09-29): PASS

Run `artifacts/pre_night_checks/20260929_185231/run2_fire/` (`FIRE_VERDICT.json`, `SETUP_LOWER.json`,
`IGNITE.json`, `LIVE_SAMPLES.jsonl`, controller ledger, `CLOSEOUT.json`). Disposable copy of
`v21_base_manualprio` (sha `6e487aef…4941` before and after, copy deleted), `BOT_DISPOSABLE_TEST`, exact 8-mod
order and prefs, normal profile hash unchanged, `runtime/LIVE_RUN.lock` taken and released, game stopped
cleanly. 360.0 ticks/s before (30 s window). Controller `python -m rimplayer run --no-ai` with
`fire_thaw_enabled` and `monitoring_enabled` ON, everything else OFF. An earlier attempt (`run2a_setup_readback_bug/`)
stopped before any fire because the harness read Firefighter from a fast poll without work data; no verdict.

Test setup (harness process, never visible to a model):

1. Waited until Day-0's Firefighter rows stopped growing: 25414 `SUCCESS`, 670 `ALREADY_SATISFIED`
   (`WORK_PRIORITY_INERT_SAME_VALUE`), both source `day0`, P6.
2. Lowered pawn 670's Firefighter 1 → 3 with one allowlisted `set_work_priority` through the harness's own
   `ActionExecutor` (source `test_setup`, own ledger): `SUCCESS` / `VERIFIED_EFFECT`, readback 3.
3. Held 30 s (longer than the 20 s strategic refresh): 10 / 10 `/colonists/detailed` readbacks stayed 3, so no
   controller path restored it before the fire.
4. Ignited one `Plant_Bush` cell (122,118), size 1.0, with the guarded test route
   `POST /api/extensions/rimplayer-test/fire` (not `ActionExecutor`, not a controller mutation).

Controller results:

| Check | Evidence |
| --- | --- |
| Guard write path | 3.2 s after ignition: one row, source `reflexes`, P4, body `{id: 670, work: Firefighter, priority: 1}`, `SUCCESS` / `READBACK_FRESH` / `VERIFIED_EFFECT` (key `firefight:670`; the ledger has no key column) |
| Mode-aware guard skip | pawn 25414 (Firefighter already 1, manual mode) got no reflex row |
| Once per episode | 1 reflex Firefighter row for 670 in the whole episode, no retry, no `ALREADY_SATISFIED` duplicate |
| Controller saw `Fire!` | `alerts`: `Fire!`, `FIRE_ACTIVE`, category `FIRE`, first seen 403583, cleared 404993 |
| Fought and out | both colonists `BeatFire` (tick 403475 and 404249); fire count 1 → 4 → 0 at tick 405026; 0 in the next 4 samples |
| `claim_ownership=False` | 0 `DEFERRED*` rows after the write; later P5 rows (`production` `tree_harvest` / `safe_hunt`) ran as usual |

What this does and does not prove:

- The §4.2 guard's write path and the §4.2 skip for a pawn already at 1 are now live-proven.
- The §4.3 back-stop is not isolated. The executor's readback after the write already showed 1 and the fire
  was out about 1800 ticks later, so the readback guard may have stopped a second write on its own. Only
  "no second write" is observed.
- `claim_ownership=False` is not isolated either: no P5–P8 intent targeting pawn 670 was proposed during the
  episode, so "no deferral" is shown only in the absence of competing intents. Both stay proven offline (§6).
