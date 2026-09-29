# Night run closeout (LIVE)

- Overall: **FAIL**
- Wall: 107.7 min of 360.0
- git HEAD: `5f9037b87bc8f2a02dd1056230c44366c5fb1600`

| Step | Verdict | Reason |
| --- | --- | --- |
| 0 Preflight + TPS gate | PASS | preflight clean; TPS 360.0 >= 300.0 |
| 1 Commitments rerun, Needle schema ON | FAIL | N3 no EXPLICIT slot link reached a satisfied outcome |
| 2 Bill probe LP-03b | PASS | add/update/suspend/remove each read back; bills restored |
| 3 Fire L1 no-fire check | PASS | fp_rows=0 fp_delivered=0 fire.alert_true_outside=0 triggers=['Need meal source'] monitoring_active=False |
| 4 Hands-off blocking-dialog trial | NOT_EXERCISED_NO_DIALOG_REPRODUCED | no BLOCKING_DIALOG incident occurred inside the budget |
| 5 Strong recovery live | NOT_EXERCISED_NO_SAFE_FAULT | qualification/faults.py injects provider/network/schema faults offline (mocks) plus a dead-port RIMAPI probe; none freezes the simulation. The only live stall sources are bridge test fixtures (spawn/incident class, god-m |

## Evidence

- step 0: `artifacts/night_run/20260929_191724/step0_preflight/PREFLIGHT.json`
- step 0: `artifacts/night_run/20260929_191724/step0_preflight/TPS_GATE.json`
- step 1: `artifacts/night_run/20260929_191724/step1_commitments/RUN_RECORD.json`
- step 1: `artifacts/night_run/20260929_191724/step1_commitments/LIVE_CRITERIA.json`
- step 1: `artifacts/night_run/20260929_191724/step1_commitments/COMMITMENTS_EVIDENCE.json`
- step 1: `artifacts/night_run/20260929_191724/step1_commitments/LINK_ROWS.json`
- step 2: `artifacts/night_run/20260929_191724/step2_bill_probe/STEP_RECORD.json`
- step 2: `artifacts/night_run/20260929_191724/step2_bill_probe/BILL_PROBE.json`
- step 3: `artifacts/night_run/20260929_191724/step3_fire_l1/RUN_RECORD.json`
- step 3: `artifacts/night_run/20260929_191724/step3_fire_l1/LIVE_CRITERIA.json`
- step 3: `artifacts/night_run/20260929_191724/step3_fire_l1/FIRE_EVIDENCE.json`
- step 4: `artifacts/night_run/20260929_191724/step4_dialog_trial/DIALOG_EVIDENCE.json`
- step 4: `artifacts/night_run/20260929_191724/step4_dialog_trial/LIVE_CRITERIA.json`
- step 5: `artifacts/night_run/20260929_191724/step5_strong_recovery/FAULT_HARNESS.json`

## Blockers

- NO_SAFE_STALL_FAULT (step 5): qualification/faults.py injects provider/network/schema faults offline (mocks) plus a dead-port RIMAPI probe; none freezes the simulation. The only live stall sources are bridge test fixtures (spawn/incident class, god-mode, forbidden for ActionExecutor) or undocumented RIMAPI routes (not invented).
