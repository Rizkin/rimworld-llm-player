# ADR-V2_1-STEWARD-WORKRANK-01 — Steward ownership of ranked work priorities (manual-priorities mode)

| Field | Value |
| --- | --- |
| Status | **DEFERRED_NEEDS_THAW** — capability is now `VERIFIED_LIVE` on the manual-priorities save only; `OWNER unambiguous` and `CHANGE_POLICY` fail; spec §16 excludes ranked-priority imitation from Steward v1 |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 (ranked priorities and manual-priority mode "explicitly not assumed available"), ADR-V2.1-006, spec §16 ("No ranked priority imitation"; "Deferred until bridge or better API: ranked work priority; manual-priority toggle"), §33, §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.4 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | Soft (a workforce commitment could drive ranks); Phase 2 PARTIAL. Not the blocking condition |

## 1. What changed since ADR-V2.1-005

ADR-V2.1-005 assumed ranked priorities were not available. That premise now changes **only for the
manual-priorities save** and only on this evidence:

| Evidence | Result |
| --- | --- |
| Silent-success investigation (`SS`) | Ranked writes are inert in simple mode by game semantics (`PlaySettings.useWorkPriorities=false`, `GetPriority` returns 3 for any stored value >0); Gate B 1,918 / 1,923 delivered writes inert, 0 effective |
| Operator action | New base save `v21_base_manualprio.rws` with manual priorities on (sha `6e487aef…`, `artifacts/manualprio_prep/20260928_202324/`) |
| Outcome fixes micro-run `MICRO_RUN_manualprio_on` (OF) | 9 writes sent, **7 `VERIFIED_EFFECT`** with fresh readback (reflex 25414 Hunting 3→1; Day-0 Patient / PatientBedRest / Doctor 1, Hauling 2, Research 4; 670 Growing 2) |
| Simple mode `MICRO_RUN_manualprio_off` (OF) | 216 writes skipped locally as `WORK_PRIORITY_INERT_SIMPLE_MODE`, 0 `NO_EFFECT` delivered |
| Phase 1C (1C) | `manual_priorities_mode` **MISSING**: no route reads or writes `useWorkPriorities`; mode is inferred from readback (`work_policy.infer_work_priority_mode`; any row reading 1/2/4 ⇒ manual; otherwise simple-equivalent, fail-closed) |

`gateb_frozen_base` stays simple mode; on it this chore is inert by definition.

## 2. Ownership today

Five production emitters write ranks, 94% of the volume from reflexes (Gate B `set_work_priority`
16,596 intents = 55.05% of all intents: Reflex 15,651, Day-0 780, Needle 141, medical 24; Phase 0.5
corroboration 73% of attributed actions, `SS/PRODUCTION_RELIANCE.json`):

- fire reflex Firefighter=1 (`src/rimplayer/reflexes.py:86-102`, P4, claims pawn);
- food reflex food chain = 1 (`reflexes.py:115-138`, P4, `claim_ownership=False`, `foodcrit:` back-stop);
- temperature Construction=1 (`src/rimplayer/temperature_safety.py:585-594`, P4);
- medical Doctor / Patient = 1 (`src/rimplayer/medical.py:55-68,103-114`, P3);
- Day-0 `DAY0_PRIORITIES` / `SAFE_FLOOR` (`src/rimplayer/playbooks/crashlanded.py:353-377`, P6);
- Needle work families, ranks 1–4 (`src/rimplayer/planner/capability_router.py:83-104,231-256`, P8).

## 3. Decision

| Condition | Result |
| --- | --- |
| CAPABILITY = VERIFIED_LIVE | Manual save only (7 `VERIFIED_EFFECT`); mode flag MISSING |
| CHANGE_POLICY explicitly allowed | **No** — food, temperature, fire (treated LOCKED), hierarchy writers own the same targets |
| READBACK available | Manual save: yes (effective rank = stored rank, observed live). Simple save: no (always 3) |
| PRECONDITIONS deterministic | Mode inference is deterministic and fail-closed (unknown ⇒ no write), but save-specific |
| OWNER unambiguous | **No** — up to five writers per `(pawn, work)`; arbiter arbitrates pawns, not targets; per-source keys allow alternation (table M5, M7) |

Additional blocker: spec §16 forbids "ranked priority imitation" and a claim to reproduce rimagent's
scorer in Steward v1. Admission needs an operator spec amendment, not only a thaw.

The concrete hazard: the food reflex writes Hunting=1 once per pawn/work pair per food-pressure episode
(`ADR-V2_1-FOOD-THAW-01` §4.3). A Steward lowering Hunting mid-episode would not be re-raised by the
reflex (back-stop consumed) → the Steward would defeat a survival reflex (§39 "fights Reflex").

## 4. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Fire / food / temperature reflexes, medical, Day-0, Needle — no single owner |
| Is the domain locked? | Yes for food, temperature, hierarchy; fire treated LOCKED (no §13 row, flagged) |
| Can the Steward act? | No |
| Who vetoes? | Would be every P1–P8 writer on the same `(pawn, work)` plus the mode inference (unknown ⇒ veto) |
| How is override leased? | Not available; would need a target-scoped `(pawn, work)` lease honoured by all writers, i.e. an arbiter change plus thaws |
| What readback proves effect? | Manual save: fresh `work_priorities` rank equals the written rank (`VERIFIED_EFFECT`, observed 7×). Simple save: none |
| What causes rollback? | (when admitted) any write to a reflex-owned type during its trigger; any rank alternation between two writers; any write on a save inferred simple-equivalent |

## 5. Thaw scope required before re-evaluation (named, not granted)

1. **Operator spec amendment** lifting §16 "no ranked priority imitation" for a named, bounded policy
   (and stating it is not a reproduction of rimagent's scorer).
2. **`food` thaw:** reflex ownership of Cooking / Hauling / Hunting / Growing during food pressure and a
   defined hand-back after the episode; tests that the Steward never lowers a food-chain rank while
   `food_pressure_active`.
3. **`temperature` thaw:** Construction ownership during `temperature_emergency`.
4. **Fire:** operator adds or denies a §13 fire row; if LOCKED, Firefighter ownership during
   `fire_emergency` (also the natural home for the pending Firefighter back-stop ADR).
5. **`hierarchy` thaw:** Needle `_work_family` rank writes either removed in favour of the Steward or
   declared the owner (then there is no Steward rank chore).
6. **Arbiter:** target-scoped `(pawn, work)` lease so a weaker writer cannot re-write a stronger
   writer's rank on the next cycle (table M5), under NORMAL change control with tests.
7. **Save scope:** manual-priorities saves only; the mode stays inferred until a companion read route
   exists (`B-WORK-PRIORITY-MODE`, interface-gap work under its own GO).
