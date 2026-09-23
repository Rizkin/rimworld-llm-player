# COLONY-INTELLIGENCE-01 / WAVE 1 Agent E (PAWNS) — §68 agent report
#
# AGENT: E
# DOMAINS: PAWNS (E001–E034), RELATIONSHIP/SOCIAL (E101–E107)
# DATE: 2026-09-23

## AGENT
E (PAWNS)

## DOMAINS
- PAWNS raw dossier (Phase 6)
- Relationship / social graph + SocialRisk (Phase 8)
- Partial combat capability snapshot (matrix #62; Combat Director FROZEN — scores only)
- DLC character fields on PawnDossier left null (Ideology/Royalty/Genes/Mechanitor NOT_EXPOSED — Agent I owns colony DLC dossiers)

## OBSERVABLE fields (from live probe artifacts/probes/colonists_detailed_v2.json)
- identity: id, name, gender
- age, mood, hunger, position x/z
- needs: sleep, comfort, joy, beauty, energy, drugs_desire, surrounding_beauty, fresh_air
- skills[]: name, level, passion, permanently/totally_disabled, disabled_work_tags, aptitude, descriptors
- traits[]: name, label, disabled_work_tags, suppressed
- work_priorities[]: work_type, priority, is_totally_disabled
- current_job
- medical_info: health, is_downed, is_dead, consciousness, moving, hediffs[], medical_policy_id
- hediff body-part mentions: part_label, part_def_name
- social_info: id, name, direct_relations[], children_count
- policies_info: food_policy_id, hostility_response
- RelationDef names observed: Parent, Lover, Bond

## DERIVED fields
- disabled_work_types from is_totally_disabled + skill permanently/totally_disabled
- permanent_hediffs where is_permanent==true (chronic proxy; no invented chronic DefName list)
- body_parts aggregated from hediff part fields
- combat: shooting/melee levels + health/downed (equipment_known=false)
- RelationshipGraph edges/nodes; SocialRisk concentration counts
- SocialResilienceSummary for Grand (conflict=UNKNOWN)

## UNAVAILABLE / UNKNOWN (null + provenance UNKNOWN; matrix-aligned)
- backstories (NEEDS_PROBE)
- equipment / apparel (NEEDS_PROBE)
- explicit incapabilities/incapable_of array (absent — PARTIAL via derived flags only)
- manipulation, sight (not in medical_info)
- ideology membership/role (NOT_EXPOSED)
- royalty title/honor, psylink/psycasts (NOT_EXPOSED)
- xenotype / genes / mechanitor (NOT_EXPOSED)
- pregnancy / growth_stage (not in probe)
- friend/rival opinions (NEEDS_PROBE /pawns/opinions)
- bereavement concentration (no death-event feed)
- WorkTags bitflag decode (not guessed)

## LIVE_PROBES_REQUIRED
1. GET inventory (documented query only) → equipment/apparel
2. GET /api/v1/pawns/opinions (documented query) → friend/rival
3. Backstory route with documented query (bare /pawns/details 404)
4. Optional: hediff DefNames for anomaly classification (Agent I / matrix #69)

## MODELS / ANALYZERS
- models/pawns.py: PawnDossier, PawnDossierBatch, Health/Needs/Skills/Traits/…
- models/social.py: RelationshipGraph, SocialRisk, SocialResilienceSummary
- collectors/pawns.py: collect_pawn_dossiers(_from_state)
- collectors/social.py: build_relationship_graph, assess_social_risk, grand_social_resilience_summary
- No analyzers beyond social risk concentration (human capital = Agent F WAVE 2)

## FILES_CHANGED
- src/rimplayer/intelligence/models/pawns.py (new)
- src/rimplayer/intelligence/models/social.py (new)
- src/rimplayer/intelligence/models/provenance.py (shim → common)
- src/rimplayer/intelligence/models/common.py (additive shared enums/helpers; merge reconciliation)
- src/rimplayer/intelligence/models/__init__.py (exports include pawns/social)
- src/rimplayer/intelligence/collectors/pawns.py (new)
- src/rimplayer/intelligence/collectors/social.py (new)
- src/rimplayer/intelligence/collectors/__init__.py (exports include pawns/social)
- tests/unit/test_intelligence_pawns.py (new)
- artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_e.md
- artifacts/intelligence/WAVE1_AGENT_E_REPORT.md (this file)

## SHARED_CHANGE_REQUESTS
See artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_e.md
(SCR-INTEL-E-001…006). No observer/state/loop/ledger edits applied.

## TESTS
tests/unit/test_intelligence_pawns.py
- E034 three-pawn fixture from colonists_detailed_v2.json
- E031 unsupported nulls
- E101 relationship graph
- E104 social risk / no emotion inference
- ColonyState flattened merge path
- moving=0.0 preserved as OBSERVED
- no ActionExecutor/AllowedMutation imports in intelligence package

## FOCUSED_TEST_RESULT
PASS — `pytest tests/unit/test_intelligence_pawns.py -q` → 7 passed

## PERFORMANCE
Offline fixture parse of 3 detailed pawns: negligible (<10ms typical). No RIMAPI calls.
No full plants poll. No unbounded retries.

## READY_FOR_MERGE
YES (with coordinator note): leaf imports preferred
`from rimplayer.intelligence.collectors.pawns import collect_pawn_dossiers`
Package root `__init__.py` intentionally minimal due to parallel WAVE 1 re-export races.
Shared `models/common.py` reconciled for Provenanced*/BottleneckKind/ResourceBand/IntelModel.

## REMAINING_GAPS
- Equipment/apparel/backstories/opinions await live GET probes (SCR E-001–E-003)
- Human capital / ColonyCapabilityMatrix deferred to Agent F (WAVE 2)
- Persistence of pawn_dossiers deferred to Agent J
- Grand/Commander briefs deferred to Agent K
- Combat remains FROZEN; combat snapshot is informational only
- Species string not on v2 wrap — stays UNKNOWN (do not invent "Human" from social_id prefix alone beyond numeric id parse)
