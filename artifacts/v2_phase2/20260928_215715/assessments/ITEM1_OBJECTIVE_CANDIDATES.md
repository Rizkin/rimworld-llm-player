# Assessment — Item 1: deterministic ObjectiveCandidate generator + predicate registry

- ISSUE_ID: V2_1-TYPED-COMMITMENTS-MONITORING-01 / item 1 (RP2-008 revised)
- OBSERVED_PROBLEM: Council objectives are catalog ids + prose; nothing machine-checks whether an objective was achieved. Phase 0.5: 17/79 historical objectives measurable, only by parsing prose after the fact.
- EVIDENCE_CLASS: MEASURED (Phase 0.5 `v2_measure_first/20260927_204327/METRIC_FEASIBILITY.json`); readback capability from CAPABILITY_MATRIX (Phase 1C) + addenda (`dialog_thaw_probe/20260928_164121`, `outcome_fixes/20260928_203234`) and outcome_fixes micro-run ledger samples.
- WHY_PRODUCT_CRITICAL: typed completion is required before commitments can be tracked; free-form predicates would let the model invent success criteria (spec §39 kill condition).
- SMALLEST_SOLUTION: new package `src/rimplayer/commitments/` with (a) a fixed Python predicate registry (7 predicates) evaluated purely over `ColonyState` readbacks, UNKNOWN on missing data; (b) a deterministic rule set that offers a candidate only when its predicate is currently NOT_SATISFIED, recording an exclusion for every rule that does not fire.
- CONFIG_ONLY_ALTERNATIVE: none; no existing config expresses completion predicates.
- INTERFACE_ALTERNATIVE: reuse `council.models.ObjectiveCandidate` catalog entries — rejected: catalog candidates carry no predicate and are guardian-scored, not gap-checked.
- LARGER_ALTERNATIVE_REJECTED: model-authored predicates / JSON-logic DSL (forbidden by ADR-V2.1-003, §39).
- EXPECTED_FILES: `src/rimplayer/commitments/{__init__,domain,models,predicates,candidates}.py`, `tests/unit/test_commitments_candidates.py`.
- EXPECTED_BEHAVIOR_CHANGE: none at runtime (not wired yet).
- CHANGE_POLICY_IMPACT: hierarchy thaw scope item "deterministic ObjectiveCandidate generation" (ADR-V2_1-HIERARCHY-THAW-01 §4.4). No locked module edited.
- TESTS: registry fixed ids; unknown predicate / bad args rejected; 21 predicate fixtures (satisfied / not / unknown per predicate); gap-only generation; deterministic ids and order; readback missing → exclusion; free-form ids and non-commitment domains rejected.
- LIVE_TEST_NEEDED: yes (part of the single Phase 2 micro-run).
- STOP_CONDITIONS: a needed predicate lacks a verified readback → document as blocked, do not guess.
- KILL_CONDITION: materialization would need a free-form model predicate.

## Blocked predicates (missing readback)
research.project_completed, construction.critical_complete, shelter.beds_cover_colonists, power.margin_non_negative, medical.no_bleeding, population.living_at_least — reasons in `PREDICATE_REGISTRY.json`.
