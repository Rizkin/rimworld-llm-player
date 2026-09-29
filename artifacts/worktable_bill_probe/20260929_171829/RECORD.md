# Work-table save + LP-03b bill probe + FOOD-THAW-02 meal-bill path (2026-09-29)

## 1. Work-table save (Option 1, no god-mode)

- Source: disposable copy `night_wt_build_20260929_171829` of `v21_base_manualprio` (sha `6e487aef…`, unchanged after the run).
- Writes, all through `ActionExecutor` with existing allowlist entries (no new mutation, no allowlist change):
  - `set_work_priority` Construction=1 for capable colonists (Speedy has Construction disabled → `GAME_REJECTED`), restored afterwards and verified.
  - `blueprint_place` of one `FueledStove` at (120, 0, 111), rotation 0. RIMAPI `BuilderService.PlaceBlueprints` → `GenConstruct.PlaceBlueprintForBuild`: a normal player blueprint (IL in `EVIDENCE/il_rimapi_builder_blueprint.txt`). The outcome was `SUBMITTED_UNVERIFIED` because the `blueprint_place` verifier only knows walls.
- The colonists hauled steel and built it at speed 3 in 100.2 s of wall time. FueledStove was chosen because the save had 4 WoodLog (a campfire needs 20) and 1170 Steel.
- Confirmed through the documented read `GET /api/v1/map/work-tables?map_id=0` → row `{id:35200, thing_def:"FueledStove", label:"fueled stove", position:{x:120,y:0,z:111}, bills_count:0}`.
- Saved through the normal save route (`SaveManager.save` via `ActionExecutor`) as the NEW save `v21_base_worktable`. The run refused to start if the target existed.
  - sha256 `e37febb67d5118d07e4e550322ee7d2994c7d54946338c18cf5c9d8a2d1c2f12`, 6 228 743 bytes.
  - Offline verify (`SAVE_VERIFY.json`) PASS: FueledStove present with a bill stack, no blueprint/frame left, `useWorkPriorities=True`, ModsConfig/prefs exact, source base unchanged.
  - The `.rws` is not committed. Its sha is pinned in `scripts/night_run/common.py` `BASE_SAVES` and the file is in `PROTECTED_SAVES`.
- First build attempt `run_build_172814`: `NO_TERRAIN_GRID`. The world-cache path returned no terrain, so no write was sent. Fixed with a direct `GET /map/terrain` (palette + RLE, decodes fine live). That run waited 180 s on `LIVE_RUN.lock`, which another agent held.

## 2. Live runs

All runs followed the same protocol:
- Isolated profile `BOT_DISPOSABLE_TEST` with ModsConfig exact.
- Prefs `automaticPauseMode=Never`, `pauseOnLoad=False`, `runInBackground=True`.
- `LIVE_RUN.lock` created with O_EXCL and released after the game stopped.
- Disposable copy deleted afterwards; base sha unchanged; normal profile hash unchanged.
- RimWorld stopped gracefully.

Every run stayed under 10 min wall clock after the lock.

| Run | Base | Ticks/s (60 s, speed 3) | Result |
| --- | --- | --- | --- |
| `run_build_173456` | `v21_base_manualprio` | 360.0 | `BUILT_AND_SAVED` |
| `run_bill_173928` (LP-03b, pre-fix) | `v21_base_worktable` | 360.0 | add `VERIFIED_EFFECT`; update/suspend/delete `SUCCESS` + `SUBMITTED_UNVERIFIED`; readback transitions all observed |
| `run_bill_174627` (LP-03b, fresh readback) | `v21_base_worktable` | 359.3 | add/update/suspend/delete all `SUCCESS` + `VERIFIED_EFFECT` |
| `run_meal_174937` (FOOD-THAW-02 flag ON) | `v21_base_worktable` | 360.0 | all 10 checks true |

`tps_at_stop` 0.0 on the bill runs is the probe's own final pause (`VERIFIED_EFFECT`). `git_head` in the summaries is `4a1a3be`. The fresh-readback wiring was uncommitted working-tree code when the runs executed and was committed together with this record.

