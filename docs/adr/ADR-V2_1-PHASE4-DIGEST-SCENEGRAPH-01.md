# ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01 — Bounded StrategicDigest and deterministic SceneGraph (read-only context)

| Field | Value |
| --- | --- |
| Status | PROPOSED (interface frozen for Phase 5C; measurement, wiring, SceneGraph and ablation in progress) — 2026-09-29 |
| Parent rule | V2.1 plan §17 (StrategicDigest / SceneGraph), §35 (measure / ablate), §39 (SceneGraph kill condition), workspace rules "single writer", "no guessing API", "never expose raw HTTP, routes, arbitrary coordinates or unrestricted DefNames to Needle or cloud models", "LangGraph ends at `list[ActionIntent]`" |
| Issues | RP2-009 (StrategicDigest), RP2-010 (SceneGraph) |
| Flags | `strategic_digest_enabled` (default OFF), `scene_graph_enabled` (default OFF) in `config.Settings` |
| Baseline | `main` @ `7b5488a` |

## 1. Context

The Guardian Council request today is ~20.7 KB of JSON per cycle (recorded `council_cycles.call_record_json`
across Gate B, v2_phase2, v2_commitments_act and night-run ledgers). It carries full analyst reports, the
synthesis packet and the execution digest. Phase 5C (pull-based Council detail) needs a small, bounded,
deterministic summary to push by default, with detail pulled on demand. Phase 4 builds that summary
(StrategicDigest) and a deterministic relation layer (SceneGraph), both read-only.

Neither component emits `ActionIntent`, calls RIMAPI, or changes any mutation path. They only produce
context text/JSON for the Council packet and the Needle prompt, each behind its own default-OFF flag.

## 2. Decision summary

1. `rimplayer.digest` provides `DigestInputs -> build_strategic_digest -> StrategicDigest` (pure function).
2. The digest is bounded twice: fixed per-section caps, then a frozen serialized byte budget with a fixed
   trimming order that never removes safety flags, domain summaries or CRITICAL threats.
3. Text is semantic only (`semantic_text`): 3+ digit runs become `#`, coordinate tuples and `/api/` routes
   are removed, every string is clipped. No ids, coordinates, routes or DefName lists reach a model.
4. Flags OFF: Council catalogue, system prompt, request body and Needle context are byte-identical to
   baseline (existing golden/hash tests).
5. SceneGraph (§6) builds only relations that are derivable from live-observed read shapes; everything
   else is listed as `BLOCKED_NEEDS_LIVE_PROBE`.

## 3. Public interface (frozen for Phase 5C)

Import: `from rimplayer.digest import build_strategic_digest, DigestInputs, StrategicDigest, ...`.
Live adapter (explicit import, kept out of the package init to avoid council/monitoring import cycles):
`from rimplayer.digest.live import digest_inputs_from_state`.

### 3.1 Builder

```python
def build_strategic_digest(inputs: DigestInputs, *, byte_budget: int = DIGEST_BYTE_BUDGET) -> StrategicDigest
```

- Pure, deterministic and input-order-insensitive (every list is sorted internally). Same facts → same
  `packet_json()` bytes → same `digest_hash()`.
- No I/O, no clock, no model, no RIMAPI.

### 3.2 Inputs (`DigestInputs`, may be unbounded)

| Field | Type | Meaning |
| --- | --- | --- |
| `tick`, `day` | int ≥ 0, float | game tick / day of the snapshot |
| `scalars` | `DigestScalars` | current colony scalars; every field `None` = not observed (never guessed). `power_margin` is only trusted when `power_reliable` (a producer was observed) |
| `alerts` | `list[AlertFact(kind, severity:int 10..60, label)]` | canonical game alerts (`AlertKind` value + `AlertSeverity`) |
| `monitoring` | `list[MonitoringFact(obligation_id, domain, status, severity, signal)]` | latest monitoring evaluations |
| `commitments` | `list[CommitmentFact(objective_id, domain, status, due_tick, closed_tick)]` | commitment ledger rows |
| `history` | `list[MetricSample(tick, food_days, population, medicine, meals, hostile_count, downed, wealth)]` | metric history (trends) |
| `actions` | `list[ActionFact(tick, source, kind, result, outcome_class)]` | recent executed actions |
| `dialogs` | `list[DialogFact(tick, kind, status)]` | blocking-dialog events |
| `blocking_windows` | int | open `force_pause` windows |
| `engineering_terminal` | str \| None | terminal engineering condition, if any |
| `missing_sources` | list[str] | sources that could not be read |

