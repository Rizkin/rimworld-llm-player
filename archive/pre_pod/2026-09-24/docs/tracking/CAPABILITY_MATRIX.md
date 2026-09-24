ARCHIVED TRACKER — current state is PROJECT_STATE.md

# Capability matrix

Generated 2026-09-21T18:53:01.592630+00:00 from `artifacts\rimapi_live\endpoints.json`.
Dump rows: 191.

| Class | Count | Meaning |
| --- | --- | --- |
| READ | 105 | GET in the live dump |
| PLAYER_ACTION | 32 | allowlisted mutation the bot may perform |
| ADMIN_FORBIDDEN | 33 | present or policy-forbidden; the bot must not call |
| SYSTEM_INTERNAL | 0 | `/dev/` write that is not a gameplay cheat |
| UNKNOWN | 21 | write in the dump that is neither allowlisted nor forbidden |

UNKNOWN routes need a decision before any controller uses them. They are not player actions.

## Player actions

| Semantic | Route | DTO | Bot | Live certified | Limitation |
| --- | --- | --- | --- | --- | --- |
| set_draft | `POST /api/v1/pawn/edit/status` | DraftStatusRequest | allow | NOT_TESTABLE | DraftStatusRequest allows only pawn_id and is_drafted. |
| set_work_priority | `POST /api/v1/colonist/work-priority` | WorkPriorityRequest | allow | NOT_TESTABLE |  |
| equip_specialized | `POST /api/v1/jobs/make/equip` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| attack | `POST /api/v1/pawn/job` | PawnJobRequest | allow | NOT_TESTABLE |  |
| direct_pawn_job | `POST /api/v1/pawn/job` | PawnJobRequest | allow | NOT_TESTABLE | job_def is limited to Goto, Equip, AttackMelee, AttackStatic, Wait_Combat. |
| equip_generic_job | `POST /api/v1/pawn/job` | PawnJobRequest | allow | NOT_TESTABLE | job_def Equip on POST /pawn/job; specialized /jobs/make/equip is a separate semantic. |
| goto | `POST /api/v1/pawn/job` | PawnJobRequest | allow | NOT_TESTABLE |  |
| medical_tend | `POST /api/v1/pawn/medical/tend` | MedicalTendRequest | allow | NOT_TESTABLE |  |
| bed_rest | `POST /api/v1/pawn/medical/bed-rest` | BedRestRequest | allow | NOT_TESTABLE |  |
| stockpile_create | `POST /api/v1/map/zone/stockpile` | StockpileCreateRequest | allow | NOT_TESTABLE |  |
| stockpile_update | `POST /api/v1/map/zone/stockpile/update` | StockpileUpdateRequest | allow | NOT_TESTABLE |  |
| stockpile_delete | `DELETE /api/v1/map/zone/stockpile/delete` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| growing_zone_create | `POST /api/v1/map/zone/growing` | GrowingZoneCreateRequest | allow | NOT_TESTABLE |  |
| blueprint_place | `POST /api/v1/builder/blueprint` | BlueprintPlaceRequest | allow | NOT_TESTABLE |  |
| zone_validate | `POST /api/v1/builder/check-zone` | ZoneCheckRequest | allow | NOT_TESTABLE |  |
| designate_area | `POST /api/v1/order/designate/area` | DesignateAreaRequest | allow | NOT_TESTABLE | type is limited to harvest, hunt, mine, deconstruct. |
| safe_hunt | `POST /api/v1/order/designate/area` | DesignateAreaRequest | allow | NOT_TESTABLE |  |
| tree_harvest | `POST /api/v1/order/designate/area` | DesignateAreaRequest | allow | NOT_TESTABLE |  |
| bill_add | `POST /api/v1/buildings/bills/add` | BillAddRequest | allow | NOT_TESTABLE | Allowlist has no query model, so a building id cannot be authorized. |
| bill_update | `PUT /api/v1/buildings/bill/update` | BillUpdateRequest | allow | NOT_TESTABLE |  |
| bill_suspend | `PUT /api/v1/buildings/bill/suspend` | BillSuspendRequest | allow | NOT_TESTABLE |  |
| bill_delete | `DELETE /api/v1/buildings/bill/remove` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| pause | `POST /api/v1/game/speed` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| set_speed | `POST /api/v1/game/speed` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| save_game | `POST /api/v1/game/save` | GameSaveRequest | allow | NOT_TESTABLE |  |
| load_game | `POST /api/v1/game/load` | GameLoadRequest | allow | NOT_TESTABLE |  |
| start_game | `POST /api/v1/game/start` | GameStartRequest | allow | NOT_TESTABLE |  |
| main_menu | `POST /api/v1/game/main-menu` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| quit_game | `POST /api/v1/game/quit` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| close_window | `POST /api/v1/ui/window/close` | WindowCloseRequest | allow | NOT_TESTABLE |  |
| set_research | `POST /api/v1/research/target` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| stop_research | `POST /api/v1/research/stop` | EmptyJsonBody | allow | NOT_TESTABLE |  |
| toggle_building_power | `POST /api/v1/map/building/power` | EmptyJsonBody | allow | NOT_TESTABLE | BuildingPowerQuery.buildingId is StrictStr (allowlist exception to integer ids). |
| set_forbidden | `POST /api/v1/things/set-forbidden` | ForbiddenToggleRequest | allow | NOT_TESTABLE |  |
| run_in_background | `POST /api/v1/game/settings/toggle/run-in-background` | JsonBoolBody | allow | NOT_TESTABLE |  |
| cache_clear | `POST /api/v1/cache/clear` | EmptyJsonBody | allow | NOT_TESTABLE | diagnostic_only; not a gameplay action. |
| cache_disable | `POST /api/v1/cache/disable` | EmptyJsonBody | allow | NOT_TESTABLE | diagnostic_only; not a gameplay action. |
| cache_enable | `POST /api/v1/cache/enable` | EmptyJsonBody | allow | NOT_TESTABLE | diagnostic_only; not a gameplay action. |

