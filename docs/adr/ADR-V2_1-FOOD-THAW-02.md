# ADR-V2_1-FOOD-THAW-02 — Scoped food thaw: growing-zone identity verification and deterministic meal-bill table (B-C10)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29; live acceptance pending) |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), spec §38 ("a locked domain is modified without ADR" is a global stop) |
| Locked domains | `food` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13); scoped co-touch of `hierarchy` (`planner/capability_router.py`, two functions only, §3.6) |
| Blockers | `B-REQ-SHAPE-LATENT` (growing-zone `name` dropped + "any growing zone" verifier), `B-C10` (Needle meal-bill tool without `building_id`) |
| Flag | `food_thaw_02_enabled` (`Settings`, env `FOOD_THAW_02_ENABLED`), **default OFF** |
| Evidence | commit `5216293`; `artifacts/bill_dto_fix/20260929_141421/`; `artifacts/silent_success_investigation/20260928_175443/`; `artifacts/rimapi_build_contract/20260928_161738/work/PROBE_RESULTS.json`; OQ-1 fix `artifacts/sliver_zone_fix/20260929_171928/` (§12); default-ON blockers `artifacts/food_flag_blockers/20260929_180154/` (§13); same-cycle check-zone for `expand_crops` (§14, offline; live rerun pending) |
| Baseline | `main` @ `3976ca6` |

## 1. Context

FOOD-THAW-01 §4.5 explicitly excluded `growing_zone_create`. Commit `5216293` (bill DTO fix) left two
known food defects open.

### 1.1 Growing zone: false "already satisfied"

`src/rimplayer/verification.py` → `Verifier._already_satisfied` (HEAD):

```text
if kind == "growing_zone_create":
    wanted = args.get("name")
    return any(zone_matches_name(zone, wanted)
               or str(zone.get("type") or "") == "Zone_Growing" for zone in state.zones)
```

- The executor runs `classify_acceptance(intent, before, before)` as a precheck. With **any** growing zone
  on the map every further `growing_zone_create` is logged `ALREADY_SATISFIED` and never POSTed, even when
  it targets a different rectangle (second farm, `expand_crops`).
- `effect_observed` reuses `_already_satisfied`, so after a POST the readback is also "any growing zone":
  a POST that created nothing still reads `effect_after=True` if a farm existed (silent success).
- The name half of the check is dead: RIMAPI drops `name` for growing zones (below), so the zone is always
  labelled "Growing zone N".
- Emitters: `production._expand_crop_intent` (key `food-expand-crops:*`, plant `"Rice"`),
  `playbooks/crashlanded` day0 (`day0:farm_A`, `Plant_Potato`), `planner/capability_router._expand_crops`
  (`strategy:expand-crops:*`, `_CROP_BIAS`), harness probes (`cli.py` `probe:growing`,
  `qualification/actions.py` `qualify:growing:v1`). All send `name`.

### 1.2 B-C10: meal bill without building_id

`planner/capability_router._increase_meal_production` emits
`bill_add {recipe_def_name: CookMealSimple, repeat_mode: Forever}` with **no query**. The allowlist
(`authorization.py`, `BillAddQuery.building_id: StrictInt`, required) rejects it locally
(`AUTHORIZATION_REJECTED`). The Needle tools `increase_meal_production` / `prioritize_food_infrastructure`
are `routed=False` in `semantic_registry.py` ("hidden until bill_add allowlist accepts building_id").
The bill verifier matches `recipe_def_name` on **any** building, so a CookMealSimple bill on table A reads
as "already satisfied" for table B.

## 2. Verified game / API semantics

Source precedence per workspace rule "No guessing API". Tags: `VERIFIED_BINARY` (IL of the pinned
RIMAPI 1.10.0 DLL), `VERIFIED_LIVE_PRIOR` (earlier live probe on this machine), `VERIFIED_XML`
(RimWorld 1.5 `Data/`), `BLOCKED_NEEDS_LIVE_PROBE` (not observed; code must not depend on it for PASS).

### 2.1 Growing zone

| Fact | Tag |
| --- | --- |
| `CreateGrowingZoneRequestDto` = `MapId, PlantDef, PointA, PointB`. No `Name` field: `name` is dropped silently. | VERIFIED_BINARY |
| `MapService.CreateGrowingZone` zones the full rectangle `min..max` x/z; cells out of bounds or already in a zone (`ZoneAt != null`) are **skipped** (partial zone possible). | VERIFIED_BINARY |
| 0 usable cells → `zone.Delete()` and fail `"No free cells in the requested N-cell rectangle (...). The area likely overlaps an existing zone ..."`. | VERIFIED_BINARY |
| `ResolvePlantDef`: `GetNamedSilentFail(defName)` with `plant != null`, else label match (OrdinalIgnoreCase) or `"Plant_"+name`; none → fail `"Invalid plant definition: X"`. So `"Rice"` ≡ `"Plant_Rice"`. | VERIFIED_BINARY |
| Success returns `Ok(GetGrowingZoneById(map, zone.ID))` → `GrowingZoneDto {zone: ZoneDto, plant_def_name, plant_count, ...}`; `ZoneDto {id, cells_count, label, base_label, type}`. No cell list / positions. | VERIFIED_BINARY |
| `GET /api/v1/map/zones?map_id=0` → `{zones:[ZoneDto], areas:[...]}`; growing zone row `{id:0, cells_count:64, label:"Growing zone 1", base_label:"Growing zone", type:"Zone_Growing"}` although a name was sent; stockpile name honoured. | VERIFIED_LIVE_PRIOR |
| `GET /api/v1/map/zone/growing?map_id=0&zone_id=N` → `GrowingZoneDto` (nested `zone` without `type`). | VERIFIED_LIVE_PRIOR |
| **`GET /api/v1/map/zone/growing` ignores `zone_id`**: `MapController.GetMapGrowingZoneById` fills `zoneId` from `RequestParser.GetMapId(context)`, so it returns the zone whose id equals `map_id`. Live: `zone_id=2` returned zone 0. Never use this route for identity; identity uses `/map/zones`. | VERIFIED_BINARY + VERIFIED_LIVE (§8) |
| `Plant_Potato`, `Plant_Rice`, `Plant_Corn` exist in `Core/Defs/ThingDefs_Plants/Plants_Cultivated_Farm.xml`. | VERIFIED_XML |
| Live `POST /api/v1/map/zone/growing` response envelope `data` = `GrowingZoneDto` (`data.zone.id`, `data.zone.cells_count`, no `type`). | VERIFIED_LIVE (LP-01, §8) |
| Live partial overlap: a 64-cell rectangle overlapping an existing zone by 42 cells created a 22-cell zone; the same rectangle again → `"No free cells in the requested 64-cell rectangle (64 already belong to another zone, 0 out of bounds) ..."`. | VERIFIED_LIVE (LP-02, §8) |
| `ZoneDto` properties are exactly `Id, CellsCount, Label, BaseLabel, Type`: no cell list, no bounds. `MapService.GetMapZones` returns `MapZonesDto {Zones, Areas}`. No zone-cell read route exists in the 191-route contract. **Cell occupancy of existing zones cannot be read.** | VERIFIED_BINARY (§12, `il_rimapi_zone_methods.txt`) |
| `MapHelper.CreateStockpile`: all rectangle cells in bounds else fail; `CellRect.FromLimits(min..max)`; `AddCell` for every rectangle cell; returns `StockpileResponseDto {Success, ZoneId, Name, CellsCount, Priority, Message}`. So a stockpile's cells lie inside its submitted rectangle. | VERIFIED_BINARY (§12) |
| Stockpile success wire key `zone_id` (snake_case, like every live RIMAPI DTO). | BLOCKED_NEEDS_LIVE_PROBE (absent key = unknown footprint, §12.2) |
| `POST /builder/check-zone` → `CheckZoneResultDto {CanBuild, Issues {Terrain, Ores, Buildings, Zones: [CheckZoneIssueDto {X, Z, DefName, Label, ZoneType}]}}` (types only; `BuilderService.CheckZone` body not readable by reflection, side effects unknown, `UNKNOWN_CAPABILITIES` U4). | VERIFIED_BINARY (types) / BLOCKED_NEEDS_LIVE_PROBE (semantics) |

### 2.2 Bills / work tables

