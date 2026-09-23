# SHARED_CHANGE_REQUESTS — food (SURVIVAL-FINAL-BLOCKERS-03 Track A)

Track A ownership fix is confined to `medical.py` + food/medical unit tests.
No shared-module edits required for this track.

## Frozen live evidence

Immutable: `artifacts/scenarios/20260923T104651Z/survival-pack/food/`

| Metric | Value |
|--------|-------|
| functional | `FOOD_NO_RESPONSE` |
| food_action_count | 0 (all food `set_work_priority` `DEFERRED`) |
| medical_tend / Doctor priority | `SUCCESS` for the whole window |
| colonists | 2 (Elsbeth rescue, Eduard medical letter) |
| root cause | `medical_tend` claimed patient **and** doctor at P3 |

## Minimal fix (Track A owned)

- `medical_tend` `target_pawn_ids` = patient only
- Doctor `set_work_priority` `claim_ownership=False`
- Patients require bleeding / downed / `needs_tending` (sticky letter alone does not renew ownership)

## Shared requests

**None.** Arbiter, reflexes, production, driver, combat, temperature, power, bridge untouched.

Coordinator may re-run survival-pack after Tracks B/C land (M001–M003).
