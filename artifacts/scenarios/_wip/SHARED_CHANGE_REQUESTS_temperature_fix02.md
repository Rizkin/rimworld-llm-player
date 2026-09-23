# SHARED_CHANGE_REQUESTS — temperature FIX-02

Owned temperature + reflexes safety path are offline-complete. Coordinator merges
the items below before live survival-pack. Do **not** have scenario agents edit
these files.

## 1. `qualification/scenarios/driver.py` `_production_tick`

When `source=="reflexes"` and `kind=="goto"` and `semantic=="seek_temperature_safety"`
and result in PASS_RESULTS, set:

- `controller["temperature_production_response"] = True`
- `controller["temperature_safety_goto_accepted"] = True`
- bump `temperature_action_count`

(Temperature helpers already accept this path via `note_temperature_production_response`
when intent rows include `kind`+`semantic`; driver flag makes response detection
robust if result pairing drifts.)

## 2. Optional REPORT field

Temperature REPORT may surface `temperature_safety_goto_accepted` next to
`construction_priority_accepted`.

## Not requested

- No survival-pack / live RimWorld from this track.
- No bridge changes for temperature in FIX-02.