| Fact | Tag |
| --- | --- |
| `BillController.CreateBill` reads `building_id` from the **query** (`RequestParser.GetIntParameter`). | VERIFIED_BINARY |
| `BillService.CreateBill` checks, in order: recipe non-empty; `FindWorkTable` (`isinst Building_WorkTable`) else `"Building {0} not found or is not a work table"`; bill stack max 15; `RecipeDef` `GetNamed` else `"Recipe not found"`. | VERIFIED_BINARY |
| `CreateBill` does **not** check that the recipe belongs to the table's `AllRecipes` (a stove could be given any recipe). | VERIFIED_BINARY |
| `WorkTableDto {id, thing_def, label, position, bills_count}`; `BillDto {load_id, recipe_def_name, ...}`; success returns `Ok(BillDto)`. | VERIFIED_BINARY |
| `GET /api/v1/map/work-tables?map_id=0` → `200 []` on every pinned save (no work table ever built); `GET /buildings/bills` without `building_id` → 404. | VERIFIED_LIVE_PRIOR |
| `CookMealSimple` is offered by `Campfire` (`Building_WorkTable`), `ElectricStove`, `FueledStove` (`Building_WorkTable_HeatPush`); Core only. | VERIFIED_XML |
| Live `WorkTableDto` row `{id:int, thing_def:str, label:str, position:{x,y,z}, bills_count:int}` (FueledStove id 35200 on `v21_base_worktable`). | VERIFIED_LIVE (LP-03a, §8.1) |
| Live `bill_add` success returns the full `BillDto` (first bill `load_id` 0); `GET /buildings/bills?building_id=` returns a list of the same `BillDto`; `bill_update` returns `BillDto`, `bill_suspend`/`bill_delete` return `null`. | VERIFIED_LIVE (LP-03b, §8.1) |

## 3. Decision

All behaviour below is active **only** when `food_thaw_02_enabled` is true. With the flag OFF every
touched function returns exactly what HEAD returns (golden test §5.1).

### 3.1 Flag plumbing

- `config.Settings.food_thaw_02_enabled: bool = False`.
- New pure module `src/rimplayer/food_thaw.py`: process-wide switch (`food_thaw_02_enabled()`,
  `set_food_thaw_02_enabled()`), constants and pure helpers. No RIMAPI calls, no I/O.
- `cli._runtime` applies the setting once at start-up (the runtime every controller command uses).

### 3.2 Growing zone: stop sending `name`, restrict `plant_def`

- Emitters build the body through `food_thaw.growing_zone_body(...)`. OFF: the HEAD body (including
  `name`). ON: `{map_id, point_a, point_b, plant_def}`; `production` sends `"Plant_Rice"` instead of
  `"Rice"` (equivalent per `ResolvePlantDef`, and an exact defName).
- Authorization ON: `growing_zone_create` validates against `GrowingZoneCreateWireRequest`
  (`extra="forbid"`, strict, `plant_def: Literal["Plant_Potato","Plant_Rice","Plant_Corn"]` required, no
  `name`). A body with `name` or another plant fails locally (`AUTHORIZATION_REJECTED`). OFF: unchanged
  `GrowingZoneCreateRequest`.

### 3.3 Growing zone: verify by identity, never "any growing zone"

- `Verifier.note_response(intent, data)` (new; executor calls it after a transport success, before the
  after-observe). ON only. Parses `data.zone.id` (int, not bool, ≥ 0), `data.zone.cells_count`,
  `data.plant_def_name` from the `GrowingZoneDto` success shape (§2.1). Stores the zone id per
  `intent_id` and per `idempotency_key` (bounded maps, 256 entries, FIFO eviction). OFF: no-op.
- Precheck (`_already_satisfied`) ON: true only if **this idempotency key** previously produced zone id
  Z and `/map/zones` still lists Z as `Zone_Growing` with `cells_count > 0`. Other growing zones are
  ignored. After a process restart the memory is empty → the POST goes out and RIMAPI's own "No free
  cells" refusal (§2.1) stops a duplicate (REJECTED, visible, not silent).
- Acceptance ON (DESIGNATION): `SUCCESS` iff the identified zone is in the after read (`Zone_Growing`,
  `cells_count > 0`). Identity source: the response id; fallback when the response did not parse:
  exactly one `Zone_Growing` id present after and absent before (two fresh reads). No identity →
  `ACCEPTED_PENDING` (never `SUCCESS`).
- Effect ON: response identity known → true/false from `/map/zones` membership; unknown → `None`
  (`SUBMITTED_UNVERIFIED`), never "any growing zone".

### 3.4 B-C10: deterministic table choice (controller, never the model)

- `food_thaw.select_meal_bill_table(state) -> int | None`, pure: rows of
  `raw_strategic["/api/v1/map/work-tables"]` with `thing_def ∈ {ElectricStove, FueledStove, Campfire}`
  (VERIFIED_XML), integer non-bool `id > 0`, `bills_count < 15` when present as int; rank
  ElectricStove > FueledStove > Campfire, then lowest id. No match → `None`.
- `food_thaw.meal_bill_present(state)`: a `CookMealSimple` bill row whose observer-tagged `building_id` is
  one of those allowlisted tables.
- `capability_router._increase_meal_production` ON: Cooking labour as before; bill only when a table is
  selected and no meal bill is present; `args.query = {"building_id": <selected id>}`, key
  `strategy:meal-bill:<id>`. No table → labour only. Needle never supplies or sees the id: the tool has
  no id/coord argument and the id comes from the observer's own read.
- Authorization ON: `bill_add` body validates against `BillAddMealRequest` (`recipe_def_name:
  Literal["CookMealSimple"]`) — closes the unrestricted recipe DefName (RIMAPI does not check
  recipe-vs-table, §2.2). `BillAddQuery.building_id: StrictInt` stays required.
- Verifier ON: `bill_add` already-satisfied only for the **same** `building_id` + recipe;
  `note_response` stores `load_id`; effect true iff a bill row with that `load_id` on that building is
  read back, else `None` (bills are a strategic read and may be stale right after the POST; absence is
  never proof).

### 3.5 B-C10: the tool stays hidden

`increase_meal_production` and `prioritize_food_infrastructure` keep `routed=False` even with the flag ON.
Reasons: (1) the selector's input rows (LP-03a) and the bill success path (LP-03b) have never been
observed live — every pinned save has zero work tables, so shipping a routed tool would claim a live
contract nobody has seen; (2) RIMAPI accepts any recipe on any work table, so the thing_def allowlist is
the only guard and needs one live proof; (3) un-hiding changes the Needle catalogue (hierarchy domain,
catalogue hash re-pin). Un-hiding requires LP-03a/LP-03b PASS on a save with a stove plus a separate GO.

### 3.6 Scoped hierarchy co-touch

`planner/capability_router.py`: `_expand_crops` (body via helper) and `_increase_meal_production`
(selector) only, flag-gated, byte-identical OFF. `semantic_registry.py`, catalogue, validators and
Needle schema are **not** changed.

### 3.7 Permitted change set

| File | Change |
| --- | --- |
| `src/rimplayer/config.py` | `food_thaw_02_enabled: bool = False` |
| `src/rimplayer/food_thaw.py` (new) | switch, constants, `growing_zone_body`, `select_meal_bill_table`, `meal_bill_present`, response parsers |
| `src/rimplayer/models.py` | `GrowingZoneCreateWireRequest`, `BillAddMealRequest` (new DTOs, `extra="forbid"`) |
| `src/rimplayer/authorization.py` | flag-gated request model for `growing_zone_create` / `bill_add` |
| `src/rimplayer/verification.py` | flag-gated identity verification, `note_response` |
| `src/rimplayer/executor.py` | one `note_response` call after transport success |
| `src/rimplayer/production.py`, `playbooks/crashlanded.py`, `cli.py`, `qualification/actions.py` | growing-zone body via helper |
| `src/rimplayer/planner/capability_router.py` | §3.6 |
| `tests/unit/test_food_thaw_02.py`, `tests/unit/food_thaw_02_corpus.py`, `tests/fixtures/food_thaw_02_flag_off_golden.json` | tests |

Out of scope: day0's own `bill_add` table pick (already sends `building_id`; RIMAPI rejects non-tables),
growing-zone update/plant change, stockpiles, qualification harness verify callbacks, fire files
(`reflexes.py`, `arbiter.py`, `work_policy.py`, `state.py`), `loop.py`.

