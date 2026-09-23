# SHARED_CHANGE_REQUESTS — dashboard frontend (PRE50 Track E)

Track E owns `dashboard/src/*` only (no UI redesign, Vitest only, no Playwright).
API / section-8 seed gaps below need Track D or coordinator.

## Shared requests

### 1. Project RAG layer modes on `DashboardState` (E014)

`DashboardProjection` already queries `rag_retrievals` but does not expose modes on the HTTP model.
Frontend cannot show Grand SHADOW / Commander SHADOW / Needle OFF from ledger truth.

Request add (exact field names preferred):

```text
rag: {
  grand: "SHADOW" | "ACTIVE" | "OFF" | "UNKNOWN",
  commander: "SHADOW" | "ACTIVE" | "OFF" | "UNKNOWN",
  needle: "SHADOW" | "ACTIVE" | "OFF" | "UNKNOWN",
  note: str | null   # no retrieved prose
}
```

Derivation: latest `rag_retrievals.rag_mode` per `layer` in {grand, commander, needle};
missing layer → `OFF` when settings/default say OFF for Needle, else `UNKNOWN`.
Do not put retrieved document text into the projection.

Files (Track D / coordinator): `dashboard/models.py`, `dashboard/projection.py`, focused backend test.

### 2. Enrich section-8 `_seed_rich` (plan §8)

Current Track D `_seed_rich` lacks:

- blocking dialog lifecycle rows (events ± attempt/resolution) so dialogs are not always `NOT_INSTRUMENTED`
- Commander SHADOW `rag_retrievals` row (Grand-only today)
- optional Needle OFF explicit row or documented absence

Frontend Vitest uses a mirrored TS fixture; keep Ledger → Projection → HTTP → frontend fixture aligned.

### 3. Optional: include `rag` in live WebSocket payload

Once (1) lands, ensure `/ws/live` publish path serializes the same `rag` object as `/api/dashboard/live`.

## Not requested

- No Playwright / browser stack.
- No visual redesign of pages or CSS theme.
- No shared `loop.py` / `executor.py` / combat edits from Track E.
- No live RimWorld from this track.

## Frontend delivered (Track E owned)

- Consume `data_health` / `DATA_ERROR` so empty alerts/actions are not shown as healthy empty.
- Status strip shows `run_id`.
- Optional `rag` panel render when present.
- Section-8 style Vitest fixture + focused deck tests (routes, runs, layers, WS helpers).
