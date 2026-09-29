# ADR-V2_1-HIERARCHY-THAW-07 — Scoped hierarchy thaw: typed, domain-sectioned, pull-based Council output (Phase 5A–5C)

| Field | Value |
| --- | --- |
| Status | ACCEPTED (user GO 2026-09-29, Phase 5 "Council / strategy adaptation", scoped to 5A–5C). Implemented behind two default-OFF flags. Offline evidence only until the live smoke in §9 |
| Parent rule | ADR-V2.1-006 (locked domains require an explicit ownership ADR); spec §38 (locked domain modified without ADR = global stop); workspace rule "Needle 3 and cloud/Commander planners may only propose semantic strategic intents"; `ADR-V2_1-HIERARCHY-THAW-01` (Phase 2 typed `CommitmentProposal`) |
| Locked domain | `hierarchy` (`CHANGE_POLICY=LOCKED`, PROJECT_STATE §13): the Council reply contract, Council prompts and the Council request packet. Needle, reflexes, executor, commitment ledger, compiler and arbiter are **not** thawed |
| Number | THAW-06 is held by a parallel task; this ADR takes the next free number, 07 |
| Flags | `council_typed_domains_enabled` (env `COUNCIL_TYPED_DOMAINS_ENABLED`), default OFF, effective only with `council_enabled` + `commitments_enabled` + a non-empty commitment context. `council_pull_detail_enabled` (env `COUNCIL_PULL_DETAIL_ENABLED`), default OFF, effective only while the first flag is effective |
| Baseline | `phase5` branched from `main` @ `7b5488a` |
| Evidence | `tests/unit/test_council_typed_domains.py`; offline pilot `artifacts/phase5_council/` (§9) |

## 1. Context

Phase 2 (THAW-01) made the Council emit typed `CommitmentProposal` rows next to the legacy directive, but
left three gaps that Phase 5 closes:

1. **Prose still in the contract.** `strategic_intent`, `rationale_summary`, `risk_notes`,
   `discretionary_notes` are requested and stored. The compiler ignores them, but they are free text from a
   cloud model travelling through the controller.
2. **No domain separation.** Commitments come back as one flat list; nothing forces the Council to reason per
   strategic domain, and a selection filed under the wrong concern cannot be detected.
3. **Push-only context.** Every cycle ships every guardian summary (~4 KB of ~12 KB) whether needed or not.

The SAGA lesson applied here: separate *fields* in one call, not extra LLM agents.

## 2. Hierarchy (unchanged)

User → Grand Strategist (doctrine only) → Council (typed commitments only) → Needle → Reflexes →
ActionExecutor. This ADR changes only what the Council may *say*: fewer, stricter fields. The Council still
never emits an `ActionIntent`, a RIMAPI route, coordinates, pawn ids or DefNames, and still never calls
anything. Commitments still create no work; the ledger copies the completion predicate from the candidate.

## 3. Decision

### 3.1 Typed reply (5A) — prose removed, not contained

When `council_typed_domains_enabled` is effective the Council reply must be exactly:

```json
{"snapshot_id": "...", "objective_plan": [{"objective_id": "...", "priority_order": 1, "phase": "NEAR"}],
 "domains": {"survival": {"assessment": "CRITICAL", "commitments": [<CommitmentProposal>]}, "...": {}}}
```

Whole-reply rejections (`MODEL_RESULT_INVALID`, no directive from this reply, prior-directive fallback as
today, never a retry): non-object; any of the four prose fields; a flat `commitments` field; any unknown
top-level field; `domains` not an object; `detail_requests` where a final answer is required; the existing
`CouncilDirectiveProposal` checks on `snapshot_id` / `objective_plan`; compiler / semantic validation.

The only remaining model-written text is the bounded per-commitment `strategic_reason` (≤240 chars,
`reject_forbidden_text`), which Phase 2 already allowed. It is audit-only.

### 3.2 Domain sections (5B)

Eight required section keys (`StrategicDomain`): `survival, security, medical, economy, infrastructure,
research, population, world`. Each section is exactly `{assessment, commitments}`;
`assessment ∈ {STABLE, WATCH, AT_RISK, CRITICAL}` is audit-only (not consumed by Needle or the compiler).

Fixed mappings (pure tables in `council/typed_output.py`):

| Commitment `Domain` | Section | Guardian | Section |
| --- | --- | --- | --- |
| FOOD, TEMPERATURE | survival | FOOD_AGRICULTURE, ENVIRONMENT_SHELTER | survival |
| HOSTILES, FIRE | security | HOSTILE_DEFENSE | security |
| MEDICAL | medical | MEDICAL_HEALTH | medical |
| LOGISTICS | economy | RESOURCES_LOGISTICS, PROSPERITY_DEVELOPMENT | economy |
| POWER | infrastructure | POWER_INFRASTRUCTURE | infrastructure |
| RESEARCH | research | TECHNOLOGY_RESEARCH | research |
| POPULATION, WORKFORCE | population | POPULATION_WORKFORCE | population |
| — | world | WORLD_DIPLOMACY | world |

