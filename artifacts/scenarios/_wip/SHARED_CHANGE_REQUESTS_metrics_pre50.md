# SHARED_CHANGE_REQUESTS — Track F Telemetry (PRE50 F001–F024)

Owned by metrics/telemetry track. Coordinator reconciles shared surfaces during Track J merge.
No 50-day soak in this track.

## ROOT_CAUSE

`dashboard_metric_samples` only stored population, food_days, temperature, alert counts, and combat_phase.
Power / wealth / research / medicine history were absent; the UI hard-coded empty trends and treated missing like “not sampled” / em-dash rather than an explicit **not recorded** vs real **0**.

## Applied (metrics agent — this track)

| Area | Change |
| --- | --- |
| `src/rimplayer/dashboard/metric_extract.py` | New optional extractors; missing → `None`, observed zero stays `0` |
| `src/rimplayer/dashboard/sampler.py` | Same loop: `record_live_sample` → `extract_metric_sample` → `record_metric_sample_if_due` (no second sampler) |
| `src/rimplayer/ledger.py` | Additive metric columns + `_migrate_metric_samples`; extended `record_metric_sample_if_due` |
| `src/rimplayer/dashboard/models.py` / `projection.py` | `MetricPoint` + projection map new columns |
| `dashboard/src/*` | Trends/tiles show **not recorded** for null; real zeros render as `0` |
| `tests/unit/test_dashboard_metrics.py` | Focused F001–F024 coverage |

## Cadence / growth (F017–F020)

| Item | Value |
| --- | --- |
| Gap | existing `METRIC_GAP_TICKS = 500` (within F018 “existing cadence”) |
| 50d rows | `3_000_000 / 500 = 6000` |
| Est. table size | `< ~2 MB` at ~280 B/row |

## Metrics sampled when evidence exists

**Already:** population, food_days, outside_temperature, active_critical/high_alerts, combat_phase.

**Added (nullable):** power_generation, power_demand, power_margin, critical_unpowered, wealth, research_project, research_progress, medicine, meal_count, raw_food_count, population_downed, hostile_count, under_attack, grand_status, commander_status, needle_runtime, ai_mode, grand/commander/needle_latency_ms, rag_mode, rag_latency_ms, rag_selected_count, loop_duration_ms, observer_poll_latency_ms, get_count_per_min, mutation_count_per_min, controller_rss_mb, dashboard_rss_mb, sqlite_size_mb, log_size_mb.

Power uses live keys (`current_power`, `total_consumption`, …) and legacy (`margin`/`net`/`current`/`needed`). Wealth only from `resources.wealth` (dossier-verified). No retrieved RAG prose in samples.

## Still coordinator / optional loop enrichment

1. **`loop.py` (shared):** optionally publish into `extra` when available (do not invent):
   - `grand_latency_ms`, `commander_latency_ms`, `needle_latency_ms`
   - `rag_mode`, `rag_latency_ms`, `rag_selected_count` (counts/latency only)
   - `loop_duration_ms`, `observer_poll_latency_ms`
   - `get_count_per_min`, `mutation_count_per_min` if transport counters exist
   - `dashboard_rss_mb` if dash process RSS is known
2. Do **not** add a second metric polling loop.
3. Do **not** start the 50-day soak from this track.
4. Reconcile if Track D also touched `ledger.py` / projection the same wave — keep additive metric columns.

## Merge notes

- `ledger.py` + `sampler.py` are shared-surface edits applied here and listed for coordinator review.
- Combat / Gate 9B / normal profile untouched.
- Missing metric must remain SQL `NULL` / UI **not recorded**; never coerce to `0`.
