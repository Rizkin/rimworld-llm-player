# Phase 3A summary — Steward change-policy / control-ownership ADRs

| Field | Value |
| --- | --- |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (spec §15, §33) |
| Result | **PASS (docs)** — every candidate chore has an ownership row and an ADR with an explicit status; no ambiguous ownership left undecided; no locked domain changed |
| Baseline | `main` @ `cd96173`; docs only (no src / tests / config, no RimWorld, no API calls) |
| Documents | `STEWARD_OWNERSHIP_TABLE.md`; `ADR-V2_1-STEWARD-{RESEARCH,UNFORBID,WORKTOGGLE,WORKRANK,BILLS,DRAFT}-01.md` |
| Phase 2 | **PARTIAL** (offline PASS, live FAIL, 0 commitments, flags OFF, hierarchy re-locked). Operator chose to proceed with 3A anyway |

## 1. Decisions

| Chore | Status | Reason (first failing admission condition) |
| --- | --- | --- |
| Unforbid / allow-item hygiene | **APPROVED_FOR_3B** (narrow) | All five conditions hold for post-Day-0, non-food, non-weapon, live-verified categories near the colony; nobody owns that gap today |
| Research target / queue | **DEFERRED** | Owner: Needle chooses the project; the Steward has no deterministic target source without a live research commitment (Phase 2). Queue route MISSING |
| Work type on/off | **DEFERRED_NEEDS_THAW** | Toggle never exercised live; six writers incl. food / temperature / fire / hierarchy |
| Ranked work priorities | **DEFERRED_NEEDS_THAW** | Verified on the manual save only; five writers; locked domains; spec §16 excludes ranked-priority imitation |
| Bills / stock targets | **DEFERRED** | Routes `GAME_REJECTED` (LP-03); readback never exercised; no workbench; meal bills need a food thaw |
| Draft | **REJECTED** | Combat / reflex / medical own it; readback MISSING; not a routine chore |

Admitted to Phase 3B: **`STEWARD-UNFORBID` only.**

## 2. Arbiter authority order (VERIFIED in code)

Implemented: **Lifecycle safety (P0, executor pre-arbiter gates, dialog hold) > P1 lethal reflex >
P2 combat > P3 medical > P4 fire/starve/temp reflexes > P5 production infra > P6 Day-0 > P8 Needle**;
P9 unused. Ownership is pawn-scoped with a 2,500-tick TTL; breaker per kind shared across sources.

Mismatches with the spec's proposed order (details `STEWARD_OWNERSHIP_TABLE.md` §3.2):
M1 lifecycle outranks reflexes (spec has the reverse); M2 no operator override tier (`LeaseOwner.OPERATOR`
exists for pauses only and is never acquired); M3 no active-commitment tier; M4 six intermediate tiers;
M5 no target-scoped lease — the manual-touch principle is not implemented; M6 shared per-kind breaker
lets one source open the circuit for all; M7 no cross-source dedupe by target.
Adopted for Steward: rank **P9**, yields to every existing emitter, Steward-local target leases,
source-scoped breaker (3B requirement).

## 3. STEWARD_PRIORITY re-assessment

Phase 0.5 set `STEWARD_PRIORITY=LOW`. Re-assessed with the silent-success, capability and outcome-fix
evidence:

| Claim | Tag | Evidence |
| --- | --- | --- |
| LLM-originated repetitive chores are small: 1.62% of Series-4 actions (235 / 14,499), 2.15 / game-day; 4.69 / game-day in LLM-active runs; 1.86% of routine-chore volume | VERIFIED | `MF/MEASURE_FIRST_CLOSEOUT.json`, `MF/STEWARD_OPPORTUNITY_REPORT.json` |
| The repetitive volume was deterministic: Gate B `set_work_priority` = 55.05% of intents, 94.3% from reflexes, 4.7% Day-0, 0.85% Needle; Phase 0.5 corroboration 73% of attributed actions | VERIFIED | `SS/PRODUCTION_RELIANCE.json` |
| Needle's own repetition in Gate B is at least 890 / 30,149 intents (2.95%): 749 `set_research` (156 inert delivered repeats) + 141 `set_work_priority` | VERIFIED (lower bound; other Needle semantics not counted) | `SS/PRODUCTION_RELIANCE.json` |
| Most of the deterministic repetition is already removed without a Steward: work-priority writes sent 33.6 / run → 2 (simple) / 9 (manual); food reflex rows 127.9 → 3 / run; 0 `NO_EFFECT` delivered | VERIFIED (one 900 s micro-run per mode) | `OF/CLOSEOUT.json`, `OF/micro/MICRO_METRICS.json` |
| Residual deterministic repetition: Firefighter reflex 214 / 218 rows per run, all skipped locally (1 sent / run) | VERIFIED | `OF/CLOSEOUT.json` |
| A Steward does **not** materially reduce LLM micromanagement: there is little to move, and the largest LLM repetition (research re-assert) is better fixed by a verifier precheck than by a new layer | VERIFIED for volume; INFERENCE_TO_TEST whether research repeats still reach RimWorld after SS-FIX-02 | `ADR-V2_1-STEWARD-RESEARCH-01` §6 |
| The real remaining win is ownership cleanup of existing emitters (fire back-stop, a target-scoped lease and source-scoped breaker in the arbiter, one owner per `(pawn, work)` in manual mode), not a new Steward layer | INFERENCE_TO_TEST — contested-target frequency in manual mode is unmeasured (measure: `(pawn, work)` targets written by >1 source within 2,500 ticks in the OF / P2 manual-save ledgers) | table §3.2 |
| Post-Day-0 forbidden items accumulate enough to matter | INFERENCE_TO_TEST — only 4 in-run spawned targets seen in Gate B 15-min runs; no multi-day measurement | `SS/PRODUCTION_RELIANCE.json` |

