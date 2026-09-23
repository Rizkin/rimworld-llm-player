# SHARED_CHANGE_REQUESTS — food (PRE50 Track B)

Track B ownership: `production.py`, `food_helpers.py`, `food_flow.py` legend, focused food tests.
No edits to shared files (`observer.py`, `reflexes.py`, `state.py`, `loop.py`, `executor.py`, `ledger.py`, `config.py`, `cli.py`).
Combat FROZEN. Live B034 deferred to coordinator. Do not spawn food via harness for effect.

## Immutable artifact

`artifacts/scenarios/20260923T121015Z/survival-pack/food/`

| Metric | Value |
|--------|-------|
| functional | `FOOD_NO_EFFECT` |
| classification | `FOOD_ACTION_SPAM_NO_JOB` |
| food_action_count | 39 (all `set_work_priority`) |
| production `tree_harvest` / `safe_hunt` | **0** |
| meals / raw / food_days | 0 / 0 / flat ~1.08 |
| hunger | fell (0.31 → 0.20) |
| job_labels_seen | `[]` (`current_job` NOT_EXPOSED) |
| baseline | Hunter weapon alert targets `[217]` only; 3 colonists |

## Root cause (first break)

1. **Priority spam, not production:** reflexes emitted Cooking/Growing/Hunting `set_work_priority` repeatedly; RESPONSE OK, EFFECT miss.
2. **Cooking preferred without stove:** `cooking_infrastructure_available` returned True when buildings were empty (no stove evidence).
3. **Hunt blocked colony-wide:** one pawn on "Hunter lacks suitable weapon" disabled Hunting for everyone and suppressed `safe_hunt` even when `/map/animals` is already polled.
4. **Harvest starved of targets:** observer never fills plant rows production reads (`/map/plants` intentionally omitted; `resources.stored.plants` empty).

## Track B done (owned, offline)

- Require observed meal building for Cooking path.
- Per-pawn weapon-alert hunting; other pawns + animals → `safe_hunt`.
- Skip already-desired work priority (==1); fall through once, then emit nothing.
- Candidate order: harvest → hunt → cook(feasibility) → expand_crops → plant_fast_crop.
- `FOOD_BLOCKED_NO_FEASIBLE_SOURCE` when nothing feasible (no infinite priority loop).
- Layer split: `FOOD_RESPONSE` / `FOOD_PRODUCTIVE_PROGRESS` / `FOOD_EFFECT`.
- Growing skipped under `NO_PRACTICAL_FARMING`.
- Focused tests: `tests/unit/test_scenario_food.py` **33 passed**.

## Shared requests

### 1. Observer — scoped harvestable plants (blocks live EFFECT)

Same gap as FIX-02 / REPAIR-04: `observer.py` omits live `GET /api/v1/map/plants` (20k+ rows stall). Production harvests only from `raw_strategic["/api/v1/map/plants"]` or `resources.stored.plants`.

**Request:** scoped ripe/harvestable plant query with a hard row cap (or populate stored plant rows used by production). **Do not** re-enable unbounded `/map/plants`.

Without this, harvest path stays empty when animals are absent / all hunters weapon-blocked.

### 2. Optional — reflexes already-desired short-circuit

Track B now skips priority==1 inside `food_priority_works_for_pawn` (called by reflexes). No reflexes edit required unless coordinator wants the same guard for Firefighter / non-food works.

### 3. Optional — verification `set_work_priority` already-satisfied

Executor/arbiter already returns `ALREADY_SATISFIED` after idempotency. Coordinator may add verifier already-at-desired for `set_work_priority` so SUCCESS is not counted before arbiter — not required for Track B offline PASS.

### 4. Live B034 (coordinator)

One live food microcheck: shortage setup → detect → productive candidate (`safe_hunt` or scoped harvest) → physical progress → food effect. Harness must not create the food. Run once. Freeze Food only after PASS.

## Not requested

- No `combat*`, Gate 9B, full pack / soak, Needle/cloud, vector RAG.
- No shared-file patches from this agent.
- No live RimWorld run from Track B.
