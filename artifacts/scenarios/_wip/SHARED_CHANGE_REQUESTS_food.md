# SHARED_CHANGE_REQUESTS — food (SCENARIO-05)

Owned food surface (do not rewrite here): `food_contract.py`, `food_helpers.py`.
Offline unit tests: `tests/unit/test_scenario_food.py`.
Flow/entrypoint (`food_flow.py`, `food.py`) intentionally deferred until the hooks below land.

## 1. RimPlayerBridge.cs — `POST .../food-deplete`

Register qualification-only admin route matching contract:

- Method/route: `POST /api/extensions/rimplayer-test/food-deplete`
- Body (strict, from `FoodDepleteRequest.to_rimapi_body()`):
  - `map_id` int (0 = current)
  - `remove_meals` bool — destroy/reduce cooked `Meal*` stacks
  - `keep_raw` bool — leave raw / non-meal food
  - `hunger_level` float clamped to `[0.25, 0.45]` — non-lethal `Need_Food.CurLevel`
- Behavior: remove cooked meals so `food_days` / meal stacks drop; leave raw food; nudge hunger into hungry-but-alive band. **Never lethal.**
- Advertise in test-extension health `capabilities` as `"food-deplete"`.
- Log as setup (not `PLAYER_ACTION`). Hard-gate: only when scenario mode / bot disposable session allows (same pattern as injure/fire).
- Cleanup: **no** admin meal restore — baseline checkpoint reload only.

## 2. `transport.py` — typed food setup API

Add to `QualificationScenarioTransport` (mirror injure/fire; no generic `request()`):

- `probe_food_capability()` → GET test-extension health; `ok` when `"food-deplete"` in capabilities.
- `deplete_food(FoodDepleteRequest)` → POST `FOOD_DEPLETE_ROUTE`, append `setup_calls`, raise `ScenarioGuardError` on failure.
- Import DTO from `food_contract.FoodDepleteRequest` (or move DTO to shared `dto.py` if coordinator prefers).
- Do **not** expose meal restore, hunger edit, or production cook/hunt helpers on transport.

## 3. `authorization.py` — forbid executor path

Add to `FORBIDDEN_ROUTES`:

- `("POST", "/api/extensions/rimplayer-test/food-deplete")`

Needs editing / item destroy / spawn remain forbidden. Food scenario must never be reachable via `ActionExecutor`.

## 4. `phases.py` — food effect bounds override

Shared `WAITING_FOR_RECOVERY` is `(60.0, 10000)`. Food contract requires **`(90.0, 15000)`** (`FOOD_EFFECT_WALL_S` / `FOOD_EFFECT_TICKS`).

Options (pick one):

- `PhaseMachine` optional per-enter bound override used only by food flow during effect phase, or
- food-specific bound check in `food_flow` (wall/ticks constants from contract) instead of `machine.bound_hit` for effect only.

Detection `(30, 5000)` and response `(60, 10000)` already match shared `PHASE_BOUNDS`.

## 5. `driver.py` — wire + production-tick food response

- `async def run_food(self)` → `from ...food_flow import run_food_on_driver; return await run_food_on_driver(self)`.
- In `_production_tick`, when recording executor results for food scenario, treat production/reflex `set_work_priority` SUCCESS for `Cooking` / `Growing` / `Hunting` as food response (analogous to `firefighter_priority_accepted`). Catalogue `bill_add` CAPABILITY_MISSING / REJECTED as `FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE` and **continue** (not hang, not PASS).
- Reuse `_production_tick`, `_check_stall`, `cleanup_or_reset`, `observe_setup` — no second control loop.
- Survival-pack baseline save name coordination: pack uses `rimplayer_survival_pack_baseline`; solo food may use `rimplayer_scenario_food_baseline` (coordinator decides).

## 6. `commands.py` — CLI dispatch

- `qualify scenario food` → `run_food_scenario` / banner (once `food.py` exists).
- Pack command `qualify scenario survival-pack` runs food first in serial order (coordinator).

## 7. Flow ownership after hooks land

Food agent (or coordinator) should add:

- `food_flow.py` — `run_food_on_driver(self)` phased like medical/fire:
  1. baseline (no food pressure / capable cook|grow|hunt pawn)
  2. `deplete_food` setup
  3. detection via `food_pressure_detected`
  4. response via `food_response_observed` (priorities / production intents; catalogue bill_add gap)
  5. effect via `food_effect_observed` (ActionResult alone ≠ PASS; need food_days↑, meal, hunger↑, starve clear, or food job)
  6. cleanup = baseline reload only
  7. reset; `RESET_FAIL` stops suite
- `food.py` — thin `asyncio.run(ScenarioDriver(...).run_food())` entrypoint.

Harness must **not** cook, hunt, grow, haul, or restore meals. Production path only.

## 8. Defect catalogue IDs (DEFECTS.json)

| id | meaning |
|----|---------|
| `FOOD_NOT_DETECTED` | no pressure within detection bound |
| `FOOD_NO_RESPONSE` | no cook/grow/hunt priority or accepted food intent within response bound |
| `FOOD_NO_EFFECT` | response without observed food_days/meal/hunger/job effect within 90s/15000 |
| `FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE` | `bill_add` / meal-bill CAPABILITY_MISSING (catalogue + continue) |
| `BLOCKED_CAPABILITY` / `BLOCKED_API_CAPABILITY` | food-deplete extension missing → suite continues after reset |
| `SCENARIO_RESET_FAILED` | baseline reload failed → **stop suite** |

## Blockers (food track)

1. **No `food-deplete` bridge endpoint** — cannot create non-lethal food pressure safely without god-mode.
2. **No transport/driver/CLI wiring** — live solo/pack food scenario cannot run.
3. **Shared effect bound too short** — 60s/10k vs required 90s/15k for food effect phase.
4. **`food_flow.py` / `food.py` not written yet** — waiting on items 1–6 to avoid a dead import surface.

No live RimWorld, no full pytest, no Gate 9B from this track.
