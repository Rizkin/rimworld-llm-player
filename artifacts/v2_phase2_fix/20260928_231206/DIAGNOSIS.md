# Phase 2 fix — diagnosis of the live Council and monitoring failures

Source transcripts: the three Council cycles of the Phase 2 live run, read from the run ledger
`artifacts/v2_phase2/20260928_215715/micro/MICRO_RUN_phase2_on/ledger/rimplayer.sqlite3`
(`council_cycles.call_record_json.sanitized_request`, `raw_response`, `usage_json.http_response_raw.raw`,
which holds the full OpenRouter completion including `finish_reason` and the model `reasoning` text).
Extracted with `scripts/extract_transcripts.py` → `work/transcripts/c{0,1,2}.json`; summarized by
`scripts/reasoning_view.py` → `work/reasoning_view.txt`. Provider for all three: Alibaba via OpenRouter,
model `qwen/qwen3.7-flash`.

| cycle | candidates sent | signals sent | finish_reason | output tokens | visible chars | reasoning chars | result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| c0 | 1 (`workforce.work_type_covered:Construction`) | none | stop | 3055 | 1283 | 9910 | `"commitments": []` |
| c1 | 2 (`food.days_at_least:3`, `…:Construction`) | 3 | **length** | 4094 / cap 4096 | 41 | 13906 | JSONDecodeError → EXTEND_PREVIOUS |
| c2 | 4 (meals + 3 work types) | 1 (CRITICAL fire_alert) | stop | 3900 | 1854 | 12938 | key omitted |

## Why the replies had empty commitments

Evidence is the model's own reasoning (quoted from `work/reasoning_view.txt`).

1. **The prompt made the field optional and offered `[]` as the default.** The addendum opened with
   "Optional field commitments: array of 0 to 5 objects" and closed with "Use [] when no candidate
   deserves a commitment." c0: *"Commitments optional. I will skip commitments … Keeping it empty is
   safer."* c2: *"I will set `commitments` to `[]` as per 'Use [] when no candidate deserves a
   commitment.'"*
2. **Conflict with the base prompt.** The unchanged base prompt says "Return one JSON object with
   exactly these fields" and lists fields without `commitments`. c0 ended with *"it says 'Optional field
   commitments:', so omitting is fine. I'll stick to omitting"* (its final JSON still carried `[]`); c2
   omitted the key.
3. **Commitments were read as new work, and the monitoring signal as a reason to skip.** c2: *"Given the
   critical situation (power margin 0, fire alert, 1 pawn), committing to new work assignments or meal
   targets right now is risky … The fire alert suggests we shouldn't commit to non-essential tasks
   yet."* The addendum never said a commitment is a tracked outcome (not an action), and "weigh them
   when choosing commitments" left the direction open.
4. **The schema allowed it.** `CouncilDirectiveProposal.commitments` defaults to `[]`; `parse_proposal`
   accepted a missing key or an empty list without any record. Nothing distinguished "no eligible
   candidate" from "candidates ignored".
5. **Not a model-capability limit and not buried candidates.** In c1 the model found both candidates,
   produced two valid commitments inside the reasoning (correct ids, domains, horizons 12 h ∈ [6, 72] and
   10 h ∈ [1, 24]), and was cut off before it could emit them. The candidate block was at the end of the
   packet (last-but-two key) in every call and was quoted verbatim in all three reasonings.

## Why one reply truncated

1. **Reasoning tokens consume the output budget.** `qwen/qwen3.7-flash` has reasoning enabled by default
   (live `GET /api/v1/models`: `reasoning.default_enabled=true`, `mandatory=false`,
   `supports_max_tokens=true`; single endpoint provider Alibaba). OpenRouter documents that reasoning
   tokens count against `max_tokens` / `max_completion_tokens` and that exhausting it yields
   `finish_reason: "length"`. c1: `finish_reason=length`, 4094 output tokens, 41 visible characters,
   13906 reasoning characters. Visible output was ≤ ~500 tokens in every call; reasoning was ~85–99% of
   output tokens.
2. **The reasoning re-drafted and re-checked the whole JSON.** c1's reasoning contains two complete
   drafts of the final JSON, re-verifies the horizon bounds four times and ends in a repetition loop
   ("Output matches. Proceeds. [Output Generation] -> *Proceeds*"). The Phase 2 addendum added more
   items to verify (per-candidate horizon bounds, review bounds, supersession rules).
3. **The flag-OFF baseline was already close to the cap.** Gate B (flags OFF, 110 calls): output mean
   2803, max 3935; outcome-fixes max 4010, against a 4096 cap. Phase 2 moved the mean to 3683 (n=3).
4. **Packet size is not the cause.** User packet 11.3–12.2 k chars (~3.5–3.8 k tokens). Phase 2 sections
   were 219 / 483 / 817 bytes (2–7%); the legacy sections dominate (guardian summaries ~4.1 k, candidates
   ~2.8 k, arbiter 2.2–3.2 k chars) and are identical with flags OFF. `max_completion_tokens` was the
   binding limit, and it is shared with reasoning.

## Why monitoring coverage was 0.6455

`scripts/monitoring_gaps.py` → `work/MONITORING_GAP_ANALYSIS.json`; `scripts/coverage_projection.py` →
`work/COVERAGE_PROJECTION.json`.

- The hook ran once per loop iteration, after `poll_strategic`. Median iteration: 5.9 s wall, 2184 ticks —
  just under the 2500-tick cadence, so aliasing alone skipped slots (median gap between evaluations 2553
  ticks; 56 gaps skipped one slot).
- 72 iterations advanced more than 2500 ticks; 44 of them contained an inline Needle call (up to 59 s /
  20932 ticks, typically ~28 s / ~10000 ticks when the hybrid cloud planner timed out).
- Fast polls between monitoring passes: median 6, min 3 — the fast-poll path runs far more often than
  the hook. A projection from the log reproduces the measured 0.6306 exactly for the loop hook, but
  gives only **0.7575** for a fast-poll-only hook, because Needle waits block every poll for ~30% of game
  time.
- The Observer's SSE stream stayed connected all run (0 `SSE_ERROR` failures) and the `heartbeat`
  event carries the game tick every ~3 s (live Phase 1C capture
  `artifacts/rimapi_build_contract/20260928_161738/SSE_EVENT_TYPES.json`: `{"timestamp", "tick"}`).
  ~3 s ≈ 1100 ticks at run speed, so a heartbeat-driven pass covers 2500-tick slots through Needle
  waits without any new request.

## Fix direction (THAW-02)

- Council: required selection when candidates exist (prompt + recorded `COMMITMENTS_REQUIRED` rejection),
  parse-time id/domain/horizon checks against the packet candidates, compact Phase 2 rows with a frozen
  byte budget, provider `reasoning.max_tokens` cap, `finish_reason=length` → `MODEL_OUTPUT_TRUNCATED`
  fallback with no second call.
- Monitoring: scheduler (and commitment monitor) driven from the Observer fast-poll callback, scheduler
  also from the SSE heartbeat tick; staleness of fast sources measured from the last fast-poll tick.
