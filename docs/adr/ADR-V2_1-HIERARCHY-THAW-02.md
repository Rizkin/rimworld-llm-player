# ADR-V2_1-HIERARCHY-THAW-02 — Scoped hierarchy thaw: Council commitment selection + monitoring cadence (Phase 2 fix)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (operator GO for the Phase 2 fix `V2_1-PHASE2-FIX-01`, 2026-09-28) — scoped thaw; authorizes only the changes in §4.4, all behind the existing Phase 2 flags that default OFF |
| Parent rule | ADR-V2_1-HIERARCHY-THAW-01 (Phase 2 thaw, re-locked after PARTIAL), ADR-V2.1-003 (typed commitments originate in Council output), ADR-V2.1-006 (locked domains require an explicit ownership ADR), spec §38 (locked domain modified without ADR is a global stop), spec §39 (commitment kill: free-form predicates; monitoring kill: RIMAPI load) |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): Guardian Council → FiveDayDirective → Needle chain |
| Issues | V2_1-PHASE2-FIX-01 (P2-FIX-COUNCIL-SELECTION, P2-FIX-COUNCIL-BUDGET, P2-FIX-MONITORING-CADENCE) |
| Evidence | Phase 2 closeout `artifacts/v2_phase2/20260928_215715/` (CLOSEOUT.json `result=PARTIAL`, LIVE_VALIDATION.json): 3/3 Council requests carried commitment candidates; 2 replies parsed with an empty `commitments` list (one omitted the key), 1 reply stopped at the 4096 output-token cap (`finish_reason=length`, broken JSON); 2500-tick monitoring obligations covered 63% of slots because the hook runs once per planning iteration |
| Baseline | `main` @ `6fca0f5` |

## 1. Context

THAW-01 added typed `CommitmentProposal` output to the Council and a MonitoringScheduler, both behind
`commitments_enabled` / `monitoring_enabled` (default OFF). The live micro-run failed §7 of THAW-01:

- The Council never produced a typed commitment. The addendum calls the field *optional* and says
  "Use [] when no candidate deserves a commitment", while the base prompt says "exactly these fields"
  (which do not include `commitments`). The captured reasoning shows the model choosing `[]` because the
  field was optional, and reading a CRITICAL monitoring signal as a reason *not* to commit.
- One Council reply was truncated. `qwen/qwen3.7-flash` reasons by default; reasoning tokens count
  against `max_completion_tokens`. The truncated call spent the budget re-drafting and re-checking the
  JSON inside its reasoning (`finish_reason=length`, 41 visible characters).
- The monitoring hook sits after `poll_strategic` in the planning section, reached about every 2200
  ticks with long gaps during inline Needle calls, so 2500-tick obligations missed slots.

## 2. Current owner (unchanged by this ADR)

- `src/rimplayer/council/*` owns the Council cycle, directive, compiler and call policy. Doctrine only.
- `src/rimplayer/commitments/*` and `src/rimplayer/monitoring/*` (THAW-01) own candidates, the
  commitment ledger/monitor and the MonitoringScheduler. They never emit `ActionIntent` or call RIMAPI.
- `src/rimplayer/observer.py` owns every RIMAPI read. `ActionExecutor` remains the only mutator.

## 3. Proposed responsibility

1. **Council prompt addendum** (flag ON only): state that `commitments` is required whenever
   `commitment_candidates` is non-empty (1 to 3 selections), that a commitment is a tracked outcome and
   not new work, that monitoring signals raise urgency and never justify skipping, and that reasoning
   stays short (no JSON drafts inside the reasoning).
2. **Council output schema constraint** (flag ON only): when ≥1 eligible candidate exists and the reply
   carries no valid commitment, a `COMMITMENTS_REQUIRED` rejection is recorded (the directive itself
   still installs, per THAW-01 §4.2). Commitments whose `objective_id` is not in the packet candidates,
   whose domain differs from the candidate, or whose due horizon is outside the candidate bounds are
   rejected at parse time with a recorded reason (the materializer keeps its own checks).
3. **Council output token budget / packet size** (flag ON only): compact the Phase 2 packet sections
   (candidate rows without redundant fields, bounded counts and string lengths, frozen byte budget) and
   bound reasoning with the provider-supported `reasoning.max_tokens` (live model discovery:
   `supports_max_tokens=true`); raise `max_completion_tokens` only if the replay shows it is needed.
4. **Bounded parse handling** (flag ON only): a reply with `finish_reason=length` is classified
   `MODEL_OUTPUT_TRUNCATED` with a recorded reason and the manager's existing fallback (extend previous /
   baseline) installs. No retry and no repair call: the Council keeps exactly one paid call per cycle.
5. **Monitoring cadence** (outside `hierarchy`, flag `monitoring_enabled`): run the MonitoringScheduler
   (and the commitment monitor) from the Observer's fast-poll path instead of the planning section, and
   let the scheduler also advance on the tick carried by the SSE `heartbeat` event the Observer already
   receives (live-verified Phase 1C: `{"timestamp", "tick"}` every ~3 s). No new route, no new poll,
   no new RIMAPI request; fast-source staleness is measured from the last fast-poll tick.

