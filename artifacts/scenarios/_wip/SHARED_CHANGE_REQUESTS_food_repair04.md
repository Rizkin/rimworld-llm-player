# SHARED_CHANGE_REQUESTS — food (FINAL-SURVIVAL-REPAIR-04 Track A)

Track A ownership: `food_helpers.py`, `food_flow.py` classification, `production.py` food path (no filter change this round), food unit tests.
Medical untouched — live 20260923T111509Z shows food `set_work_priority` SUCCESS (doctor not blocked).

## Frozen live evidence

Immutable: `artifacts/scenarios/20260923T111509Z/survival-pack/food/`

| Metric | Value |
|--------|-------|
| functional | `FOOD_NO_EFFECT` |
| classification (offline) | `FOOD_ACTION_SPAM_NO_JOB` |
| food_action_count | 32 (Cooking/Growing/Hunting PASS) |
| firefighter_action_count | 32 (same tick noise; work omitted on executor rows) |
| production `tree_harvest` / `safe_hunt` / `bill_add` | **0** |
| Need meal source | yes (no stove) |
| meals / raw / food_days | 0 / 0 / 0 |
| hunger | fell (0.30 → 0.15) |
| job_labels_seen | `[]` |
| colonists | 2 (Elsbeth rescue/downed, Eduard idle + medical letter) |

Artifact does **not** include plant rows or a huntable wild-animal payload. Pen-needed tame animal IDs exist in alerts only. No proof that production dropped a reachable harvest/hunt target — so Track A did **not** change the production candidate filter.

## Track A done (owned)

- Productive-progress split: response may be priority; effect needs food job / harvest / hunt / inventory / hunger.
- `classify_food_effect_miss` → `FOOD_ACTION_SPAM_NO_JOB` when priorities fire with zero productive progress.
- `food_flow` attaches classification on effect-bound / stall miss.
- Tests: spam stays `FOOD_NO_EFFECT` + spam class; one job/harvest sets progress; Growing incap emits nothing (existing); third free pawn food while patient owned; doctor free after tend (existing).

## Shared requests

### 1. Observer — harvestable plants still never reach production

Same gap as FIX-02: `observer.py` omits live `GET /api/v1/map/plants` (20k+ rows). `production.production_intents` only harvests from `resources.stored.plants` or rare raw_strategic plants. Live run emitted **zero** `tree_harvest`.

**Request (coordinator / observer owner):** scoped ripe/harvestable plant query with a hard row cap, **or** ensure stored plant rows production reads are actually filled on observe. Do not re-enable unbounded `/map/plants`.

Without that, live food with no stove / no raw / no observed plants+huntable animals remains effect-miss with `FOOD_ACTION_SPAM_NO_JOB` — do not spawn food and do not treat priority SUCCESS as PASS.

### 2. Optional — driver records `work` on executor_results

Executor result rows omit `work`, so Firefighter and food priorities are indistinguishable offline without `food_action_count`. Coordinator may persist `work` on the result dict in `driver.py` — not required for Track A classification when `food_action_count` is present.

## Not requested

- No `combat*`, `temperature*`, `power*`, bridge, `survival_pack` edits from Track A.
- No live RimWorld / survival-pack rerun from Track A (coordinator after M001–M005).
