# FAILURES

## Q-001
- run: `20260922T173905Z`
- tick: `None`
- feature: `dialogs.naming_e2e`
- expected: bridge live + naming E2E + unknown fail-closed + pause ownership
- actual: ok=False naming=False bridge=True offline=True reason=naming_verification_failed failure_class=PLANNER_WRITES
- classification: `PLANNER_WRITES`
- artifact: `07_dialogs/REPORT.md`
- fixed: `False`
- retest_artifact: ``
