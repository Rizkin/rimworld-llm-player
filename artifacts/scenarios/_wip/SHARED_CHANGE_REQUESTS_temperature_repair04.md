# SHARED_CHANGE_REQUESTS — temperature repair-04 (Track B)

Owned temperature path (`temperature_safety.py`, `temperature_helpers.py`, temp tests)
is offline-complete for:

- hardened shelter building read (`def` / `thing_def` / `type=Building_Bed` / label; list positions)
- `temperature_safety_diagnosis` + `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION`
- snapshot fields: `candidate_count`, `unresolvable_indoor_rooms`, `temperature_safety_blocked`
- `note_temperature_safety_blocked(controller, snap)`

Coordinator must land the items below before live M002 classification stops saying
`TEMP_NO_RESPONSE` when the honest outcome is no resolvable safer cell.

## 1. `qualification/scenarios/temperature_flow.py`

During WAITING_FOR_RESPONSE (and when writing failures / REPORT):

1. After each `temperature_snapshot(state)`, call:

   ```python
   from rimplayer.qualification.scenarios.temperature_helpers import (
       note_temperature_safety_blocked,
   )
   note_temperature_safety_blocked(controller, tsnap, state=state)
   ```

2. When response bound / stall hits **and**
   `controller.get("temperature_safety_blocked") == "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION"`
   **and** there was no `temperature_production_response`:

   - Set `report["reason"] = "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION"`
   - Append failure category `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` (not `TEMP_NO_RESPONSE`)
   - Keep functional FAIL + `suite_continue` (same catalogue style as TEMP_NO_RESPONSE)
   - Do **not** treat blocked as `temperature_production_response` / effect PASS

3. Persist on controller / REPORT:
   - `temperature_safety_blocked`
   - `temperature_candidate_count`
   - `temperature_unresolvable_indoor_rooms`

Do not touch baseline dialog. Do not loosen temperature thresholds.

## 2. `qualification/scenarios/survival_pack.py` (optional catalogue)

Add `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` next to `TEMP_NO_RESPONSE` in known defect ids
so DEFECTS.json aggregation keeps the explicit blocked id.

## 3. `state.py` — bed_capacity live field (optional / cheap)

```python
beds = sum(
    1
    for b in state.buildings
    if "bed" in str(b.get("def_name") or b.get("def") or "").lower()
)
```

Live buildings use `"def"` (RIMAPI docs). Current `def_name`-only sum under-counts beds
for derived shelter stats. Not required for Goto emit (temperature_safety already reads
`def`), but keeps derived bed_capacity honest.

## Not requested

- No survival-pack / live RimWorld from Track B.
- No baseline-dialog edits.
- No threshold loosening.
- Do not invent Goto coordinates from `cells_count` alone.
