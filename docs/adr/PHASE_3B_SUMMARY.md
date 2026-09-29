# Phase 3B — capability-bounded Steward v1: summary

Operator GO 2026-09-29 (V2.1 plan §16). Branch `phase3b` (worktree), merged to `main` under
`runtime/LIVE_RUN.lock`. All Steward flags default OFF; with every flag OFF no Steward object exists and the
controller's intent lists are byte-identical.

## 1. Chores: admitted or rejected (§16 admission rule)

Admission needs all five: CAPABILITY `VERIFIED_LIVE`, CHANGE_POLICY allowed by an ADR, READBACK available,
PRECONDITIONS deterministic, OWNER unambiguous.

| Candidate | Decision | Evidence |
| --- | --- | --- |
| B. Unforbid hygiene (`STEWARD-UNFORBID-01`) | **ADMITTED; live acceptance PASS_WEAK_TPS** | Capability LP-01 `VERIFIED_LIVE`; ADR-V2_1-STEWARD-UNFORBID-01 §8.1: Steward unforbid `VERIFIED_EFFECT`, manual re-forbid leased, 0 re-proposals, 0 no-effect, guards clean; 49 ticks/s in-run (weak) |
| A. Bills / stock target (`STEWARD-BILLS-02`) | **REJECTED at live acceptance** (built behind a flag, stays OFF) | ADR-V2_1-STEWARD-BILLS-02 §9: (1) no controller path creates the managed `Forever` meal bill live — Day-0 and Needle look up the stove by `def_name`, live `/map/buildings` rows carry `def`; (2) with a harness-made bill the precondition "no food pressure" never held (RimWorld `Low food`, 0 days stored, all run); (3) ownership inferred from `repeat_mode` cannot tell player bills apart. `TargetCount` readback stays unproven live |
| C. Research | **Not admitted** (DEFERRED) | Needle owns selection (hierarchy LOCKED); no deterministic target without a live research commitment; queue route MISSING (`STEWARD_OWNERSHIP_TABLE.md` §2.1) |
| D. Work type on/off | **Not admitted** (DEFERRED_NEEDS_THAW) | Toggle route `ROUTE_PRESENT_UNVERIFIED` (never exercised 0↔n live); six writers (food, temperature, fire, medical, Day-0, Needle); §16 excludes ranked-priority imitation (`STEWARD_OWNERSHIP_TABLE.md` §2.3) |
| Deferred list (draft, ranked priorities, …) | Stays deferred | `PHASE_3A_SUMMARY.md` |

## 2. ADRs and flags

| ADR | Flag (env) | Default | Status |
| --- | --- | --- | --- |
| `ADR-V2_1-STEWARD-UNFORBID-01` | `steward_unforbid_enabled` (`STEWARD_UNFORBID_ENABLED`) | OFF | ACCEPTED, live PASS_WEAK_TPS |
| `ADR-V2_1-STEWARD-BILLS-02` | `steward_bills_enabled` (`STEWARD_BILLS_ENABLED`) | OFF | REJECTED AT LIVE ACCEPTANCE |

Steward design (both rules): `ActionIntent` only (source `steward`, `P9_OPTIONAL`), separate state, one
`StewardDecision(rule_id, target, evidence, desired_effect, owning_commitment_id)` per proposal in the additive
`steward_decisions` table (result / outcome class written back; `RULE_ACTIVE`, `STEWARD_MANUAL_TOUCH`,
`STEWARD_STUCK` events). Loop prevention: evaluation cadence + intent cooldown, fresh readback classification,
bounded attempts per target then `STEWARD_STUCK`, per-rule breaker (3 sent-but-unverified) and source-scoped
arbiter breaker `steward:{kind}`, telemetry with no-effect counts and per-reason skip counters; a log line
whenever a rule's stand-down reason changes.

## 3. Live acceptance runs (disposable `v21_base_worktable`, isolated profile, 15-min controller budget)

Machine state for all runs: every agent's RimWorld ran at ~46 ticks/s from about 23:55 local (displays asleep;
not fixed by holding `ES_DISPLAY_REQUIRED` or opting RimWorld out of power throttling). All runs are therefore
**weak evidence** (< 300 ticks/s). Every run: lock held, guards before/after clean, base saves unchanged,
ModsConfig exact, game stopped cleanly, disposable deleted.

