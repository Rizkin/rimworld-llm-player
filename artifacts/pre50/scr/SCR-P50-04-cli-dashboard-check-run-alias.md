# SCR-P50-04: CLI dashboard-check `--run` alias

- **Author lane:** P50-04
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [ ] None (CLI UX only)

## Files to touch (integrator-owned / shared)
- `src/rimplayer/cli.py` — add `--run` as alias for `--run-id` on `dashboard-check`

## API / schema diff
- None. `python -m rimplayer.dashboard.check` already accepts `--run` / `--run-id`.

## Apply steps
1. On the `dashboard-check` argparse group, register `--run` with `dest="run_id"` (same as `--run-id`).
2. Keep existing `--controller-db` wiring.

## Tests after apply
- `pytest tests/unit/test_cli.py -q`
- `python -m rimplayer.dashboard.check --help` shows `--run`

## Rollback
- Remove the alias flag.

## Dependencies
- None
