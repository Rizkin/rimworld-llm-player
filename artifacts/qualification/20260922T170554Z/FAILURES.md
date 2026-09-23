# FAILURES

## Q-001
- run: `20260922T170554Z`
- tick: `None`
- feature: `lifecycle.cycles`
- expected: requested_cycles == completed_cycles == successful_cycles == 3
- actual: requested=3 completed=1 successful=0 bridge_health_all_ok=False planner_writes=[] failure_class=BRIDGE_HEALTH
- classification: `BRIDGE_HEALTH`
- artifact: `03_lifecycle/REPORT.md`
- fixed: `False`
- retest_artifact: ``