## 4. Ownership (ADR-006 fields)

| Field | Value |
| --- | --- |
| Owner | `production` / day0 / Commander router emit `ActionIntent` only; `ActionExecutor` is the single writer |
| Mutations | `POST /api/v1/map/zone/growing` (`growing_zone_create`), `POST /api/v1/buildings/bills/add` (`bill_add`), both already allowlisted; no new route |
| Effect proof | zone id from response ↔ `/map/zones`; bill `load_id` ↔ `/buildings/bills?building_id` |
| Model exposure | none new; no raw ids, coordinates, routes or DefNames reach Needle/cloud |
| Loops | none added; maps bounded (256) |

## 5. Tests

1. `test_food_thaw_02.py::test_flag_off_corpus_matches_golden` — `food_thaw_02_corpus.build_corpus()`
   (verifier rows, authorization rows, router/emitter outputs) with the flag OFF equals
   `tests/fixtures/food_thaw_02_flag_off_golden.json`, generated from HEAD `3976ca6` code **before** any
   change.
2. Growing zone ON: body has no `name`; `name` / unknown plant → `AUTHORIZATION_REJECTED`; precheck not
   satisfied by an unrelated growing zone; executor with mocked transport returning `GrowingZoneDto`
   → `SUCCESS` + `EFFECT_VERIFIED` only when that id is read back; response id absent from readback →
   no success; unparseable response + exactly one new zone → identity by diff; same key re-run after
   success → `ALREADY_SATISFIED`; key memory bounded.
3. B-C10 ON: selector ranking/tie-break/bills_count/bool-id/foreign-def rows; router emits query
   `building_id` from the selector, none without a table, none when a meal bill exists on an allowed
   table; tool still hidden (`route_semantic_proposal` → `[]`); recipe allowlist; per-building
   verifier; `load_id` effect via mocked executor.

## 6. Rollback

Set `FOOD_THAW_02_ENABLED=false` (the default) → HEAD behaviour. Full rollback: revert the commit(s);
no data migration. §13 adds one additive ledger table (`zone_footprints`), ignored with the flag OFF.

## 7. Re-lock condition

`food` returns to `LOCKED` for anything outside §3.7 (as amended by §12.6) as soon as this change lands.
Flipping the default to ON requires LP-01 PASS (§8, met: 356.7 ticks/s), an operator answer to OQ-1
(met: §12) and a separate GO; §12.8 lists what is still recommended first. Un-hiding the meal tool
requires LP-03a/LP-03b PASS.

## 8. Live re-evidence

Run `artifacts/food_thaw_02/20260929_150226/` (2026-09-29, `run_live.py`, reusing `scripts/night_run/`
launch/TPS/stop). `LIVE_RUN.lock` acquired without waiting and released after the game stopped; isolated
profile `BOT_DISPOSABLE_TEST`; ModsConfig order exact; prefs `automaticPauseMode=Never`,
`pauseOnLoad=False`, `runInBackground=True`; RIMAPI DLL sha pinned; disposable copy of
`v21_base_manualprio` (base sha unchanged before/after, copy deleted, never saved); normal profile hash
unchanged; 140.5 s wall clock after the lock. **Ticks/s 356.7** (60.4-s window at speed 3, gate PASS);
359.9 at stop.

| Step | Result |
| --- | --- |
| A — real Commander emitter `expand_crops` (flag ON) → `growing_zone_create` | wire body `{map_id, point_a, point_b, plant_def: Plant_Rice}` (no `name`); response `GrowingZoneDto` zone id 2, 22 cells; `/map/zones` lists id 2 `Zone_Growing`; `SUCCESS` + `VERIFIED_EFFECT` |
| B — same idempotency key, fresh arbiter | `ALREADY_SATISFIED` by identity (zone 2), no POST, outcome `UNCHANGED` |
| C — new key, same rectangle | RIMAPI "No free cells …" → `REJECTED` / `GAME_REJECTED` (visible) |
| D — HEAD verifier (flag OFF) on the live zones, new key | `ALREADY_SATISFIED` (bug reproduced: any growing zone satisfies) |

Verdict **LP-01 PASS**, **LP-02 observed** (partial zone, see OQ-1). `/map/work-tables` → `[]` again, so
LP-03a/LP-03b stay `NOT_EXERCISED_NO_WORKTABLE` and the meal tool stays hidden (§3.5).

### 8.1 LP-03a / LP-03b / B-C10 on `v21_base_worktable` (2026-09-29)

Record `artifacts/worktable_bill_probe/20260929_171829/RECORD.md`. New base save `v21_base_worktable.rws`
(sha `e37febb6…`) was built with no god-mode: allowlisted `blueprint_place` (FueledStove) through
`ActionExecutor` on a disposable `v21_base_manualprio` copy, colonists built it at normal speed, then
saved through the normal save route. Same lock/profile/ModsConfig/prefs protocol as §8.

| Run | Ticks/s | Result |
| --- | --- | --- |
| LP-03b (bill add → update → suspend → delete, query `building_id`+`bill_id`, fresh bills readback) | 359.3 | all four `SUCCESS` + `VERIFIED_EFFECT` (earlier run without the fresh readback: update/suspend/delete `SUBMITTED_UNVERIFIED`) |
| B-C10 meal path, flag ON (controller `_increase_meal_production`) | 360.0 | table 35200 selected; one `bill_add` `CookMealSimple` `VERIFIED_EFFECT` (load_id 0 read back); same key `ALREADY_SATISFIED` no POST; emitter re-poll emits nothing; `CookMealFine` refused locally; Needle meal tool still `routed=False` |

Verdict **LP-03a PASS**, **LP-03b PASS**, **B-C10 controller path PASS**. The meal tool stays hidden;
un-hiding still needs its own GO (§3.5).

## 9. Open questions

- OQ-1 Partial zones — **RESOLVED 2026-09-29 (user GO), §12.** Candidates exclude known zone footprints
  and must keep a worst-case free-cell floor; the executor refuses any `growing_zone_create` rectangle
  below that floor before sending. A partial zone that still gets created (stale read) keeps the
  §3.3 rule: `SUCCESS` if the identified zone has `cells_count > 0`.
- OQ-2 Identity survives restarts only through RIMAPI's own overlap refusal. A persisted key→zone map
  (ledger) would need a schema change; deferred. **Partly addressed 2026-09-29 (§13):** zone
  *footprints* are persisted per save identity (the idempotency key→zone map itself is still not).
- OQ-3 Day0's `bill_add` picks "stove" from `/map/buildings`; should it use the selector? Deferred
  (NORMAL domain, already sends `building_id`).
- OQ-4 Qualification harness `_grow_verify` still accepts any growing zone (harness only, not the
  controller). Deferred.

## 10. Consequences

- With the flag ON a second farm is requested instead of silently skipped only when its rectangle is
  provably clear enough (§12); the result is `SUCCESS` only with a zone-id readback.
- The Needle meal tool remains unavailable; the router path is ready and tested offline.
- `name` is no longer sent for growing zones (it was dropped by RIMAPI anyway).

## 11. Implementation record

- Code exactly within §3.7. The golden corpus was regenerated from a detached worktree at `3976ca6`
  and matched the pre-generated fixture (modulo line endings), then the thawed code reproduced it with
  the flag OFF.
- `tests/unit/test_food_thaw_02.py`: 40 tests (mocked transport, no network).
- Gates vs the working-tree baseline at `3976ca6`: ruff 0 → 0; mypy 11 → 11 (same 3 files);
  pytest 0F/1984P/2S → 0F/2025P/1S (total +40 = the new tests; one fixture/environment-dependent
  skip in another area ran instead of skipping);
  `scripts/check_project_state.py` PASS.

## 12. OQ-1 resolution — no sliver growing zones (user GO 2026-09-29)

Evidence: `artifacts/sliver_zone_fix/20260929_171928/` (IL dump, live run, CLOSEOUT).

### 12.1 Root cause

- `map_analyst.py` `MapAnalyst.analyze` (HEAD l.106-107) builds `farm_A` / `farm_B` from
  `farm.growable_cells(cache)` (terrain only) and never reads `state.zones`. `_farm_candidate`
  (HEAD l.136-183) returns `valid=True` for any rectangle of growable terrain (`"validated fertile
  non-water cells"`, l.177-183), or for the raw 8×8 window when the terrain grid is not decoded
  (l.146-155, the path the live probes actually took). Zone occupancy is not part of candidate
  validity at all.
