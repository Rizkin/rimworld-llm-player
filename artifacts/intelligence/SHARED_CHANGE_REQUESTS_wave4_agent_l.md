# COLONY-INTELLIGENCE-01 / WAVE 4 Agent L — SHARED_CHANGE_REQUESTS
#
# Agent L implemented dashboard intelligence UI + projection from IntelligenceStore.
# Did NOT edit observer.py / loop.py / ledger.py / grand_strategy / planner.
# Coordinator: apply shared wiring when merging WAVE 4.

## SCR-INTEL-L-001 — Intelligence DB path for dashboard (optional Settings)
Dashboard defaults to `{ledger_db.parent}/intelligence.db` via
`default_intelligence_db_path`. CLI `dashboard` already passes that path.
When Settings gains `intelligence_db_path`, thread it through:
- GameLoop / refresh manager persist target
- `create_app(..., intelligence_db_path=settings.intelligence_db_path())`
Until then sibling-of-ledger default is OK for local runs.

## SCR-INTEL-L-002 — Observer / GameLoop must persist dossiers (from SCR-J-003)
Dashboard only *reads* IntelligenceStore. Without SCR-J-003 wiring, UI stays
NO_DATA with honest UNKNOWN labels (not fake healthy zeros). Apply J-003 first
so Strategy intelligence panels populate on live runs.

## SCR-INTEL-L-003 — Ledger mirror tables (from SCR-J-002) — optional
If coordinator mirrors intel tables into controller ledger, add
`DashboardRepository` readers and prefer ledger over sibling `intelligence.db`.
Until then, keep IntelligenceStore as source of truth for history.

## SCR-INTEL-L-004 — PRE50 gate label
When PRE50 readiness list is updated (§62), mark `DASHBOARD_INTELLIGENCE`
PASS after focused UI/API tests + one live recon shows freshness strip +
overview domains without invented zeros. Do not start Gate 9B / soak here.

## SCR-INTEL-L-005 — Needle / cloud exposure
Dashboard shows human-operator intelligence only. Never pipe dashboard
`IntelligencePanel` JSON into Needle/cloud prompts (candidate IDs + compact
briefs from Agent K remain the planner surface).
