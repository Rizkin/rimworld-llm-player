# ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01 — Bounded StrategicDigest and deterministic SceneGraph (read-only context)

| Field | Value |
| --- | --- |
| Status | ACCEPTED behind default-OFF flags — offline PASS (measurement, wiring, SceneGraph, ablation); live smoke NOT EXERCISED (environmental 46 ticks/s gate) — 2026-09-30 |
| Parent rule | V2.1 plan §17 (StrategicDigest / SceneGraph), §35 (measure / ablate), §39 (SceneGraph kill condition), workspace rules "single writer", "no guessing API", "never expose raw HTTP, routes, arbitrary coordinates or unrestricted DefNames to Needle or cloud models", "LangGraph ends at `list[ActionIntent]`" |
| Issues | RP2-009 (StrategicDigest), RP2-010 (SceneGraph) |
| Flags | `strategic_digest_enabled` (default OFF), `scene_graph_enabled` (default OFF) in `config.Settings` |
| Baseline | `main` @ `7b5488a` |

## 1. Context

The Guardian Council request today is ~13.3 KB per cycle (median of 134 recorded requests, system + user;
user JSON median 11.1 KB, provider input tokens median 3240; `council_cycles.call_record_json` across Gate B,
v2_phase2, v2_commitments_act and night-run ledgers). It carries full analyst reports, the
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

- `DIGEST_BYTE_BUDGET = 2560` bytes of `packet_json()`; `DIGEST_BYTES_PER_TOKEN = 3.5`;
  `DIGEST_TOKEN_BUDGET = ceil(2560 / 3.5) = 732`. Frozen from the §5 measurement.
- Trimming order when over budget: trends → execution repeats → execution by_source → non-critical alerts
  → commitments rows (counts stay) → non-critical threats → critical alerts down to the floor of 2.
- Worst-case test (every list far above its cap, every safety flag set) must stay ≤ budget.

## 4. Consumers and wiring

- `CouncilCommitmentContext` gains optional `strategic_digest: dict | None` and `scene_relations: list[str] | None`.
  They are excluded from `packet_bytes()` (the Phase 2 2048-byte budget is unchanged) and preserved by
  `bounded()`. `allows_commitments` still depends only on `commitment_candidates`, so the digest alone never
  turns on the commitment addendum or the reasoning cap.
- `CouncilPacket` gains the same two fields; `request_json()` omits them when `None` (as the Phase 2 fields).
  `council_request_body` appends `COUNCIL_CONTEXT_ADDENDUM` to the system prompt only when either is present.
- `digest.runtime.Phase4ContextRuntime` (created only when a flag is ON) keeps an in-memory metric ring
  (one `MetricSample` per ≥ 2500 ticks, ≤ 26 samples = one game day), reads the monitoring scheduler's latest
  evaluations, the commitment ledger and `ledger.recent_actions` (one-day window), and wraps the Council context
  factory after monitoring in `_council_boundary`. It never writes to RIMAPI and never builds an intent.
- Needle: `PlannerObservation.digest_lines` / `scene_lines` (`exclude=True`, like the Phase 2 fields) feed
  optional context sections `digest` (priority 6, ≤ 2 × 160 chars) and `scene` (priority 7, ≤ 3 × 120 chars).
  `_assemble` skips empty sections, so flags OFF render the same bytes.
- Phase 5C reads `context.strategic_digest` (the frozen `StrategicDigest.packet_dict()`) or calls
  `build_strategic_digest` directly. Replacing existing Council packet sections with the digest is Phase 5C's
  decision; Phase 4 is additive only.

## 5. Measurement (frozen corpus, same snapshots as the recorded Council packets)

Corpus: `artifacts/v2_phase4/20260930_000410/corpus` — 225 point-in-time cases from 4 live ledgers:
134 Council cycles (each with its recorded request) + 91 safety-event ticks (first fire / hostile peak /
starvation / medical / temperature / dialog per run). Built read-only by `scripts/phase4/build_digest_corpus.py`
(ledger adapter `digest.corpus`); 11 cases are pinned in `tests/fixtures/digest_corpus_v1.json`.

