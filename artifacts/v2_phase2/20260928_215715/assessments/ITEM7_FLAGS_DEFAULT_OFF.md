# Item 7 — Flags default OFF

## Flags
- `COMMITMENTS_ENABLED` → `Settings.commitments_enabled` (default False).
- `MONITORING_ENABLED` → `Settings.monitoring_enabled` (default False).
- Both effective only with `COUNCIL_ENABLED=true` (constructed inside the Council branch of `GameLoop.run`).
- `.env.example` documents both as `false`; `.env` / `.env.p50` do not set them.

## Flag-OFF identity (tests)
- `tests/unit/test_phase2_flags_default_off.py` (7):
  - Settings defaults False with env cleared.
  - `.env.example`, `.env.p50`, `.env` do not enable either flag.
  - AST guard: `CommitmentRuntime(` / `MonitoringRuntime(` constructed only under `if settings.commitments_enabled` / `if settings.monitoring_enabled`.
  - `GameLoop.__init__` leaves `_commitments` / `_monitoring` None.
  - Every `self._commitments.` / `self._monitoring.` use is None-guarded.
- Existing identity tests from items 2/4: flag-OFF Council request body unchanged (no addendum, no Phase 2 packet fields); flag-OFF parse keeps legacy shape; empty Phase 2 observation fields leave the Needle context byte-identical and are excluded from dumps.

## Verification
- ruff pass; `pytest -q`: 1 failed (pre-existing `test_faults_offline_suite_passes`), 1607 passed, 2 skipped.
