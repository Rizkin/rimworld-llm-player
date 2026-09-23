# COLONY-INTELLIGENCE-01 / WAVE 2 Agent H — SHARED_CHANGE_REQUESTS
#
# Agent H primary work is new modules under intelligence/{models,analyzers}.
# Coordinator: apply only if accepted. No observer/state/loop/ledger/combat edits by H.

## SCR-INTEL-H-001 — Package-root `__init__.py` additive exports (optional)
Prefer leaf imports. If exporting from package root, add only:
- `analyze_construction`, `analyze_defense`, `analyze_calendar`, `analyze_schedules`, `analyze_policies`
- `ConstructionMasterPlan`, `DefenseDossier`, `StrategicCalendar`, `SchedulePlan`, `PolicyDossier`
Do not replace sibling WAVE 1/2 agent exports.

## SCR-INTEL-H-002 — `models/__init__.py` / `analyzers/__init__.py`
Agent H already applied additive exports for construction/defense/calendar alongside
human_capital / world / topology. If merge conflict: keep **all** sibling exports.

## SCR-INTEL-H-003 — Live probe GET `/api/v1/time-assignments` (matrix #94)
Read-only probe required before SchedulePlan leaves NEEDS_PROBE.
Do not allowlist POST colonist/time-assignment. Persist sample under
`artifacts/intelligence/live_time_assignments_probe.json` when probed.
`analyze_schedules(..., time_assignments_payload=)` already accepts a raw payload.

## SCR-INTEL-H-004 — Policy contents / outfits (matrix #93 / #91)
Policy IDs are observed; full policy bodies and outfit defs remain PARTIAL.
Optional GET `/api/v1/outfits` probe — still plan-only unless an allowlisted mutation exists.

## SCR-INTEL-H-005 — Datetime season key confirmation (matrix #130)
Season on StrategicCalendar stays PARTIAL until live `/api/v1/datetime` sample confirms
season/quadrum key names (Agent B GameContext path). Do not invent season from day math.

## SCR-INTEL-H-006 — Quest expiry field verification (matrix #135)
Calendar marks quest expiries NEEDS_PROBE until active quest rows expose verified expiry.
Wire QuestDossier list into `analyze_calendar(..., quests=)` after Agent B probe.

## SCR-INTEL-H-007 — Ledger tables (Agent J)
When persistence lands, additive tables:
- `construction_projects` (project_id, bucket, phase, candidate_id, tick)
- optional `defense_snapshots`, `strategic_calendar` deadline summaries
Never persist full cell grids. Map candidates stay fingerprint + candidate_id only.

## SCR-INTEL-H-008 — Planner brief wiring (Agent K)
GrandStartupBrief CONSTRUCTION / DEFENSE / CALENDAR sections should consume:
- `planner_construction_view(plan)`
- `planner_defense_view(dossier)`
- `commander_deadline_list(calendar)` / `needle_near_term_deadlines(calendar)`
No coordinates from planners; ActionExecutor remains blueprint placer.

## SCR-INTEL-H-009 — Combat stays FROZEN
Do not wire DefenseDossier into CombatDirector mutations. Analysis only.
Safe/retreat/fallback zones remain DEFERRED (matrix #106–#109).

## SCR-INTEL-H-010 — ColonySystems SchedulesSlice default
Agent H set `SchedulesSlice.status` default to `NEEDS_PROBE` (was UNKNOWN stub).
Economy tests updated. Coordinator: keep aligned with `SchedulePlan`.
