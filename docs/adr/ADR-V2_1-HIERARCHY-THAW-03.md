# ADR-V2_1-HIERARCHY-THAW-03 — Scoped hierarchy thaw: commitments drive Needle action

| Field | Value |
| --- | --- |
| Status | CLOSED — re-locked 2026-09-29 under §8 condition 2 (live §7 C3 and C5 failed; `artifacts/v2_commitments_act/20260929_105845/CLOSEOUT.json`). Was ACCEPTED (operator GO "commitments act", 2026-09-29) as a scoped thaw authorizing only the changes in §4.4, all behind the flag `commitment_actions_enabled` that defaults OFF |
| Parent rule | ADR-V2_1-HIERARCHY-THAW-02 (Phase 2 fix, re-locked after PARTIAL), ADR-V2.1-003 (typed commitments originate in Council output), ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38 (locked domain modified without ADR is a global stop), spec §39 (commitment kill conditions) |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): Guardian Council → FiveDayDirective → Needle chain |
| Issues | V2_1-COMMITMENTS-ACT-01 (CA-ACTIONABILITY, CA-NEEDLE-TARGETS, CA-LINKAGE, CA-STALE-SEMANTICS) |
| Evidence | Phase 2 fix closeout `artifacts/v2_phase2_fix/20260928_231206/` (CLOSEOUT.json `result=PARTIAL`): 9 typed commitments materialized, 0 DONE (8 EXPIRED, 1 ACTIVE); no Needle intent referenced a commitment; `logistics.no_forbidden_food` and `food.days_at_least:*` were committed although no Needle-reachable intent can move them; critical-signal stale rate 0.436 |
| Baseline | `main` @ `8bade32` |

## 1. Context

THAW-02 made the Council select typed commitments reliably, but commitments were only *observed*:
nothing downstream consumed them. Needle kept planning from the directive goal text (mostly
`prioritize_survival_tech`), so the knowing→doing gap stayed open. Two further defects:

- Candidates were offered even when no Needle-reachable, live-verified intent can change the
  predicate (forbidden food, food days, meals, medicine, downed). Those commitments could only expire.
- Between full fast polls the MonitoringScheduler records STALE on a per-evaluation basis, which makes
  the critical stale rate reflect evaluation count during inline Needle waits rather than data age.

## 2. Current owner (unchanged by this ADR)

- `src/rimplayer/council/*` owns the Council cycle and directive. Doctrine only; untouched here.
- `src/rimplayer/commitments/*` owns candidates, ledger and monitor; `src/rimplayer/monitoring/*`
  owns the MonitoringScheduler. Neither emits `ActionIntent` nor calls RIMAPI.
- Needle 3 proposes semantic tools; `planner/capability_router.py` maps them to `ActionIntent`
  (P8_STRATEGIC); `IntentArbiter` + `ActionExecutor` remain the only path to RIMAPI.

## 3. Proposed responsibility

1. **Actionability** (commitments): every `ObjectiveCandidate` declares its action path(s): the
   existing, routed Needle tools (with bound arguments) whose intent kind has `VERIFIED_EFFECT`
   evidence on this RIMAPI build and inferred work-priority mode. A candidate without a verified path
   is not offered to the Council (exclusion `NO_VERIFIED_ACTION_PATH`). An open commitment whose path
   is not currently verified moves to `BLOCKED` with reason `NO_VERIFIED_ACTION_PATH: …` (never a
   silent EXPIRED). A commitment whose linked intents keep failing (≥3 `NO_EFFECT`/`GAME_REJECTED`
   outcomes, 0 `VERIFIED_EFFECT`) moves to `BLOCKED` with `ACTION_PATH_INEFFECTIVE: …`.
2. **Needle consumes commitments as targets**: open, actionable commitments (≤3, Council priority
   order) are rendered as a mandatory `TARGET` block in the Needle packet with the allowed tool and
   bound argument; the target tools are guaranteed a slot in the retrieved candidate list. Needle
   output may carry an `owning_commitment_id` (or short ref `c1`–`c3`) in the tool arguments; the
   reference is validated locally (unknown → `COMMITMENT_UNKNOWN`, not PLANNED/ACTIVE →
   `COMMITMENT_NOT_ACTIVE`, tool/argument outside the commitment's allowed paths →
   `INTENT_OUT_OF_PATH`) and a rejected proposal is dropped before routing with the reason recorded.
   An unreferenced proposal that matches exactly the allowed path of an open actionable commitment is
   attributed to the highest-priority match (`PATH_MATCH`). The native Needle tool schemas are not
   changed (no new tool parameter), so `PATH_MATCH` is expected to be the common case.
   If an actionable commitment is targeted for 3 Needle cycles without a valid linked intent, a
   `NEEDLE_NO_ACTION` commitment event is recorded (once per 3 cycles; no deterministic fallback).
