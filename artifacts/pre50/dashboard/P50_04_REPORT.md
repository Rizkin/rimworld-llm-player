# P50-04 COMMAND-CENTER-TRUTH — Report

**Lane:** integrated on `p50/integration` @ `D:\Rim_worldplayer` (offline work originated on P50-04 worktree)  
**Mode:** OFFLINE_PASS + **LIVE_PASS** (Phase 3 browser truth)  
**Date:** 2026-09-23  
**Status:** **LIVE_PASS** — see live section below + `LIVE_BROWSER_REPORT.md`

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

## Live section (Phase 3 step 3) — LIVE_PASS

| Item | Result |
|------|--------|
| Dashboard port | **8787** (production default) |
| DB match | `runtime/data/rimplayer.sqlite3` — **no `DASHBOARD_DB_MISMATCH`** |
| Short hybrid runs | `e4ec9b42-…` (tick advance 332720→360972) + `970d5d15-…` (restart carrier) |
| HTTP/WS truth | run id, tick, pop, food, actions, alerts, intel, failures, save |
| Grand/Commander/Needle | panels present; Needle layers=16 + route=needle on run1; doctrine/epoch empty without Grand cadence |
| `/runs` navigation | historical fetch without live cross-contamination |
| Dashboard-only restart | controller unaffected; WS recovers; UI/API repopulates |
| Browser MCP | absent — documented manual checklist + probe JSON |

Primary artifacts:
- `artifacts/pre50/dashboard/LIVE_BROWSER_REPORT.md`
- `artifacts/pre50/dashboard/LIVE_BROWSER_PROBE.json`
- `artifacts/pre50/dashboard/DASHBOARD_RESTART_EVIDENCE.json`
- `artifacts/pre50/dashboard/dashboard_check_p50_04.json`

## Still out of scope

- Gate 9B / soak / P50-05
- Controller loop writes for new metric columns (SCR only)
