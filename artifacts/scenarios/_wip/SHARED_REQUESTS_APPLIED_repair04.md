# SHARED_REQUESTS_APPLIED — FINAL-SURVIVAL-REPAIR-04 Track E

Coordinator merge of Tracks A–D shared requests. Isolated profile only.

| Track | Request | Status |
| --- | --- | --- |
| Temperature | Wire `temperature_flow` → `note_temperature_safety_blocked`; classify `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` (not `TEMP_NO_RESPONSE`); persist blocked/candidate fields on REPORT | **APPLIED** |
| Temperature | Catalogue `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` in `survival_pack._severity_for` | **APPLIED** |
| Temperature | Optional `state.py` bed_capacity read `def` as well as `def_name` | **APPLIED** |
| Combat | Reset: clear stale `combat_phase` on reload; remove `baseline_tick + 5000` RALLY escape hatch; require calm phase for `ok` | **APPLIED** |
| Food | Observer scoped plant feed (`/map/plants` with hard row cap) | **NOT_APPLIED** — RIMAPI `GET /api/v1/map/plants` has no documented limit/filter; unbounded fetch stalls sim (20k+ rows). Same as FIX-02. Live food may remain `FOOD_NO_EFFECT` / `FOOD_ACTION_SPAM_NO_JOB` without plant/hunt target. |
| Food | Optional driver `work` on executor_results | **NOT_APPLIED** (optional; `food_action_count` already present) |
| Power | Rebuild RimPlayerBridge Release DLL + deploy + one isolated RimWorld restart | **REQUIRED** before M003 (Track C source prefers WoodFired) |

## Diff review (Track E)

- No Grand Strategy / Needle / Gate 9B / dashboard / new scenarios
- Rejected timeout-only and ActionResult-as-effect shortcuts
- Food: classification only; no production filter change
- Combat: sticky wound latch already in-track; reset verification shared
- Power: no production recovery invented; ActionExecutor still forbids fixture routes
