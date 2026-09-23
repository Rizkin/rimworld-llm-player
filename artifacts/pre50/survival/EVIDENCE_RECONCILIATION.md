# A000 — Survival evidence reconciliation (P50-03)

**Lane:** P50-03 SURVIVAL-CLOSURE (offline only)  
**Date:** 2026-09-23  
**Inputs:** `artifacts/pre50/FROZEN.json`, `artifacts/pre50/PRE50_READINESS_REPORT.md`, REPAIR-04 tracking (`artifacts/scenarios/20260923T121015Z/survival-pack/REPAIR04_SUMMARY.md`)

## Conflict

| Source | Food | Temperature | Power |
| --- | --- | --- | --- |
| **REPAIR-04** (12:10Z pack) | OPEN — `FOOD_NO_EFFECT` + spam class | OPEN — honest `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` | OPEN — `POWER_DETECTION_TIMEOUT` after WoodFired setup |
| **PRE50-05 / FROZEN.json** (16:09–16:36Z) | FROZEN live EFFECT PASS | FROZEN P003 class + P004 Goto effect PASS | Functional recovery PASS; harness `RESET_FAIL` |

Tracking docs that still say food/temp/power OPEN are **stale relative to PRE50-05 live microchecks**. They correctly describe the earlier survival-pack; they do **not** invalidate the later proofs.

## Verdict per subsystem

### Food — REUSE live EFFECT proof; harden classification offline

- **Live proof (reuse):** `artifacts/scenarios/20260923T161821Z/food` — `food_days_up` + `raw_food_appeared`; hunt + weapon unforbid; no harness-created food; no unbounded `/map/plants`.
- **Do not rewrite** the frozen food artifact or re-run live microchecks in P50-03.
- **Offline harden:** named effect states (`FOOD_ADMIN_RESPONSE_ONLY` / `FOOD_PRODUCTIVE_ACTION` / `FOOD_EFFECT_VERIFIED` / `FOOD_BLOCKED_NO_FEASIBLE_SOURCE`), feasibility pre-check in production + miss classifier, no-op when priority already 1, `claim_ownership=False` on food productive intents so medical ownership does not starve a third worker.

### Temperature — REUSE live Goto+movement proof; name no-movement class

- **Live proof (reuse):** `artifacts/scenarios/20260923T160908Z/temperature` — enclosed shelter fixture; `moved_toward_safe_cell`.
- **Blocked class (reuse):** `artifacts/scenarios/20260923T152802Z/survival-open/temperature` — `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION`.
- **Offline harden:** keep safe-location analyzer; add explicit `TEMP_GOTO_ACCEPTED_NO_MOVEMENT` when Goto ACCEPTED but pawn stationary (distinct from blocked / effect PASS).

### Power — REUSE functional recovery; fix harness RESET_FAIL only

- **Live proof (reuse):** `artifacts/scenarios/20260923T155211Z/power` — detect + `toggle_building_power` recovery; functional PASS.
- **Harness defect:** calm restore reported `hostile_presence_after=true` with `hostile_after=0`, `combat_phase_after=NO_THREAT`, no drafts → `RESET_FAIL` stopped the suite. Power injects no hostiles; sticky alert-derived presence must not fail calm restore after functional PASS.
- **Offline harden:** UNKNOWN≠healthy (already in `power.py`); detection payload fixtures from live capture; recovery path unchanged vocabulary; `reconcile_power_calm_reset` in power harness.

## Stale offline gate note

PRE50 readiness notes ruff/mypy/pytest were not re-run after late production/temperature/bridge edits. P50-03 runs **focused** survival + combat regression unit tests only (no full gate, no live RIMAPI).

## What stays OPEN until Phase 3

| Item | Status |
| --- | --- |
| Equip worn-equipment readback (P006) | LIVE_ACCEPTED, readback deferred to Phase 3 microcheck |
| Power live re-verify after RESET_FAIL fix | Offline harness fix now; live microcheck Phase 3 |
| Observer `critical_unpowered_count` / loop watchdog wiring | SCR only this phase |
| Full survival-pack 3/3 selective | Phase 3 |

## Artifact layout (this phase)

```
artifacts/pre50/survival/
  EVIDENCE_RECONCILIATION.md   # this file
  food/
  temperature/
  power/
  ACTION_CERTIFICATION.json    # also mirrored/updated at artifacts/pre50/
  ACTION_EFFECT_REPORT.json
```