The packet offers the same bounded Phase 2 candidate rows (`CouncilCommitmentContext.bounded()`, 2048-byte
budget), regrouped as `domain_candidates` with all eight keys.

### 3.3 Deny-by-default validation (item level, recorded, never fatal to the directive)

| Code | Rule |
| --- | --- |
| `UNKNOWN_SECTION` | section key outside the eight |
| `SECTION_MISSING` | a section with offered candidates is absent |
| `SECTION_INVALID` | section not an object, extra fields, bad assessment, `commitments` not an array (all its items rejected) |
| `OVER_SECTION_CAP` | 3rd+ item in a section (cap 2) |
| `OVER_PROPOSAL_CAP` | more than `MAX_COMMITMENT_PROPOSALS` (8) accepted in total |
| `SCHEMA_INVALID` | `CommitmentProposal` validation (extra fields, bounds, forbidden text, supersession shape) |
| `UNKNOWN_OBJECTIVE` | id not offered in `domain_candidates` |
| `DOMAIN_MISMATCH` | `domain` differs from the offered row |
| `DOMAIN_SECTION_MISMATCH` | offered under another section |
| `DUPLICATE_OBJECTIVE` | same id selected twice |
| `SUPERSEDE_TARGET_UNKNOWN` | `supersedes_objective_id` not in `active_commitments` |
| `DUE_OUT_OF_BOUNDS` | `due_in_game_hours` outside the row's `horizon_h` |
| `COMMITMENTS_REQUIRED` | candidates offered but 0 accepted (as Phase 2) |

Accepted rows flatten into the existing `CouncilDirectiveProposal` (prose empty), so `compile_directive`,
the store and `CommitmentLedger.materialize` (which re-checks ids, domains, horizons, the 5-per-directive cap
and supersession targets) are reused unchanged. The typed audit (assessments, section status, accepted by
domain, rejection codes) goes to `CouncilCallRecord.product_result["typed"]`.

### 3.4 Digest-first packet (5C, `council_pull_detail_enabled`)

The packet drops `guardian_summaries` and `global_summary`, compacts catalog `candidates` to
`{objective_id, guardian_id, severity, locked, deadline_day}`, and adds `digest` and `views_available`.
`arbiter`, `previous_directive`, identity fields and the Phase 2 sections stay.

`digest` comes from a `StrategicDigestSource` (`council/strategic_digest_adapter.py`):

- **Live cycles with a `ColonyState`:** `Phase4StrategicDigest` pushes Phase 4's
  `build_strategic_digest(digest_inputs_from_state(state))`, stamped `source =
  "rimplayer.strategic_digest.v1"`. This follows ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01 §4, which allows 5C
  to use it as the default push layer. It is bounded by Phase 4's `DIGEST_BYTE_BUDGET`, semantic-only,
  and has no ids, coordinates or routes. Its per-domain levels are `OK/WATCH/CRITICAL/UNKNOWN`, so the pull
  addendum states that returned assessments must still use the typed enum.
- **No state (dossier projection) and offline frozen packets (ablation harness):** `AdapterStrategicDigest`,
  stamped `source = "ADAPTER_PENDING_PHASE4"`, derived only from the flag-OFF packet (summary ≤400 chars,
  per-domain deterministic assessment from guardian severities, top risk ≤60 chars, execution digest
  keys), bounded to 1536 bytes.

No competing digest is built. The pilot arm D ran on the adapter with the earlier addendum (`778c62ab…`,
recorded in `PILOT_FREEZE.json`).

### 3.5 Pull protocol (5C)

- The first reply may be exactly `{"snapshot_id", "detail_requests": [1..2 StrategicDomain names]}`.
  Anything else in that shape (extra key, 0 or 3+ names, unknown or duplicate name, wrong snapshot id) is
  `MODEL_RESULT_INVALID` after one call.
- The controller answers once with `build_domain_views`: a pure function of the already-built packet
  (guardian summaries, catalog candidates, commitment candidates, active commitments, signals mapped to
  the domain), ≤1536 bytes per view, trimmed deterministically. **A view never exposes anything the flag-OFF
  packet did not already contain** (tested). No SQL, HTTP, RimWorld read or free-form query exists.
- The second reply must be final; a second detail request is `MODEL_RESULT_INVALID`.
- At most **2 provider calls per cycle**. Each call: sanitized request committed before send (same
  `OBSERVABILITY_FAILURE` rule), durable OpenRouter budget admission before send, raw persisted before
  parse (`<logical_call_id>::pull1`, then `<logical_call_id>`), `finish_reason=length` handled as Phase 2
  (no retry). Tokens, cost and latency are summed on the call record; per-call rows and the requested views
  are in `product_result`. A persisted probe or final reply is reused instead of paying again.
- A first reply that is already final is accepted (1 call).

## 4. Permitted change set