3. **Linkage and metrics**: an additive ledger table records, per Needle proposal, the owning
   commitment, link method, verdict/reason, and each routed `intent_id`; after execution the arbiter /
   executor result and `outcome_class` are copied onto the link row. Metrics:
   `actions_per_commitment`, `verified_effects_per_commitment`, `CER@6h`, `CER@1d`,
   `blocked_with_reason_rate`.
4. **Stale semantics** (monitoring, `monitoring_enabled`): an evaluation between full polls carries
   forward the last observed value with its explicit data age; it is STALE only when that age exceeds
   the obligation's `max_staleness_ticks`. The critical stale rate is computed per scheduled slot on
   the slot's final status. Thresholds are not changed. Still 0 monitoring RIMAPI requests.

## 4. Decision

Thaw `hierarchy` for exactly items 1–3 above (Needle packet, retrieval slot, proposal validation,
commitment BLOCKED transitions). Item 4 is a `monitoring/*` change recorded here because it serves
the same re-evidence (`MonitoringScheduler` row, PROJECT_STATE §13).

### 4.1 Arbitration priority

Unchanged. Linked intents keep `source=planner:needle` and `P8_STRATEGIC`; the arbiter, its
ownership TTL, idempotency window and breaker, all reflexes (P1–P6) and the executor are untouched.
The link is a side record keyed by `intent_id`; `ActionIntent` is not modified.

### 4.2 Override semantics

Reflexes and higher arbiter priorities always win; a deferred or rejected linked intent is recorded
as such on its link row and never retried by commitment code. Commitments never create intents; only
Needle proposes, and only through existing routed tools.

### 4.3 Feature flags (rollback switch)

- `commitment_actions_enabled` (default **False**): items 1–3. Requires `commitments_enabled`.
- `monitoring_enabled` (default **False**): item 4.
- With `commitment_actions_enabled` OFF, the Council packet, candidate set, commitment monitor
  transitions, Needle context, retrieval and `proposals_to_intents` output stay identical to
  `8bade32` (asserted by tests). Candidates always carry `action_paths`, but the field is not part of
  the Council packet row.

### 4.4 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/commitments/actionability.py` (new) | objective → action-path mapping, capability evidence table, path matching |
| `src/rimplayer/commitments/linkage.py` (new) | Needle proposal validation/attribution, NEEDLE_NO_ACTION tracking, outcome bookkeeping |
| `src/rimplayer/commitments/{models,candidates,monitor,runtime,metrics,store}.py` | `action_paths` field, `NO_VERIFIED_ACTION_PATH` exclusion, `NEEDLE_NO_ACTION` event kind, actionability-aware BLOCKED/UNBLOCKED (flag ON only), target lines, new metrics |
| `src/rimplayer/monitoring/{scheduler,metrics}.py` | carry-forward value + data age, per-slot stale rate |
| `src/rimplayer/planner/state.py` | Needle-only excluded observation fields for targets / target tools |
| `src/rimplayer/planner/router.py` | guarantee target tools a retrieval slot (only when targets are present) |
| `src/rimplayer/strategy/needle_context.py` | mandatory bounded `TARGET` section (only when targets are present) |
| `src/rimplayer/ledger.py` (`NORMAL`) | additive `commitment_intent_links` table and accessors |
| `src/rimplayer/config.py` | `commitment_actions_enabled: bool = False` |
| `src/rimplayer/loop.py` (`NORMAL`) | flag-gated wiring: targets into the observation, per-proposal validation/routing, link rows, outcome notes |
| `tests/` | tests for the above |

**Not authorized (hierarchy stays LOCKED):** arbiter priorities / ownership / idempotency, reflexes,
combat, medical, food, temperature, power, actions_equip, dialogs code, `capability_router.py`
routing, `semantic_registry.py` / Needle catalogue / native tool schemas, Council prompt, schema,
compiler, cadence and call policy, executor, authorization / allowlist, a Steward module, Phase 3B/4.
An edit outside §4.4 stops the item and is reported.

