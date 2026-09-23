# FAILURES — UI diagnostic 20260923T034138Z

## D-20260923-001

- **Symptom:** `GET http://127.0.0.1:8787/`, `/api/dashboard/live`, `/api/dashboard/runs`, and `/ws/live` all failed before any restart (`curl` HTTP `000` / connection refused). No process owned port 8787.
- **Root cause:** `UI_BACKEND_NOT_RUNNING`. Dashboard uvicorn was not running. Ruled out: `UI_PORT_CONFLICT` (no listener), `UI_BUNDLE_MISSING` / `UI_INDEX_MISSING` (`dashboard/dist/index.html` and hashed assets present from 2026-09-22), `UI_BUNDLE_STALE` (no stale dashboard process serving an old PID), `UI_WEBSOCKET_ERROR` / `UI_REST_ERROR` (unreachable, not bad responses).
- **Subsystem:** dashboard process / operator environment
- **Files:** N/A (process start). Static bundle later rebuilt for AI chain: `dashboard/dist/assets/index-BI0ijaI1.js`
- **Test:** Pre-fix probe (this folder `probe_before.json`). Post-fix probe `probe_after.json` — `/` 200, live 200, runs 200, `/ws/live` 101.
- **Retest:** Start `python -m rimplayer dashboard --port 8787`; re-probe the four endpoints.
- **Status:** FIXED (minimum fix: start dashboard). Full live `qualify dashboard` still blocked — see D-20260923-002.

## D-20260923-002

- **Symptom:** `python -m rimplayer qualify dashboard` wrote `artifacts/qualification/20260923T033636Z` with `ok=false`, `failure_class=RuntimeError`, reason `dashboard server failed to start` / WinError 10048 bind on `127.0.0.1:8787`.
- **Root cause:** `UI_PORT_CONFLICT`. Diagnostic dashboard already bound 8787 while the qualifier tried to start its own uvicorn on the same port. RimWorld was launched but RIMAPI never answered `GET /api/v1/version` within the follow-up wait; orphan process stopped after the FAIL.
- **Subsystem:** qualification dashboard phase / port ownership
- **Files:** `src/rimplayer/qualification/dashboard.py` (`DASHBOARD_PORT = 8787`); artifact `artifacts/qualification/20260923T033636Z/18_dashboard/summary.json`
- **Test:** Qualify run 20260923T033636Z (FAIL). Historical PASS `20260922T220709Z` left immutable.
- **Retest:** Stop any process on 8787, ensure isolated RimWorld + RIMAPI healthy, then `python -m rimplayer qualify dashboard`.
- **Status:** OPEN (blocker for fresh E2E_PASS). Smoke routes PASS recorded under `05_ui/smoke_e2e.json`.
