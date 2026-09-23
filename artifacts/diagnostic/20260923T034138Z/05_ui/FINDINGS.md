# UI findings — 20260923T034138Z

## Reproduce (no restart)

Port 8787 had no owner. All four probes connection-refused.

## Classification

Primary: **UI_BACKEND_NOT_RUNNING**

Ruled out before start: UI_PORT_CONFLICT, UI_BUNDLE_MISSING, UI_INDEX_MISSING, UI_BUNDLE_STALE (dist present; no stale dashboard PID).

## Minimum fix

Started `python -m rimplayer dashboard --port 8787`. After start: `/` 200, live 200, runs 200, `/ws/live` 101.

## Rebuild

Dashboard rebuilt for AI chain UI (`index-BI0ijaI1.js`). Projection now emits plain Needle tool lines without model rationales.

## Qualify dashboard

Attempted `python -m rimplayer qualify dashboard` → `artifacts/qualification/20260923T033636Z` **FAIL** (`UI_PORT_CONFLICT` / bind 8787 while diagnostic dashboard held the port). Historical `20260922T220709Z` untouched. Fresh smoke recorded in `smoke_e2e.json`.

## AI chain

Human-readable Grand → Commander → Needle → Reflex on `/` and `/strategy` from ledger projection only.
