# OBSERVABILITY-01 — Structured controller failure capture

**Status:** PASS  
**Date:** 2026-09-23  
**Scope:** FailureEvent + ledger migration + `record_exception` + instrumentation + dashboard surface + 13 focused tests. No Gate 9B, no scenario injection, no AI strategy changes.

---

## Schema

`failures` remains a single table. Additive `_migrate_failures()` columns:

| Column | Type | Notes |
| --- | --- | --- |
| `component` | TEXT | observer, executor, lifecycle, needle, commander, grand_strategy, dashboard, heartbeat |
| `severity` | TEXT | critical/high/medium/low/info |
| `exception_type` | TEXT | |
| `traceback` | TEXT | full traceback; console shows short line only |
| `recoverable` | INTEGER | |
| `fallback_used` | TEXT | e.g. `HEURISTIC_FALLBACK`, `CONSERVATIVE_CONTINUITY`, `baseline`/`previous` |
| `correlation_json` | TEXT | action/intent/planner/epoch/grand/operation/route/model/provider when known |
| `occurrence_count` | INTEGER | fingerprint aggregation |
| `first_seen_at` / `last_seen_at` | TEXT | |
| `fingerprint` | TEXT | component+category+operation+normalized message |

Historical `SAVE_*` rows stay readable; new columns are NULL on legacy rows. No second table. No deletes.

API: `FailureEvent` in `src/rimplayer/failures.py`; `record_exception(ledger, ...)` is the write path; `Ledger.record_failure` is a thin wrapper for SAVE_* callers.

---

## Instrumented components

| Component | When recorded | Fallback unchanged |
| --- | --- | --- |
| Observer | unexpected poll/SSE errors; SSE task death (not CancelledError) | n/a |
| Executor | unexpected Python exceptions only (not authorized REJECTED) | n/a |
| Lifecycle / saves | launch/recover/restart + existing SAVE_* | n/a |
| Needle | load/inference failure that already returns heuristic | HEURISTIC / continues |
| Commander | provider/schema exception that already returns continuity | CONSERVATIVE_CONTINUITY |
| Grand | `_fallback` paths | baseline or previous doctrine |
| Dashboard | snapshot publish / broadcaster publish errors | best-effort only |
| Heartbeat | unexpected task death via `task.exception()`; cancel → no row | n/a |

---

## Example console line

```text
ERROR rimplayer.failure component=needle category=NEEDLE_INFERENCE failure_id=e4b7287c-182d-413b-b349-0fa2716ebce3 run=60c15803 tick=1200 recoverable=True fallback=HEURISTIC_FALLBACK message=RuntimeError: boom
```

Full traceback goes to `runtime/logs/rimplayer.log` via `rimplayer.failure.trace` (file-only) and the DB `traceback` column — not dumped on the console.

---

## Example DB row

```json
{
  "failure_id": "e4b7287c-182d-413b-b349-0fa2716ebce3",
  "run_id": "60c15803-8949-4457-b8ff-cd70da78a0e1",
  "timeline_id": null,
  "game_tick": 1200,
  "category": "NEEDLE_INFERENCE",
  "message": "RuntimeError: boom",
  "component": "needle",
  "severity": "high",
  "exception_type": "RuntimeError",
  "recoverable": 1,
  "fallback_used": "HEURISTIC_FALLBACK",
  "correlation_json": "{\"operation\": \"generate\"}",
  "occurrence_count": 1,
  "fingerprint": "f324ac69a52b14ba296a86c39fb13fd9"
}
```

---

## Aggregation / dedupe

Same fingerprint within 15 minutes with identical message+traceback updates `occurrence_count` and `last_seen_at` instead of inserting. Different fingerprint (or different message/traceback) inserts a new row.

---

## Heartbeat

`GameLoop` retains the heartbeat task and attaches `_on_heartbeat_done`. Unexpected exit → `task.exception()` → `component=heartbeat`. Shutdown `cancel()` → no failure row.

---

## Dashboard

No new page. Existing `/system` and run failures path expose:

- `watchdog.recent_failures[]` with component, severity, message, tick, recoverable, fallback, failure_id, occurrence_count
- `controller.live_status` / `watchdog.live_status`: `LIVE / HEALTHY` vs `LIVE / DEGRADED` when badge is LIVE and a recent recoverable failure has `fallback_used`
- Timeline events for failures use component as category/actor when present (old SAVE_* rows still work)

---

## Offline checks

| Check | Result |
| --- | --- |
| 13 focused OBSERVABILITY-01 tests | 13 passed |
| `python -m ruff check .` | All checks passed |
| `python -m mypy src/rimplayer` | Success (168 files) |
| `python -m pytest -q` | **430 passed**, 1 skipped |
| `dashboard` `npm test -- --run` | 8 passed |
| `dashboard` `npm run build` | ok |

---

## Remaining gaps

1. **Planner IDs on actions:** `planner_request_id` / epoch / grand IDs are recorded only when the caller already has them; they are not threaded through the full `ActionIntent` pipeline.
2. **RIMAPI / RimWorld file logging** remains separate (inherited process logs); this task covers controller structured failures only.
3. **Pre-DB failures:** if SQLite cannot open, only console + file log; no row. Pre-`run_id` with an open ledger may insert with null run/timeline.
4. **No scenario bridge / Gate 9B / C-10** — out of scope by design.
5. **Authorized REJECTED ActionResults** are never failure rows (by design).