New: `council/typed_output.py`, `council/typed_client.py`, `council/domain_views.py`,
`council/strategic_digest_adapter.py`, `council/ablation.py` (offline harness, §8),
`scripts/council_ablation/*`, `scripts/council_smoke/*` (live smoke wrapper over the night-run session),
`tests/unit/test_council_typed_domains.py`,
`tests/unit/test_council_ablation.py`.
Edited: `config.py` (two flags), `council/manager.py` (one branch on `typed_domains_effective`),
`cli.py` (ignored-flag warnings).

## 5. Not authorized

Changing `COUNCIL_SYSTEM`, `COUNCIL_COMMITMENT_ADDENDUM`, `CouncilPacket`, `request_council_directive`,
`parse_proposal`, the compiler, arbiter, analysts, commitment candidates / ledger / monitor, the Needle
catalogue, prompts or validators; the product model gate (`assert_council_model` stays
`qwen/qwen3.7-flash`); any new mutation, route or tool; any model-visible DefName, coordinate or id beyond
the Phase 2 candidate ids.

## 6. Byte identity and hashes

Flag-OFF (and flag-ineffective) requests are byte-identical to `7b5488a`; pinned in
`test_golden_flag_off_and_phase2_council_bytes_unchanged`:

| Item | sha256 |
| --- | --- |
| `COUNCIL_SYSTEM` | `3f7ba59b70b58d55efe2704b8606693840ab2f0bdfe82d33ea298ed2bbeca1d4` |
| `COUNCIL_COMMITMENT_ADDENDUM` | `0c3feee9627fd01ef1139c5cf2306ff0970b98abc87dd990167e03a560e9aa82` |
| fixture flag-OFF user packet | `479975359e0f5d0abb46bf0720ab5d2ce096940186ce9b0791899011e6bb31e4` |
| fixture flag-OFF request body (sorted keys) | `1ccea676951811494dc06d41fdd61ab90d5f8d45253bdbef86e93f00078a4ed8` |
| fixture Phase 2 request body (sorted keys) | `ec4e2089d0d046819b997960499468382eace8fcc018fefe379e9f4ceb1b5773` |
| `COUNCIL_TYPED_SYSTEM` (new) | `2ffba39482ed9a0d3f899f6342c01a4209a60a1b2b938f4fb1a24e118c58c2ac` |
| `COUNCIL_PULL_ADDENDUM` (new) | `b87bb3a97f5dea1f13cb985e7f747810c79ba4e36e1b2855c6c54949ec027476` |

Needle catalogue pins (`test_needle_commitment_slots`) are untouched.

## 7. Rollback

Set both flags OFF (default). The legacy path is not modified, so rollback needs no code change. Ledger
rows written while ON are ordinary Phase 2 commitments.

## 8. Ablation (5D / 5E) — offline harness only

`council/ablation.py` + `scripts/council_ablation/run_ablation.py` replay frozen recorded Council packets
through the **same** typed request builder, varying exactly one factor per comparison:

- 5D: guardian summaries shown to the one synthesis call — C10 (all), C3 (three most severe), C1 (none).
- 5E: model (current `qwen/qwen3.7-flash` vs a cheaper JSON+reasoning model) on the identical typed body;
  a guard asserts the bodies differ only in `model`.

The harness has its own model allowlist and a global paid-call cap (40 for this task) enforced before
every call via `artifacts/phase5_council/CALL_LEDGER.jsonl`; it never changes the product model gate. The
full ablation needs a separate user GO (protocol and estimate: `artifacts/phase5_council/PROTOCOL.md`).
Kill rule (spec §39): if the reduced Council materially degrades valid commitment selection under the
predeclared metric, retain Council-10.

## 9. Live evidence

Recorded in `artifacts/phase5_council/` and PROJECT_STATE when run. Never marked PASS from code inspection.

## 10. Re-lock condition

Re-lock `hierarchy` after the Phase 5 merge. Any change to the typed prompts (hash above), section set,
mappings, caps or pull limits needs a new ADR.

## 11. Open questions

1. Live pull cycles now use the Phase 4 `StrategicDigest`. It currently carries state-derived facts
   only: monitoring, commitment, history and action facts are not yet passed from the runtime. Frozen
   ablation cases have no `ColonyState`, so the offline harness still uses the adapter. A full ablation
   of arm D against the Phase 4 digest needs frozen `DigestInputs` per case.
2. Whether `assessment` should ever feed Needle (currently audit-only).
3. Commitment domains cover survival / medical / economy / research / population only; security,
   infrastructure and world sections are assessment-only until those domains gain commitment candidates.
4. Pilot (20 paid calls, descriptive) showed contract-ergonomics failures that deny-by-default rejected
   correctly. Examples: the phase value `DISCRETIONARY` used as an assessment (6 of 12 flash replies), a
   WORKFORCE Construction candidate filed under infrastructure/survival, an objective the model invented
   rather than chose from the offered set, and an over-long `strategic_reason` from the cheaper model.
   Clarifying the typed prompt changes its hash and needs an amendment plus a re-freeze before any
   full ablation.
5. Arm D never requested a detail view in the pilot. The pull round trip is exercised only by unit
   tests and a live smoke.
