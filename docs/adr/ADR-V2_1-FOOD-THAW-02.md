# ADR-V2_1-FOOD-THAW-02 — Scoped food thaw: growing-zone identity verification and deterministic meal-bill table (B-C10)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29; live acceptance pending) |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR), ADR-V2.1-007 (silent success is a first-class defect), spec §38 ("a locked domain is modified without ADR" is a global stop) |
| Locked domains | `food` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13); scoped co-touch of `hierarchy` (`planner/capability_router.py`, two functions only, §3.6) |
| Blockers | `B-REQ-SHAPE-LATENT` (growing-zone `name` dropped + "any growing zone" verifier), `B-C10` (Needle meal-bill tool without `building_id`) |
| Flag | `food_thaw_02_enabled` (`Settings`, env `FOOD_THAW_02_ENABLED`), **default OFF** |
| Evidence | commit `5216293`; `artifacts/bill_dto_fix/20260929_141421/`; `artifacts/silent_success_investigation/20260928_175443/`; `artifacts/rimapi_build_contract/20260928_161738/work/PROBE_RESULTS.json` |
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

### 2.2 Bills / work tables

| Fact | Tag |
| --- | --- |
| `BillController.CreateBill` reads `building_id` from the **query** (`RequestParser.GetIntParameter`). | VERIFIED_BINARY |
| `BillService.CreateBill` checks, in order: recipe non-empty; `FindWorkTable` (`isinst Building_WorkTable`) else `"Building {0} not found or is not a work table"`; bill stack max 15; `RecipeDef` `GetNamed` else `"Recipe not found"`. | VERIFIED_BINARY |
| `CreateBill` does **not** check that the recipe belongs to the table's `AllRecipes` (a stove could be given any recipe). | VERIFIED_BINARY |
| `WorkTableDto {id, thing_def, label, position, bills_count}`; `BillDto {load_id, recipe_def_name, ...}`; success returns `Ok(BillDto)`. | VERIFIED_BINARY |
| `GET /api/v1/map/work-tables?map_id=0` → `200 []` on every pinned save (no work table ever built); `GET /buildings/bills` without `building_id` → 404. | VERIFIED_LIVE_PRIOR |
| `CookMealSimple` is offered by `Campfire` (`Building_WorkTable`), `ElectricStove`, `FueledStove` (`Building_WorkTable_HeatPush`); Core only. | VERIFIED_XML |
| Live `WorkTableDto` row shape (`id`, `thing_def`, `bills_count` keys and value types). | BLOCKED_NEEDS_LIVE_PROBE (LP-03a) |
| Live `bill_add` success path and `GET /buildings/bills` row shape (`load_id`). | BLOCKED_NEEDS_LIVE_PROBE (LP-03b) |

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

`food` returns to `LOCKED` for anything outside §3.7 as soon as this change lands. Flipping the default
to ON requires LP-01 PASS (§8, met: 356.7 ticks/s), an operator answer to OQ-1 and a separate GO;
un-hiding the meal tool requires LP-03a/LP-03b PASS.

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

## 9. Open questions

- OQ-1 Partial zones: RIMAPI zones only the free cells. Should a partial zone (`cells_count` < area)
  count as success? Current decision: yes if `cells_count > 0` (the zone exists; the game sows it).
  Live (§8): the MapAnalyst `farm_A` candidate is marked valid although 42 of its 64 cells already belong
  to "Growing zone 1", so the thawed path created a 22-cell sliver. Before the default flips ON, decide
  whether candidates should exclude zoned cells (`map_analyst.py`, outside this change set) or whether
  the emitter should skip rectangles that overlap a known zone.
- OQ-2 Identity survives restarts only through RIMAPI's own overlap refusal. A persisted key→zone map
  (ledger) would need a schema change; deferred.
- OQ-3 Day0's `bill_add` picks "stove" from `/map/buildings`; should it use the selector? Deferred
  (NORMAL domain, already sends `building_id`).
- OQ-4 Qualification harness `_grow_verify` still accepts any growing zone (harness only, not the
  controller). Deferred.

## 10. Consequences

- With the flag ON a second farm is actually requested instead of silently skipped; the result is
  `SUCCESS` only with a zone-id readback.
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
