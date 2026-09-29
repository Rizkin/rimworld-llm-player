# Night run closeout (LIVE)

- Overall: **NOT_EXERCISED_MACHINE_STARVED**
- Wall: 3.1 min of 240.0
- git HEAD: `6b788dc30927fd99039d83a24ded8a8778110506`

| Step | Verdict | Reason |
| --- | --- | --- |
| 0 Preflight + TPS gate | NOT_EXERCISED_MACHINE_STARVED | TPS 45.8 over 82.46 s -> STARVED |
| 1 Commitments rerun, Needle schema ON | NOT_EXERCISED_MACHINE_STARVED | night aborted at step 0: TPS 45.8 over 82.46 s -> STARVED |

## Evidence

- step 0: `artifacts/night_run/20260929_235546/step0_preflight/PREFLIGHT.json`
- step 0: `artifacts/night_run/20260929_235546/step0_preflight/TPS_GATE.json`

## Blockers

