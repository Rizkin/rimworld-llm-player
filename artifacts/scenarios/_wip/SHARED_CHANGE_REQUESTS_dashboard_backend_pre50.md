# SHARED_CHANGE_REQUESTS — dashboard backend (PRE50 Track D)

Track D ownership: `src/rimplayer/dashboard/*` (repository, projection, models, truth, check, routes diagnostics).
No RimWorld live pack. Quiet empty UI on query failure treated as defect.

## Done in dashboard package (no shared edit required for core fix)

- Repository no longer treats SQLite errors as healthy empty lists; sections record `OK` / `NO_DATA` / `QUERY_FAILED` / `DB_MISSING` / `DB_UNREACHABLE`.
- Projection exposes `data_health` + `truth` (`DATA_ERROR` / `DEGRADED` / `NO_DATA` / `DB_MISMATCH`).
- Read-only `GET /api/dashboard/diagnostics`.
- Runnable now: `python -m rimplayer.dashboard.check --db <path> [--controller-db <path>]`.

## Shared requests

### 1. CLI — wire `dashboard-check` (required for D031 shape)

**File:** `src/rimplayer/cli.py` (shared; Track D did not edit)

**Request:** Add a top-level subcommand (preferred) or `dashboard` sub-mode:

```text
python -m rimplayer dashboard-check
```

Implementation sketch (coordinator applies once):

- `sub.add_parser("dashboard-check", help="read-only SQLite truth vs DashboardProjection")`
- optional `--run-id`, optional `--controller-db` (default: `settings.db_path()`)
- body: `from rimplayer.dashboard.check import run_dashboard_check` then
  `code, report = run_dashboard_check(settings.db_path(), controller_db_path=..., run_id=...)`
- print mismatches / `ERROR / DB_MISMATCH` explicitly; return `code`
- dispatch next to existing `if ns.command == "dashboard"`

Logic already lives in `rimplayer.dashboard.check`; CLI is wiring only. Do not invent a second DB path default — controller and dashboard must resolve to the same absolute `settings.db_path()`.

### 2. Optional — config/ledger

No change requested. `Settings.db_path()` already resolves absolute. Dashboard `create_app(..., controller_db_path=)` defaults to the same path; mismatch is intentional only for diagnostics tests.

## Not requested

- No `ledger.py` / `config.py` / `state.py` / `observer.py` / `loop.py` / `executor.py` / `reflexes.py` edits from Track D.
- No frontend Track E work from Track D.
- No RimWorld live microcheck for Track D offline PASS.