- HEAD masked it: `production._expand_crop_intent` returns early when any growing zone exists
  (`_has_growing_zone`, l.357), and the flag-OFF verifier precheck (`_already_satisfied`, "any growing
  zone") turns every further `growing_zone_create` into `ALREADY_SATISFIED` before a POST. §3.3 removed
  the verifier mask with the flag ON, so the router's `_expand_crops` (`capability_router.py` l.152,
  first `valid` farm) POSTed the overlapping `farm_A`, and RIMAPI zoned only the 22 free cells (§2.1).
- The day-0 "refine" (`farm.refine_farm_candidate`, `day0_start.py` only) reads `can_create` /
  `occupied_cells` from `POST /builder/check-zone`; the DTO has `CanBuild` / `Issues.Zones` instead
  (§2.1), so `rect_is_clear` can never be true on the documented shape. Out of this change set (OQ-6).

### 12.2 Data available (no guessing)

`/map/zones` rows carry `cells_count` but no cells (VERIFIED_BINARY). Exact per-cell overlap is
therefore **not readable** from any documented or saved shape in the planning path; check-zone lists
zone cells per issue but its semantics / side effects are unverified and it is a routed mutation
(executor-only, not usable from the analyst or router). The most conservative documented signal is:

- **Own footprints (exact bound):** growing and stockpile creation only zone cells inside the submitted
  rectangle (VERIFIED_BINARY). When a create succeeds, `Verifier.note_response` (flag ON) records
  `(map_id, zone_id) → rectangle` in `food_thaw.ZONE_FOOTPRINTS` (bounded 256, FIFO). Zone id: growing
  `data.zone.id` (VERIFIED_LIVE), stockpile `data.zone_id` (property VERIFIED_BINARY; an absent key
  records nothing, i.e. stays unknown).
- **Unknown zones (worst case):** every `/map/zones` row whose id has no recorded footprint is assumed to
  lie entirely inside the candidate rectangle (`cells_count` summed; a row without an integer
  `cells_count` makes the whole rectangle occupied).

`free_lower_bound(rect) = (area − cells inside own footprints) − min(that, unknown zoned cells)`.

### 12.3 Rule and threshold

A growing-zone rectangle is admissible iff
`free_lower_bound ≥ max(36, ceil(0.90 × area))` (`GROWING_ZONE_MIN_FREE_CELLS = 36`,
`GROWING_ZONE_MIN_FREE_PERCENT = 90`, integer arithmetic).

- **0 overlap where the data allows:** own footprint cells are removed from the growable set before the
  rectangle search, so a candidate never overlaps a known zone.
- **90 %:** unknown zones cannot be placed, so an exact 0 would forbid any farm on a map with any unknown
  zone. RIMAPI zones exactly the free cells, so a ≥ 90 % free lower bound guarantees the created zone is
  ≥ 90 % of the rectangle the analyst chose (at most 6 unknown zoned cells for the 8×8 window).
- **36 cells:** a design floor, not a game fact: the smallest square (6×6) at or above half of the
  analyst's 8×8 (64-cell) farm window. The recorded 22-cell sliver fails it; the old `MIN_FARM_CELLS = 9`
  (3×3) would not. The rectangle search itself now uses 36 as its minimum, so a smaller free patch falls
  through to the analyst's existing nearby-window search instead of being submitted.

### 12.4 Behaviour (flag ON only)

- `MapAnalyst.analyze` → `_zone_free_farm_candidate`: growable minus own footprints, largest rectangle
  ≥ 36 in the 8×8 window, else the existing 16×16 nearby window; then the admissibility check. Failing
  candidates are `valid=False` with reason `"zone overlap: free-cell lower bound F < N"`. Consumers
  already take the first `valid` farm (`capability_router._expand_crops`, `production`, day0), so the
  next valid candidate or none is chosen. Bounded: 2 candidates × 2 windows, no retries.
- Creation-path guard: `ActionExecutor` calls `Verifier.local_refusal(intent, before)` after local
  authorization; for `growing_zone_create` below the floor on the fresh `before` read it persists
  `REJECTED` / category `GROWING_ZONE_FREE_AREA_BELOW_MIN` / outcome `REJECTED_PRECONDITION` and sends
  nothing. This covers every emitter (router, production, day0, harness probes).
- No new route, DTO, allowlist entry or semantic; no coordinates or ids reach Needle / cloud.

### 12.5 Flag gating

Gated under `food_thaw_02_enabled`. With the flag OFF the HEAD verifier mask means no second growing
zone is ever POSTed, day-0 stockpile and farm come from one analysis and are disjoint by construction,
and §5.1 pins flag-OFF byte identity (golden corpus). The change alters candidate validity and adds a
refusal path, so it is a behaviour change of the thawed path, not a pure bug fix of HEAD. Flag OFF:
`analyze`, `note_response`, the executor and the golden corpus are unchanged (tests pin it).

### 12.6 Change set (amends §3.7)

| File | Change |
| --- | --- |
| `src/rimplayer/food_thaw.py` | constants, rectangle helpers, `ZoneFootprints`, `zone_occupancy`, `growing_rect_admissible`, `growing_rect_refusal` |
| `src/rimplayer/map_analyst.py` | flag-ON `_zone_free_farm_candidate` (emits candidates only; no RIMAPI) |
| `src/rimplayer/verification.py` | `note_response` records footprints; `local_refusal` |
| `src/rimplayer/executor.py` | one `local_refusal` check after authorization |
| `tests/unit/test_sliver_zone_fix.py` (new), `tests/unit/test_food_thaw_02.py` | 21 new tests; existing ON tests use an 8×8 rectangle and known GROW/STOCK footprints so the guard admits them |

### 12.7 Evidence

- Offline: `test_sliver_zone_fix.py` replays `artifacts/food_thaw_02/20260929_150226/zone_probe.json`:
  flag OFF reproduces `farm_A` = x125..132 z122..129 valid; flag ON rejects it (free lower bound 0 < 58)
  and `farm_B`, router emits no `growing_zone_create`; with the old farm footprint (42-cell overlap)
  known, `farm_A` moves to a disjoint 96-cell rectangle and the guard admits it; the recorded body is
  refused before send (no transport call) with or without known footprints.
- Live (`run_live.py` + `sliver_probe.py`, reusing `scripts/night_run/`): `LIVE_RUN.lock` acquired
  without waiting, released after a graceful quit; `BOT_DISPOSABLE_TEST`; ModsConfig exact 8-mod order;
  prefs `automaticPauseMode=Never`, `pauseOnLoad=False`, `runInBackground=True` before and after; RIMAPI
  DLL sha pinned; disposable copy of `v21_base_manualprio` (base sha unchanged, copy deleted); normal
  profile hash unchanged; 140.3 s after the lock. **Ticks/s 360.0** (60.45-s window, gate PASS; 360.0 at
  stop). Zones before: growing id 0 (64), stockpile id 1 (36), both unknown footprints (100 unknown
  cells). `farm_A` (x124..131 z124..131) and `farm_B` invalid (free lower bound 0 < 58); router emitted no
  `growing_zone_create`; the recorded sliver body → `REJECTED` / `GROWING_ZONE_FREE_AREA_BELOW_MIN`,
  0 mutations sent; `/map/zones` after = before (no new zone, so no sliver). Verdict **PASS**.
  Not exercised live after the fix: an admitted rectangle creating a full zone (§12.8).
- Live probes ran on the analyst's "terrain grid unavailable" path (`decode_terrain_grid` returned no
  grid for the live `/map/terrain` payload), so terrain was not checked there either; recorded as OQ-7.

### 12.8 Default-ON status

OQ-1 no longer blocks. §7 now needs only the separate GO. Recommended before flipping:

1. **LP-04 fresh-map day-0 with the flag ON:** day 0 creates the stockpile and then the farm; the farm is
   admitted only if the stockpile footprint was recorded from `zone_id` in the stockpile response (wire
   key unobserved). If the key differs, the day-0 farm is refused visibly (`REJECTED`), not silently.
