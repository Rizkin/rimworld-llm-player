# SCR-P50-04: Controller metric sample writes (loop ms / intelligence refresh)

- **Author lane:** P50-04
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [x] Listed interfaces in docs/P50_SHARED_CONTRACTS.md: `dashboard_metric_samples` reserved names `controller_loop_ms`, `intelligence_refresh_ms`

## Files to touch (integrator-owned)
- `src/rimplayer/ledger.py` — additive columns + `record_metric_sample_if_due` kwargs
- `src/rimplayer/loop.py` — pass measured loop duration + intelligence refresh latency into sampler `extra`

## API / schema diff
- Additive REAL columns on `dashboard_metric_samples`:
  - `controller_loop_ms` (preferred name; may alias/mirror existing `loop_duration_ms`)
  - `intelligence_refresh_ms`
- Readers already consume via dashboard projection (`MetricPoint.controller_loop_ms` falls back to `loop_duration_ms`; `intelligence_refresh_ms` stays NULL / NOT_RECORDED until written).

## Apply steps
1. Add migration entries for the two REAL columns (same pattern as existing `_migrate_metric_samples`).
2. Extend `Ledger.record_metric_sample_if_due` INSERT to include the columns.
3. In `GameLoop`, measure wall ms for the main cycle and for intelligence refresh (when wired by P50-01 SCR) and pass as `extra["controller_loop_ms"]` / `extra["intelligence_refresh_ms"]` into `record_live_sample`.
4. Keep writing `loop_duration_ms` for backward compatibility (same value as controller_loop_ms is fine).

## Tests after apply
- `pytest tests/unit/test_dashboard_metrics.py tests/unit/test_p50_04_command_center_truth.py -q`
- Confirm projection `controller_loop_ms` / `intelligence_refresh_ms` non-null after a fake loop sample.

## Rollback
- Drop the two columns only if never written in production DBs; otherwise leave nullable and stop writing.

## Dependencies
- P50-01 loop intelligence hooks SCR (for real `intelligence_refresh_ms` values); until then column may remain NULL.
