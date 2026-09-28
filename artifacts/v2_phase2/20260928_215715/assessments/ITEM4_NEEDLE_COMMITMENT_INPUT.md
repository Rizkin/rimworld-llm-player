# Assessment — Item 4: Needle consumes active commitments as typed input

- ISSUE_ID: V2_1-TYPED-COMMITMENTS-MONITORING-01 / item 4
- OBSERVED_PROBLEM: Needle sees only a prose `commander_brief` and hard constraints; it cannot tell which strategic commitments are open or due.
- EVIDENCE_CLASS: CODE_READ (`council/needle.py`, `strategy/needle_context.py`, loop Needle cycle).
- WHY_PRODUCT_CRITICAL: commitments that never reach the operational layer cannot be executed.
- SMALLEST_SOLUTION: `PlannerObservation.active_commitments` / `monitoring_signals` (default empty, `exclude=True` so observation dumps, cloud prompts and hashes are unchanged). `NeedleContextBuilder` renders (a) an optional `COMMIT <objective_id> [STATUS] due Nh` section, max 4 lines × 72 chars, filled before metrics; (b) one mandatory `SIGNAL ...` line capped at 160 chars (content supplied by item 5). Both render nothing when empty. Loop adds commitment lines from the ledger (open, priority order) when `commitments_enabled`.
- CONFIG_ONLY_ALTERNATIVE: append commitments to `commander_brief` prose — rejected (untyped; brief feeds the domain scorer, which is locked).
- INTERFACE_ALTERNATIVE: new Needle tool to query commitments — rejected (pull model; tool registry is locked).
- LARGER_ALTERNATIVE_REJECTED: Needle prompt redesign (out of scope).
- EXPECTED_FILES: `src/rimplayer/planner/state.py`, `src/rimplayer/strategy/needle_context.py`, `src/rimplayer/loop.py`, `tests/unit/test_needle_commitment_input.py`.
- EXPECTED_BEHAVIOR_CHANGE: none when lists are empty (context text and `section_chars` identical); with flags ON Needle context gains ≤ 4 COMMIT lines (optional, dropped first under budget) and ≤ 160 chars of SIGNAL.
- CHANGE_POLICY_IMPACT: hierarchy thaw item "Needle directive input gains active commitments" (ADR §4.4 rows planner/state.py, needle_context.py). Domain scorer, tool registry, router untouched.
- TESTS: empty inputs → identical context; fields excluded from dumps; commitments bounded and rendered; signal line mandatory, capped, never makes context oversize.
- LIVE_TEST_NEEDED: yes.
- STOP_CONDITIONS: context goes oversize because of the new sections → stop (bounded by construction).
- KILL_CONDITION: Needle call rate drops (oversize) because of the signal line → disable `monitoring_enabled`.
