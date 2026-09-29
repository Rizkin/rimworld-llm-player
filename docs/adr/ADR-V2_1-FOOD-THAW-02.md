# ADR-V2_1-FOOD-THAW-02 — Scoped food thaw: growing-zone identity verification and deterministic meal-bill table (B-C10)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29; live acceptance pending) |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), spec §38 ("a locked domain is modified without ADR" is a global stop) |
| Locked domains | `food` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13); scoped co-touch of `hierarchy` (`planner/capability_router.py`, two functions only, §3.6) |
| Blockers | `B-REQ-SHAPE-LATENT` (growing-zone `name` dropped + "any growing zone" verifier), `B-C10` (Needle meal-bill tool without `building_id`) |
| Flag | `food_thaw_02_enabled` (`Settings`, env `FOOD_THAW_02_ENABLED`), **default OFF** |
| Evidence | commit `5216293`; `artifacts/bill_dto_fix/20260929_141421/`; `artifacts/silent_success_investigation/20260928_175443/`; `artifacts/rimapi_build_contract/20260928_161738/work/PROBE_RESULTS.json`; OQ-1 fix `artifacts/sliver_zone_fix/20260929_171928/` (§12) |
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
no data migration, no ledger schema change.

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
  (ledger) would need a schema change; deferred.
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
2. **Restart / pre-existing zones:** footprints are process memory. After a restart, or on a save whose
   zones the controller did not create in this process, every zone counts as unknown, so with > 6
   zoned cells no farm rectangle is admissible: `expand_crops` adds nothing, and day 0 creates no farm on
   a save that has a stockpile but no growing zone. That is no worse than flag OFF for second farms (HEAD
   never POSTs them) but differs for that day-0 case. Persisting footprints needs a ledger schema change
   (with OQ-2).
3. A failed `/map/zones` read leaves `state.zones = []` (`observer._apply_zones`), which reads as "no
   zones"; RIMAPI then zones only free cells. Observer is outside this change set.

- OQ-5 Persist zone footprints across restarts (ledger schema) — deferred with OQ-2.
- OQ-6 `farm.refine_farm_candidate` parses `can_create` / `occupied_cells`, which `CheckZoneResultDto`
  does not have; check-zone semantics need a live probe first. Deferred (day-0 start path, not food thaw).
- OQ-7 Live `/map/terrain` did not decode into a grid in the analyst (both FOOD-THAW-02 probes). Deferred.