Adapters: `digest_inputs_from_state(state, *, monitoring, commitments, history, actions, engineering_terminal)`
(live `ColonyState` + in-memory runtime objects) and the offline ledger adapter used by the corpus (§5).

### 3.3 Output (`StrategicDigest`, bounded)

| Field | Bound | Content |
| --- | --- | --- |
| `schema_id` | const | `rimplayer.strategic_digest.v1` |
| `tick`, `day` | — | snapshot time |
| `safety` | fixed | `fire`, `hostiles`, `under_attack`, `starvation`, `food_critical`, `medical_emergency`, `downed`, `bleeding`, `temperature_emergency`, `blocking_dialog`, `engineering_terminal`, `unknown` (flags whose source was not observed). Never trimmed |
| `domains` | exactly 8, fixed order | `survival, security, medical, economy, infrastructure, research, population, world` → `level` (`OK/WATCH/CRITICAL/UNKNOWN`) + `summary` ≤ 72 chars. Never trimmed |
| `threats` | ≤ 7 (one per kind) | `FIRE, HOSTILES, STARVATION/FOOD, MEDICAL, TEMPERATURE, DIALOG, TERMINAL`; all CRITICAL; never trimmed |
| `alerts` | ≤ 6 | CRITICAL/HIGH monitoring signals and game alerts ≥ WARNING, text ≤ 56 chars; CRITICAL floor 2 rows |
| `commitments` | ≤ 4 | open commitments by due tick (`objective_id`, `domain`, `status`, `due_in_h`) |
| `commitment_counts` | fixed | `open, blocked, done, expired, superseded, other` |
| `trends` | ≤ 5 | first→last delta over the last game day for food_days, population, downed, hostile_count, medicine, meals, wealth (food_days always shown) |
| `execution` | fixed | last-day totals `by_outcome` (VERIFIED_EFFECT, SUBMITTED_UNVERIFIED, UNCHANGED, NO_EFFECT, REJECTED, FAILED, OTHER), top-3 `by_source`, ≤ 3 non-verified `repeats`, `last_verified` kind |
| `truncated` | — | sections trimmed to fit the budget |

Methods: `packet_dict()`, `packet_json()` (sorted keys, compact separators, UTF-8), `packet_bytes()`,
`token_estimate()`, `digest_hash()` (sha256 of `packet_json`), `domain(name)`, `needle_lines()`
(≤ 2 lines × 160 chars, prefix `DIGEST`).

Not contained (by construction): pawn or building lists, raw action history, raw map, ids, coordinates,
routes.

### 3.4 Budget and trimming

- `DIGEST_BYTE_BUDGET` (bytes of `packet_json()`), `DIGEST_TOKEN_BUDGET = ceil(budget / DIGEST_BYTES_PER_TOKEN)`.
  Values frozen in §5 after measurement.
- Trimming order when over budget: trends → execution repeats → execution by_source → non-critical alerts
  → commitments rows (counts stay) → non-critical threats → critical alerts down to the floor of 2.
- Worst-case test (every list far above its cap, every safety flag set) must stay ≤ budget.

## 4. Consumers

- Phase 4 wiring (behind `strategic_digest_enabled`): additive optional `strategic_digest` field on the
  Council packet (omitted when `None`, like the Phase 2 fields) and an optional Needle context section built
  from `needle_lines()`. Replacing existing Council packet sections with the digest is Phase 5C's decision.
- Phase 5C may call `build_strategic_digest` directly on `digest_inputs_from_state(...)` output and treat
  `StrategicDigest` as the default push layer.

## 5. Measurement (pending)

## 6. SceneGraph (pending)

## 7. Ablation (pending)

## 8. Live smoke (pending)
