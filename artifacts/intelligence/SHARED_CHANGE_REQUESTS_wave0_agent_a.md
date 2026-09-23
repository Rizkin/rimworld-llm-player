# COLONY-INTELLIGENCE-01 / WAVE 0 Agent A — SHARED_CHANGE_REQUESTS
#
# Agent A made no edits to shared runtime modules.
# Coordinator: no merge action required for WAVE 0 beyond accepting new intel docs/artifacts.
#
# Deferred requests (do NOT apply in WAVE 0):

## SCR-INTEL-A-001 — Observer strategic reads (later waves)
When Agents B/E need verified payloads, consider adding GET-only polls (never mutations):
- `/api/v1/factions`, `/api/v1/faction/relations` (map_id/query per live probe)
- `/api/v1/quests?map_id=`
- `/api/v1/world/settlements`, `/api/v1/world/sites`
- `/api/v1/time-assignments`
- `/api/v1/colonist/inventory` or `/api/v1/pawns/inventory` (documented query only)
- `/api/v1/map/ore` schema capture (already fetched by WorldCache — persist sample)
Do not unbounded-poll `/api/v1/map/plants`.

## SCR-INTEL-A-002 — Ledger additive tables (Agent J)
`intelligence_snapshots`, `pawn_dossiers`, `capability_snapshots`, etc. — WAVE 2.

## SCR-INTEL-A-003 — Grand/Commander/Needle briefs (Agent K)
Replace pre-intel dossier grounding only after synthesis exists — WAVE 3.

## SCR-INTEL-A-004 — Dashboard Strategy page intelligence panels (Agent L)
WAVE 4.
