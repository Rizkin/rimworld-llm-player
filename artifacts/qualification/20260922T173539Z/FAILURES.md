# FAILURES

## Q-001
- run: `20260922T173539Z`
- tick: `None`
- feature: `dialogs.naming_e2e`
- expected: bridge live + naming E2E + unknown fail-closed + pause ownership
- actual: ok=False naming=False bridge=True offline=True reason=naming_dialog_not_observed failure_class=NAMING_NOT_OBSERVED
- classification: `NAMING_NOT_OBSERVED`
- artifact: `07_dialogs/REPORT.md`
- fixed: `False`
- retest_artifact: ``
