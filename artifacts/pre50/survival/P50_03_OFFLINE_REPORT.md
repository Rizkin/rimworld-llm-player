# P50-03 SURVIVAL-CLOSURE — Offline report

**Status:** OFFLINE_COMPLETE  
**Branch:** `p50/03-survival-closure`  
**Live RIMAPI:** none (sentinel only)  
**Combat.py:** untouched  

## A000 reconciliation

See `artifacts/pre50/survival/EVIDENCE_RECONCILIATION.md`.

- Food/temp live EFFECT proofs reused (not rewritten).
- Power functional PASS reused; harness RESET_FAIL fixed offline.
- REPAIR-04 OPEN labels treated as stale vs PRE50-05 FROZEN evidence.

## Deliverables

| Item | Result |
| --- | --- |
| Food effect states + feasibility | PASS (offline) |
| Temperature analyzer + `TEMP_GOTO_ACCEPTED_NO_MOVEMENT` | PASS (offline) |
| Power UNKNOWN≠healthy + fixtures + calm RESET reconcile | PASS (offline) |
| ACTION_CERTIFICATION / ACTION_EFFECT_REPORT | Written under `artifacts/pre50/survival/` |
| Watchdog libs promoted | `rimplayer.watchdogs.{action_effect,pending_horizon}` |
| SCRs | listed below |
| Focused tests | survival + food/temp/power suites + combat regression green |

## SCRs (integrator Phase 2)

1. `artifacts/pre50/scr/SCR-P50-03-watchdogs-and-survival-state.md`
2. `artifacts/pre50/scr/SCR-P50-03-reflexes-food-claim-ownership.md`
3. Fixture: `artifacts/pre50/scr/fixtures/power_critical_unpowered.json`

## Deferred to Phase 3

- Live microchecks: power → food → temp unsafe → temp safe → equip readback
- Selective survival 3/3 (no combat)
- Gate 9B / soak — untouched
