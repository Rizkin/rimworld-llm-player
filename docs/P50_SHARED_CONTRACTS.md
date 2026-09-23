# P50 Shared Contracts (FROZEN)

**Status:** FROZEN as of P50-CONTRACT-00.  
**Change policy:** Any additive or breaking change to these interfaces requires an SCR under `artifacts/pre50/scr/` and integrator application on `p50/integration`. Parallel worktrees must not silently diverge.

Combat remains FROZEN. Semantic / vector RAG stays OFF for P50 unless an SCR explicitly lifts it. Intelligence and dashboard never mutate RIMAPI; only `ActionExecutor` writes.

---

## Identity keys (cross-cutting)

| Key | Meaning | Owner of wiring |
|-----|---------|-----------------|
| `run_id` | Ledger run identity | integrator (`ledger.py` / loop) |
| `timeline_id` | Branch within a run (rollback / continue) | integrator |
| `intelligence_snapshot_id` | Persisted intel row / bundle identity | P50-01 store; consumers via SCR |
| `game_tick` | RimWorld tick at observation | Observer / intel collectors |
| `observation_tick` | Intel observation counter (may equal game tick) | P50-01 |

All persistence that joins controller ↔ intelligence ↔ dashboard must carry `run_id` + `timeline_id` where additive columns are introduced (SCR for shared migrations).

---

## `ColonyState` (`src/rimplayer/state.py`)

Frozen **bag** for controller observation. Parallel tracks may propose fields via SCR only.

**Current structural slots (do not rename):** `game_tick`, `day`, `speed`, `paused`, `map_id`, `world_seed`, `starting_tile`, `pawns`, `hostiles`, `alerts`, `windows`, `fires`, `resources`, `things`, `buildings`, `zones`, `bills`, `research`, `weather`, `power`, `rooms`, `farms`, `derived`, `environment`, `combat_phase`, `lifecycle_phase`, `candidates`, `raw_fast`, `raw_strategic`, `observation`.

**Planned additive slots (names reserved; integrator applies):**

| Slot | Purpose | Proposed by |
|------|---------|-------------|
| `power` (typed / richer) | Critical unpowered + margin truth | P50-03 |
| `food` | Food effect / feasibility bag | P50-03 |
| `temperature` | Temp emergency + safe-location | P50-03 |
| `world` | WorldObservation attach (strategic bag) | P50-01 |

`ColonyState.model_config` currently allows extras; new **shared** fields still need SCR so Observer/dashboard stay aligned.

---

## `WorldObservation` (NEW — P50-01)

Not yet a production type. Frozen **shape intent**:

- Sources: STATIC (grid/settlements) → SLOW (factions/sites) → EVENT (quests/caravans/traders)
- Fields: tick, provenance per slice, UNKNOWN on missing, topology fingerprint
- Explicitly unsupported: `404` `/faction/relations`, `/world/caravan/path`
- Attach point: Observer strategic bag / `ColonyState.world` via SCR only

---

## `IntelligenceSnapshot`

Logical name for a persisted multi-domain observation at `(run_id, timeline_id, game_tick[, intelligence_snapshot_id])`.

Backed by `intelligence_snapshots` (+ related tables) in the intelligence SQLite store. Additive columns reserved by contract:

`run_id`, `timeline_id`, `game_tick`, `intelligence_snapshot_id`, `refresh_reason`, `provenance`

---

## `IntelligenceBundle` (`intelligence/models/bundle.py`)

Read-only multi-domain input for synthesis / briefs. Domains optional → UNKNOWN/degraded, never invented:

`observation_tick`, `world`, `local_map`, `resources`, `wildlife`, `human_capital`, `economy`, `construction`, `defense`, `calendar`, `dlc`, `recent_delta_labels`, `recent_outcome_labels`, `notes`

---

## `StrategicSynthesis` (`intelligence/models/synthesis.py`)

Evidence-backed SWOT + constraints. Core lists:

`strengths`, `weaknesses`, `opportunities`, `threats`, `hard_constraints`, `single_point_failures`, `strategic_dependencies`, `bottlenecks`, `questions`, `degraded_domains`, `notes`

Briefs that consume synthesis must pass `intelligence_snapshot_id` + `strategic_synthesis_id` (P50-01 adapters; Grand/Commander consumption = SCR).

