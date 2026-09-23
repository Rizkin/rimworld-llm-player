# STATUS_RECONCILIATION

- diagnostic_run: `20260923T033727Z`
- run_path: `D:\Rim_worldplayer\artifacts\diagnostic\20260923T033727Z`
- ui_historical_pass_run: `20260922T220709Z` (dashboard gate=E2E_PASS)
- latest_qualification_ready_run: `20260922T224448Z` (ready_for_gate_9b=True)

## Truth classes

- `CURRENT_PASS`
- `CURRENT_FAIL`
- `CURRENT_UNKNOWN`
- `HISTORICAL_FAIL_FIXED`
- `HISTORICAL_PASS_REGRESSION_REOPENED`
- `NOT_TESTABLE`
- `NOT_IMPLEMENTED`

## Living doc header claims

- `current_gate`: `QUALIFICATION_CAMPAIGN`
- `status`: `PENDING_01_02_PASS`
- `CHECKLIST.md`: `present`

## Subsystems

### dashboard_ui
- latest_artifact: `artifacts/qualification/20260922T220709Z/18_dashboard/`
- latest_PASS: `20260922T220709Z`
- latest_FAIL: `none_recorded_in_this_reconciliation`
- PASS_superseded_FAIL: `n/a`
- newer_regression: `reported_operator_UI_break_unverified`
- doc_claim: PENDING_01_02_PASS
- truth: `HISTORICAL_PASS_REGRESSION_REOPENED`
- notes: Dashboard E2E was E2E_PASS in 20260922T220709Z; fresh UI failure reported — treat as regression until new probe.

### offline_suite
- latest_artifact: `artifacts/qualification/20260922T224448Z/01_offline/`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `none_in_latest_ready_run`
- PASS_superseded_FAIL: `yes_historically`
- newer_regression: `unknown_pending_today_rerun`
- doc_claim: PENDING_01_02_PASS
- truth: `CURRENT_UNKNOWN`
- notes: Re-run under this diagnostic 01_repo before trusting.

### hierarchy
- latest_artifact: `artifacts/qualification/20260922T224448Z`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `historical_compressed_smoke_cab98cb4`
- PASS_superseded_FAIL: `yes_in_qualification_artifact`
- newer_regression: `not_rerun_this_campaign`
- doc_claim: mixed (PENDING header vs later ready prose)
- truth: `CURRENT_UNKNOWN`
- notes: Do not copy Sep 22 PASS forward; requalify later.

### dialogs
- latest_artifact: `artifacts/qualification/20260922T224448Z`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `none_in_latest_ready_run`
- PASS_superseded_FAIL: `yes`
- newer_regression: `not_rerun`
- doc_claim: mixed
- truth: `CURRENT_UNKNOWN`
- notes: Historical E2E_PASS; fresh diagnostic pending.

### combat
- latest_artifact: `artifacts/qualification/20260922T224448Z`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `none_in_latest_ready_run`
- PASS_superseded_FAIL: `yes`
- newer_regression: `not_rerun`
- doc_claim: mixed
- truth: `CURRENT_UNKNOWN`
- notes: Full live combat not started by diag-harness/offline-now.

### faults
- latest_artifact: `artifacts/qualification/20260922T224448Z`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `none_in_latest_ready_run`
- PASS_superseded_FAIL: `yes`
- newer_regression: `not_rerun`
- doc_claim: mixed
- truth: `CURRENT_UNKNOWN`
- notes: 

### five_day
- latest_artifact: `artifacts/qualification/20260922T224448Z/21_qualification/`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `none_in_latest_ready_run`
- PASS_superseded_FAIL: `yes`
- newer_regression: `not_rerun`
- doc_claim: mixed
- truth: `CURRENT_UNKNOWN`
- notes: 6/6 claimed historically; Gate 9B not started this campaign.

### gate9b_readiness
- latest_artifact: `artifacts/qualification/20260922T224448Z/GATE9B_READINESS.json`
- latest_PASS: `20260922T224448Z`
- latest_FAIL: `n/a`
- PASS_superseded_FAIL: `n/a`
- newer_regression: `UI_regression_reopens_readiness`
- doc_claim: manifest ready_for_gate_9b=True; IMPLEMENTATION_STATUS status=PENDING_01_02_PASS
- truth: `HISTORICAL_PASS_REGRESSION_REOPENED`
- notes: Historical READY_FOR_GATE_9B=true is immutable under qualification/; new diagnostic GATE9B_READINESS starts false until evidenced.

### benchmark_lock
- latest_artifact: `artifacts/runs/benchmark_lock.json + series3/SERIES.json`
- latest_PASS: `registered_not_started`
- latest_FAIL: `n/a`
- PASS_superseded_FAIL: `n/a`
- newer_regression: `ai_mode_none_vs_product_hybrid`
- doc_claim: series 3 registered; product path hybrid
- truth: `CURRENT_UNKNOWN`
- notes: runs_started=false; do not start Gate 9B; lock AI mode needs explicit decision later.

### needle_tools
- latest_artifact: `NEEDLE_TOOL_MATRIX.md / semantic registry`
- latest_PASS: `inventory_only`
- latest_FAIL: `C-10 meal bills path unverified`
- PASS_superseded_FAIL: `no`
- newer_regression: `unknown`
- doc_claim: matrix present
- truth: `CURRENT_UNKNOWN`
- notes: Sibling defect-reaudit owns live tool hide/show.

## Campaign rule

Do not promote historical qualification PASS into this diagnostic run.
UI starts as `HISTORICAL_PASS_REGRESSION_REOPENED` until a fresh UI probe says otherwise.