## Admin / cheat (bot must not call)

- `POST /api/v1/lords/create`
- `POST /api/v1/item/change/image`
- `POST /api/v1/builder/copy`
- `POST /api/v1/builder/paste`
- `POST /api/v1/incident/trigger`
- `POST /api/v1/pawn/edit/basic`
- `POST /api/v1/pawn/edit/health`
- `POST /api/v1/pawn/edit/needs`
- `POST /api/v1/pawn/edit/skills`
- `POST /api/v1/pawn/edit/traits`
- `POST /api/v1/pawn/edit/inventory`
- `POST /api/v1/pawn/edit/apparel`
- `POST /api/v1/pawn/edit/position`
- `POST /api/v1/pawn/edit/faction`
- `POST /api/v1/pawns/interactions/force`
- `POST /api/v1/pawns/relations/add`
- `DELETE /api/v1/pawns/relations/remove`
- `POST /api/v1/pawn/spawn`
- `POST /api/v1/dev/console`
- `POST /api/v1/dev/materials-atlas/clear`
- `POST /api/v1/dev/stuff/color`
- `POST /api/v1/mods/configure`
- `POST /api/v1/game/start/devquick`
- `POST /api/v1/item/spawn`
- `POST /api/v1/faction/change/goodwill`
- `POST /api/v1/faction/goodwill`
- `POST /api/v1/map/weather/change`
- `POST /api/v1/map/destroy/corpses`
- `POST /api/v1/map/destroy/forbidden`
- `POST /api/v1/map/destroy/rect`
- `POST /api/v1/map/repair/positions`
- `POST /api/v1/map/repair/rect`
- `POST /api/v1/map/droppod`

## Unknown writes (not a player action, not yet forbidden)

- `POST /api/v1/camera/change/zoom` — Change game camera zoom
- `POST /api/v1/camera/change/position` — Change game camera position
- `POST /api/v1/camera/follow/pawn` — Jump/follow the camera to a pawn by id (cinematic capture).
- `POST /api/v1/camera/screenshot` — Capture a screenshot of the game view. Supports resizing and format changes.
- `POST /api/v1/camera/screenshot/native` — Moves the camera and saves a high-quality screenshot directly to the host machine's hard drive.
- `POST /api/v1/camera/stream/start` — Start game camera stream
- `POST /api/v1/camera/stream/stop` — Stop game camera stream
- `POST /api/v1/camera/stream/setup` — Set game camera stream configuration
- `POST /api/v1/ui/message` — UIController
- `POST /api/v1/ui/dialog` — UIController
- `POST /api/v1/client/learning/mark-learned` — LearningController
- `POST /api/v1/ui/announce` — OverlayController
- `DELETE /api/v1/buildings/bills/remove` — Clear all bills from a work table
- `PUT /api/v1/buildings/bill/reorder` — Reorder a bill on a work table
- `POST /api/v1/colonist/time-assignment` — Schedule pawn assignment during provided hour
- `POST /api/v1/colonists/work-priority` — Set multiple work priorities to several pawns
- `POST /api/v1/game/select-area` — Select an area on the map
- `POST /api/v1/select` — Select game object
- `POST /api/v1/deselect` — Clear game selection
- `POST /api/v1/open-tab` — Open interface tab
- `POST /api/v1/game/send/letter` — GameController
