# Item 6 — Phase 2 metrics

## Scope
- `src/rimplayer/commitments/metrics.py::commitment_metrics(ledger, now_tick)`.
- `src/rimplayer/monitoring/metrics.py::monitoring_metrics(evaluations, surfacing, now_tick)` and `request_rate(counters)`.
- `scripts/phase2_metrics.py --db PATH [--run-id ID] [--out FILE]` — harvest from a run ledger.

## Definitions (all computed from SQLite; `None` = not measurable)
| metric | definition |
|---|---|
| CER@6h / CER@1d | commitments DONE with `closed_tick - created_tick <= H` / commitments with `created_tick + H <= now_tick` (H = 15000 / 60000 ticks). Superseded/cancelled/expired stay in the denominator. |
| blocked_count | distinct commitments with ≥1 BLOCKED event (`blocked_open_count` = currently BLOCKED) |
| expired_count | commitments in EXPIRED |
| silent_drop_count | union of `silent_drop_audit`: missing MATERIALIZED event, terminal status without terminal event, open and unchecked for > 3 monitor cadences |
| supersession_with_reason_rate | SUPERSEDED events with a non-empty reason / SUPERSEDED events |
| MonitoringCoverageRate | Σ distinct evaluated slots / Σ expected slots (`now // cadence - first_slot + 1`) over obligations |
| CriticalSignalStaleRate | STALE or UNAVAILABLE evaluations / evaluations of obligations whose `severity_if_stale` is CRITICAL |
| CriticalSignalSurfacedRate | Σ surfaced critical signals / Σ available critical signals over Needle + Council calls |
| AvailableNotSurfacedCount | Σ (available − surfaced) |
| requests_per_min | Δ cumulative transport request counter / Δ wall minutes (first to last `request_counters` row) |

## Verification
- ruff (touched files) pass; mypy (both metrics modules) pass.
- `pytest -q`: 1 failed (pre-existing `test_faults_offline_suite_passes`), 1600 passed, 2 skipped.
- New tests: `tests/unit/test_phase2_metrics.py` (6).
