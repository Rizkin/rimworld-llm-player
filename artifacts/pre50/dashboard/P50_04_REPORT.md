# P50-04 COMMAND-CENTER-TRUTH — Offline Report

**Lane:** P50-04 (`p50/04-command-center-truth` @ `D:\Rim_worldplayer-p50-04`)  
**Mode:** OFFLINE ONLY — RIMAPI sentinel `http://127.0.0.1:18765`, DB `runtime/p50_04/`, dashboard port **8784**  
**Date:** 2026-09-23  
**Status:** OFFLINE_PASS (Phase 3 live browser deferred)

## Delivered

| Item | Result |
|------|--------|
| `DASHBOARD_DB_MISMATCH` | Primary mismatch status on truth / data_health / diagnostics |
| Truth diagnostics | `GET /api/dashboard/diagnostics` + `dashboard-check` (`--run` / `--run-id`) |
| Seeded rich-run fixture | `perf_fixture.seed_rich_contract_run` → SQL↔projection↔HTTP↔WS |
| Run selection + timeline | Latest live; `/runs/:id` never swaps; timeline scoped |
| `DATA_ERROR` vs silent `[]` | Corrupt snapshot JSON → `DATA_ERROR` + `CORRUPT_ROW` |
| UNKNOWN vs 0 | Power `NO_GRID`/`NOT_RECORDED`; wealth `UNKNOWN`/`NOT_RECORDED`; observed 0 kept |
| Metric history consumer | `controller_loop_ms` (aliases `loop_duration_ms`); `intelligence_refresh_ms` read-ready |
| UI | Intelligence / colonists / construction / AI / actions / alerts / failures / dialogs + freshness labels |
| WS reconnect | Vitest reconnect + no-storm after `close()` |
| `dashboard-check` | Extended report fields; `--run` alias in check module |
| Synthetic 50-day DB perf | 6000 rows; see `PERF_50D.json` |
| Vitest | Fixture-driven; no Playwright |

## Tests

```
pytest tests/unit/test_p50_04_command_center_truth.py \
       tests/unit/test_dashboard_backend_truth.py \
       tests/unit/test_dashboard_metrics.py \
       tests/unit/test_dashboard_perf_50d.py -q
# 30 passed

cd dashboard && npm test -- --run
# 22 passed
```

## Artifacts

- `artifacts/pre50/dashboard/PERF_50D.json`
- `artifacts/pre50/dashboard/CONTRACT_RESULTS.json`
- `artifacts/pre50/dashboard/P50_04_REPORT.md` (this file)
- SCRs under `artifacts/pre50/scr/`

## Explicitly not done (by plan)

- Live RimWorld / browser truth (Phase 3)
- Gate 9B / soak
- Controller loop writes for new metric columns (SCR only)
