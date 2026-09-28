# Assessment — Item 2: CommitmentProposal in the Council output schema

- ISSUE_ID: V2_1-TYPED-COMMITMENTS-MONITORING-01 / item 2 (ADR-V2.1-003 Council output)
- OBSERVED_PROBLEM: `CouncilDirectiveProposal` carries only catalog `objective_plan` + prose; no typed, time-bounded selection exists for the controller to track.
- EVIDENCE_CLASS: CODE_READ (council/models.py, client.py) + Phase 0.5 measurement (no due tick / lifecycle in any historical directive).
- WHY_PRODUCT_CRITICAL: commitments must originate in Council output (ADR-V2.1-003) or the lifecycle ledger has nothing authoritative to materialize.
- SMALLEST_SOLUTION: add `CommitmentProposal` (extra=forbid; objective_id, domain, priority_order 1..16, phase, due_in_game_hours ≤240 or null, review_in_game_hours ≤120, strategic_reason passed through `reject_forbidden_text`, optional explicit supersession + mandatory reason) and `CouncilDirectiveProposal.commitments` (default empty, max 8). `parse_proposal(allow_commitments=...)` validates each item separately (bad items become recorded rejections, not a fatal directive error). Optional `CouncilPacket` fields (`commitment_candidates`, `active_commitments`, `monitoring_signals`) are omitted from the request JSON when unset; the prompt addendum is appended only when candidates are supplied. `CouncilManager.review` passes an optional context factory (receives guardian ids active this cycle). Flag `commitments_enabled` (default False) added to Settings.
- CONFIG_ONLY_ALTERNATIVE: none.
- INTERFACE_ALTERNATIVE: extracting commitments from prose `strategic_intent` — rejected (Phase 0.5: prose extraction too weak; §39).
- LARGER_ALTERNATIVE_REJECTED: replacing `objective_plan` / compiler with commitments (Council redesign; out of scope).
- EXPECTED_FILES: `src/rimplayer/council/{models,client,manager}.py`, `src/rimplayer/config.py`, `tests/unit/test_council_commitment_proposal.py`.
- EXPECTED_BEHAVIOR_CHANGE: none with the flag OFF (request body byte-identical: system prompt unchanged, packet JSON excludes the new keys; non-empty `commitments` still rejected). Only relaxation: a serialized flag-OFF proposal carrying `"commitments": []` now round-trips (needed because the proposal model now has the field).
- CHANGE_POLICY_IMPACT: hierarchy thaw item "CommitmentProposal in Council output schema" (ADR §4.4 rows council/models.py, client.py, manager.py). Compiler, arbiter, analysts, synthesis hash, logical_call_id, retry/budget/cache policy untouched.
- TESTS: strict field validation (12 negative cases incl. model-supplied predicate, route text, out-of-bound horizons, supersession without reason); flag-OFF parse compatibility; flag-ON per-item validation; flag-OFF request unchanged; flag-ON request carries candidates + addendum with unchanged logical_call_id; end-to-end `request_council_directive` flag ON (typed commitments returned) and flag OFF (commitments payload → MODEL_RESULT_INVALID, legacy system prompt).
- LIVE_TEST_NEEDED: yes (Council emits typed proposals in the Phase 2 micro-run).
- STOP_CONDITIONS: any change needed to compiler/arbiter/analysts → stop (not needed).
- KILL_CONDITION: model can only succeed with free-form predicates → flag OFF.
