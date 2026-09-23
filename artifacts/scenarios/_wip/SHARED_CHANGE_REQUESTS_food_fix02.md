# SHARED_CHANGE_REQUESTS — food (FIX-02)

Track A ownership done offline: `production.py` food candidate filter + `reflexes.py` food boost + tests.
Do **not** re-edit those for the items below — coordinator owns shared surfaces.

## Frozen live evidence

Immutable: `artifacts/scenarios/20260923T095438Z/survival-pack/food/`

| Metric | Value |
|--------|-------|
| functional | `FOOD_NO_EFFECT` |
| food_action_count | 41 (all admin `set_work_priority` Cooking/Growing/Hunting via reflexes) |
| production `tree_harvest` / `safe_hunt` | **0** |
| `bill_add` | 0 |
| Need meal source | yes (no stove) |
| Hunter lacks suitable weapon | yes |
| effect | food_days flat 5.416; meals 0; hunger worse; `current_job` NOT_EXPOSED |

## 1. Observer — harvestable plants never reach production

`observer.py` intentionally omits live `GET /api/v1/map/plants` (20k+ rows stall the sim). Comment: harvest from stored plants only.

`production.production_intents` therefore emits `tree_harvest` only when `resources.stored.plants` (or rare raw_strategic plants) is populated. Live food run had **zero** harvest intents.

**Request (coordinator / observer owner):** one of:

- scoped plant query (ripe/harvestable only, hard row cap), or
- ensure `resources/stored` plant rows used by production are actually filled on observe,

so `tree_harvest` can fire without stalling. Do not re-enable unbounded `/map/plants`.

## 2. Optional — driver food response vs food-producing

`driver.py` counts Cooking/Growing/Hunting `SUCCESS`/`ALREADY_SATISFIED` as `food_production_response`. That correctly advanced RESPONSE while EFFECT still failed (`FOOD_NO_EFFECT`). Track A left this alone.

If pack gates should require an *executable* food action (`tree_harvest` / `safe_hunt` / food job), coordinator may tighten response classification in `driver.py` / `food_flow.py` only — not a Track A edit.

## 3. Hunter weapon equip (out of food ownership)

When `Hunter lacks suitable weapon` is present, food reflexes now skip Hunting and fall through to Growing. Equipping a ranged weapon is day0/combat (`nearest_weapon_id`) — not food track.

**Request:** if live Growing is too slow for the food effect bound, coordinator may wire a single equip intent on the food pressure path via an owned non-food module — do not put weapon logic in `production.py`.

## Not requested

- No changes to `loop.py`, `executor.py`, `authorization.py`, `ledger.py`, `cli.py`, `survival_pack.py`, bridge.
- No live RimWorld / survival-pack rerun from Track A.