## 3. LP-03b: add → update → suspend → remove

- Table 35200, recipe `CookMealSimple`. Query `building_id` + `bill_id` (bill `load_id`, first bill = 0).
- Every write goes through `ActionExecutor`, with bills read back after each step.
- Captured shapes: `EVIDENCE/LIVE_SHAPES.json`.
  - `GET /api/v1/buildings/bills?building_id=` returns a list of the full `BillDto`: `load_id, recipe_def_name, recipe_label, suspended, paused, repeat_mode, repeat_count, target_count, store_mode, pause_when_satisfied, unpause_when_you_have, include_equipped, include_tainted, hp_range, quality_range, limit_to_allowed_stuff, ingredient_search_radius, allowed_skill_range, player_custom_name, allowed_materials, available_materials`.
  - `bill_add` / `bill_update` responses are the `BillDto`; `bill_suspend` / `bill_delete` responses are `null`.
  - A single-bill GET returns the `BillDto`.
- Observed transitions:
  - add: `load_id` 0 appears.
  - update: `repeat_count` 1 → 2.
  - suspend: `suspended` false → true.
  - delete: the list becomes `[]`.

Verdict: **LP-03b PASS**, all four steps `VERIFIED_EFFECT` in `run_bill_174627`.

### Verifier change (from the live-observed shape)

Before the change, update/suspend/delete could only be `SUBMITTED_UNVERIFIED`. Bills are cached per strategic poll, so a verifier-only change would have judged against stale rows. Wired end to end instead:
- `observer.refresh_readback(semantic, query=...)` does a targeted `GET /buildings/bills?building_id=` and replaces that building's rows (`raw_strategic["/api/v1/buildings/bills"][building_id]`).
- The executor reads fresh before the send (`PRE_READBACK_SEMANTICS`) and after it (`FRESH_READBACK_SEMANTICS`).
- The verifier checks by `load_id == bill_id`:
  - delete → the row is gone.
  - update/suspend → every comparable body field matches the row.
  - Anything unknown → `None`, which gives `SUBMITTED_UNVERIFIED`.
- The precheck never skips these writes.
- Offline tests use the captured row shapes: `tests/unit/test_bill_target_readback.py` (17).

## 4. FOOD-THAW-02 meal-bill path (flag ON)

The path was exercised through the real controller emitter `capability_router._increase_meal_production`. Only its `bill_add` was executed, via `ActionExecutor`; the probe never calls RIMAPI mutation routes.

- The selector picked table 35200 (only table, FueledStove).
- Wire: body `{recipe_def_name:"CookMealSimple", repeat_mode:"Forever"}`, query `{building_id:35200}`.
- A: POST sent → `SUCCESS` + `VERIFIED_EFFECT`. Identity comes from the response `load_id` 0, which was found in the bills readback.
- B: same idempotency key on a fresh arbiter → `ALREADY_SATISFIED`, no POST.
- C: after a re-poll, `meal_bill_present=True` and the emitter emits no further `bill_add`.
- D: a `CookMealFine` bill_add is refused locally by `BillAddMealRequest` (Literal `CookMealSimple`).
- The Needle meal tool is still hidden: `routed=False`, and `route_semantic_proposal` returns `[]`.
- The emitter also proposed two `set_work_priority` Cooking=1 intents. They were not sent (out of this probe's scope).

Verdict: **meal-bill controller path PASS**. Un-hiding the Needle tools needs a separate GO.

## 5. Side findings (no code change here)

- The live `/map/check-zone` shape is `{can_build, issues:{terrain,ores,buildings,zones}}` (the binary DTO, not the docs shape), so `farm.rect_is_clear` is always False live (ADR OQ-6).
- `/map/terrain` decodes with a direct GET. The OQ-7 failure lies in the `world_cache.ensure` path.
- Scripts: `scripts/` (`run_live.py`, `build_worktable.py`, `meal_probe.py`, `verify_worktable_save.py`).
