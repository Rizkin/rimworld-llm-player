# Operations deck

Read-only spectator for a RimWorld AFK run. It does not call RIMAPI and it does not mutate the colony.

Status (2026-09-24): P50-04 **LIVE_PASS** — truth diagnostics, DB-path match, HTTP/WS/`dashboard-check`, dashboard-only restart; Strategy intelligence panels. Ops deck at `http://127.0.0.1:8787` (DB `runtime/data/rimplayer.sqlite3`). Vitest **22**. Report: `artifacts/pre50/dashboard/LIVE_BROWSER_REPORT.md`. Optional `/alerts` page not built — home AlertStack + SeverityRail cover severity. Campaign tip: STOP awaiting operator GO (`artifacts/soak50/READY_FOR_SOAK50.md`).

## Open it

From the repo root, after this folder has been built:

```powershell
npm install
npm run build
python -m rimplayer dashboard
```

The page is `http://127.0.0.1:8787`. Default port is 8787. Bind address is `127.0.0.1`.

`npm test` renders the React shells without a server (7 Vitest cases). `npm run dev` is the Vite dev server only; the controller still has to be serving the API for live data.

## Pages

`/` command center, `/strategy`, `/colonists`, `/timeline`, `/dialogs`, `/system`, `/runs`, `/run/:id`.

Missing ledger fields stay unknown. A run with no dialog rows shows `NOT_INSTRUMENTED`. That empty card is not a Blocking Dialog Manager — it is spectator-only for `blocking_dialog_*` ledger rows when present.

## Data

SQLite ledger, `dashboard_snapshots`, `dashboard_metric_samples`, canonical `alerts` / `alert_events`, and the WebSocket projection. See `DASHBOARD_SPEC.md` and `UI_REDESIGN_NOTES.md`.
