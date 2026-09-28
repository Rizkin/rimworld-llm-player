# ADR-V2_1-STEWARD-DRAFT-01 — Steward ownership of draft / undraft

| Field | Value |
| --- | --- |
| Status | **REJECTED** for Steward — drafting is owned by safety tiers (combat, P1 reflex, medical), is not a routine chore, and has no readback |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 ("tick-rate combat micro" not assumed), ADR-V2.1-006, spec §16 ("combat drafting cadence" deferred until bridge), §33, §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.6 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | None |

## 1. Context

| Owner | Code | Rank | Ownership |
| --- | --- | --- | --- |
| Combat director draft / undraft per wave | `src/rimplayer/combat.py:269-279` | P2 | claims pawn |
| Reflex stand-down (starving / exhausted / downed drafted pawn leaves combat) | `src/rimplayer/reflexes.py:22-68` | P1 | `claim_ownership=False` (frees the pawn) |
| Medical undraft of doctor / patient | `src/rimplayer/medical.py:118-129` | P3 | `claim_ownership=False` |

The arbiter already splits the draft breaker by direction so a failed draft never blocks undraft
(`src/rimplayer/arbiter.py:9-17`). Gate B: 211 `set_draft` intents (combat 171, medical 26, reflex 14),
171 delivered, all value-changing by replay (`SS/PRODUCTION_RELIANCE.json`).

## 2. Capability

| Capability | Status | Evidence |
| --- | --- | --- |
| `POST /api/v1/pawn/edit/status` (draft) | ROUTE_PRESENT_UNVERIFIED | DP: game accepted, `SUBMITTED_UNVERIFIED`; indirect `current_job` Wait_Combat |
| Drafted-state readback | **MISSING** | DP `draft_state_readback`: no drafted field in 101 GET routes |

## 3. Decision

Rejected, not deferred: even with a readback, draft belongs to combat / reflex / medical, which already
own it with explicit priorities. A "routine" Steward policy must never draft or undraft.

## 4. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Combat (P2), P1 reflex stand-down, medical (P3) |
| Is the domain locked? | Yes, `combat` |
| Can the Steward act? | No, never |
| Who vetoes? | n/a — the Steward has no role; any Steward `set_draft` intent is a defect |
| How is override leased? | n/a (existing pawn ownership + stand-down release) |
| What readback proves effect? | None exists (`draft_state_readback` MISSING) |
| What causes rollback? | n/a. 3B must include an architecture test that the Steward cannot emit `set_draft` |

## 5. Re-open condition

Only by a new operator decision to move drafting ownership, which would require a `combat` thaw and a
drafted-state readback (companion read route under interface-gap work). Not expected.
