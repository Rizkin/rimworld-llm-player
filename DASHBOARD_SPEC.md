# RimWorld AFK command center

Status, 2026-09-22+: **phases A–C plus the operations-deck UI redesign are offline PASS; personality/cadence controller-config mutation narrowly allowed.** Dashboard may mutate bot/controller configuration only via `PUT /api/dashboard/config/personality` and `PUT /api/dashboard/config/cadence` (strict `extra=forbid`; durable `controller_config_requests`). GameLoop validates and applies — FastAPI never writes GameLoop memory and never calls RIMAPI/ActionExecutor. Hierarchy: User → Grand Strategist (**10d**) → Strategist/Commander (**2d**) → Needle 16L (**6h** async) → Reflexes → ActionExecutor → RimWorld. `/strategy` shows AI PERSONALITY + AI CADENCE panels with ACTIVE vs DESIRED and schedule rail. A dedicated `/grand-strategy` scorecard page is **not** implemented; doctrine text that is already in the ledger shows on `/` and `/strategy`. Optional dedicated `/alerts` page is **not** built (AlertStack + SeverityRail on home). Canonical alert pipeline offline PASS (`src/rimplayer/alerts/`). The strategy library in `knowledge/` is loaded by the planner. Gate 9B series 3 is not part of this work. The blocking-dialog card can show ledger rows when they exist; a run with no dialog rows stays `NOT_INSTRUMENTED`. That card is spectator-only — not the Blocking Dialog Manager (BDM still pending live).

## What it is

A local spectator UI. It answers what the colony is doing, what the controller believes, what the current strategy is, which alerts and actions happened, and whether the controller ledger is healthy.

It shows a short operational rationale (title, summary, trigger, accepted and rejected proposals). It does not show hidden model chain-of-thought.

## What it must never do

Only `ActionExecutor` mutates RimWorld through RIMAPI. The dashboard package does not import the executor, the mutation allowlist, or the HTTP transport. It has no POST routes. It does not poll RIMAPI. Bind address is `127.0.0.1`.

Closing the dashboard must not stop the controller. A dashboard failure must not stop the game loop. The loop publishes a compact snapshot inside a try/except.

## How to run

```powershell
python -m rimplayer run --hybrid-ai --max-days 2
python -m rimplayer dashboard
python -m rimplayer dashboard --port 8787
python -m rimplayer report <run-id>
```

The page is `http://127.0.0.1:8787` after `npm run build` in `dashboard/`. The two processes stay independent. Live updates are a WebSocket (`/ws/live`) plus a 2-second REST refresh. Cross-process updates come from SQLite, because the dashboard is a separate process. An in-process broadcaster exists for a later same-process attach and is best-effort.

## Data

`DashboardProjection` builds `DashboardState` from:

- the runs, actions, alerts, planner decisions, failures, and save tables
- `dashboard_snapshots` (one compact row per run, rewritten by the game loop)
- `dashboard_metric_samples` (at most every 500 game ticks)

The snapshot stores colonist name, needs that were actually present, skills, traits, draft flag, and pawn ownership. Missing fields stay unknown. Snapshot freshness and controller connectivity are separate: a wall-clock heartbeat is written every five seconds even during cloud waits. Badges are `LIVE`, `GAME_PAUSED_AI_REVIEW`, `GAME_PAUSED_DIALOG`, `GAME_PAUSED_LIFECYCLE`, `CONTROLLER_ALIVE_STATE_STALE`, and `CONTROLLER_DISCONNECTED`. Only heartbeat staleness means disconnected; a stale game snapshot with a fresh heartbeat is `CONTROLLER_ALIVE_STATE_STALE`.

Planner decisions can store `strategy_title`, `short_rationale`, objectives, rejected proposals, and strategy card ids. Cards live in `knowledge/` and are selected before planning. A live hybrid decision has not stored card ids yet. Cards render when a decision references them. Strategy documents never emit actions.

## Pages in this build

Routed read-only views, served as the same `index.html` shell:

- `/` command center
- `/strategy` doctrine, epoch, Needle focus, personality preset
- `/colonists`
- `/timeline`
- `/dialogs` blocking-dialog card (not instrumented until the manager writes ledger state)
- `/system`
- `/runs`
- `/run/:id` archived run on the command center

