# Night run closeout (DRY RUN)

- Overall: **NOT_EXERCISED**
- Wall: 0.1 min of 240.0
- git HEAD: `5325f575d76aa07857014da1110c12d176e46c2e`

| Step | Verdict | Predicted live | Reason |
| --- | --- | --- | --- |
| 0 Preflight + TPS gate | NOT_EXERCISED_DRY_RUN | TPS gate | dry run: static preflight only, no TPS gate; would block live: outside 21:00-06:00 local and --force-time not given |
| 1 Commitments rerun, Needle schema ON | NOT_EXERCISED_DRY_RUN | LIVE | flags=['council_enabled', 'commitments_enabled', 'monitoring_enabled', 'commitment_actions_enabled', 'needle_commitment_schema_enabled'] missing=[] |
| 2 Bill probe LP-03b | NOT_EXERCISED_DRY_RUN | LIVE | bill save pick: {'save': 'v21_base_worktable', 'reason': 'default: BASE_SAVE', 'sha256': 'e37febb67d5118d07e4e550322ee7d2994c7d54946338c18cf5c9d8a2d1c2f12'} |
| 3 Fire L1 no-fire check | NOT_EXERCISED_DRY_RUN | LIVE | normal 20-min run on v21_base_manualprio ('Need meal source' seen there before) |
| 4 Hands-off blocking-dialog trial | NOT_EXERCISED_DRY_RUN | LIVE (may end NOT_EXERCISED_NO_DIALOG_REPRODUCED) | Gate B saw 4 dialog terminals in 60 x 15-min runs on gateb_frozen_base; 3 attempts give a low reproduction chance |
| 5 Strong recovery live | NOT_EXERCISED_DRY_RUN | NOT_EXERCISED_NO_SAFE_FAULT | qualification/faults.py injects provider/network/schema faults offline (mocks) plus a dead-port RIMAPI probe; none freezes the simulation. The only live stall sources are bridge test fixtures (spawn/incident class, god-m |

## Evidence

- step 0: `artifacts/night_run/dryrun_20260929_191408/step0_preflight/PREFLIGHT.json`

## Blockers

- NO_SAFE_STALL_FAULT (step 5): qualification/faults.py injects provider/network/schema faults offline (mocks) plus a dead-port RIMAPI probe; none freezes the simulation. The only live stall sources are bridge test fixtures (spawn/incident class, god-mode, forbidden for ActionExecutor) or undocumented RIMAPI routes (not invented).
