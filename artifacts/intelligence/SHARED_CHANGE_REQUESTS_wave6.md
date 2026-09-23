# COLONY-INTELLIGENCE-01 / WAVE 6 — SHARED_CHANGE_REQUESTS

WAVE 6 delivered `python -m rimplayer qualify intelligence` (GET-only live recon).
It does **not** rewrite survival controllers, Combat, Gate 9B, or soak.

## Applied in WAVE 6 (read-path only)

### SCR-INTEL-W6-001 — Qualify CLI phase
- `cli.py` choices: add `intelligence`
- `qualification/commands.py`: route to `cmd_qualify_intelligence`
- New: `src/rimplayer/qualification/intelligence.py`
- Uses `Transport.block_mutations=True`; never calls ActionExecutor for writes
- URL probe order: configured → 127.0.0.1 → `[::1]` → localhost (live working URL was `http://localhost:8765`)

### SCR-INTEL-W6-002 — Live probe artifacts (SCR-INTEL-B-002)
Writes under `artifacts/intelligence/`:
- `live_world_probe.json`, `live_map_probe.json`, `LIVE_CAPABILITY_PROBE.json`
- Full §50 dossier/brief JSON set + `dashboard_truth.json`
- Compact samples only (no full cell grids / plants)

### SCR-INTEL-W6-003 — Live facts recorded
| Route | Live result |
| --- | --- |
| GET `/api/v1/factions` | 200; 15 rows; keys include `goodwill`, `relation`, `is_player` |
| GET `/api/v1/faction/relations` | **404** — diplomacy stays NEEDS_PROBE / PARTIAL via factions rows |
| GET `/api/v1/quests?map_id=` | 200; `active_quests` / `historical_quests` (0 active this colony) |
| GET `/api/v1/world/settlements` | 200 |
| GET `/api/v1/world/sites` | 200 |
| GET `/api/v1/world/caravans` | 200 |
| GET `/api/v1/world/caravan/path` | **404** — travel cost NOT_EXPOSED |
| GET `/api/v1/traders/defs` | 200 |
| GET `/map/plants` | **never polled** |

## Still coordinator-owned (not applied in WAVE 6)

### SCR-INTEL-J-002 / J-003 — GameLoop + ledger mirror
Qualify persists to `runtime/intelligence/intelligence_live.db` via `IntelligenceStore`.
Production `GameLoop` still needs:
1. One `IntelligenceRefreshManager` + store per run
2. Observe → plan → recompute domains → persist (never wait P0/P1 survival on recon)
3. Optional mirror tables into `ledger.py`

### SCR-INTEL-B-001 — Observer WORLD bag
Observer does not yet poll WORLD routes into `raw_strategic` every cycle.
Qualify injects GET payloads for the recon only.

### SCR-INTEL-L / K — Dashboard HTTP + planner wire
`dashboard_truth.json` proves SQLite → `IntelligencePanel` projection.
Live browser UI + GameLoop brief injection remain follow-ups (not Gate 9B).

## Explicitly out of scope
- Survival-pack / five-day / 50-day soak / Gate 9B
- Combat unfreeze
- Capability matrix mass rewrite (optional follow-up: mark faction goodwill OBSERVED from `/factions` sample; keep `/faction/relations` NOT_EXPOSED/404)