2. **Restart / pre-existing zones** (restart part **RESOLVED §13**; pre-existing zones partly, §13.7):
   footprints are process memory. After a restart, or on a save whose
   zones the controller did not create in this process, every zone counts as unknown, so with > 6
   zoned cells no farm rectangle is admissible: `expand_crops` adds nothing, and day 0 creates no farm on
   a save that has a stockpile but no growing zone. That is no worse than flag OFF for second farms (HEAD
   never POSTs them) but differs for that day-0 case. Persisting footprints needs a ledger schema change
   (with OQ-2).
3. A failed `/map/zones` read leaves `state.zones = []` (`observer._apply_zones`), which reads as "no
   zones"; RIMAPI then zones only free cells. Observer is outside this change set. **RESOLVED §13.3.**

- OQ-5 Persist zone footprints across restarts (ledger schema) — deferred with OQ-2. **RESOLVED §13.2.**
- OQ-6 `farm.refine_farm_candidate` parses `can_create` / `occupied_cells`, which `CheckZoneResultDto`
  does not have; check-zone semantics need a live probe first. Deferred (day-0 start path, not food thaw).
  **RESOLVED §13.4.**
- OQ-7 Live `/map/terrain` did not decode into a grid in the analyst (both FOOD-THAW-02 probes). Deferred.
  **RESOLVED §13.5** (probe artefact, not a controller defect).

## 13. Default-ON blockers: persisted footprints, fail-closed zone reads, check-zone (user GO 2026-09-29)

Evidence: `artifacts/food_flag_blockers/20260929_180154/` (`RECORD.md`, IL dump, two live runs). The
default stays OFF; flipping it needs its own GO (§7, §13.7).

### 13.1 Save identity (how the ledger tells saves apart)

The ledger identifies a controller process by `run_id` (`runs` table) and a timeline by
`(save_name, world_seed, starting_tile, map_id)`; actions carry `run_id` / `timeline_id` / `map_id` /
`world_seed` / `starting_tile`. `world_seed` only comes from the save's config file and is often None, and a
run id changes on every restart, so neither can key footprints. `food_thaw.save_identity(state)` is
`"map_seed=<seed>;tile=<starting_tile>"`, both read live (`/maps` home-map `seed`,
`/world/player/settlements` tile via `poll_config`). If either is missing the identity is None: footprints
stay in memory only and nothing is persisted or reloaded. Two copies of the same save share an identity;
the reconciliation in §13.2 is what protects that case (a copy loaded at an older tick fails
`tick_before_creation`; a copy whose zone was deleted fails `zone_absent`).

### 13.2 Persisted footprints (OQ-5)

- Table `zone_footprints` (ledger `SCHEMA`, `CREATE TABLE IF NOT EXISTS`, additive like every other
  ledger table): `seq`, `save_identity`, `map_id`, `zone_id`, `zone_type`, `x0 z0 x1 z1`, `created_tick`,
  `source`, `created_at`; `UNIQUE(save_identity, map_id, zone_id)`. Bounded to the newest 256 rows per
  identity (same bound as memory). Methods `load_zone_footprints`, `save_zone_footprint`,
  `delete_zone_footprint`.
- `ActionExecutor.__init__` attaches the ledger as the footprint store only with the flag ON (the ledger
  instance is already there; `cli.py` is not touched). `food_thaw` does no I/O except through that
  injected store.
- Write: a successful `growing_zone_create` / `stockpile_create` records `(map_id, zone_id) → submitted
  rectangle` with zone type and the `before` read's game tick (`Verifier.note_response` gets the state).
- Reload: on the first footprint use under an identity (`ZoneFootprints.sync`), the rows of that identity
  are loaded; an identity change clears memory first, so another save's footprints never apply.
- Reconciliation (`footprint_invalid_reason`, only on a successful `/map/zones` read): drop and delete the
  row when the id is absent (`zone_absent`), the game tick is before the footprint's creation tick
  (`tick_before_creation`: older copy / rollback), the live type differs (`type_mismatch`), or
  `cells_count` is missing or exceeds the rectangle area (`cells_exceed_rect`). A zone may lose cells and
  keep its footprint (it never gains cells outside the rectangle through the controller). Deleting only
  ever makes the bound more conservative.

### 13.3 Failed zone read fails closed

`ColonyState.zones_read_failed` (new, default False). Flag ON, `observer._apply_zones` sets it when the
`/map/zones` payload is not a list (None, `{"zones": null}`, other shapes); `zones` stays `[]` as in HEAD.
Flag ON consumers: `zone_occupancy` returns an unbounded unknown count (every rectangle occupied), the
analyst marks both farm candidates invalid (`"zone read failed: admitting no farm"`), check-zone evidence
is neither recorded nor applied, footprints are not reconciled (no deletion on a failed read), and the
executor's §12.4 guard refuses any `growing_zone_create` before sending. Flag OFF: the field stays False.

### 13.4 Check-zone (OQ-6)

`BuilderService.CheckZone` (raw IL, `EVIDENCE/il_builderservice_checkzone.txt`) is read-only. Per cell:
terrain row if the terrain lacks `TerrainAffordanceDefOf.Heavy`, ore rows (`def.mineable`), building rows.
Then per `Zone_Growing` / `Zone_Stockpile` it adds **one** `Issues.Zones` row for the first zone cell inside
the rectangle and leaves that zone's cell loop; other zone classes are ignored. `CanBuild` = all four
lists empty. Live shapes (both runs, RIMAPI 1.10.0):

```json
{"can_build": false,
 "issues": {"terrain": [], "ores": [{"x": 97, "z": 125, "def_name": "Limestone", "label": "limestone"}],
            "buildings": [{"x": 111, "z": 109, "def_name": "Wall", "label": "wall"}],
            "zones": [{"x": 133, "z": 128, "def_name": "Zone_Growing", "label": "Growing zone 1",
                       "zone_type": "Growing"}]}}
```

Run 2 returned 2 zone rows for a 64-cell and a 36-cell zone inside the window. The first reading of the
IL had assumed one row per cell; run 2 contradicted it and the code below was corrected before commit.

- Parser `food_thaw.check_zone_result`: strict (`can_build` bool, all four issue lists, zone rows with
  int `x`/`z` and str `def_name`/`label`); anything else is None and never "clear". Flag ON,
  `farm.rect_is_clear` = `can_build` and every issue list empty; flag OFF keeps the HEAD parser.
- Evidence (`note_check_zone`, via `Verifier.note_response` for `zone_validate`, flag ON, bounded 32,
  valid 2500 ticks): the checked rectangle, the live zone ids its rows name (matched on label + type;
  duplicate labels count every candidate; an unmatched row or a row outside the rectangle discards the
  evidence), the `/map/zones` signature, tick and save identity.
- `zoned_cells_upper_bound(state, rect)`: for a rectangle inside fresh evidence, unlisted zones have no
  cell in it; a listed zone counts its footprint cells in the rectangle, or its whole `cells_count` when
  the footprint is unknown. Stale when a seen zone changed type / `cells_count`, when a zone was added
  without a valid footprint, on another identity, on a failed read, or when a non growing/stockpile zone
  exists (check-zone cannot see it).
- `growing_rect_admissible` uses the larger of the §12.2 lower bound and `area − zoned upper bound`.
- `refine_farm_candidate` shrinks to at least 36 cells (flag ON) instead of `MIN_FARM_CELLS`;
  `day0_start._refine_farms` also refines candidates the analyst marked `"zone overlap"` (flag ON), so the
  day-0 check-zone can admit a rectangle the worst case refused.