| Run `artifacts/steward_3b/…` | Chore | TPS gate / in-run | Verdict |
| --- | --- | --- | --- |
| `20260930_001408_accept_bills` | bills | 216.7 (gate) | not started (TPS gate) |
| `20260930_001700_accept_bills` | bills | 46 | not started (TPS gate) |
| `20260930_004228_accept_bills` | bills | 46.0 / 41.9 | FAIL: no meal bill ever existed |
| `20260930_010853_accept_bills_probe` | bills (harness bill) | 46.0 / 57.9 | FAIL: Steward stood down (food pressure) all run |
| `20260930_012830_accept_unforbid` | unforbid | 46.1 / 35.8 | not active: Day-0 then hostiles (designed stand-downs) |
| `20260930_014732_accept_unforbid` | unforbid | 46.1 / 56.5 | harness timed out 1 s before `RULE_ACTIVE` (harness bug, fixed) |
| `20260930_020637_accept_unforbid` | unforbid | 46.3 / 49.0 | **PASS_WEAK_TPS** |

Upgrade to PASS: one re-run of `run_steward.py --mode accept-unforbid` at ≥ 300 ticks/s.

## 4. Steward OFF vs ON ablation (STEWARD3B-ABL-01)

Protocol: `docs/adr/PHASE_3B_ABLATION_PROTOCOL.md` (frozen before the first run). Arms OFF = no Steward,
ON = unforbid only. Paired, ABBA order, frozen save as seed, 15-min horizon; engineering censoring separate
from gameplay loss (colony wipe is never censored).

Sample size recomputed from 83 existing ledgers (not the plan's 23): Gate B lineage 59 comparable runs,
retention 29/59 = 0.49, food colonist-days sd 2.75. Primary retention +30 pp (0.50 → 0.80) → **N = 39 pairs**;
secondary food colonist-days δ = 2 → 32 pairs. Cost ≈ 29 h exclusive machine time. Stated up front: this is a
harm screen; a survival effect is implausible.

Runs: see §6 (status at merge time) — every observation needs the ≥ 300 ticks/s gate.

## 5. Open items

1. **Day-0 / Needle stove lookup key** (`def_name` vs live `def`): the Day-0 meal bill is never created live.
   Locked food/hierarchy code; needs its own thaw (HIERARCHY-THAW-05 item 4 / FOOD-THAW-02 OQ-3).
2. **Bills ownership**: a controller-side record of the bills it created is needed before any bills chore can
   be re-admitted; plus a scenario without standing food pressure.
3. **`bill_add` readback**: the harness `bill_add` classified `NO_EFFECT` although the bill read back;
   `bill_add` is not in the observer's `BILL_READBACK_SEMANTICS`.
4. **TPS / display blocker**: all live evidence tonight is weak; the ablation cannot collect observations until
   the machine runs RimWorld at ≥ 300 ticks/s (operator action: display awake / interactive session).
5. **Unforbid value on the scenario**: Day-0 stays active 6–10 controller-minutes at 46 ticks/s and performs
   the needed unforbids itself; the Steward only acted on the harness-forbidden stack.
6. `TargetCount` bill readback is unproven live (no run reached a Steward bill write).

## 6. Ablation status at merge time

Filled in by the run record below (updated when runs complete; interim numbers are descriptive only).

- Status: not started at the time of writing.

## 7. Commits

`a082eff` (Steward v1, merged in `f4316d8`), `f304993`, `7557f4c`, `60bfca9`, `b826830`, `daa53ce`, `177e5ae`,
`2d21e98`, plus this summary; merges of `main` into `phase3b` kept both sides (`config.py` flags).

## 8. Resume

```powershell
$env:RIMPLAYER_DATA_ROOT='D:\Rim_worldplayer'
git worktree add --detach D:\Rim_worldplayer_frozen_3b <FREEZE.json code_sha>
python -u D:\Rim_worldplayer_frozen_3b\scripts\steward_3b\run_steward.py --mode ablation `
  --out artifacts/steward_ablation/STEWARD3B-ABL-01 --max-runs 8 --deadline-min 240
python D:\Rim_worldplayer_frozen_3b\scripts\steward_3b\run_steward.py --mode interim `
  --out artifacts/steward_ablation/STEWARD3B-ABL-01
```
