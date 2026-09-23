# COLONY-INTELLIGENCE-01 / WAVE 2 Agent F (HUMAN_CAPITAL) — §68 agent report
#
# AGENT: F
# DOMAINS: HUMAN_CAPITAL (F001–F024)
# DATE: 2026-09-23
# WAVE: 2

## AGENT
F (HUMAN_CAPITAL)

## DOMAINS
- Colony capability matrix / role coverage / fragility (F001–F007)
- Role conflicts (F008)
- Pawn development plans — portfolio primary/secondary/backup (F009–F018, F024)
- Recruitment needs + optional recruit-candidate evaluation (F019–F022)
- Focused unit scenarios (F023)

## OBSERVABLE fields (inputs reused from WAVE 1 — not re-collected)
- PawnDossier.skills[]: name, level, passion, permanently/totally_disabled
- disabled_work_types / work_priorities.is_totally_disabled
- health.is_dead / health.is_downed
- name, pawn_id
- Optional when present: ideology_role, mechanitor, psylink_level (else NOT_EXPOSED)

## DERIVED fields
- ColonyCapabilityMatrix per RoleFamily: primary, backups, coverage band, fragility, candidates
- Coverage: NONE / SINGLE_POINT_FAILURE / WEAK_BACKUP / ADEQUATE / STRONG (UNKNOWN for DLC)
- RoleConflict[] (e.g. ONLY_COOK_IS_ONLY_GROWER, ONLY_DOCTOR_IS_FRONTLINE_*)
- RoleFitnessComponents: skill_score, passion_bonus, incapability_penalty, health_penalty, total, reason_codes
- PawnDevelopmentPlan: primary/secondary/backup roles, development_targets, avoid_roles, equipment_risk_posture
- RecruitmentNeeds (P0/P1/P2 by gap severity)
- RecruitCandidateEvaluation fit bands vs gaps (when candidates supplied)

## UNAVAILABLE / UNKNOWN (matrix-aligned — not invented)
- Prisoner/recruit payloads (matrix #78 NEEDS_PROBE) — omit candidates → note only
- Ideology leader/moral guide/specialist roles — NOT_EXPOSED → coverage UNKNOWN
- Mechanitor / psycaster — NOT_EXPOSED → coverage UNKNOWN
- WorkTags bitflag decode — not guessed (SCR-INTEL-E-005 / F-005)
- Equipment risk posture is qualitative advisory only (equipment fields still UNKNOWN)
- moving==0.0 alone is not treated as immobile (Agent E probe quirk)

## LIVE_PROBES_REQUIRED
1. GET `/api/v1/map/pawns` (+ detailed) prisoner schema → #78 recruit evaluation inputs
2. Ideology role labels on pawn when ideology GET exists (Agent I) → DLC role coverage
3. Mechanitor / psylink fields if ever exposed on colonists/detailed

## MODELS / ANALYZERS
- `models/human_capital.py`: RoleFamily, RoleCoverage, RoleFitnessComponents, RoleCoverageEntry,
  RoleConflict, ColonyCapabilityMatrix, PawnDevelopmentPlan, RecruitmentNeeds,
  RecruitCandidateEvaluation, HumanCapitalDossier
- `analyzers/human_capital.py`: analyze_human_capital, build_capability_matrix,
  build_development_plans, derive_recruitment_needs, evaluate_recruit_candidates,
  score_role_fitness
- Prefer leaf import: `rimplayer.intelligence.analyzers.human_capital`

## FILES_CHANGED
- src/rimplayer/intelligence/models/human_capital.py (new)
- src/rimplayer/intelligence/analyzers/human_capital.py (new)
- src/rimplayer/intelligence/models/__init__.py (additive exports)
- src/rimplayer/intelligence/analyzers/__init__.py (additive exports)
- tests/unit/test_intelligence_human_capital.py (new)
- artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_f.md
- artifacts/intelligence/WAVE2_AGENT_F_REPORT.md (this file)

## SHARED_CHANGE_REQUESTS
See `artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave2_agent_f.md`
(SCR-INTEL-F-001…006). No observer/state/loop/ledger edits applied.

## TESTS
tests/unit/test_intelligence_human_capital.py
- F023 balanced three
- F023 single doctor → SPF + P0 recruit need
- F023 cook+grower conflict
- F023 new doctor joins clears SPF
- F023 pawn dies
- F023 pawn disabled (Medicine)
- F024 plans reassign dynamically
- F010 Medicine 5 vs zero backup
- F017 componentized scores
- F020 recruit candidate fills doctor gap
- DLC roles UNKNOWN when NOT_EXPOSED
- analyze() notes NEEDS_PROBE when candidates omitted
- no ActionExecutor/AllowedMutation imports

## FOCUSED_TEST_RESULT
PASS — `pytest tests/unit/test_intelligence_human_capital.py -q` → 13 passed

## PERFORMANCE
Offline synthetic scoring of small colonies: negligible (<10ms typical).
No RIMAPI calls. No full plants poll. No unbounded retries.

## READY_FOR_MERGE
YES — leaf modules + additive `__init__` exports only.
Package root `intelligence/__init__.py` left untouched (WAVE 1 merge contention).
Sibling domains (world/map/economy/DLC/social collectors) not rewritten.

## REMAINING_GAPS
- Matrix doc status still DEFERRED until SCR-INTEL-F-001 applied by coordinator
- Prisoner evaluation awaits live probe (#78)
- Persistence of capability/dev-plan snapshots → Agent J
- Grand/Commander/Needle briefs → Agent K
- Combat still FROZEN; ranged/melee roles are coverage scores only
- Full M101–M107 offline matrix cases → WAVE 5 Agent M (not run here)
