# COLONY-INTELLIGENCE-01 / WAVE 2 Agent F (HUMAN_CAPITAL) — SHARED_CHANGE_REQUESTS
#
# Agent F made no edits to observer/state/loop/ledger/map_analyst/grand_strategy/
# strategic_epoch/planner/dashboard. Coordinator applies shared flips only.

## SCR-INTEL-F-001 — Matrix status flip for HUMAN_CAPITAL rows #70–#79
WAVE 2 derived analyzers now exist. Request Agent A / coordinator update
`docs/intelligence/INFORMATION_CAPABILITY_MATRIX.md` (+ JSON copies):
- #70–#77, #79: status `DEFERRED` → `AVAILABLE` (DERIVED_PYTHON; inputs from
  WAVE 1 PawnDossier).
- #78 Prisoner/recruit evaluation: remain `NEEDS_PROBE` until GET `/api/v1/map/pawns`
  (or documented prisoner detailed) schema is live-probed. Analyzer accepts
  optional `PawnDossier` candidates only — does not invent prisoner fields.

## SCR-INTEL-F-002 — Ledger tables (Agent J)
Additive persistence when Agent J lands:
- `capability_snapshots` (ColonyCapabilityMatrix JSON summary)
- `pawn_development_plans` (PawnDevelopmentPlan[] per tick)
- Optional nested recruitment_needs on capability snapshot
Do not dump full candidate fitness lists every FAST_STATE tick — COMMANDER_REFRESH.

## SCR-INTEL-F-003 — Grand/Commander brief consumers (Agent K)
- GrandStartupBrief CAPABILITIES + PAWN DEVELOPMENT sections should consume
  `ColonyCapabilityMatrix` SPF/missing roles and compact `PawnDevelopmentPlan`
  (named roles, reason_codes) — not hediff dumps.
- CommanderBrief: recruitment P0 needs + role conflicts.
- Needle: capability summary only (coverage bands), not full matrix.

## SCR-INTEL-F-004 — Package root `__init__.py`
Prefer leaf imports:
  `from rimplayer.intelligence.analyzers.human_capital import analyze_human_capital`
Agent F additively exported from `models/__init__.py` and `analyzers/__init__.py`
only. Do not force contested package-root re-exports until WAVE 1 merge settles.

## SCR-INTEL-F-005 — WorkTags bitflag decode (carry SCR-INTEL-E-005)
Still do not invent WorkTags enum mapping. Incapabilities remain from
`disabled_work_types` / skill disabled flags / work_priorities.is_totally_disabled.

## SCR-INTEL-F-006 — No recruit / work-priority mutation from intel
RecruitmentNeeds and RecruitCandidateEvaluation are plan-only. Any future
work-priority or recruit ActionIntent must stay behind ActionExecutor allowlist —
never from intelligence analyzers.
