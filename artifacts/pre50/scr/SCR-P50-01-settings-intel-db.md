# SCR-P50-01: Settings intelligence DB path + CLI qualify wire

- **Author lane:** P50-01
- **Date:** 2026-09-23
- **Status:** APPLIED (p50/integration)

## Contract impact
- [ ] None (config path + CLI choice only)

## Files to touch (integrator-owned)
- `src/rimplayer/config.py` — additive `intelligence_db_path` / resolve under `runtime_dir`
- `src/rimplayer/cli.py` — add qualify phase `intelligence-runtime`
- `src/rimplayer/qualification/commands.py` — dispatch to owned module

## API / schema diff
- Default path: `{runtime_dir}/intelligence.db` (or sibling of ledger DB)
- CLI: `python -m rimplayer qualify intelligence-runtime` → `rimplayer.intelligence.qualify_runtime.cmd_qualify_intelligence_runtime`
- Live Phase 3 may later extend the same entry to hit BOT_DISPOSABLE_TEST; offline self-check ships in P50-01 owned package

## Apply steps
1. Add Settings field; do not change Ludeon profile paths.
2. Add `"intelligence-runtime"` to qualify choices.
3. Dispatch without importing ActionExecutor writes.

## Tests after apply
- `python -m rimplayer.intelligence.qualify_runtime` or wired CLI offline self-check
- `pytest -q tests/intelligence/runtime/test_fixtures_and_loop.py`

## Rollback
- Remove CLI choice; Settings field unused

## Dependencies
- None for offline self-check (module already callable)
- Live qualify depends on loop/observer SCRs
