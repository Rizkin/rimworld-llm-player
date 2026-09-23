# Operations deck UI

Status (2026-09-22): **offline PASS.** Visual redesign of the existing FastAPI + React dashboard. Read only. No RIMAPI calls and no gameplay mutation routes. Serve with `python -m rimplayer dashboard` at `http://127.0.0.1:8787` after `npm run build` in `dashboard/`. Vitest 7; dashboard pytest 11. Not a live colony watch. Optional `/alerts` page not added. `/dialogs` is spectator only — not the Blocking Dialog Manager (BDM still pending live).

## Visual goals

Answer, on the home page: what is happening, why, what the colony is trying to do, what is urgent, which AI layer is in control, and whether the run is healthy.

Dark navy field, glassy rounded cards, a fine grid, and cyan, blue, magenta, violet, and orange accents. High contrast. Color is paired with text. Motion is a hover glow, a slow pulse on critical items, and nothing else. No animation library and no heavy blur.

Clarity comes before urgency, then hierarchy, then aesthetics.

## Page map

| Path | What it shows |
| --- | --- |
| `/` | Command center |
| `/strategy` | Doctrine, **2-day** Strategist epoch, Needle focus, AI PERSONALITY + AI CADENCE panels (controller-config requests only; GameLoop applies), layer status |
| `/colonists` | Full roster |
| `/timeline` | Ledger timeline and semantic action results |
| `/dialogs` | Blocking-dialog card. Empty or `NOT_INSTRUMENTED` until dialog rows exist |
| `/system` | Run, ledger, snapshot freshness, layer status, save, watchdog |
| `/runs` | Ledger run list |
| `/run/:id` | Command center for one archived run |

There is no `/grand-strategy` scorecard page.

Home columns, left to right: colony status, objectives, alerts; AI ownership, timeline, current plan, action feed; concerns, rationale, doctrine, risks, dialogs. Lower band: colonists, sparklines, system health. Columns stack under 1180px.

The status strip carries run, day/tick, storyteller and difficulty, personality, active layer, mode (`normal`, `paused`, `review`, `emergency`), food days, population, threat, and dialog status. Under it, lamps: SAFE, WATCH, DANGER, CRITICAL, PAUSED, REVIEWING, BLOCKED. A dark lamp means the ledger does not support that word. No run shows “Severity unknown”.

## Color tokens

Defined once in `dashboard/src/styles.css`:

- Surfaces: `--bg`, `--bg-2`, `--elev`, `--elev-2`, `--line`, `--text`, `--muted`, `--dim`
- Accents: `--cyan`, `--blue`, `--magenta`, `--violet`, `--orange`, `--red`, `--pink`, `--teal`, `--amber`, `--green`
- Shape: `--radius`, `--radius-sm`, `--radius-pill`, `--shadow`, `--glow-cyan`, `--space-2` through `--space-4`
- Type: `--font-ui`, `--font-mono`
- Layer tones: Grand violet, Commander magenta, Needle cyan, Reflex orange, Lifecycle blue, Dialog amber
- Row severity: `sev-INFO`, `sev-NOTICE`, `sev-WATCH`, `sev-WARNING`, `sev-DANGER`, `sev-CRITICAL`
- Concerns also use P0–P3 (critical is P0)

Components use `tone-*` and `data-lamp` classes. They do not set their own hex colors.

## Components

In `dashboard/src/components.tsx`:

`StatusPill`, `SeverityRail`, `GlowCard`, `MetricTile`, `SeverityBadge`, `ConcernList`, `AlertStack`, `LayerStatusCard`, `StrategySummaryCard`, `ObjectivesCard`, `ActionFeed`, `TimelineFeed`, `ColonistCard`, `MiniTrendChart`, `BlockingDialogCard`, `SystemHealthCard`, `ColonyStatusCard`, `HomeDeck`.

Pages are in `dashboard/src/pages.tsx`. Route parsing is `parseRoute` in `dashboard/src/model.ts`.

## Data the deck actually reads

SQLite via `DashboardProjection`: snapshots, metric samples, alerts, actions, planner decisions, saves, failures, `grand_strategy_cycles`, `strategic_epochs`. WebSocket `/ws/live` pushes the same JSON. Doctrine cards use thesis, commander brief, goals, constraints, and risk titles. They do not render analysis dumps or chain-of-thought.

The `alerts` table stores id, run, timeline, first/last seen, active, priority, severity, category, fingerprint, lifecycle_state, label, normalized kind, and related fields. `alert_events` records meaningful transitions only. Pause, review, reflex, and log-only are taken from `raw_payload_json` when those flags exist. Otherwise the row says `not recorded`. Live projection includes `alert_panel` counts. SeverityRail shows CRITICAL/WARNING/WATCH or ALERTS CLEAR. The dashboard HTTP layer does not write alerts.

Power, wealth, and research trends are labeled not sampled. Medicine is the current snapshot value only. Last AI latency is not recorded. Resolved concerns are not a separate history; the concern list is the current projection and each row is marked active.

## Not claimed by this pass

- Blocking Dialog Manager (live resolver still pending). The card can display NONE, DETECTED, RESOLVING, RESOLVED, ESCALATED, or FAILED_SAFE when the ledger has that status. With no rows it stays `NOT_INSTRUMENTED`.
- Dedicated `/alerts` page (home AlertStack + SeverityRail are the current surface).
- Gate 9B, live Grand smoke, and a live colony watch (Phase F).

## Future polish

- Fill dialog rows from the manager once a live run writes them
- Optional dedicated `/alerts` page
- Sample power, wealth, research, and medicine history
- Record last AI latency on the snapshot
- Store a handler on alert rows if the observer starts writing one
- `/grand-strategy` scorecard as its own read-only page
- Phase F: watch a live colony in the browser
