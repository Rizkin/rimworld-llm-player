# SCR-P50-03: Wire production watchdogs + survival state fields

- **Author lane:** P50-03
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] `ActionResult` effect semantics already frozen — no change
- [x] Additive ColonyState/observer fields (optional): `critical_unpowered_count`
- [ ] None for mutation allowlist

## Files to touch (integrator-owned)
- `src/rimplayer/loop.py` — call action-effect + pending-horizon watchdogs each cycle
- `src/rimplayer/ledger.py` — invoke `Ledger.complete_pending` when pending-horizon fires
- `src/rimplayer/observer.py` / `src/rimplayer/state.py` — optional `critical_unpowered_count` from power payload
- Do **not** edit `combat.py`

## API / schema diff
- Additive derived field: `DerivedMetrics.critical_unpowered_count: int | None` (None = UNKNOWN)
- Payload fixture for observer wiring tests: `artifacts/pre50/scr/fixtures/power_critical_unpowered.json`
- Library modules already landed in feature branch:
  - `rimplayer.watchdogs.action_effect` (`ACTION_NO_EFFECT_LOOP`)
  - `rimplayer.watchdogs.pending_horizon` (`PENDING_ACTIONS_PAST_HORIZON`)

## Apply steps
1. Import `evaluate_action_spam` / `ActionSpamTracker` and `evaluate_pending_horizon` from `rimplayer.watchdogs`.
2. After executor batch: feed semantic/target/desired + `had_effect` into tracker; escalate on finding.
3. Each strategic poll: load pending rows, run `evaluate_pending_horizon`, then `Ledger.complete_pending` for overdue ids.
4. Optionally compute `critical_unpowered_count` from buildings with power consumers off under outage pressure (UNKNOWN when power bag missing).
5. Keep soak harness importing via `qualification.soak.watchdogs` (re-exports library).

## Tests after apply
- `pytest -q tests/survival tests/unit/test_soak_harness.py`
- Combat regression: `pytest -q tests/unit/test_survival_standdown.py tests/unit/test_scenario_combat_waves.py` (if present)

## Rollback
- Remove loop/ledger/observer hooks; leave library modules in place (harmless unused).

## Dependencies
- None (P50-03 offline libs land first).