**Admission tighter?** No per-cell zoned count or free-cell count exists in any RIMAPI shape (ZoneDto has
none, check-zone gives zone presence only), so the 36 / 90 % threshold is unchanged. Check-zone makes
admission more precise: an empty `zones` list proves 0 growing/stockpile cells (admits rectangles the worst
case refused, e.g. run 1's full 64-cell farm); a listed zone keeps its full count; non-overlapping unknown
zones drop out. Buildings, ores and terrain issues now also block `rect_is_clear`.

### 13.5 OQ-7 (terrain grid)

Both runs took the grid path: `WorldCache.ensure` with `map_id` 0 decoded 250×250, direct reads with the
default timeout and with 60 s took 0.03–0.04 s. `GET /map/terrain` without `map_id` →
`API_FAILURE` "Required parameter 'map_id' was not found or is empty" (run 2). The §8/§12 probes called
`poll_strategic` (whose `WorldCache.ensure` uses `state.map_id`) before any `/maps` read, so `map_id` was
None. The controller (`cli.py`, `day0_start.py`) calls `poll_config` first. Probe artefact; no code change.

### 13.6 Live evidence

Same protocol as §12.7 (lock, `BOT_DISPOSABLE_TEST`, exact ModsConfig and prefs before/after, RIMAPI DLL
sha, disposable `v21_base_worktable` copy with base sha `e37febb6…` unchanged and copy deleted, normal
profile hash unchanged, graceful quit). Run 2 waited 180 s for another agent's lock.

| Run | Ticks/s | Result |
| --- | --- | --- |
| run1 | 358.3 (357.3 at stop) | **(b)** check-zone shape captured; clear 8×8 → `rect_is_clear` True; zones/buildings unchanged after the call. **(c)** admitted farm x140..147 z104..111 → zone id 2, 64 cells = area, `SUCCESS` / `VERIFIED_EFFECT`. **(a)** footprint row persisted; restart (new process, same SQLite) reloaded 1 row, reconciled (kept), same rectangle refused `GROWING_ZONE_FREE_AREA_BELOW_MIN`. Caveat: also refused without the footprint (100 cells of two pre-existing, unknown zones), so the decisive with/without difference is offline only |
| run2 | 359.2 (360.0 at stop) | zone-row shape captured (one row per zone). Exposed the per-cell misreading: the analyst admitted farm_A x124..131 z119..126, which overlaps growing zone 1. No sliver: the refine check-zone listed the zone (candidate invalid) and farm_B was refused before send (evidence expired); 0 growing-zone POSTs, zones unchanged. Nothing created, so (a)/(c) not re-exercised |

Run 1's decisions hold under the corrected code (an empty `zones` list gives bound 0 either way); run 2's
farm_A, farm_B and the refine rectangle are refused under it. Both are pinned by offline replays of the
captured responses (`tests/fixtures/check_zone_live_response.json`). The corrected code was not run live
(task limit: two runs).

### 13.7 Default-ON status (replaces §12.8; superseded by §14.9)

Resolved: restart loses footprints (§13.2), failed zone read (§13.3), OQ-6 (§13.4), OQ-7 (§13.5).
Still blocking or recommended before a GO:

1. **LP-04 fresh-map day-0, flag ON** — unchanged from §12.8.1: the stockpile footprint needs the
   `zone_id` key in the stockpile-create response, never observed live.
2. **Pre-existing zones on the steady-state path.** Zones the controller did not create stay "unknown"
   (worst case: inside every rectangle). Only a fresh check-zone of a containing rectangle lifts that, and
   `zone_validate` is issued only by the day-0 refine. So on a save like `v21_base_worktable`,
   router / production `expand_crops` still admits no farm (run 1 reload: refused). Fix options (need a
   decision): emit a `zone_validate` intent for the chosen candidate one cycle before
   `growing_zone_create`, or accept "no second farm" on such saves.
3. **Evidence lifetime** is 2500 ticks (~7 s at speed 3); the check and the create must land in the same
   decision cycle, as in the day-0 refine.
4. **Corrected check-zone semantics are offline-proven only** (§13.6); a live re-run of admission with a
   listed zone is recommended.
5. Footprint reconciliation cannot see a zone that lost cells and regained the same count elsewhere
   (only possible through a non-controller writer; the AFK controller is the only zone writer).

### 13.8 Change set (amends §3.7 / §12.6)

| File | Change |
| --- | --- |
| `src/rimplayer/food_thaw.py` | `save_identity`, `ZoneFootprint`, `ZoneFootprintStore`, reconciled/persisted `ZoneFootprints`, `CheckZoneResult` / `check_zone_result` / `check_zone_clear`, check-zone evidence, `zoned_cells_upper_bound`, failed-read handling in `zone_occupancy` |
| `src/rimplayer/ledger.py` | `zone_footprints` table + 3 methods |
| `src/rimplayer/state.py` | `zones_read_failed` |
| `src/rimplayer/observer.py` | flag-ON `zones_read_failed` in `_apply_zones` (no RIMAPI write) |
| `src/rimplayer/executor.py` | flag-ON store attach; passes `before` to `note_response` |
| `src/rimplayer/verification.py` | `note_response(intent, data, state)`: footprints with type/tick, check-zone evidence |
| `src/rimplayer/map_analyst.py` | zoned upper bound + failed-read refusal in `_zone_free_farm_candidate` |
| `src/rimplayer/farm.py` | flag-ON `rect_is_clear` parser; refine minimum 36 |
| `src/rimplayer/day0_start.py` | flag-ON refine of `"zone overlap"` candidates |
| `tests/unit/test_food_flag_blockers.py` (new), `tests/fixtures/check_zone_live_response.json` (new) | 43 tests |

No new route, DTO, allowlist entry or semantic; nothing reaches Needle / cloud. Flag OFF: observer,
verifier, executor, analyst, farm and day-0 behave as HEAD (golden corpus unchanged, tests pin it); the only
flag-independent change is the empty additive `zone_footprints` table. Rollback: flag OFF (the table is
ignored) or revert; no data migration.

### 13.9 Gates

ruff 0 → 0; mypy 11 → 11 (same 3 files); pytest 0F/2069P/2S → 0F/2147P/2S (+43 from this change, the rest
from concurrent work in the tree); `scripts/check_project_state.py` PASS.

## 14. Same-cycle check-zone admission for `expand_crops` (4a + 4b, user GO 2026-09-29)

Decision on §13.7.2 / §13.7.3. Offline only; the live check-zone rerun is a follow-up task. The default stays
OFF (§7).

### 14.1 Decision

- **4a:** before an `expand_crops` `growing_zone_create` executes, the controller runs a check-zone of exactly
  that rectangle in the same decision cycle. A clear, fresh result lifts the "unknown zone" worst case (§12.2)
  for that rectangle only.
- **4b:** when the check cannot positively clear the rectangle (failure, timeout, unparseable shape, stale
  result, any non-empty issue list), the create is refused before send. On a save where no candidate clears,
  `expand_crops` adds no farm.

### 14.2 Check-zone is a POST, so it stays on the executor path

The brief described check-zone as a GET read. Discovery says otherwise: `POST /api/v1/builder/check-zone` in
`artifacts/rimapi_live/endpoints.json` and in the build contract (`NORMALIZED_ENDPOINTS.json`, class
`UNKNOWN`, "allowlisted as zone_validate"). `Transport` decides read vs write by method (`READ_METHODS =
{GET, HEAD}`), so a POST is a single-attempt write request with no read retry, and the allowlist holds it as
`AllowedMutation(POST, /api/v1/builder/check-zone, ZoneCheckRequest, {"zone_validate"})` (`extra="forbid"`,
integer points). The IL shows no side effect (§13.4), but the brief's rule ("add it to the read registry only if
discovery documents a GET read") excludes the observer read path. The check therefore runs as a
`zone_validate` intent through `ActionExecutor` (authorization, ledger row, transport), exactly like the day-0
refine. Observer unchanged; no new route, DTO, allowlist entry or semantic.

### 14.3 Where the check happens

- **Router** `capability_router._expand_crops` (flag ON): offers up to 2 farm candidates in analyst order
  (`farm_A`, then `farm_B` as the same-cycle fallback) that are `valid` or invalid only by `"zone overlap"`
  (`food_thaw.growing_zone_checkable`, the same rule as the day-0 refine). `"zone read failed"` and empty
  candidates are never offered. Keys stay `strategy:expand-crops:<name>`. Flag OFF: first valid farm, as HEAD.
- **Controller** `farm.GrowingZoneCheckGate` (new): `GameLoop` builds one per decision cycle in its main
  execution pass, only with the flag ON. `prepare()` runs right before each `expand_crops` create
  (`food_thaw.expand_crops_create`: flag ON, `growing_zone_create`, key prefix `strategy:expand-crops:` or
  `food-expand-crops:`): it executes a `zone_validate` of exactly the create's rectangle (key
  `food-check-zone:<intent_id>`, `IMMEDIATE`), then the create executes. `note_result()` records an accepted
  create.
- **Executor** `Verifier.local_refusal` → `food_thaw.rect_check_refusal` for `expand_crops` creates, before the
  §12 floor. It covers every caller, so a create that arrives without a gate (qualification driver, replay,
  harness) is refused (`GROWING_ZONE_CHECK_MISSING`). Day-0 (`day0:farm_A`) and harness probe keys are not
  `expand_crops` and keep the §12/§13 rules only.