### 4.5 Actionability mapping (build `daa5163c…7304`, `v21_base_manualprio`)

| Objective (predicate) | Action path (Needle tool → intent) | Evidence | Actionable |
| --- | --- | --- | --- |
| `workforce.work_type_covered:W` | `rebalance_work{emphasis=W}` / `assign_backup_role{role=W}` → `set_work_priority(W, 2)`; plus fixed-work tools whose routed work is W (`protect_critical_specialist`/`reduce_food_consumption_pressure` → Cooking; `increase_hauling`/`increase_food_stockpile`/`protect_food_supply` → Hauling) | `set_work_priority` VERIFIED_EFFECT (ranked, manual mode, OF addendum); the 0→n enable sub-case (`work_type_toggle`) is ROUTE_PRESENT_UNVERIFIED | only when mode = MANUAL_OBSERVED; a linked `VERIFIED_EFFECT` in the run is the first live toggle evidence, repeated failure → `ACTION_PATH_INEFFECTIVE` |
| `research.any_target_active` | `change_research_priority{project ∈ allowlist}` / `prioritize_survival_tech` → `set_research` | VERIFIED_LIVE (both modes) | when the research allowlist is non-empty |
| `logistics.no_forbidden_food` | none: no Needle tool routes `set_forbidden` (unforbid is owned by food/day-0/equip, locked) | — | no (`NO_VERIFIED_ACTION_PATH`) |
| `food.days_at_least:*` | indirect only (crop/hunt labour, `growing_zone_create`, `safe_hunt` SUBMITTED_UNVERIFIED) | — | no |
| `food.meals_at_least:*` | `bill_add` GAME_REJECTED / unrouted | — | no |
| `medical.medicine_at_least:*` | none | — | no |
| `population.none_downed` | tend / bed-rest are medical-reflex writes, not Needle | — | no |

## 5. Rollback

- Flag OFF (the committed default); no deletion needed.
- Full rollback: revert the commitments-act commits.
- Trigger rollback (flag OFF) if a kill condition fires: a free-form predicate would be needed; Needle
  fights reflexes or oscillates on a work type; no-effect loops rise; a survival-critical error;
  RIMAPI load rises beyond §7.

## 6. Tests

Offline, before any live run: actionability mapping per predicate and mode; candidates without a path
excluded with `NO_VERIFIED_ACTION_PATH`; open non-actionable commitment → BLOCKED with reason and no
silent drop; `ACTION_PATH_INEFFECTIVE` after repeated failures; Needle output validation (unknown id,
inactive id, out-of-path tool/argument rejected with reason; path match attributed); `NEEDLE_NO_ACTION`
bounded; link rows + metrics; stale carry-forward semantics under a fake clock; flag-OFF packet /
context / routing unchanged; static single-writer and 0-monitoring-request tests still pass.

Gate per item: `ruff` on touched files, `mypy` on touched modules, full `pytest -q` with no new
failure against 1 failed (pre-existing `test_faults_offline_suite_passes`) / 1642 passed / 2 skipped.

## 7. Live re-evidence

One hands-off ~30-min production micro-run on a fresh disposable copy of `v21_base_manualprio`, same
CLI and settings as the Phase 2 fix run, `commitments_enabled`, `monitoring_enabled` and
`commitment_actions_enabled` ON in the controller environment only. Criteria predeclared in the
artifact directory before the run, including the re-declared route criterion: monitoring/commitment
code makes 0 RIMAPI requests (static + runtime attribution) and total RIMAPI rate ≤ +10% vs the
flags-OFF same-save control; mutation routes are judged only by allowlist membership and
ActionExecutor attribution.

## 8. Re-lock condition

`hierarchy` returns to fully `LOCKED` when any of:

1. the commits land, offline tests pass and the §7 run PASSes → re-lock with the evidence recorded
   (flag stays default OFF; default-ON needs a separate GO);
2. a §7 criterion or a kill condition fails → flag OFF, re-lock, record the failure;
3. the operator withdraws the GO → re-lock with no further change;
4. the RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`);
5. the work needs an edit outside §4.4 → stop; a new ADR or amendment is required.