| Metric | Value |
| --- | --- |
| Digest bytes, all 225 | min 1255 / median 1740 / p95 2232 / max 2524 (budget 2560, 0 truncated) |
| Digest bytes, 134 Council cases | median 1434 / max 2367 |
| Recorded Council user JSON (same cases) | median 11095 / max 12592 bytes |
| Digest / packet user ratio | median 0.12, max 0.20 |
| Recorded bytes per provider token | 3.58–3.73 (median 3.65) → 3.5 chosen (conservative) |
| Critical recall, digest, all cases | 236 / 236 facts (FIRE 4, HOSTILES 52, STARVATION 8, FOOD_CRITICAL 4, DOWNED 50, MEDICAL 15, TEMPERATURE 7, DIALOG 5, COMMITMENTS_OPEN 1, CRITICAL alerts 90) |
| Critical recall, Council cases: current packet vs digest | 2 / 7 vs 7 / 7 |
| High-severity (≥ DANGER) alert recall, digest | 402 / 406 (4 non-critical alerts trimmed by the 6-row cap) |
| Determinism | 225 / 225 identical across repeated and input-shuffled builds |

Budget sweep (critical misses stay 0 at every budget because safety/domains/critical threats are never
trimmed): 2048 → 39 cases truncated; 2560 → 0 truncated, max 2524. 2560 was frozen.

Finding: the current Council packet has no alert list at all; only Phase 2 `monitoring_signals` can carry
alert text. Fire, starvation, medical and dialog facts are therefore invisible to the Council today unless a
guardian happens to mention them. The council-cycle safety sample is small (7 facts) because Council cycles
rarely coincide with emergencies; the safety-event ticks cover that gap for the digest.

## 6. SceneGraph

`rimplayer.scene.build_scene_graph(state) -> SceneGraph` (pure, deterministic, input-order-insensitive).
Built only from shapes observed live in the Phase 1C read probe
(`artifacts/rimapi_build_contract/20260928_161738/work/PROBE_RESULTS.json`, frozen as
`tests/fixtures/scene_probe_v1.json`).

| Node | Source (live shape) |
| --- | --- |
| colonist (+ downed) | `/colonists` `position{x,z}`, detailed `medical_info.is_downed` |
| bed / door / production / power | `/map/buildings` `type` (`Building_Bed`, `Building_Door`, `*WorkTable*`, power defs); frames ignored |
| room (role, temperature, roofed, outdoors, doorway, enclosed) | `/map/rooms` |
| freezer (derived) | enclosed roofed room with temperature ≤ 0 °C |
| stockpile / growing | `/map/zones` `type`, `cells_count` |
| hostiles (aggregate) | `/map/creatures/summary` counts |
| fire (aggregate) | fire alert / `fire_emergency` |

| Relation | Status |
| --- | --- |
| NEAR (colonist → bed/door/bench/power/colonist, Chebyshev ≤ 6) | BUILT |
| IN_ROOM (bed → room) | BUILT, conservative: live `contained_beds_ids` lists a bed in every room it touches (outdoors + doorway), so a bed is placed only in a unique enclosed room, else a unique non-doorway room |
| REACHABLE | BLOCKED_NEEDS_LIVE_PROBE — no path/reachability read; rooms return no cells |
| BLOCKS | BLOCKED_NEEDS_LIVE_PROBE — no door open/locked state or path read |
| SUPPLIES | BLOCKED_NEEDS_LIVE_PROBE — zones/rooms return no cell lists, no per-zone contents |
| POWER_CONNECTED | BLOCKED_NEEDS_LIVE_PROBE — `/map/power/info` producer/consumer/store lists were empty live; no net id |
| THREATENS (hostile) | BLOCKED_NEEDS_LIVE_PROBE — creatures summary gives counts only |
| THREATENS (fire) | BLOCKED_NEEDS_LIVE_PROBE — fire rows are omitted from `/map/things`, the fire alert has no cells |
| IN_ROOM (colonist / other buildings) | BLOCKED_NEEDS_LIVE_PROBE — rooms return no cells |

