# Phase 5D/5E Council ablation protocol (V2.1)

Status: **harness built, pilot run (descriptive only), full ablation NOT launched.**
The full paid ablation requires a separate user GO with the estimate in section 6.

- Contract: `council_typed_domains_v1` (ADR `docs/adr/ADR-V2_1-HIERARCHY-THAW-07.md`)
- Harness: `src/rimplayer/council/ablation.py`, CLI `scripts/council_ablation/run_ablation.py`
- Pilot freeze: `artifacts/phase5_council/PILOT_FREEZE.json` (code `c9a6273`)
- Call ledger: `artifacts/phase5_council/CALL_LEDGER.jsonl` (append-only, SENT row before each call, DONE row after)

## 1. Questions

- **5D, Council size:** does showing the synthesizer fewer guardian analyses (C1 or C3 instead of C10) reduce valid commitment selection?
- **5E, model cost:** does a lower-cost model (`openai/gpt-oss-20b`) on the identical typed contract reduce valid commitment selection compared with the current model (`qwen/qwen3.7-flash`)?
- **5C, interface (secondary):** does digest-first pull (arm D) change validity, tokens or latency relative to push (arm A)?

The Council is 10 deterministic guardian analysts, a deterministic arbiter and ONE LLM synthesis call. "C10/C3/C1" means how many guardian summaries the single synthesizer sees. No arm adds or removes LLM agents.

## 2. Single-variable arms

| Arm | Analysts | Model | Pull | Compared with | Only difference |
|---|---|---|---|---|---|
| A_C10_flash | C10 | qwen/qwen3.7-flash | no | (control) | n/a |
| B_C1_flash | C1 | qwen/qwen3.7-flash | no | A | `guardian_summaries` in the user packet |
| B3_C3_flash | C3 | qwen/qwen3.7-flash | no | A | `guardian_summaries` in the user packet |
| C_C10_cheap | C10 | openai/gpt-oss-20b | no | A | `model` field only |
| D_C10_flash_pull | C10 | qwen/qwen3.7-flash | yes | A | packet shape and system addendum (interface) |

The model and the interface are never changed together. Before any paid call, `assert_single_variable` diffs each arm's request body against arm A for every case and aborts if anything besides the declared variable differs. A unit test asserts that the arm-A harness body is byte-identical to the product request built by `request_council_directive_typed`.

## 3. Inputs

- Frozen cases are CouncilPackets harvested from recorded live runs (`harvest` subcommand). They are identity-only snapshots with empty budgets, so there is no live game access.
- There are 18 cases in the pool. **Only 4 discriminate selection quality** (multi-candidate, and 3 of them multi-domain). The other 14 offer a single WORKFORCE candidate.
- **Prerequisite for the full ablation:** harvest at least 12 discriminating cases (at least 2 candidates spanning at least 2 strategic domains) from Phase 3B/4 live runs. Then freeze them (sha256 per case in `frozen_cases_index.json`) before the batch, per §23.

## 4. Metrics (predeclared)

- **Primary: `valid_selection`.** This is true only when all of the following hold:
  - the typed reply parses;
  - it compiles and passes semantic validation;
  - it has at least 1 accepted commitment;
  - the top-priority accepted commitment is filed under the offered strategic domain with the most severe deterministic assessment.
- **Secondary:**
  - parse and compile rates;
  - `commitments_required_missing` rate;
  - mean valid commitments and mean rejections (by reason code);
  - sections ok (out of 8);
  - agreement between the model's assessment and the deterministic assessment;
  - input and output tokens, latency (mean and SD), and cost;
  - detail reads per cycle (arm D);
  - repeat Jaccard of accepted objective keys on the same case.
- **Execution (live only):** the commitment execution rate is the fraction of accepted commitments that reach ledger COMPLETED or RESOLVED within their due window. Strategic outcome is measured by colony survival and the food/medical/defense indicators at +2 in-game days. **Neither can be measured offline.** Both need paired live runs (same seed and save, arm A versus the winning challenger) under the normal live rules and a separate GO.

## 5. Decision rule (kill rule §39)

- The comparison is a paired analysis per case (same case, same repeat index). McNemar's test on `valid_selection`, two-sided, alpha 0.05.
- A challenger arm (B, B3 or C) **materially degrades** selection if its valid_selection rate is at least 0.10 lower than arm A's, or if McNemar p < 0.05 with arm A better.
- **If reduced Council materially degrades valid commitment selection: retain current Council.** The same rule applies to the cheaper model: retain `qwen/qwen3.7-flash`.
- A challenger may be adopted only if it is non-inferior (margin 0.10) on the primary metric AND on the live execution rate. That needs its own GO and a flag flip ADR.
- Failed calls are recorded, never retried, and excluded pairwise: if either arm's call failed, that pair is dropped for both arms. The loss rate per arm is reported. If more than 20% of any arm's pairs are lost, the batch is inconclusive for that arm.

## 6. Full-ablation estimate (needs separate GO)

- **Design:** 12 discriminating cases × 9 repeats = 108 trials per arm. Every arm uses the same (case, repeat) pairs.
- **Power:** with the pilot discordance of about 0.3 and a detectable difference of 0.15, this gives about 80% power.
- **Estimate:** `FULL_ABLATION_ESTIMATE.json`, from the `estimate` subcommand. It uses input tokens estimated from the packets, a conservative 2700 output tokens for every arm (the cheap model actually produced about 520), and 1.8 calls per pull trial.

