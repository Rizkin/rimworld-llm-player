# SHARED_REQUESTS_APPLIED — FIX-02 Track E

Coordinator applied shared requests once before offline gate / live pack.

## Temperature (required)

| Request | Status | Change |
| --- | --- | --- |
| `driver.py` count reflexes `goto` + `seek_temperature_safety` as `temperature_production_response` | APPLIED | `_production_tick`: on PASS_RESULTS set `temperature_production_response`, `temperature_safety_goto_accepted`, bump `temperature_action_count` |
| REPORT field `temperature_safety_goto_accepted` | APPLIED | Temperature REPORT.md lines include goto + construction flags |

## Food

| Request | Status | Notes |
| --- | --- | --- |
| Observer scoped plant feed / stored plants | NOT_APPLIED | Outside coordinator ownership (`observer.py`); unbounded `/map/plants` remains forbidden; track A food filter already offline-complete |
| Optional driver food-producing tightening | NOT_APPLIED | Optional; Track A left RESPONSE vs EFFECT separation intentional |
| Hunter weapon equip on food path | NOT_APPLIED | Out of food ownership; day0/combat equip not wired into food reflexes |
| Breaker fallthrough glue (offline gate) | APPLIED | `food_priority_works_for_pawn(..., refused_works=)` + reflexes pass refused so cook refusal falls through to hunt/grow; integration test expects Hunting |

## Combat

| Request | Status |
| --- | --- |
| (none) | N/A |

## Power

| Request | Status | Notes |
| --- | --- | --- |
| No food/combat/temp/driver edits | CONFIRMED | Coordinator touched driver for temperature only; food refused-works glue only |
| Bridge already deployed / no rebuild unless changed | CONFIRMED | No bridge edits in Track E; isolated RW already on D004 DLL |
| Expect `POWER_RECOVERY_NOT_IMPLEMENTED` | NOTED | Live classification target |

## Diff review (four tracks)

- Food: cook→hunt→grow filter; Growing incap; refused fallthrough; no tile/seed hardcode; no admin leak into production PASS
- Combat: sticky threat latch only; no shared edits
- Temperature: prefer Goto seek_temperature_safety; Construction only with unfinished blueprints
- Power: bridge qualification-only fixtures; no production recovery invented

## Offline gate (Track E)

- `ruff check .` — pass (fixed `_wip/power_fixture_probe.py` I001)
- `mypy src/rimplayer` — pass (206 files)
- `pytest -q` — **578 passed**