Output to models is `relation_lines()` only (≤ 6 lines × 120 chars, safety first): roles and categories
("downed colonist NEAR bed (1 tiles)", "beds 3: 0 in enclosed roofed rooms, 3 not", "no freezer; enclosed
roofed rooms 1"). No names, ids, coordinates or DefNames. Node keys stay internal.

## 7. Ablation (offline, `scripts/phase4/ablation.py`, 0 model calls)

Digest OFF/ON on the 134 recorded Council requests:

| | OFF (recorded) | ON (+ digest + addendum) |
| --- | --- | --- |
| Request bytes median / max | 11849 / 14561 | 13590 / 16805 |
| Added tokens (est.) median / max | — | 525 / 792 (+14 % median, +20 % max) |
| Critical recall | 2 / 7 | 7 / 7 |
| Determinism | — | 225 / 225 cases stable over 4 builds (2 shuffled) |
| Needle digest section | — | median 139 / max 246 chars |

SceneGraph OFF/ON on the live probe fixture and 6 single-field variants derived from it (downed near / far
from a bed, freezer, enclosed bedroom, bench + power, raid + fire). OFF = Council user JSON + Needle context
built from the same `ColonyState`. OFF counts as answering only if its text differs between variants whose
true answer differs (constant goal text such as "Maintain roofed beds" matches keywords but carries no fact).

| | OFF | ON |
| --- | --- | --- |
| Spatial questions answerable (beds enclosed, freezer present, downed colonist near a bed, colonist near a bench) | 0 / 17 | 17 / 17, all correct |
| Council addition | — | ≤ 6 lines, 127–230 bytes on the fixture cases; Needle section 120–139 chars |
| Build cost | — | live fixture 0.14 ms median; stress (30 colonists, 720 buildings, 80 rooms) 7.1–7.8 ms median, 272 nodes / 1883 edges, 190-byte output |
| Determinism | — | 7 / 7 cases stable across 5 shuffles |

§39 kill check: cost is small and the spatial fixture improves (0 → 17 answerable), so SceneGraph is kept
behind its flag. Hostile/fire THREATENS, REACHABLE, BLOCKS, SUPPLIES and POWER_CONNECTED stay blocked until a
live probe shows a read shape that supports them.

## 8. Live smoke — NOT EXERCISED (environmental throughput gate)

`scripts/phase4/live_smoke.py` (night-run harness: `runtime/LIVE_RUN.lock`, isolated `BOT_DISPOSABLE_TEST`
profile, fresh `nightp4_A` copy of `v21_base_manualprio`, pre-run TPS recheck ≥ 300, clean stop, disposable
deleted). Flags: council, commitments, monitoring, commitment actions, Needle commitment schema,
`strategic_digest_enabled`, `scene_graph_enabled`; code `8386819`; planned 9 controller minutes.

| Attempt | Pre-run TPS | Result |
| --- | --- | --- |
| 1 (18:57 UTC) | 46.2 (segments 46.1–46.3) | `TPS_GATE` STARVED; controller not started |
| 2 (19:03 UTC) | 46.0 (segments 45.9–46.0) | `TPS_GATE` STARVED; controller not started |

Both attempts: launch/load OK (RimWorld 1.5.4063, RIMAPI 1.10.0), prefs `automaticPauseMode=Never`,
`pauseOnLoad=False`, `runInBackground=True`, ModsConfig exact, global checks before/after all true (normal
profile, `.env`, source tree, git head, RIMAPI DLL, base saves), clean stop, disposable deleted, lock
released. 0 model calls, 0 spend. Every live run on this machine since ~00:15 local (Phase 3B acceptance,
Phase 5 Council smoke ×2, this smoke ×2) measured the same ~46 ticks/s, while runs earlier the same night
passed at ~360, so the starvation is environmental and unrelated to Phase 4 code. No PASS is claimed from
code inspection; live Council/Needle use of the digest and scene lines remains unverified.
Evidence: `artifacts/v2_phase4/20260930_000410/live*/`.

## 9. Interaction with Phase 5 (ADR-V2_1-HIERARCHY-THAW-07)

The typed Council path (`council_typed_domains_enabled`) builds its own packet from explicit fields and
ignores `CouncilPacket.strategic_digest` / `scene_relations`; its pull mode builds a Phase 4 digest from the
live state only (no monitoring, commitment, history or action inputs). With typed flags ON the Phase 4 flags
therefore affect Needle only. No double send is possible. Feeding the runtime digest and scene lines into the
typed pull packet is an open item for a later GO.

## 10. Open items

- Live smoke with flags ON on an unthrottled machine (≥ 300 ticks/s gate), ≤ 10 minutes.
- Typed Council pull path: prefer `context.strategic_digest` (runtime inputs) and carry `scene_relations`.
- SceneGraph relations blocked on read shapes: REACHABLE, BLOCKS, SUPPLIES, POWER_CONNECTED, hostile/fire
  THREATENS, colonist/building IN_ROOM. Each needs a live probe of a route that returns cells, paths, power
  nets or hostile/fire positions.
- Production/power node classification relies on `type`/power-def values not present in the live probe
  save (no benches or generators existed); first live observation should confirm them.
