# ADR-V2_1-STEWARD-RESEARCH-01 — Steward ownership of research target / queue

| Field | Value |
| --- | --- |
| Status | **DEFERRED** — missing `OWNER unambiguous` and `PRECONDITIONS deterministic` (no deterministic target source without a live research commitment). Queue semantics: not available in the pinned build |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 ("research target/queue semantics available in the actual build"), ADR-V2.1-006, spec §15 "Research target", §16, §33, §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.1 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | **Hard.** The only non-strategic role a Steward can take here is "keep the committed project selected", which needs `owning_commitment_id` → a materialized research commitment. Phase 2 is PARTIAL: live flags-ON run produced 0 typed proposals and 0 commitments (`artifacts/v2_phase2/20260928_215715/CLOSEOUT.json`) |

## 1. Context

- **Needle** chooses research: `capability_router._research` emits `set_research` for a project in
  `research_project_allowlist(state)`, source `planner:needle`, `P8_STRATEGIC`, key
  `strategy:research:{project}` (`src/rimplayer/planner/capability_router.py:108-127`).
- **Day-0** sets `RecurveBow` when food is stable and research progress is empty, only while the Day-0
  plan runs (`src/rimplayer/playbooks/crashlanded.py:235-246`, `P6_DAY0`).
- Gate B: 749 `set_research` intents, all Needle, all `RecurveBow`; 216 delivered, 60 first-per-run
  effective, 156 identical inert repeats (`SS/PRODUCTION_RELIANCE.json`). Series-4: 4 LLM-originated
  (`MF/STEWARD_OPPORTUNITY_REPORT.json`). The verifier has no state precheck for `set_research`
  (`src/rimplayer/verification.py:138-192`), so repeats are stopped only by idempotency (TTL 60,000
  ticks, `src/rimplayer/arbiter.py:21`).

## 2. Capability

| Capability | Status | Evidence |
| --- | --- | --- |
| Set current target `POST /api/v1/research/target` | **VERIFIED_LIVE** | DP restore probe (`ColoredLights`), OF Needle `RecurveBow` `VERIFIED_EFFECT` both micro-runs |
| Current project readback `GET /api/v1/research/progress` name (`none` when idle) | **VERIFIED_LIVE** | 1C; `research.any_target_active` predicate implemented (P2 `PREDICATE_REGISTRY.json`) |
| Project completion readback | **not proven** | `research.project_completed` blocked: progress stayed 0.0 across the OF micro-run (P2) |
| Research queue | **MISSING** | no queue route among 191 pinned routes; only target + stop (1C) |

## 3. Decision

Not admitted to 3B. Admission check:

| Condition | Result |
| --- | --- |
| CAPABILITY = VERIFIED_LIVE | Target yes; queue no (queue permanently out of scope on this build) |
| CHANGE_POLICY explicitly allowed | Yes for an additive Steward emitter (research is not §13 locked). Any change to Needle's research emission needs a `hierarchy` thaw |
| READBACK available | Yes (project name). Completion not provable |
| PRECONDITIONS deterministic | **No.** "Idle" (`name == none`) is readable, but *which* project to set has no deterministic source except a commitment. A Steward-chosen project is a strategic choice |
| OWNER unambiguous | **No.** Needle owns project selection today; a Steward pick is a second chooser for the same target, and the arbiter has no ownership for pawn-less targets (table M5) |

## 4. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Needle (`P8`) for selection; Day-0 (`P6`) for the first project while Day-0 runs |
| Is the domain locked? | Research itself: no. Needle's emitter: `hierarchy` LOCKED |
| Can the Steward act? | Not now. When re-opened: only "if `research/progress` reads `none`, set the project named by the active research commitment" — never choose, never override a selected project |
| Who vetoes? | Needle (`P8`, stronger than Steward `P9`), Day-0 while active, lifecycle holds |
| How is override leased? | Steward-local target lease: if the current project changes to something the Steward did not write, the Steward stays idle until the commitment changes (no re-assert) |
| What readback proves effect? | Fresh `research/progress` name equal to the committed project (`verification.py:255`, `mutation_outcome.py:83`) |
| What causes rollback? | Steward writes while a project is active; Steward target differs from the commitment; any Needle/Steward alternation on the project (§39 "fights Needle / oscillates"); `NO_EFFECT` above bound |

## 5. Re-open conditions (all required → re-evaluate for APPROVED_FOR_3B)

1. Phase 2 follow-up (Council commitment output: 0 typed proposals, 1/3 truncated at 4,096 output
   tokens) is fixed under its own GO, and a live run materializes at least one commitment whose
   candidate names a research project from `research_project_allowlist`.
2. A research-target field exists on the typed commitment / candidate contract (no free-form model
   predicate; §39 commitment kill condition).
3. Idle detection only (`name == none`); completion readback remains unproven, so the Steward never
   infers "done" from progress.
4. No hierarchy change: the Steward yields to Needle at `P9`. If the operator instead wants the Steward
   to absorb Needle's research re-assertion (the 156 inert repeats), that needs a `hierarchy` thaw scoped
   to `capability_router._research` suppression while a research commitment is active.

## 6. Note (not a Steward decision)

The one clearly LLM-originated repetitive research load (Needle re-asserting the same project) can be
removed without a Steward: a same-project `ALREADY_SATISFIED` precheck for `set_research` against the
fresh `research/progress` readback in `verification.py` (NORMAL change control). INFERENCE_TO_TEST:
whether repeats still reach RimWorld after SS-FIX-02; measure from the OF / P2 micro-run ledgers before
proposing it.