---

## `PawnDossier` (`intelligence/models/pawns.py`)

Normalized colonist dossier from verified RIMAPI fields only. Key identity: `pawn_id`. Includes needs/skills/traits/work/health/social/policies/combat snapshots and DLC-nullable fields left null until matrix upgrades.

---

## `ColonyCapabilityMatrix` (`intelligence/models/human_capital.py`)

Colony-wide role coverage: `roles`, `conflicts`, `single_point_failures`, `missing_roles`, `notes`, provenance.

---

## `ConstructionMasterPlan` (`intelligence/models/construction.py`)

Construction portfolio / district / project plan. Reason codes for DEFERRED/LATER (P50-02 ownership of analyzers) must stay within the frozen vocabulary when published:

`PREREQUISITE`, `RESOURCE_RESERVE`, `LABOR_PRESSURE`, `WEALTH_PRESSURE`, `PHASE_MISMATCH`, `CAPABILITY_MISSING`, `ALREADY_SATISFIED`, `LOW_PRIORITY`

---

## Action effect semantics

### Existing transport/result enum (`ActionResult` in `models.py`)

`SUCCESS`, `ACCEPTED_PENDING`, `ALREADY_SATISFIED`, `PARTIAL_ACCEPTANCE`, `DEFERRED`, `REJECTED`, `FAILED_VERIFIED`, `TIMED_OUT`, `UNKNOWN_RESULT`, `CAPABILITY_MISSING`, `CIRCUIT_OPEN`, `INVALIDATED_BY_ROLLBACK`

Do not remove or rename without SCR.

### P50 effect-layer vocabulary (watchdogs / dashboard / survival)

Semantic effect states used in certification and UI (map onto `ActionResult` + pending ledger; do not invent parallel mutation paths):

| Effect state | Meaning |
|--------------|---------|
| `ACCEPTED` | Mutation accepted by executor/API |
| `PENDING` | Accepted; effect not yet verified |
| `SUCCESS` | Effect verified in game state |
| `FAILED` | Failure verified or rejected |
| `NO_EFFECT` | Accepted/attempted but no observable effect |
| `DEFERRED` | Intentionally not executed this cycle |

Pending reconcile uses existing `Ledger.complete_pending` (production caller = SCR from P50-03).

---

## Dashboard contracts

### `DashboardProjection` (`dashboard/projection.py`)

Builds read-only `DashboardState` from ledger (+ optional intelligence store). Must surface truth/health rather than silent empty defaults (`DATA_ERROR` / `UNKNOWN` vs `0` — P50-04).

### `IntelligencePanel` (`dashboard/models.py`)

Read-only Strategy intelligence overview. Status literals frozen:

`OK | PARTIAL | NO_DATA | DEGRADED | DATA_ERROR | UNKNOWN`

### `dashboard_metric_samples` (ledger schema)

Frozen columns (additive only via SCR):

`id`, `run_id`, `timeline_id`, `game_tick`, `population`, `food_days`, `outside_temperature`, `active_critical_alerts`, `active_high_alerts`, `combat_phase`, `power_generation`, `power_demand`, `power_margin`, `critical_unpowered`, `wealth`, `research_project`, `research_progress`, `medicine`, `meal_count`, `raw_food_count`, `population_downed`, `hostile_count`, `under_attack`, `grand_status`, `commander_status`, `needle_runtime`, `ai_mode`, `grand_latency_ms`, `commander_latency_ms`, `needle_latency_ms`, `rag_mode`, `rag_latency_ms`, `rag_selected_count`, `loop_duration_ms`, `observer_poll_latency_ms`, `get_count_per_min`, `mutation_count_per_min`, `controller_rss_mb`, `dashboard_rss_mb`, `sqlite_size_mb`, `log_size_mb`, `created_at`

Reserved future metric names (SCR to write from loop): `controller_loop_ms`, `intelligence_refresh_ms` (aliases or columns — integrator decides without breaking readers).

---

## Non-goals under this freeze

- No combat API / `combat.py` behavior changes (regression tests only)
- No god-mode / admin cheats
- No raw RIMAPI exposure to Needle or cloud models
- No Gate 9B or soak start from P50-CONTRACT-00
