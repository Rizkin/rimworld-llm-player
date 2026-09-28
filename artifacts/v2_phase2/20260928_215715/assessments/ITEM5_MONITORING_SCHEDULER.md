# Item 5 — MonitoringScheduler

## Scope
- `src/rimplayer/monitoring/obligations.py`: fixed set of 10 `MonitoringObligation`s over facts the Observer already fetches.
- `src/rimplayer/monitoring/scheduler.py`: evaluates each obligation at most once per cadence slot (`tick // cadence`), classifying FRESH / STALE / UNAVAILABLE.
- `src/rimplayer/monitoring/runtime.py`: loop facade; persists evaluations, request counters and surfacing rows to SQLite.
- `src/rimplayer/observer.py`: read-only `last_strategic_tick` property (no poll change).
- `src/rimplayer/loop.py`: gated by `settings.monitoring_enabled` (Council mode only), default OFF.

## Obligations
| id | cadence (ticks) | max staleness | severity if stale | source |
|---|---|---|---|---|
| food.days | 2500 | 9000 | HIGH | strategic things |
| medicine.stock | 15000 | 15000 | LOW | strategic resources |
| temperature.outdoor | 2500 | 2500 | HIGH | fast weather |
| hostiles.presence | 2500 | 2500 | CRITICAL | fast creatures summary |
| fire.alert | 2500 | 2500 | CRITICAL | fast alerts |
| population.downed | 2500 | 9000 | HIGH | strategic colonists detailed |
| population.living | 2500 | 2500 | HIGH | fast colonists |
| research.current | 15000 | 15000 | LOW | strategic research progress |
| commitments.open | 2500 | 5000 | MEDIUM | commitment ledger (only when commitments ON) |
| alerts.lethal_needs | 2500 | 2500 | HIGH | fast alerts |

Excluded: `power.margin` (read 0.0 in all 106 outcome_fixes samples), `construction.backlog` (fields unverified on RIMAPI 1.10.0), `letters` (capability unproven).

## Freshness
- Fast sources: present in `raw_fast` → source tick = current tick.
- Strategic sources: present in `raw_strategic` and `Observer.last_strategic_tick` known → source tick = last strategic poll tick.
- Ledger: current tick when commitments are enabled; obligation dropped otherwise.

## Surfacing
- `signals()` = CRITICAL/HIGH latest evaluations (fresh findings, stale/unavailable sources), max 6, CRITICAL first then obligation order.
- Needle: `monitoring_signals` on `PlannerObservation` → mandatory `SIGNAL` line (≤160 chars). Surfacing row records critical signals available vs contained in the rendered line.
- Council: `council_factory` wraps the commitment context factory (or builds a signals-only context); recorded only when a Council request is actually assembled.

## RIMAPI load
- Zero new requests: monitoring reads `ColonyState` and a snapshot copy of `Transport.route_counts` taken in the loop. No new task/poller; observer poll rates unchanged.
- Guards: commitments/ and monitoring/ added to the single-writer import guard; static scan rejects httpx/transport/executor/observer imports and `.request(`/`AsyncClient`/`route_counts` tokens.

## Hierarchy
- Monitoring-signal surfacing into Council/Needle packets goes beyond the four ADR-thaw items; it is flag-gated and flagged in the report as required.

## Verification
- `ruff check` touched files: pass.
- `mypy src/rimplayer/monitoring src/rimplayer/loop.py src/rimplayer/observer.py`: pass.
- `pytest -q`: 1 failed (pre-existing `test_faults_offline_suite_passes`), 1594 passed, 2 skipped.
- New tests: `tests/unit/test_monitoring_scheduler.py` (14), architecture guard extended.