| Arm | Calls | Est. cost (USD) |
|---|---|---|
| A_C10_flash | 108 | 0.0506 |
| B_C1_flash | 108 | 0.0469 |
| B3_C3_flash | 108 | 0.0480 |
| C_C10_cheap | 108 | 0.0338 |
| D_C10_flash_pull | 194 | 0.0896 |
| **Total** | **~626** | **~0.27** |

- **With the observed 429 loss:** about 31% of flash calls were lost to upstream rate limits, and failed calls are never retried. Budget about 1.35× more attempts, roughly **850 calls and about $0.36 upper bound**. Pilot-measured cost was $0.00046 per flash call and $0.00018 per cheap call, so the real spend should come in under this.
- **Wall time:** calls are serial with 20 s pacing. Flash latency is about 17 s and cheap about 4.5 s, so expect about 7–8 hours. The ledger cap for that batch must be set explicitly (`--cap`). The current task cap of 40 does not cover it.
- A reduced option (only 5D and 5E, dropping B3 and D) needs about 324 calls and costs about $0.13.

## 7. Pilot (descriptive only; no PASS/FAIL, no kill decision)

- **Scope:** run1 was 4 cases × 4 arms (A, B, C, D). run2 repeated arm A on the same 4 cases with 20 s pacing. There was also 1 probe call.
- **Paid calls used: 20 of 40.** 15 succeeded and 5 got upstream HTTP 429 (all `qwen/qwen3.7-flash`). Reported cost was $0.0055 for 53k input and 31k output tokens.

| Arm (run1, n=4) | valid_selection | parse ok | mean valid | out tok | latency ms | cost/call |
|---|---|---|---|---|---|---|
| A_C10_flash | 0.50 | 0.75 | 1.25 | 2649 | 16772 | $0.00046 |
| B_C1_flash | 0.75 | 0.75 | 1.75 | 2677 | 17808 | $0.00043 |
| C_C10_cheap | 0.50 | 1.00 | 2.00 | 521 | 4521 | $0.00018 |
| D_C10_flash_pull | 0.50 | 0.50 | 1.00 | 2775 | 11647 | $0.00045 |
| A repeat (run2) | 0.50 | 0.75 | 1.00 | 2597 | 16557 | $0.00039 |

- Arm-A repeat Jaccard over the 2 case pairs where both calls succeeded is 0.5: one pair was identical (1.0) and one was disjoint (0.0).
- With n=4 per arm and 429 losses, these differences are noise. **Do not read the pilot as evidence either way.**

**Qualitative findings.** Deny-by-default worked as designed, and every rejection had a typed reason code.

1. **Assessment enum confusion.** The flash model repeatedly wrote research `assessment: "DISCRETIONARY"` (a phase value), which produced `SECTION_INVALID [research]`. It happened in 6 of 12 successful flash replies (the probe included).
2. **Cross-section filing.** Examples: `workforce.work_type_covered:Construction` filed under infrastructure or survival instead of population, and `logistics.no_forbidden_food` under survival instead of economy. These produced `DOMAIN_SECTION_MISMATCH`. The domain map is correct per the ADR, but the grouping is not intuitive to the model.
3. **Invented objectives.** On night_run c2, arm A (run2) proposed `power.margin.restore`, which was not offered, and got `UNKNOWN_OBJECTIVE`.
4. **Length overrun.** The cheap model wrote a `strategic_reason` longer than 240 chars, which produced `SCHEMA_INVALID` and then `COMMITMENTS_REQUIRED`.
5. **Arm D never pulled views.** It always answered final on the first call. That cut input tokens by about 25%, but the pull path was not exercised by the paid model; it is covered only by unit tests. Arm D ran on the packet-derived adapter digest with addendum `778c62ab…`. Since the Phase 4 merge, live pull cycles push the Phase 4 `StrategicDigest` with a revised addendum (`b87bb3a9…`). A full arm-D batch therefore needs frozen Phase 4 `DigestInputs` per case and a re-freeze.
6. **Rate limits.** The upstream limit on `qwen/qwen3.7-flash` is the main operational risk: 5 of 16 flash calls failed. Pacing helped only partly.

Items 1–4 are prompt or contract ergonomics. Changing the typed prompt changes the frozen `COUNCIL_TYPED_SYSTEM` hash and needs an ADR-07 amendment plus a re-freeze **before** the full batch. It was deliberately not changed mid-pilot.

## 8. Reproduce

```powershell
$env:PYTHONPATH="src"
python scripts\council_ablation\run_ablation.py estimate --arms A_C10_flash B_C1_flash B3_C3_flash C_C10_cheap D_C10_flash_pull --trials 108 --output-tokens 2700 --pull-calls 1.8
python scripts\council_ablation\run_ablation.py pilot --cases <ids...> --arms <arms...> --run <name> --pace 20 --cap <explicit cap> --env-file <path to .env>
python scripts\council_ablation\run_ablation.py score artifacts\phase5_council\pilot\<name>\results.jsonl
```

The API key is read only from the environment or the env file. Ledger and result rows go through `scrub_secrets`, and no key material is written.
