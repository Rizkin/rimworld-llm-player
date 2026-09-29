# Phase 3B — Steward OFF vs ON ablation protocol (STEWARD3B-ABL-01)

Status: **FROZEN** before the first ablation run (plan §16 "Ablation", §23.1–23.5).
Runner: `scripts/steward_3b/run_steward.py --mode ablation` (sequential, bounded, resumable).
Evidence root: `artifacts/steward_ablation/STEWARD3B-ABL-01/` (`FREEZE.json`, `runs.jsonl`, `INTERIM.json`,
one folder per run with `RUN_RECORD.json`, controller ledger and logs).

## 1. Question

Does turning on the admitted Steward v1 chore (STEWARD-UNFORBID-01) change colony outcomes, LLM load,
no-effect actions, oscillation or cost versus the same controller with the Steward off?

STEWARD-BILLS-02 was rejected at live acceptance (`ADR-V2_1-STEWARD-BILLS-02.md` §9) and is not in the ON arm;
its flag stays false in both arms.

## 2. Arms

| Arm | `STEWARD_UNFORBID_ENABLED` | `STEWARD_BILLS_ENABLED` |
|---|---|---|
| OFF | false | false |
| ON  | true  | false |

Everything else is identical and frozen: code SHA, `.env`, Settings (config hash excludes only the two Steward
flags), pinned RIMAPI DLL, endpoint catalog (capability catalog + authorization allowlist), prompt/schema files,
models (`FREEZE.json` records them), controller command `rimplayer run --hybrid-ai --max-days 50`.

## 3. Scenario and "seed" schedule

- Every run loads a fresh disposable copy of `v21_base_worktable` (sha256 `e37febb6…2c12f12`, 2 colonists,
  FueledStove 35200, no bills). Base saves are never written; the copy is deleted after the run.
- RimWorld's RNG cannot be seeded through RIMAPI, so the frozen save *is* the seed; same-save runs diverge
  strongly (baseline below), so pairs are treated as nearly independent (ρ ≈ 0) in the sizing.
- Pairs run back-to-back with ABBA order (pair 1 OFF→ON, pair 2 ON→OFF, …) to balance machine drift and
  time-of-night effects. Analysis is paired.
- Horizon: 15 min controller wall time per run (≈ 5 game days at ~355 ticks/s).

## 4. Endpoints

**Primary (plan §16 "survival/progress"):** colonist retention over the horizon — `pop_end >= pop_start` from
the run's own `dashboard_metric_samples`. Analysis: exact McNemar on discordant pairs (paired), with an
unpaired Fisher test as sensitivity (ρ ≈ 0).

**Secondary (descriptive + paired differences ON − OFF, mean and 95% CI):**
food stock at end in colonist-days (`food_days × population`), meals at end, wealth delta, planner decisions
per game day (LLM-call proxy), repetitive LLM actions, no-effect actions (all / controller-only), Steward
outcomes (VERIFIED_EFFECT / NO_EFFECT / rejected / stuck / manual-touch), oscillation (Steward bill target
changes), run spend (USD), ticks/s (pre-recheck, in-run, post-probe).

## 5. Baseline and sample size (recomputed, §23.3)

Baseline harvested read-only from 83 existing controller ledgers under `artifacts/`
(`dashboard_metric_samples`, first vs last sample per run):

| Lineage | Comparable 15-min runs | Retention (pop kept) | Food colonist-days at end |
|---|---|---|---|
| Gate B (`gateb_frozen_base`, t0 ≈ 309k) | 59 | 29/59 = 0.49 | mean 6.87, sd 2.75 |
| v21 (`v21_base_*`, t0 ≈ 384k) | 7 | 2/7 = 0.29 | mean 6.11, sd 7.63 (mixed horizons) |

Sizing (two-sided α = 0.05, power 0.80, normal approximation):

- **Primary, retention.** Meaningful effect = +30 pp absolute (0.50 → 0.80). N = **39 pairs** (39 runs per
  arm). For reference: the plan's 40 % → 80 % example gives 23/arm (reproduced); 0.30 → 0.70 gives 24/arm;
  a realistic +10 pp (0.50 → 0.60) needs 388/arm and +20 pp needs 93/arm — **infeasible**.
