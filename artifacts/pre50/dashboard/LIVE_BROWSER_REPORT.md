# P50-04 LIVE Browser Truth Report

**Date:** 2026-09-23 (UTC) / 2026-09-24 IST  
**Lane:** `p50/integration` @ `D:\Rim_worldplayer`  
**Isolation:** `BOT_DISPOSABLE_TEST`  
**RIMAPI:** `http://localhost:8765`  
**Dashboard:** `http://127.0.0.1:8787`  
**DB:** `D:\Rim_worldplayer\runtime\data\rimplayer.sqlite3` (= `RIMPLAYER_DB`)  
**Browser MCP:** **not available** — truth via HTTP + `/ws/live` + `dashboard-check` + manual UI checklist  
**Combat / Gate 9B / soak:** untouched

## Result: LIVE_PASS

| Gate | Result |
|------|--------|
| `DASHBOARD_DB_MISMATCH` | **ABSENT** (`db_paths_match=true`, diagnostics `ok=true`) |
| Short production-path controller | **PASS** (two `--hybrid-ai --max-days 1` attaches) |
| Live fields (run id / tick / pop / food / actions / alerts) | **PASS** |
| Grand / Commander / Needle panels | **PASS** (panels populate; doctrine/epoch empty on short hybrid without Grand cadence; Needle `layers=16`, route=`needle` observed on run1) |
| Intelligence panel | **PASS** (`present=true`, `status=PARTIAL`, store reachable) |
| Failures + save | **PASS** (failures endpoint + `last_verified_save=rimplayer_A`) |
| `/runs` → historical → live, no cross-contamination | **PASS** |
| Dashboard-only restart | **PASS** (controller PID unaffected; WS recovers; same run repopulates) |

## Runs exercised

| Run | Role | Notes |
|-----|------|-------|
| `e4ec9b42-fe9b-4f27-9211-3176e921a3f8` | Primary live sample | ~68s wall; day 5→6; ticks **332720 → 354671 → 360972**; Needle planning; save verified |
| `970d5d15-c5d6-4253-8dd9-db08a137f853` | Restart + recovery | Attached while Playing; game later **paused (spd=0)** so intra-sample ticks flat; used for dashboard-only restart |

## Checklist evidence

### 1. Dashboard start + DB match
- Restarted dashboard on **8787** with current tree (prior process lacked `/api/dashboard/diagnostics` + `/intelligence`).
- `GET /api/dashboard/diagnostics`: `db_paths_match=true`, `DASHBOARD_DB_MISMATCH=false`, `data_health=OK`.
- `python -m rimplayer dashboard-check --run <id>` → `ok=true`.

### 2. Short controller (ledger samples)
- `python -m rimplayer run --hybrid-ai --max-days 1` against attached Playing colony.
- Snapshots + heartbeats written; actions/alerts/saves populated.

### 3. Browser / HTTP / WS truth
No IDE browser MCP tools were present. Automated truth:

| Item | Evidence |
|------|----------|
| Run id | Live + WS `e4ec9b42-…` / `970d5d15-…` |
| Tick updates | Controller log run1: 332720→354671→360972; initial LIVE probe tick=332720 |
| Population | 2 |
| Food | ~5.1–5.9 days |
| Actions | 36+ then 40+ on live projection |
| Alerts | 6–11 active across samples |
| Grand | Doctrine card present: `"No doctrine recorded"` (expected without `--grand-strategy-days`) |
| Commander | Epoch card present: `"No epoch recorded"` |
| Needle | `needle_layers=16`; run1 log `needle=REAL_LOCAL_AI_16L`, `route=needle` |
| Intelligence | `GET /api/dashboard/intelligence` 200, `present=true` |
| Failures | Endpoint 200; run1 `failure_count=1` (pending horizon) |
| Save | `last_verified_save=rimplayer_A` |
| `/runs` historical | Fetched `e1033cbb-…` while live stayed on current run — **no cross-contamination** |
| UI routes | `/`, `/runs`, `/strategy`, `/colonists`, `/run/{id}` all HTTP 200 HTML |

Artifacts: `LIVE_BROWSER_PROBE.json`, `dashboard_check_p50_04.json`.

### Manual UI checklist (operator eyeball; API already green)
1. Open http://127.0.0.1:8787 — LIVE badge, run id, tick, population, food  
2. Actions / Alerts panels  
3. Grand / Commander / Needle status cards  
4. Intelligence panel  
5. Failures + Saves  
6. `/runs` → historical → back to live (no swap of live id)

### 4. Dashboard-only restart
- Stopped dashboard PID only; controller PID **42444 remained alive**.
- Restarted `python -m rimplayer dashboard --port 8787`.
- Post-restart: same `run_id`, population/food present, `db_paths_match=true`.
- WS `/ws/live` reconnected (`ws_ok=true`); badge recovered **LIVE**.
- Evidence: `DASHBOARD_RESTART_EVIDENCE.json`.

## Explicit non-goals
- P50-01 / P50-03 not re-run  
- P50-05 / soak / Gate 9B not started  
- Combat frozen / untouched  
- No Playwright added  

## Freeze
`FROZEN.json` → `p50.P50_04 = LIVE_PASS`