### 14.4 Bounds

- At most `GROWING_ZONE_CHECKS_PER_CYCLE = 2` checks per cycle; a third `expand_crops` create gets no check and
  is refused.
- Once an `expand_crops` create returns `SUCCESS` / `ACCEPTED_PENDING`, the remaining ones of that cycle are not
  executed (`skipped_farm_created_this_cycle`), so the fallback never adds a second farm in the same cycle.
- Per-save cooldown: the first check of a cycle opens a `GROWING_ZONE_CHECK_COOLDOWN_TICKS = 7500` window keyed
  by save identity (§13.1). Cycles starting inside it issue no check, so their creates are refused. 7500 (three
  in-game hours) is a design value, not a game fact.
- No check when the arbiter would answer the create without a POST (deferred, already satisfied, circuit open).
- One POST per check, no retry; bounded memories (32 rectangle results, 32 cooldown keys).

### 14.5 Freshness and admission

`note_rect_check` (via `Verifier.note_response` for `zone_validate`) stores per `(map_id, rectangle)`: status,
game tick, save identity, zone signature (`/map/zones` id → type, `cells_count`). The gate stores `failed` when
the executor returns anything but `SUCCESS` or no response data. A create is admitted iff:

1. a record exists for exactly its rectangle and map;
2. same save identity and `0 <= age <= 2500` ticks (`CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS`);
3. status clear: the strict live shape, `can_build` true, all four issue lists empty, and a zone list
   check-zone can see completely (only `Zone_Growing` / `Zone_Stockpile` rows, successful read);
4. at create time the zone read succeeded and the zone signature is unchanged.

Admission consumes the record, so every create needs its own check. The §12 floor still runs afterwards and
passes (the same response gives a zoned bound of 0, §13.4).

### 14.6 Reason categories (ledger `category`, outcome `REJECTED_PRECONDITION`, nothing sent)

| Category | When |
| --- | --- |
| `GROWING_ZONE_CHECK_MISSING` | no check of this rectangle (budget, cooldown, caller without gate, evidence consumed) |
| `GROWING_ZONE_CHECK_STALE` | older than 2500 ticks, tick went back, other save, zone added/changed, or failed zone read at create time |
| `GROWING_ZONE_CHECK_FAILED` | executor result not `SUCCESS` (API refusal, network failure / timeout, unparseable envelope, capability missing, circuit open), unparseable data, or a zone class check-zone cannot see |
| `GROWING_ZONE_CHECK_NOT_CLEAR` | parsed, but `can_build` false or any issue row (terrain, ores, buildings, zones) |

The gate also logs `growing zone check <decision> key=<key>` (`checked:<status>`, `check_budget_exhausted`,
`check_cooldown`, `skipped_farm_created_this_cycle`).

### 14.7 Flag OFF

The gate is not built, the router takes the HEAD path, `local_refusal` / `note_response` return early. The
golden corpus (§5.1) is unchanged and passes.

### 14.8 Tests

`tests/unit/test_growing_zone_check_gate.py` (new, 29 tests, scripted transport with the captured live
responses): clear live shape → `farm_A` admitted, fallback skipped; `farm_B` admitted when `farm_A` is listed;
zones issue refused; live buildings / ores / terrain / `can_build` false refused; API failure, timeout,
unparseable envelope, HEAD shape, missing issue list, null data, invisible zone class refused; stale (TTL, tick
back, zone added, zone changed, other save, failed read) refused; executor refuses without a check (also on an
empty map); evidence consumed; 2 checks per cycle; per-save cooldown; day-0 create needs no check; flag OFF
inert; run-2 `farm_A` (x124..131 z119..126, overlapping growing zone 1) refused with the captured row, and the
refine rectangle refused with its own captured response. Existing tests: `_gz` helpers in
`test_food_thaw_02.py`, `test_sliver_zone_fix.py`, `test_food_flag_blockers.py` now use a non-`expand_crops`
key (they test identity / floor rules); two sliver router tests now expect both candidates offered and refused
without a check.

### 14.9 Default-ON status (replaces §13.7)

Resolved: §13.7.2 (pre-existing zones on the steady-state path: 4a/4b), §13.7.3 (check and create in the same
cycle by construction). Still before a GO:

1. ~~**LP-04 fresh-map day-0, flag ON**.~~ Done 2026-09-29, §14.13.2: stockpile `zone_id` key observed, both
   day-0 footprints persisted under a live identity; new finding on the day-0 farm (§14.13.2, item 4).
2. ~~**Live rerun of §14** (follow-up task; also covers §13.7.4).~~ Done 2026-09-29, §14.12: clear and not-clear
   cases PASS through the real `GameLoop`; the footprint row was **not** persisted there (§14.12, item 7;
   fixed in `40dac67`, live PASS §14.13.1).
3. Footprint reconciliation blind spot (§13.7.5, unchanged).
4. Callers other than `GameLoop` that execute router / production intents build no gate, so their
   `expand_crops` creates are refused `GROWING_ZONE_CHECK_MISSING` with the flag ON (fail closed).
5. Buildings, ores and terrain rows also block (§13.4), so a colony whose two candidate windows each hold a wall
   or a non-heavy terrain cell gets no farm from `expand_crops` (4b by design).

### 14.10 Change set (amends §3.7 / §12.6 / §13.8)

| File | Change |
| --- | --- |
| `src/rimplayer/food_thaw.py` | §14 constants, `expand_crops_create`, `growing_zone_checkable`, `body_rect`, rectangle check records, `rect_check_refusal`, cooldown |
| `src/rimplayer/farm.py` | `GrowingZoneCheckGate` (issues `zone_validate` through the executor) |
| `src/rimplayer/verification.py` | `note_response` records the rectangle check; `local_refusal` applies `rect_check_refusal` to `expand_crops` creates |
| `src/rimplayer/planner/capability_router.py` | `_expand_crops` flag ON: up to 2 checkable candidates (§3.6 scope) |
| `src/rimplayer/loop.py` | flag-ON gate around the main execution pass (two hunks: import, loop) |
| `tests/unit/test_growing_zone_check_gate.py` (new); `test_food_thaw_02.py`, `test_sliver_zone_fix.py`, `test_food_flag_blockers.py` | §14.8 |

No new route, DTO, allowlist entry or semantic; nothing reaches Needle / cloud (the router tool keeps its
single `crop_bias` argument). Rollback: flag OFF or revert; no data migration.

### 14.11 Gates

ruff 0 → 0; mypy 11 → 11 (same 3 files); pytest 0F/2200P/2S → 0F/2229P/2S (+29 new; the baseline already
counts a concurrent agent's uncommitted tests; one baseline failure in `test_phase2_fix_monitoring_cadence.py`
was `inspect.getsource` reading `loop.py` while it was being edited mid-run, and passes on a clean run);
`scripts/check_project_state.py` PASS.

### 14.12 Live record: §14 through the real `GameLoop` (pre-night checks 2026-09-29)

Evidence `artifacts/pre_night_checks/20260929_185231/` (`run1_zone_meal/`, `run1c_zone_notclear/`, each with
`EVIDENCE_SUMMARY.json`, `TRACE.jsonl`, controller ledger, `CLOSEOUT.json`; scripts in `scripts/`). Both runs:
disposable copy of `v21_base_worktable` (sha `e37febb6…2f12` before and after, copy deleted),
`BOT_DISPOSABLE_TEST` profile, exact 8-mod order and prefs before and after, normal profile hash unchanged,
`runtime/LIVE_RUN.lock` taken and released, game stopped cleanly. Controller: `python -m rimplayer run
--local-ai` (`cli.main` → `cmd_run` → `GameLoop.run`) with `food_thaw_02_enabled` and `needle_meal_bill_enabled`
ON, real Needle 16L, cloud / council / commitments / monitoring / fire OFF, `--needle-interval-hours 2`.
Test setup (in the controller process, no controller file changed): one `expand_crops` semantic proposal
(`crop_bias=rice`) appended to `final_proposals` after the real planner ran, so router → gate → executor are
the production path. Run 1c also put a 3×3 stockpile inside the pending rectangle through the harness's own
`ActionExecutor` (allowlisted `stockpile_create`, source `test_setup`) while the controller waited before its
check.

