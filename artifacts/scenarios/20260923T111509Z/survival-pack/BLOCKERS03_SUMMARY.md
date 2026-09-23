# SURVIVAL-FINAL-BLOCKERS-03 — Track D coordinator

**Status:** Track D complete (one live pack only; no second rerun)  
**FIRST (immutable):** `artifacts/scenarios/20260923T081918Z/survival-pack/`  
**REPAIR-01:** `artifacts/scenarios/20260923T095438Z/survival-pack/`  
**FIX-02:** `artifacts/scenarios/20260923T104651Z/survival-pack/`  
**BLOCKERS-03 live:** `artifacts/scenarios/20260923T111509Z/survival-pack/`  
**Gate 9B touched:** `false`  
**Normal profile touched:** `false`  
**Isolated profile:** `BOT_DISPOSABLE_TEST` / `runtime/rimworld_data` (pid 53476)

## SHARED_REQUESTS_APPLIED

| Track | Request | Status |
| --- | --- | --- |
| Temperature | `observer.py` unwrap `/api/v1/map/rooms` `data.rooms` dict | **APPLIED** |
| Temperature | `authorization.py` add `seek_temperature_safety` on `POST /api/v1/pawn/job` | **APPLIED** |
| Temperature | Optional `compute_derived` shelter via `cells_count` / not doorway | **APPLIED** |
| Food / Power / Combat | (none) | N/A |

Detail: `artifacts/scenarios/_wip/SHARED_REQUESTS_APPLIED_blockers03.md`

## Diff review

- Food: medical_tend claims patient only; Doctor SWP `claim_ownership=False`; sticky letter alone no tend — **no combat edits**
- Temperature: classifier + safe-cell owned path; shared observer/auth/shelter — **no combat edits**
- Power: `select_power_source_after_fixture` honors fixture Vanometric id — **no combat edits**
- Combat: **FROZEN** — Phase-1 tracks did not edit `combat.py` / `combat_waves*`; no admin leak; bridge DLL unchanged this merge (`skipped_identical`)
- ActionExecutor still forbids `/api/extensions/rimplayer-test/*` (AuthorizationError); qualification transport only; ModsConfig isolated order intact

## OFFLINE_GATE

| Check | Result |
| --- | --- |
| `python -m ruff check .` | PASS (excluded `research` staging noise; fixed Track A food test E501/I001) |
| `python -m mypy src/rimplayer` | PASS (206 files) |
| `python -m pytest -q` | **589 passed** (>578) |
| Focused food/temp/power/guards/auth | PASS |
| Bridge rebuild | **SKIPPED** (no bridge source change in Track D / shared requests) |

## PRE_LIVE (M001–M003)

| Check | Result |
| --- | --- |
| M001 live power fixture | PASS — Vanometric `53292` / `53296`, `source_count=1`, `select_power_source_after_fixture(... from_fixture=True)` |
| M002 Goto + medical not false temp | PASS — PawnJobRequest-valid Goto; Doctor SWP not `intent_is_temperature_response` |
| M003 doctor food after tend | PASS — food on doctor not `DEFERRED` |
| RimWorld isolated | Running `-savedatafolder=D:\Rim_worldplayer\runtime\rimworld_data` |

## LIVE_RUN (one pack only)

- Command: `python -m rimplayer qualify scenario survival-pack`
- Artifact: `artifacts/scenarios/20260923T111509Z/survival-pack/`
- Log: `artifacts/scenarios/_wip/survival_pack_blockers03.log`
- Runner: **PASS** (4/4, resets clean, no early stop)
- Wall: ~392 s
- Second pack: **NOT RUN**

## Per-scenario functional classification

| Scenario | Runner | Functional | Reason | vs FIX-02 | Notes |
| --- | --- | --- | --- | --- | --- |
| Food | PASS | FAIL | `FOOD_NO_EFFECT` | CHANGED | Ownership fix landed: `food_action_count=32`, response accepted; effect still miss (hunger fell further) |
| Combat | PASS | FAIL | `recovery_bound_hit` | **REGRESSION** | w1 draft+standdown OK; w2 draft OK; **w2 stand_down=False**. Code frozen / no track combat diffs — live miss |
| Temperature | PASS | FAIL | `TEMP_NO_RESPONSE` | CHANGED | Classifier no longer false-counts Doctor SWP (`temperature_action_count=0`); **zero Goto** emitted (no safer cell / no beds on map) |
| Power | PASS | BLOCKED | `POWER_SETUP_FAILED` | CHANGED | Fixture + Vanometric select **worked** (left `POWER_NO_SOURCE_ON_MAP`); cut failed: Vanometric **not flickable** (`Building … has no flickable power component`) |

## FIRST → REPAIR → FIX-02 → BLOCKERS-03

| Area | FIX-02 | BLOCKERS-03 | Status |
| --- | --- | --- | --- |
| Runner | PASS 4/4 | PASS 4/4 | CLOSED |
| Food | FOOD_NO_RESPONSE (0 food PASS) | FOOD_NO_EFFECT (32 food actions) | STILL_OPEN (path **FIXED** through response) |
| Combat | PASS full w1/w2 | recovery_bound_hit (w2 stand-down) | **REGRESSION** (live; code untouched) |
| Temperature | TEMP_NO_EFFECT (false response) | TEMP_NO_RESPONSE (honest; no Goto) | STILL_OPEN (classifier **FIXED**; emit miss) |
| Power | POWER_NO_SOURCE_ON_MAP | POWER_SETUP_FAILED (not flickable) | STILL_OPEN (picker **FIXED**; outage inject miss) |
| Gate9B / profile | false / false | false / false | CLOSED |

## REMAINING_OPEN

Multiple functional gaps remain (do **not** freeze three of four — more than one FAIL):

1. **Food effect** — priorities apply; colony still cannot raise food_days / hunger in window (no meal source / production effect)
2. **Temperature Goto emit** — need a live safer cell (beds/rooms) or alternate safety path when map has no shelter anchors
3. **Power outage inject** — Vanometric selected but cannot `powerOn=false`; need flickable source def for cut, then expect `POWER_RECOVERY_NOT_IMPLEMENTED` without inventing recovery
4. **Combat wave2 stand-down** — live regression under frozen combat code; investigate timing/latch without reopening food/temp/power

## READY_FOR_NEXT

**Further targeted fix** — not ready for Gate 9B. Runner/resets healthy. Do not auto-rerun survival-pack. Prefer isolating one subsystem (power flickable fixture, or combat w2 stand-down) before the next single pack.
