# SCR-P50-03: Food priority claim_ownership=False in reflexes

- **Author lane:** P50-03
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] None (intent field already exists; default True)

## Files to touch (integrator-owned)
- `src/rimplayer/reflexes.py` — food `set_work_priority` intents under `food_pressure_active`

## API / schema diff
- None. Set `claim_ownership=False` on food priority intents so medical ownership and a free third worker are not blocked by food admin spam.

## Apply steps
1. In the food-pressure loop that emits `set_work_priority`, pass `claim_ownership=False` (mirrors production food designations already fixed in P50-03).
2. Do not change Firefighter / other reflex claim semantics unless already `False`.

## Tests after apply
- `pytest -q tests/survival/test_p50_03_survival_closure.py tests/unit/test_scenario_food.py`

## Rollback
- Revert the single keyword argument.

## Dependencies
- SCR-P50-03-watchdogs-and-survival-state (optional; independent).