**Verdict: `STEWARD_PRIORITY` stays LOW.** The one admitted chore is safe but low-value. Consolidating
reflex / playbook chores is the bigger lever, but every high-volume target sits in a locked domain
(food, temperature, fire, hierarchy), so it is thaw / ADR work, not Steward v1.

## 4. Phase 2 dependency

- The spec's `StewardDecision.owning_commitment_id` assumes live commitments. Phase 2 live produced
  **0 typed proposals, 0 commitments** (1/3 Council outputs truncated at 4,096 output tokens).
- **Not a hard prerequisite for 3B as admitted.** `STEWARD-UNFORBID` is routine hygiene with
  `owning_commitment_id=None`. The 3B `StewardDecision` schema must allow `None` for routine rules; if the
  operator requires every Steward decision to be commitment-owned, the unforbid ADR reverts to DEFERRED.
- **Hard prerequisite for** research-target ownership and for any "materialize an active commitment"
  Steward behaviour (spec §15 "Research target" example).

## 5. Next

`NEXT_ENGINEERING_PHASE = Phase 3B for STEWARD-UNFORBID only, pending operator GO.` Operator
alternatives, each under its own GO: Phase 2 follow-up (Council commitment output / output budget,
monitoring cadence) — unlocks re-evaluation of `STEWARD-RESEARCH`; fire-domain ADR (§13 row +
Firefighter back-stop); skip Steward v1 and go to Phase 4. Given `STEWARD_PRIORITY=LOW`, the cheap
read-only measurements in §3 (INFERENCE_TO_TEST rows) are recommended before any 3B code.

## 6. Closeout (spec §40 shape, recorded here; no artifact directory for a docs-only phase)

```json
{
  "schema": "RIMPLAYER_V2_1_PHASE_CLOSEOUT_V1",
  "phase": "V2_1-STEWARD-OWNERSHIP-ADR-01",
  "issue_ids": ["V2_1-STEWARD-OWNERSHIP-ADR-01"],
  "baseline_sha": "cd96173",
  "result": "PASS",
  "files_changed": [
    "docs/adr/STEWARD_OWNERSHIP_TABLE.md",
    "docs/adr/ADR-V2_1-STEWARD-RESEARCH-01.md",
    "docs/adr/ADR-V2_1-STEWARD-UNFORBID-01.md",
    "docs/adr/ADR-V2_1-STEWARD-WORKTOGGLE-01.md",
    "docs/adr/ADR-V2_1-STEWARD-WORKRANK-01.md",
    "docs/adr/ADR-V2_1-STEWARD-BILLS-01.md",
    "docs/adr/ADR-V2_1-STEWARD-DRAFT-01.md",
    "docs/adr/PHASE_3A_SUMMARY.md",
    "PROJECT_STATE.md"
  ],
  "tests": {"check_project_state": "PASS", "code_tests": "not run (docs only, no code change)"},
  "live_runs": {},
  "profile_breach": false,
  "action_executor_bypass": 0,
  "admitted_to_3b": ["STEWARD-UNFORBID"],
  "deferred": ["STEWARD-RESEARCH", "STEWARD-BILLS"],
  "deferred_needs_thaw": ["STEWARD-WORKTOGGLE", "STEWARD-WORKRANK"],
  "rejected": ["STEWARD-DRAFT"],
  "steward_priority": "LOW",
  "phase2_hard_prerequisite_for_3b": false,
  "phase2_hard_prerequisite_for": ["STEWARD-RESEARCH"],
  "research_inferences_used": [],
  "unresolved_unknowns": [
    "post-Day-0 forbidden-item accumulation rate",
    "contested (pawn, work) write frequency in manual-priorities mode",
    "whether Needle set_research repeats still reach RimWorld after SS-FIX-02",
    "fire domain CHANGE_POLICY (no PROJECT_STATE section 13 row)"
  ],
  "kill_conditions_triggered": [],
  "next_recommended_phase": "Phase 3B (STEWARD-UNFORBID only) pending GO",
  "operator_go_required": true
}
```