| Run | ticks/s | Verdict |
| --- | --- | --- |
| `run1_zone_meal` | 359.5 pre | clear case PASS; cooldown PASS; not-clear not exercised |
| `run1c_zone_notclear` | 360.0 pre / 360.1 post | not-clear case PASS (twice); clear fallback PASS; ≤2 checks per cycle PASS |
| `run1a_harness_crash` | — | harness `TypeError` in the trace hook; kept for the record, no verdict |

1. **Check right before the create, same rectangle.** Every create was preceded by a `zone_validate` with key
   `food-check-zone:<create intent_id>` of exactly its rectangle. Tick gaps (ledger): 561 (run 1), 1093, 1128,
   552 (run 1c), all ≤ 2500.
2. **Clear case.** Run 1 cycle 1: `farm_A` x107..114 z137..144 (analyst: invalid only by "zone overlap: free-cell
   lower bound 0 < 58") → gate `checked:clear` → `growing_zone_create` `SUCCESS` / `VERIFIED_EFFECT`, new zone
   `Growing zone 2` `cells_count` 64 = 8×8 → `farm_B` `skipped_farm_created_this_cycle`. Run 1c: `farm_B` x95..110
   z115..121 → `checked:clear` → `SUCCESS` / `VERIFIED_EFFECT`, 112 cells = 16×7. One growing-zone POST per run.
3. **Not-clear case.** Run 1c cycle 1: `farm_A` x123..130 z119..126 → check-zone `issues.zones` = `Growing zone 1`
   (129,126) and the seeded stockpile (125,121), `issues.buildings` = `AncientWarspiderRemains` (131,117) →
   `checked:not_clear` → create `REJECTED` `GROWING_ZONE_CHECK_NOT_CLEAR` / `REJECTED_PRECONDITION`, nothing sent,
   no zone. Cycle 2: same `farm_A` rectangle checked again (cooldown had expired), rejected again the same way.
   The rectangle was already blocked without the seed (it overlaps pre-existing `Growing zone 1`, whose
   footprint the analyst does not know, plus a building), so this is the §13.7.2 case the gate exists for.
4. **Bounds.** Run 1c cycle 1 used exactly 2 checks (`farm_A` not clear, `farm_B` clear; gate counter 1 → 2).
   Run 1 cycle 2 (about 5400 ticks after the first check, inside the 7500-tick window): `farm_B` →
   `check_cooldown` → `REJECTED` `GROWING_ZONE_CHECK_MISSING`, no check, no POST.
5. **Check-zone is read-only.** Read-only `GET /map/zones` and `/map/buildings` right before and after each of the
   4 checks: zone list and building count (28) identical.
6. **Day-0 unaffected.** Day-0 `set_work_priority` rows `SUCCESS` / `VERIFIED_EFFECT` in both runs; no Day-0 row
   carries a `GROWING_ZONE_CHECK_*` category.
7. **Finding: footprint row not persisted under `GameLoop` attach.** `zone_footprints` stayed empty in both
   runs. The gate logged `identity=None`: `cmd_run` → `ensure_playing_colony` attaches to a playing colony
   without `Observer.poll_config`, so `map_seed` / `starting_tile` stay unset and `food_thaw.save_identity`
   returns None, which by design (§13.1) disables persistence and reload. The footprint is still recorded in
   process memory, and the per-save cooldown is keyed by None for that process. Persistence was proven only
   by the probe path that calls `poll_config` (§13). Not fixed here: adding `poll_config` to the attach path
   also changes `map_id` / `starting_tile` for other `GameLoop` users (`_map_fingerprint`) and needs its own
   change. Open before default-ON. **Resolved 2026-09-29** (`40dac67`, live PASS §14.13.1).
8. **Observed key reuse.** Router keys are `strategy:expand-crops:<farm name>` across cycles. After a `SUCCESS`,
   a later `farm_A` with a different rectangle is `ALREADY_SATISFIED` with no check and no POST (run 1 cycle 2).
   After `NOT_CLEAR`, the same bad rectangle is re-checked each cycle outside the cooldown (run 1c), spending one
   of the 2 checks. Pre-existing behaviour, bounded; recorded for the default-ON review.

### 14.13 Live record: overnight campaign 2026-09-29 (attach identity fix, LP-04)

Both runs: `BOT_DISPOSABLE_TEST` profile, exact 8-mod order and pinned prefs before and after, base saves and
normal profile hash unchanged, `runtime/LIVE_RUN.lock` taken and released, RimWorld stopped, disposable copy
deleted. Controller `python -m rimplayer run --local-ai` with `food_thaw_02_enabled` ON (env only; default not
flipped), real Needle 16L, cloud / council / commitments / monitoring / fire OFF.

#### 14.13.1 §14.12 item 7 fix: save identity under `GameLoop` attach

Fix `40dac67`: `demo_start._attach_config` calls `Observer.poll_config()` when `ensure_playing_colony` attaches
to a playing colony (before `_set_speed`); a failed config read logs a warning and keeps the attach and the
memory-only fallback. +5 tests (`tests/unit/test_attach_save_identity.py`).

Live `artifacts/zone_footprint_attach/20260929_210809/` on a `v21_base_worktable` copy, 360.0 ticks/s pre and
post, **PASS**:

1. Controller A: `footprints_sync identity=map_seed=16622162;tile=61450 store=true`; `farm_A` check-zone not
   clear (refused, nothing sent), `farm_B` clear → `growing_zone_create` `SUCCESS` / `VERIFIED_EFFECT` zone 2;
   `zone_footprints` row seq 1 persisted with that identity.
2. Controller A stopped, controller B started on the same running game: `footprints_sync reload_count=1 size=1
   rects={"0:2": [95,115,110,121]}` (row reloaded from the ledger), then a new `farm_A` rectangle
   (x136..143 z133..140) clear → zone 3 `VERIFIED_EFFECT`, row seq 2 persisted.

#### 14.13.2 LP-04 fresh-map day-0, flag ON

Live `artifacts/lp04_fresh_day0/20260929_215622/` (`CLOSEOUT.json`, `TRACE.jsonl`, ledger). No operator, no
dev mode: the harness made `demo_start.should_start_new_colony` return True once, so `ensure_playing_colony`
took its new-colony branch and `Lifecycle` sent the allowlisted `start_game` (`POST /api/v1/game/start`,
source `lifecycle`, key `start:backgammon:100781`, Randy / Medium / 250 map). Everything after that was the
unchanged `GameLoop`. 359.6 ticks/s pre (loaded base), ~359 ticks/s in-run (tick 15773 → 25254 in 26.4 s),
360.0 post on the fresh map. Controller stopped by the harness 60 s after both day-0 zones were traced (95 s).
**PASS** on the two §12.8.1 questions:

1. **Stockpile response carries `zone_id`.** Day-0 `stockpile_create` response
   `{"zone_id": 0, "name": "stockpile_A", "cells_count": 36, "priority": 0, "success": true, …}`,
   `VERIFIED_EFFECT`.
2. **Footprints persisted on a fresh colony.** `footprints_sync identity=map_seed=16622162;tile=100781
   store=true` before the first create; `zone_footprints` rows seq 1 `Zone_Stockpile` zone 0
   (132,153)–(137,158) and seq 2 `Zone_Growing` zone 1 (146,153)–(153,159), both `source=created` with that
   identity. `map_seed` equals the `v21_base_worktable` value (same world seed); the identity still differs by
   tile.
3. **Day-0 farm admitted.** Day-0 `growing_zone_create` (`Plant_Potato`) `SUCCESS` / `VERIFIED_EFFECT`, zone 1.
4. **Finding: day-0 farm under the §12.3 threshold.** The same cycle's router `expand_crops` `farm_A` had the
   same rectangle (8×7 = 56 cells); its check-zone returned `can_build=false`, `issues.buildings` =
   `AncientMiniWarwalkerRemains` (145,157), `zones=[]`, so it was refused `GROWING_ZONE_CHECK_NOT_CLEAR`, nothing
   sent. The day-0 create of that rectangle is not gated by check-zone (§14, "Day-0 unchanged") and the §12
   free-area guard counts zones only, so it was sent and made a 50-cell zone (89 % of 56, below
   max(36, 90 %)). A partial day-0 farm is not a sliver, but the day-0 path and the steady-state path disagree
   on the same rectangle. Recorded for the default-ON review; no change made.
