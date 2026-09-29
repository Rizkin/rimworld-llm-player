# FOOD-THAW-02 default-ON blockers — evidence record (2026-09-29)

Task: fix the two blockers that keep `food_thaw_02_enabled` default OFF (persisted zone footprints; OQ-6
check-zone parser). The default was NOT flipped. ADR: `docs/adr/ADR-V2_1-FOOD-THAW-02.md` §13.

## Binary evidence

`EVIDENCE/il_builderservice_checkzone.txt` — raw IL of `RIMAPI.Services.BuilderService::CheckZone`
(RIMAPI 1.10.0 DLL, sha pinned by night_run), dumped with `scripts/ildump/` (System.Reflection.Metadata).
Read-only: no mutation calls. Per cell of the rectangle: terrain row if the terrain lacks
`TerrainAffordanceDefOf.Heavy`; ore rows (`def.mineable`, dedup); building rows. Then for each
`Zone_Growing` / `Zone_Stockpile` in `zoneManager.AllZones`: the first cell of `zone.cells` inside the
rectangle becomes ONE `Issues.Zones` row `{X, Z, DefName = zone.GetType().Name, Label, ZoneType}` and the
cell loop is left (`IL_042C List.Add` → `IL_0432 br.s IL_0441` → `leave.s`). `CanBuild` = all four lists
empty. The first reading of this dump (before run 2) missed the `br.s IL_0441` exit and assumed one row per
cell; run 2 contradicted it live and the code was corrected (see below).

## Live runs (`scripts/run_live.py` + `scripts/ffb_probe.py`, flag ON, reusing `scripts/night_run/`)

Both runs: `LIVE_RUN.lock` (O_CREAT|O_EXCL) acquired, released after the game fully stopped; isolated
profile `BOT_DISPOSABLE_TEST`; ModsConfig exact 8-mod order and prefs (`automaticPauseMode=Never`,
`pauseOnLoad=False`, `runInBackground=True`) before and after; RIMAPI DLL sha pinned; disposable copy of
`v21_base_worktable` (base sha `e37febb6…` identical before/after, copy deleted, never saved); normal
profile hash unchanged; graceful quit.

| Run | Lock wait | Wall after lock | Ticks/s (window / at stop) | Summary verdict |
| --- | --- | --- | --- | --- |
| run1 | 0 s | 148.6 s | 358.3 / 357.3 | a PASS, b PASS, c PASS |
| run2 | 180 s (other agent's run) | 169.4 s | 359.2 / 360.0 | all FAIL / NOT_EXERCISED (see below) |

### run1

- Survey check-zone x104..152 z72..120 (colonist centre ±24): `{can_build: false, issues: {terrain: [],
  ores: [], buildings: [29 rows {x, z, def_name, label}], zones: []}}`; `/map/zones` and building count
  unchanged after the call (read-only). The two pre-existing zones (x113..134 z123..130, located read-only
  from the base save with `runtime/scratch_ffb/zone_cells_peek.py`) lie outside the window.
- The empty `zones` list proves farm_A x140..147 z104..111 holds no growing/stockpile cell. Refine
  check-zone on that rect: `{can_build: true, issues: {…all empty}}` → `rect_is_clear` True.
- Router `expand_crops` → `growing_zone_create` → zone id 2, `cells_count` 64 = rect area,
  `SUCCESS` / `VERIFIED_EFFECT` (verdict c). Footprint persisted: SQLite `zone_footprints` row
  `map_seed=16622162;tile=61450`, zone 2, x140..147 z104..111, created_tick 459088.
- Reload phase (new process, same SQLite, game untouched): 1 row reloaded before any write, reconciled
  against `/map/zones` (kept, 0 dropped); the created rect asked again → refused
  `GROWING_ZONE_FREE_AREA_BELOW_MIN` with the persisted footprint (verdict a). Caveat: the same rect is
  also refused without it, because the two pre-existing zones (100 cells) stay unknown; the decisive
  with/without difference is proven offline only (`test_reloaded_footprints_decide_the_second_admission`).

### run2

- Survey widened to ±36 (x78..150 z75..147) to cover the pre-existing zones. Live zone-row shape:
  `{x, z, def_name, label, zone_type}`; only 2 rows for the 64-cell growing zone and the 36-cell stockpile
  → one row per overlapping zone (matches the IL once read correctly).
- Consequence under the pre-fix code (per-cell reading): the analyst admitted farm_A x124..131 z119..126
  (bound "0 zoned cells"), which overlaps growing zone 1 (x127..134 z123..130). No sliver resulted: the
  day-0 refine's own check-zone listed zone 1 → candidate invalid; the router's farm_B was refused before
  send (`REJECTED_PRECONDITION`, the survey evidence had expired: 2500-tick limit); 0 growing-zone POSTs,
  zones after = before. The run therefore created nothing, so a/c/a2/c2 could not pass.
- OQ-7: `GET /map/terrain` without `map_id` → `API_FAILURE` "Required parameter 'map_id' was not found
  or is empty"; with `map_id` 0 (cache, default timeout, 60 s) → 250×250 decoded in 0.03 s.

## Code after run2

`food_thaw.py` now treats check-zone as zone-overlap evidence: an empty `zones` list proves zero
growing/stockpile cells in the rectangle; a row keeps its zone's whole `cells_count` (or its footprint
cells) in the bound; unlisted zones drop out. The bounding-box "survey" was removed (impossible from one
row per zone). Offline replays of all three captured live responses are in
`tests/unit/test_food_flag_blockers.py` (fixture `tests/fixtures/check_zone_live_response.json`): run1
still admits the farm that was created full size; run2's farm_A / farm_B and the refine rect are refused.
No third live run (task limit: 2).

`scripts/ffb_probe.py` is kept as it ran (it imports the pre-fix name `exact_zoned_cells` and has survey
steps); it is a record, not a runnable harness for the current code.