## 4. Decision

Thaw `hierarchy` for exactly items 1–4 above; item 5 is a NORMAL-policy loop/observer change recorded
here because it serves the same re-evidence.

### 4.1 Arbitration priority

Unchanged. Commitments and monitoring signals stay inputs; the compiler, arbiter, analysts, scheduler
cadence of the Council, emergency path and install sources are untouched.

### 4.2 Override semantics

Unchanged from THAW-01 §4.2. A missing or invalid commitment selection never invalidates the directive;
it is recorded as a rejection. A truncated reply never triggers a second paid call.

### 4.3 Feature flags (rollback switch)

- `commitments_enabled` (default **False**): items 1–4.
- `monitoring_enabled` (default **False**): item 5.
- With both flags OFF the Council request body, `parse_proposal` behaviour, `CouncilPacket` JSON, the
  Needle context and the loop's observable behaviour stay byte-identical to `6fca0f5` (asserted by the
  existing THAW-01 tests).

### 4.4 Permitted change set

| File | Allowed edit |
| --- | --- |
| `src/rimplayer/council/client.py` | flag-ON addendum text, flag-ON `reasoning.max_tokens` / `max_completion_tokens`, `finish_reason` capture, flag-ON truncation classification, candidate-aware `parse_proposal` checks; flag-OFF path unchanged |
| `src/rimplayer/council/models.py` | constants and the rejection record for the selection constraint |
| `src/rimplayer/commitments/*` | compact packet rows, packet caps / byte budget, sent-candidate set |
| `src/rimplayer/monitoring/*` | scheduler evaluation tick separate from the last fast-poll tick; fast-poll / heartbeat entry points; bounded signal text in the Council packet |
| `src/rimplayer/observer.py` | read-only post-fast-poll callback and SSE `heartbeat` tick callback (parse only; no route, no poll, no write) |
| `src/rimplayer/loop.py` (`CHANGE_POLICY=NORMAL`) | flag-gated wiring of the monitors to the observer callbacks |
| `tests/` | Phase 2 fix tests |

**Not authorized (hierarchy stays LOCKED):** analysts, arbiter, compiler / canonical order, catalog ids,
`FiveDayDirective` schema, `validate_directive_semantics`, Council cadence, emergency amendments,
baseline / extend-previous policy, retry policy (still one paid call), synthesis hash / logical call id,
Needle tool registry, domain scorer, routing, reflexes, any other locked domain (combat, food,
temperature, power, actions_equip, dialogs), Steward work, Phase 3B/4. An edit outside §4.4 stops the
item and is reported.

## 5. Rollback

- Flags OFF (the committed default); no deletion needed.
- Full rollback: revert the Phase 2 fix commits.
- Trigger rollback (flag OFF) if a §39 kill condition fires: a free-form model predicate would be needed,
  or monitoring materially increases RIMAPI load / causes queue instability.

## 6. Tests

Offline, before any live run: selection schema rejects an empty list when candidates exist, accepts a
non-empty list with known ids, rejects unknown ids / domain mismatch / out-of-bound horizons;
`finish_reason=length` → `MODEL_OUTPUT_TRUNCATED` with a recorded reason and no second call; Phase 2
packet sections under a frozen byte budget; flag-OFF request and parse unchanged; fake-clock monitoring
coverage ≥95% of scheduled slots (including 2500-tick obligations) while strategic iterations are slow;
static proof of 0 monitoring RIMAPI requests still passes.

Gate: `ruff` on touched files, `mypy` on touched modules, full `pytest -q` with no new failure against
1 failed (pre-existing `test_faults_offline_suite_passes`) / 1607 passed / 2 skipped.

Offline provider replay (authorized): the captured Phase 2 Council requests rebuilt with the new
prompt/schema against the same model, ≤10 calls, hard cap $1.

## 7. Live re-evidence

One hands-off ~30-min production micro-run on a fresh disposable copy of `v21_base_manualprio`, same CLI
and settings as the Phase 2 live run, Phase 2 flags ON in the controller environment only. Criteria are
predeclared in the artifact directory before the run: ≥1 valid typed commitment in every Council call
with eligible candidates; 0 truncated / broken Council replies; commitments materialize and at least one
monitor transition with evidence (DONE / BLOCKED / EXPIRED) if the run length allows, otherwise
NOT_REACHED recorded honestly; 0 silent drops; monitoring coverage ≥0.95; RIMAPI rate ≤ +10% vs the
flags-OFF same-save run from Phase 2; 0 engineering stalls; 0 new no-effect loops; provider cost ≤ $2.

## 8. Re-lock condition

`hierarchy` returns to fully `LOCKED` when any of:

1. the fix commits land, offline tests pass and the §7 live run PASSes → re-lock with the new evidence
   recorded (flags stay default OFF; enabling them in production needs a separate GO);
2. a §7 criterion or a §39 kill condition fails → flags OFF, re-lock, record the failure;
3. the operator withdraws the GO → re-lock with no further change;
4. the RIMAPI build identity changes from the pinned 1.10.0 DLL (sha `daa5163c…7304`) before re-evidence;
5. the work needs an edit outside §4.4 → stop; a new ADR or amendment is required.
