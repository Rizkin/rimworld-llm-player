# ADR-V2_1-STEWARD-WORKTOGGLE-01 — Steward ownership of work type on/off

| Field | Value |
| --- | --- |
| Status | **DEFERRED_NEEDS_THAW** — missing `CAPABILITY=VERIFIED_LIVE` (toggle never exercised live), `OWNER unambiguous`, and `CHANGE_POLICY` (writers in locked domains) |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 ("colonist work-type on/off toggles"), ADR-V2.1-006, spec §15 "Work type on/off", §16 D, §33, §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.3 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | Soft: a toggle policy tied to a workforce commitment (`workforce.work_type_covered` predicate is implemented) would need live commitments; Phase 2 PARTIAL. Not the blocking condition |

## 1. Context

Work type on/off is `set_work_priority` with 0 (off) or >0 (on). No emitter writes 0 today, but every
writer that sends rank 1–4 to a disabled type turns it on. Current writers (`cd96173`):

| Writer | Work types | Rank | Ownership | Domain |
| --- | --- | --- | --- | --- |
| Fire reflex `src/rimplayer/reflexes.py:86-102` | Firefighter | P4 | claims pawn (default) | fire — LOCKED in prose, **no §13 row** (flagged) |
| Food reflex `reflexes.py:115-138` | Cooking, Hauling, Hunting, Growing | P4 | `claim_ownership=False` | food LOCKED |
| Temperature `src/rimplayer/temperature_safety.py:585-594` | Construction | P4 | `claim_ownership=False` | temperature LOCKED |
| Medical `src/rimplayer/medical.py:55-68,103-114` | Doctor, Patient | P3 | rescue: False; patient: claims | NORMAL |
| Day-0 `src/rimplayer/playbooks/crashlanded.py:353-377` | `DAY0_PRIORITIES` | P6 | claims pawn | NORMAL |
| Needle `src/rimplayer/planner/capability_router.py:83-104,231-256` | Cooking, Hauling, Cleaning, Growing, Hunting, and any `{work}` via `rebalance/backup/legacy` | P8 | claims pawn | hierarchy LOCKED |

Silent-success finding: Day-0 derives targets only from already-enabled rows, so capable-but-disabled
types (e.g. Construction for pawn 25414) are never enabled (`SS/PRODUCTION_RELIANCE.json`
`dependent_product_behaviours`). That is the only concrete toggle gap on record.

## 2. Capability

| Capability | Status | Evidence |
| --- | --- | --- |
| Toggle write `POST /api/v1/colonist/work-priority` (0 = off) | **ROUTE_PRESENT_UNVERIFIED** | OF addendum: `NOT_EXERCISED` (no 0↔n write in either micro-run); DP: indirect only (row absent after 0, not claimed) |
| Readback `GET /api/v1/colonists/detailed` `work_priorities` | VERIFIED_LIVE | 1C `work_priority_readback`; absent row on a present colonist = 0 (`e413e42`) |
| Incapable types | absent from readback → `GAME_REJECTED` once per pair | `B-WORK-PRIORITY-MODE` (LP-02 not run) |

## 3. Decision

Not admitted. A Steward that turns types off can starve a reflex that needs them (spec §15 risk:
"a policy engine can fight medical/combat/reflex needs"); a Steward that turns types on duplicates
Needle's work families, and the arbiter only arbitrates by pawn, with most reflex writes releasing
rather than leasing (table M5/M7).

## 4. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Six writers (table above); no single owner |
| Is the domain locked? | Partly: Firefighter (fire, treated LOCKED), Cooking/Hauling/Hunting/Growing (food), Construction (temperature), Needle families (hierarchy) |
| Can the Steward act? | No |
| Who vetoes? | Would be every P1–P8 writer on the same `(pawn, work)` |
| How is override leased? | Not implementable with current arbiter semantics without a target-scoped lease; a Steward-local `(pawn, work)` lease would be required |
| What readback proves effect? | `work_priorities` row present with rank >0 (on) / absent (off) after a fresh readback — known but not live-verified for toggles |
| What causes rollback? | (when admitted) any reflex-owned type disabled while its trigger is active; toggle oscillation; `NO_EFFECT` rise |

## 5. Required before re-evaluation

1. **Live capability:** one bounded toggle probe (0→n→0 on a capable, non-reflex work type, restore
   verified) showing `VERIFIED_EFFECT` both ways on the pinned build.
2. **Thaw scope (named, not granted):**
   - `food`: declare Cooking / Hauling / Hunting / Growing reflex-owned during food pressure and define
     the hand-back rule after an episode (interaction with the `foodcrit:` back-stop,
     `ADR-V2_1-FOOD-THAW-01` §4.3);
   - `temperature`: Construction reflex-owned during a temperature emergency;
   - fire: operator decides whether fire gets a §13 row; if LOCKED, Firefighter reflex-owned during
     `fire_emergency`;
   - `hierarchy`: Needle `_work_family` either stops emitting enable writes for Steward-owned types or is
     declared the owner (then no Steward toggle chore exists).
3. **Scope candidate if thawed:** "enable capable-but-disabled non-reflex work types" only (never
   disable), Steward-local `(pawn, work)` lease, `P9`.
