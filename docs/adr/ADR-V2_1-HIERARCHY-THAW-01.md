# ADR-V2_1-HIERARCHY-THAW-01 — Scoped hierarchy thaw: typed commitments + monitoring signals (Phase 2)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (operator GO for Phase 2 `V2_1-TYPED-COMMITMENTS-MONITORING-01`, 2026-09-28) — scoped thaw; authorizes only the additive changes in §4.4, behind feature flags that default OFF |
| Parent rule | ADR-V2.1-003 (typed commitments originate in Council output), ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38 ("a locked domain is modified without ADR" is a global stop), spec §39 (commitment / monitoring kill conditions) |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): Guardian Council → FiveDayDirective → Needle chain |
| Issues | RP2-008 revised (typed commitment contract), RP2-007 revised (MonitoringScheduler) |
| Evidence | Phase 0.5 `artifacts/v2_measure_first/20260927_204327/` (17/79 historical objectives measurable; no lifecycle, due tick, predicate or supersession record; silent-drop estimate 11/37); Phase 1C capability matrix `artifacts/rimapi_build_contract/20260928_161738/` + addenda `artifacts/dialog_thaw_probe/20260928_164121/`, `artifacts/outcome_fixes/20260928_203234/` |
| Baseline | `main` @ `f10b20c` |

## 1. Context

The live hierarchy is Guardian Council (one `qwen/qwen3.7-flash` call per 5 game days) →
`CouncilDirectiveProposal` (catalog `objective_plan` + prose) → `DirectiveCompiler` → `FiveDayDirective` →
`needle_brief_from_directive` → Needle (`PlannerObservation.commander_brief` / `hard_constraints`) →
semantic proposals → `ActionIntent` → `ActionExecutor`.

Nothing in that chain records *whether* a strategic objective was achieved. Phase 0.5 could measure only
17 of 79 historical objectives, and only by parsing prose after the fact. Directive refreshes silently
replace the objective list (estimated silent-drop 11/37). Critical facts reach Needle only if its
deterministic domain scorer happens to pick them.

## 2. Current owner (unchanged by this ADR)

- `src/rimplayer/council/*` owns the Council cycle, the directive and its compiler. It emits doctrine only
  (no `ActionIntent`, no RIMAPI).
- `src/rimplayer/council/needle.py` + `src/rimplayer/loop.py` adapt the directive into the Needle packet.
- `src/rimplayer/strategy/needle_context.py` renders the packet into the Needle prompt.
- `ActionExecutor` remains the only mutator.

## 3. Proposed responsibility

- **Deterministic `ObjectiveCandidate` generator** (`src/rimplayer/commitments/`): from the current
  observed `ColonyState` and the active directive's guardian domains, produce candidates that each carry a
  `completion_predicate_id` from a fixed Python registry evaluated over readbacks that are verified
  readable on the pinned RIMAPI build. No model involvement; no free-form predicates.
- **Council output** gains an optional typed `commitments: list[CommitmentProposal]`. The model may only
  select a known `objective_id` from the candidate list, a priority order, a phase, a due/review horizon
  inside the candidate's allowed bounds, and a short strategic reason. It may not invent predicates,
  routes or entity ids.
- **Materializer + commitment ledger + `CommitmentMonitor`** (`src/rimplayer/commitments/`, additive
  SQLite tables): deterministic, idempotent materialization; predicate copied immutably from the
  candidate; lifecycle `PLANNED/ACTIVE/BLOCKED/DONE/CANCELLED/SUPERSEDED/EXPIRED` with an event row for
  every transition; no silent drop.
- **Needle packet** gains the bounded list of active commitments (typed input, no prompt redesign).
- **MonitoringScheduler** (`src/rimplayer/monitoring/`): fixed obligations over data the Observer already
  fetches; stale / critical signals pushed deterministically into the Council and Needle packets.

## 4. Decision

Thaw `hierarchy` for exactly these additive behaviours.

### 4.1 Arbitration priority

Unchanged. Commitments and monitoring signals are *inputs* to Council and Needle; they do not create
intents, do not reorder `must_precede` / tiers, and do not outrank P0/P1 reflexes or the Arbiter. The
directive compiler, arbiter, analysts, scheduler, emergency path and install sources are untouched.

### 4.2 Override semantics

- A commitment never emits an `ActionIntent` and never calls RIMAPI. Commitment and monitoring code
  may not import the transport, executor or observer (enforced by a static test).
- A later directive preserves every non-terminal commitment unless the Council proposal names it in
  `supersedes_objective_id` (explicit supersession, reason required). Re-selecting the same objective is
  recorded as `REAFFIRMED`, not duplicated.
- Cancellation requires a non-empty reason.
- An invalid commitment proposal (unknown objective, domain mismatch, horizon outside bounds, duplicate)
  is rejected and recorded; it does not invalidate the directive.