Home is a status strip (run, day/tick, storyteller, personality, active layer, mode, food, population, threat, dialog) plus severity lamps SAFE, WATCH, DANGER, CRITICAL, PAUSED, REVIEWING, and BLOCKED. A lamp stays dark when the ledger does not support it. No loaded run shows “Severity unknown” rather than SAFE.

The main grid is three columns: colony status, objectives, and alerts; AI ownership, timeline, current plan, and the action feed; concerns (visually dominant), rationale, doctrine, risks, and dialogs. The lower band is colonists, one-series sparklines, and system health. Columns stack on a narrow window.

Visual tokens live in `dashboard/src/styles.css` (`--bg`, `--cyan`, `--blue`, `--magenta`, `--violet`, `--orange`, `--red`, `--amber`, `--teal`, radii, shadow, glow). Severity words on rows are INFO, NOTICE, WATCH, WARNING, DANGER, and CRITICAL. Concerns also show P0–P3. See `UI_REDESIGN_NOTES.md` and `dashboard/README.md`.

Grand doctrine and the Commander epoch are read from `grand_strategy_cycles` and `strategic_epochs`. The cards show title, summary, goal, constraints, risks, and objectives. Analysis text and lesson dumps are not copied onto the card. Power, wealth, and research trends are labeled not sampled. Medicine is the current snapshot value only. With no dialog rows, dialog status stays `NOT_INSTRUMENTED`.

## Read API

`GET /api/dashboard/live` and `GET /api/dashboard/runs`, plus per-run timeline, alerts, actions, planner, metrics, colonists, saves, and failures. Compact alert projection: `GET /api/dashboard/alerts`, `GET /api/dashboard/alerts/active`, `GET /api/dashboard/alerts/{alert_instance_id}` (all read-only). Live state includes `alert_panel` (`critical_count` / `warning_count` / `watch_count` / `unknown_count` / `clear`). No alert mutation endpoints. No mutation endpoints for gameplay.

## Alerts

Canonical pipeline is `src/rimplayer/alerts/` → ledger `alerts` + `alert_events` (offline PASS). Dashboard sorts by severity then age. SeverityRail shows CRITICAL/WARNING/WATCH counts or ALERTS CLEAR. AlertStack uses severity badges from the operations-deck redesign. Optional dedicated `/alerts` page remains a gap while those home hooks exist.

## Tests

`tests/unit/test_dashboard_projection.py` covers an empty ledger, concern order, colonist roles, staleness, missing fields, and doctrine/epoch summaries. `tests/integration/test_dashboard_api.py` covers the read API, the WebSocket snapshot, and the page routes. `tests/unit/test_dashboard_architecture.py` rejects executor, authorization, transport, and httpx imports under `src/rimplayer/dashboard/`. Together these are **11** dashboard pytest cases. `dashboard/` `npm test` (Vitest **7**) renders the main cards for empty data, staleness, critical severity, the dialog card, strategy/system shells, severity lamps, and route mapping.

Alerts already live in the SQLite `alerts` table (`alert_id`, `run_id`, `timeline_id`, first and last seen tick, `active`, `priority`, `label`, `normalized_kind`). Pause, review, reflex, and log-only are read from `raw_payload_json` when those flags were stored. If the flags are absent the deck says `not recorded`. There is no separate handler column. The dashboard process does not insert alert rows.

## Not done

- Phase E: deeper strategy-card rendering. The library in `knowledge/` is already selected into planner observations.
- Phase F: watch `run --hybrid-ai --max-days 2` in the browser against isolated RimWorld and write `artifacts/rimapi_live/ai_demo_2day.json`.
- Eventual `/grand-strategy` spectator page for cycle scorecards. Doctrine summaries on `/strategy` are not that page.
- Optional dedicated `/alerts` page (home AlertStack + SeverityRail are the current surface).
- Blocking Dialog Manager (live pending). The dialog card reads stored status when rows exist and stays `NOT_INSTRUMENTED` otherwise. The card is spectator-only, not the manager.
- Power, wealth, and research series are not in `dashboard_metric_samples`. Last AI latency is not recorded.
- Capability certification (live POSTs of the demo vocabulary) is still `NOT_TESTABLE`.
- Safe stop/pause buttons are out of scope. V1 is read-only. Gate 9B is not PASS.