- **Secondary, food colonist-days.** σ = 2.75, ρ = 0 → σ_d = 3.89; δ = 2 colonist-days → 32 pairs
  (δ = 1.5 → 55; δ = 1 → 121). The primary N (39) covers δ = 2.

**Target: 39 uncensored OFF/ON pairs.** Wall cost ≈ 15 min run + ≈ 7–8 min launch/TPS/stop overhead per run
≈ 45 min per pair ≈ 29 h of exclusive machine time. This spans several sessions; the runner resumes from
`runs.jsonl`.

**Expectation stated up front.** The chore does not target survival directly (unforbid skips food and
corpses, and stands down while the Day-0 plan runs), and Needle never performed it, so the LLM-relief effect
is expected ≈ 0 and a +30 pp survival effect is implausible. The experiment is therefore mainly a **harm
screen** (retention and food non-inferiority, no-effect/oscillation/cost).

## 6. Censoring (§23.5)

A run is **engineering-censored** (never a gameplay loss) when: classification is not `COMPLETED_BUDGET` /
`COMPLETED` (engineering stall, crash, blocking dialog, cost cap), or the game advanced < 150k ticks, or the
freeze was violated. A colony wiped out (`pop_end = 0`) is a gameplay loss and is never censored.
TPS gate: a 20-s window right after load; if it is < 300 ticks/s, one re-measure after a 30-s settle (a single
post-load hitch is not machine starvation); the re-measure must be ≥ 300.
Runs that never reach the controller (foreign RimWorld, launch failure, TPS gate < 300) are not observations;
they are logged in `not_started.jsonl` and the slot is retried. A censored slot is re-run once; a slot censored
twice closes the pair (excluded, counted). Report separately: gameplay loss, engineering censored, completed.
Runs with any ticks/s < 300 are flagged weak evidence (kept; sensitivity analysis excludes them).

## 7. Stop rule

Fixed N: stop when 39 uncensored pairs exist. No stopping or tuning on outcomes; interim summaries are
descriptive only and labeled PARTIAL. Safety stop (and a new experiment ID for any restart): global-check
abort (profile/.env/src/git/DLL/base saves/ModsConfig), lock anomaly (RimWorld still running after stop), or a
freeze violation (`FREEZE_VIOLATION.json`). Code changes to Steward or controller during the batch require a
new experiment ID.

## 8. Live rules (every run)

Shared `runtime/LIVE_RUN.lock` (atomic create, 60 s poll, stale only if > 60 min and no RimWorld) held for one
run; isolated profile `BOT_DISPOSABLE_TEST` only; ModsConfig exact order checked before/after; Prefs
automaticPauseMode=Never, pauseOnLoad=False, runInBackground=True; base-save hashes checked before/after;
RimWorld stopped cleanly (quit via ActionExecutor, isolated taskkill fallback only for the instance this run
started); a RimWorld process already running when the lock is taken is never touched (run not started).

## 9. Speed requirement and current blocker

Every observation needs the TPS gate ≥ 300 ticks/s; `--allow-weak-tps` is refused in ablation mode. A 15-min
run must also advance ≥ 150k ticks (≥ ~167 ticks/s average) to be uncensored.

From about 23:55 local on 2026-09-29 every agent's RimWorld on this machine ran at ~46 ticks/s (flat
45.5–47 across saves and agents; Win32 monitors report "off line", i.e. displays asleep). Holding
`ES_DISPLAY_REQUIRED` from the runner and opting RimWorld out of power throttling did not restore speed.
While this lasts, ablation slots end as not-started (TPS gate) and are logged in `not_started.jsonl`; no
slow run is ever counted. Restoring speed (display awake / interactive session) is an operator action.

## 10. Resuming

```powershell
$env:RIMPLAYER_DATA_ROOT='D:\Rim_worldplayer'
git worktree add --detach D:\Rim_worldplayer_frozen_3b <FREEZE.json code_sha>   # if missing
python -u D:\Rim_worldplayer_frozen_3b\scripts\steward_3b\run_steward.py --mode ablation `
  --out artifacts/steward_ablation/STEWARD3B-ABL-01 --max-runs 8 --deadline-min 240
python D:\Rim_worldplayer_frozen_3b\scripts\steward_3b\run_steward.py --mode interim `
  --out artifacts/steward_ablation/STEWARD3B-ABL-01
```

The runner refuses to continue if any frozen hash differs from `FREEZE.json`.