### 4.3 Feature flags (rollback switch)

- `commitments_enabled` (default **False**): candidate generation, Council `commitments` field, prompt
  addendum, materializer, monitor, Needle commitment lines.
- `monitoring_enabled` (default **False**): MonitoringScheduler, its ledger rows and signal lines.
- With both flags OFF the Council request body, `parse_proposal` behaviour (a `commitments` key is still
  rejected), `CouncilPacket` JSON and the Needle context are byte-identical to `f10b20c` (asserted by
  tests).

### 4.4 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/commitments/*` (new) | candidate generator, predicate registry, models, materializer, store, monitor, metrics |
| `src/rimplayer/monitoring/*` (new) | obligations, scheduler, signals, metrics |
| `src/rimplayer/council/models.py` | `CouncilDirectiveProposal.commitments` (optional, default empty); optional `CouncilPacket` fields `commitment_candidates` / `active_commitments` / `monitoring_signals` (omitted from JSON when unset) |
| `src/rimplayer/council/client.py` | flag-gated prompt addendum, packet fields, `parse_proposal(allow_commitments=...)`; no other change to the call, retry, budget or cache policy |
| `src/rimplayer/council/manager.py` | pass-through of the optional commitment/monitoring context into `request_council_directive` only |
| `src/rimplayer/planner/state.py`, `planner/router.py` | `PlannerObservation.active_commitments` / `monitoring_signals` (default empty) and `build_observation` parameters |
| `src/rimplayer/strategy/needle_context.py` | two bounded sections rendered only when the lists are non-empty |
| `src/rimplayer/ledger.py` | additive `commitments`, `commitment_events`, `monitoring_evaluations`, `monitoring_surfacing` tables + accessors |
| `src/rimplayer/config.py` | the two flags |
| `src/rimplayer/observer.py` | read-only `last_strategic_tick` property (no new route, no new poll) |
| `src/rimplayer/loop.py` (`CHANGE_POLICY=NORMAL`) | flag-gated wiring |
| `tests/` | new Phase 2 test modules |

**Not authorized (hierarchy stays LOCKED):** analysts, arbiter, compiler / canonical order, catalog ids,
`FiveDayDirective` schema, `validate_directive_semantics`, scheduler cadence, emergency amendments,
baseline / extend-previous policy, synthesis hash / logical call id, Needle tool registry, Needle domain
scorer, Needle routing / capability router, reflexes, and any other locked domain (combat, food,
temperature, power, actions_equip, dialogs). If implementation needs an edit outside §4.4, that item
stops and is reported.

## 5. Rollback

- Set both flags OFF (the committed default). No code deletion is needed; the additive tables stay empty.
- Full rollback: revert the Phase 2 commits. The tables are additive (`CREATE TABLE IF NOT EXISTS`); older
  code ignores them.
- Trigger rollback (flag OFF) if a §39 kill condition fires: materialization needs a free-form model
  predicate, or monitoring materially increases RIMAPI load / queue instability.

## 6. Tests

Offline, required before the live run: unknown objective rejected; predicate immutable from candidate;
idempotent materialization; directive refresh preserves active commitments unless explicitly superseded
(reason required); deterministic due/review ticks; completion predicate fixtures (satisfied / not /
unknown per predicate); cancellation reason mandatory; no silent drop; monitoring cadence and staleness
with a fake clock; synthetic 100% obligation scheduling; no extra RIMAPI client / poll (static import and
route scan); single-writer invariant; flags default OFF with byte-identical Council request and Needle
context.

Gate: `ruff` on touched files, `mypy src/rimplayer`, full `pytest -q` with no new failure against
1 failed (pre-existing `test_faults_offline_suite_passes`) / 1525 passed / 2 skipped.

## 7. Live re-evidence

One hands-off production micro-run (~30 min wall) on a disposable copy of `v21_base_manualprio`, same CLI
as Gate B, both flags ON, Council on (spend cap $2). PASS requires: typed proposals emitted, commitments
materialized, monitor transitions with evidence, 0 silent drops, obligations fired on schedule, RIMAPI
request-rate proxy not more than 10% above the Gate B mean, no engineering stall, no new no-effect loop,
global stops clean.

## 8. Re-lock condition

`hierarchy` returns to fully `LOCKED` when any of:

1. the Phase 2 commits are merged, offline tests pass and the §7 live run PASSes → re-lock with the new
   evidence recorded (flags stay default OFF until a separate GO enables them in production);
2. a §7 criterion or a §39 kill condition fails → flags OFF, re-lock, record the failure;
3. the operator withdraws the Phase 2 GO → re-lock with no further change;
4. the RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before re-evidence;
5. the work needs an edit outside §4.4 → stop; a new ADR or amendment is required.
