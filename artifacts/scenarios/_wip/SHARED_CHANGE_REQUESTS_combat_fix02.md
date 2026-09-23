# SHARED_CHANGE_REQUESTS — combat FIX-02 (Track B)

**Status:** none

Combat stand-down fix is confined to:

- `src/rimplayer/combat.py` (sticky threat latch after `note_hostiles_cleared`)
- `src/rimplayer/qualification/scenarios/combat_waves_helpers.py` (`colony_is_calm` respects latch)
- `tests/unit/test_scenario_combat_waves.py` (failing stand-down + wound regressions)

No coordinator edits required for `loop.py`, `executor.py`, `authorization.py`, `ledger.py`, `cli.py`, `driver.py`, `survival_pack.py`, or bridge registration.

C-11 `set_draft:on` / `set_draft:off` breaker split in `arbiter.py` already correct; not changed.
