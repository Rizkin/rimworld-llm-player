# SHARED_CHANGE_REQUESTS — combat repair (SURVIVAL-PACK-REPAIR-01)

Combat track owns `combat.py`, `combat_waves*`, helpers, and combat unit tests.
Do **not** edit `driver.py` from the combat agent; coordinator applies below.

## 1. REPORT.md wave fields read wrong dict (`driver.py`)

First-run artifact `REPORT.md` shows `wave1_draft: None` (etc.) even though
`controller_response.json` has the real booleans.

Cause: `_write_artifacts` combat-waves branch uses:

```python
waves = ctrl.get("waves") or safe.get("waves") or {}
...
waves.get("wave1_draft")  # always missing — flags are flat on controller
```

Controller shape (`empty_wave_controller` / live run) stores flags **flat**:

- `wave1_draft`, `wave1_stand_down`, `wave2_redraft`, `wave2_stand_down`
- `keys_disjoint`, `harness_drafted`

Fix REPORT lines to read `ctrl.get("wave1_draft")` (and peers), with
`wave2_draft` ← `ctrl.get("wave2_redraft")` for display alias. Do not invent a
nested `waves` object unless all writers are updated together.

## 2. No other shared edits from this track

- Do **not** lengthen `PHASE_BOUNDS` WAITING_FOR_RECOVERY unless a later live
  run shows recovery still progressing inside the bound after this repair.
- Bridge / transport / authorization clear-manhunters requests remain as in
  `SHARED_CHANGE_REQUESTS_combat.md` (already applied or pending merge).
- CTRL-001 work-priority filter stays with the merge agent (`reflexes.py`).
