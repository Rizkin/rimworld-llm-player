# QUALIFICATION_MATRIX (campaign rollup)

Rollup for Gate 9B readiness. Historical per-run FAIL rows in repo `QUALIFICATION_MATRIX.md` are not wiped.

- campaign_run_id: `20260922T224448Z`
- READY_FOR_GATE_9B: `true`
- artifact: `artifacts/qualification/20260922T224448Z`

## Requirements

| Requirement | OK | Blocking | Artifact | Detail |
| --- | --- | --- | --- | --- |
| `q001_fixed_retested` | `True` | `True` | `artifacts/qualification/20260922T161546Z/FAILURES.json` | fixed=True retest=artifacts/qualification/20260922T163413Z/00_environment/environment.json effective_ai_mode=hybrid |
| `bridge_live_health` | `True` | `True` | `artifacts/qualification/20260922T224448Z/21_qualification/bridge_health.json` | bridge health ok in 20260922T224448Z |
| `cloud_grand_commander` | `True` | `True` | `artifacts/qualification/20260922T164750Z/02_cloud/REPORT.md` | grand=True commander=True run=20260922T164750Z |
| `no_advertised_unrouted_needle_tools` | `True` | `True` | `NEEDLE_TOOL_MATRIX.md` | registered=93 presented_eligible=27 unrouted=66 advertised_unrouted=[] |
| `lifecycle` | `True` | `True` | `artifacts/qualification/20260922T172317Z/03_lifecycle/summary.json` | requested=3 completed=3 successful=3 bridge_health_all_ok=True |
| `naming_e2e` | `True` | `True` | `artifacts/qualification/20260922T174432Z/07_dialogs/summary.json` | naming_e2e.ok=True bridge=True |
| `unknown_fail_closed` | `True` | `True` | `artifacts/qualification/20260922T174432Z/07_dialogs/summary.json` | unknown_fail_closed_ok=True |
| `safe_actions` | `True` | `True` | `artifacts/qualification/20260922T175551Z/05_actions/summary.json` | required_pass=['pause_resume', 'speed', 'save', 'set_forbidden', 'stockpile', 'growing_zone', 'blueprint', 'research', 'work_priority', 'draft', 'undraft', 'movement'] required_fail=[] not_testable=['equipment', 'medical', 'bills'] |
| `draft_stand_down_redraft` | `True` | `True` | `artifacts/qualification/20260922T202704Z/09_combat/summary.json` | wave1_draft=True stand_down=True wave2_redraft=True |
| `hierarchy` | `True` | `True` | `artifacts/qualification/20260922T203602Z/20_integrated/summary.json` | grand=1 commander=3 needle=14 shared=1/1 ticks_resumed=True |
| `personality_cadence_e2e` | `True` | `True` | `artifacts/qualification/20260922T220709Z/18_dashboard/summary.json` | personality.ok=True cadence.ok=True |
| `faults` | `True` | `True` | `artifacts/qualification/20260922T222553Z/19_fault_injection/summary.json` | offline_ok=True live_ok=True fault_count=13 |
| `timeline_rollback` | `True` | `True` | `artifacts/qualification/20260922T222553Z/19_fault_injection/summary.json` | timeline_rollback.ok=True |
| `five_day_4_to_6` | `True` | `True` | `artifacts/qualification/20260922T224448Z/21_qualification/summary.json` | completed=6/6 controller_failures=0 gameplay_losses=0 gameplay_passes=6 |
| `zero_unresolved_controller_critical` | `True` | `True` | `artifacts/qualification/20260922T224448Z/FAILURES.md` | unresolved_count=0 |
| `dlc_honest_level` | `True` | `False` | `artifacts/qualification/20260922T223618Z/17_dlc/summary.json` | result_level=OFFLINE_PASS live_ok=False (OFFLINE_PASS acceptable per Phase L) |

## Gate status (culminating five-day campaign)

- `offline`: `OFFLINE_PASS`
- `environment`: `NOT_RUN`
- `cloud`: `LIVE_EXERCISED`
- `lifecycle`: `LIVE_EXERCISED`
- `dialogs`: `E2E_PASS`
- `actions`: `E2E_PASS`
- `combat`: `E2E_PASS`
- `hierarchy`: `E2E_PASS`
- `dashboard`: `E2E_PASS`
- `faults`: `E2E_PASS`
- `dlc`: `OFFLINE_PASS`
- `five-day`: `E2E_PASS`

## Historical FAIL gate snapshots (retained)

- `20260922T161407Z`: offline=FAIL
- `20260922T161546Z`: offline=FAIL
- `20260922T163346Z`: offline=FAIL
- `20260922T164303Z`: cloud=FAIL
- `20260922T164452Z`: cloud=FAIL
- `20260922T165458Z`: lifecycle=FAIL
- `20260922T170554Z`: lifecycle=FAIL
- `20260922T173539Z`: dialogs=FAIL
- `20260922T173905Z`: dialogs=FAIL
- `20260922T175425Z`: actions=FAIL
- `20260922T182139Z`: combat=FAIL
- `20260922T205948Z`: dashboard=FAIL
- `20260922T210459Z`: dashboard=FAIL
- `20260922T212909Z`: dashboard=FAIL
- `20260922T223604Z`: dlc=FAIL
