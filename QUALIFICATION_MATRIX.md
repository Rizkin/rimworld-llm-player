# QUALIFICATION_MATRIX

Authoritative pre-Gate-9B evidence summary. Timestamped runs under
`artifacts/qualification/<timestamp>/` are never overwritten.

## Current status (2026-09-23, post COLONY-INTELLIGENCE-01)

Living tip of tree — not a qualification timestamp folder (those stay immutable):

| Item | Value |
| --- | --- |
| Last completed project | **COLONY-INTELLIGENCE-01** COMPLETE (WAVE 0–6) |
| Intel report | `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md` |
| Intel live | `qualify intelligence` **LIVE_PASS**; mutations=0; LIV010 PARTIAL |
| Offline (WAVE 5) | ruff PASS; mypy 305; pytest **1086** / 1 skipped; Vitest 20; npm build PASS |
| Active gate | Survival-pack qualification (before Gate 9B) — resume after intel |
| Latest pack | `artifacts/scenarios/20260923T121015Z/survival-pack/` |
| Runner | PASS 4/4 |
| Combat | **FROZEN PASS** (w1+w2 draft/stand-down) |
| Food | OPEN — `FOOD_NO_EFFECT` / `FOOD_ACTION_SPAM_NO_JOB` |
| Temperature | OPEN — `TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION` |
| Power | OPEN — `POWER_DETECTION_TIMEOUT` (WoodFired setup ok) |
| Gate 9B | Series 3 REGISTERED, runs_started=false, **on hold** |
| Next | Isolate one open survival subsystem; no automatic second pack; no Gate 9B from intel |

Detail: `IMPLEMENTATION_STATUS.md` (`colony_intelligence_01`, `survival_pack_repair04`), ERROR_LOG §25 / §24.

Historical `READY_FOR_GATE_9B=true` at `20260922T224448Z` remains in the run tables below; it is **not** an operational green light while survival food/temp/power are OPEN.

## Run `20260922T161546Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T161546Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Environment isolation / provenance | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | superseded by next run |
| Offline:ruff | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:mypy | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:pytest | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | 380 passed, 1 skipped |
| Offline:npm_test | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:npm_build | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Provider schema + HTTP classification | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| RimPlayerBridge compile | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Needle semantic registry (inventory) | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | not live exercised |
| Environment AI_MODE | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | AI_MODE=none blocks offline gate |
| Live phases | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | gated until offline PASS |

## Run `20260922T161738Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T161738Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Environment isolation / provenance | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:ruff | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:mypy | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:pytest | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:npm_test | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:npm_build | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Provider schema + HTTP classification | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| RimPlayerBridge compile | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Needle semantic registry (inventory) | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | not live exercised |
| Live phase:cloud | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:lifecycle | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dialogs | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:actions | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:combat | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:hierarchy | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dashboard | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:faults | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:five-day | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |

## Run `20260922T163346Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T163346Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Environment isolation / provenance | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Environment AI_MODE | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:ruff | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL |  |
| Provider schema + HTTP classification | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Needle semantic registry (inventory) | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | not live exercised |
| Live phase:cloud | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:lifecycle | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dialogs | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:actions | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:combat | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:hierarchy | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dashboard | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:faults | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:five-day | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |

## Run `20260922T163413Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T163413Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Environment isolation / provenance | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Environment AI_MODE | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:ruff | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:mypy | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:pytest | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:npm_test | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Offline:npm_build | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Provider schema + HTTP classification | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| RimPlayerBridge compile | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |
| Needle semantic registry (inventory) | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | not live exercised |
| Live phase:cloud | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:lifecycle | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dialogs | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:actions | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:combat | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:hierarchy | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:dashboard | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:faults | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |
| Live phase:five-day | True | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | not started on this landing |

## Run `20260922T163556Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T163556Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Isolated ModsConfig / bridge disk | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |

## Run `20260922T163613Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T163613Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Isolated ModsConfig / bridge disk | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |

## Run `20260922T164303Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T164303Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:cloud | True | OFFLINE_PASS | FAIL | FAIL | NOT_RUN | FAIL | failure_class=TIMEOUT |

## Run `20260922T164452Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T164452Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:cloud | True | OFFLINE_PASS | FAIL | FAIL | NOT_RUN | FAIL | failure_class=SCHEMA_REJECTED |

## Run `20260922T164750Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T164750Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:cloud | True | OFFLINE_PASS | LIVE_EXERCISED | LIVE_EXERCISED | NOT_RUN | LIVE_EXERCISED |  |

## Run `20260922T165458Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T165458Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:lifecycle | True | OFFLINE_PASS | FAIL | FAIL | NOT_RUN | FAIL | requested=3 completed=1 successful=0 failure_class=BRIDGE_HEALTH |

## Run `20260922T170554Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T170554Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:lifecycle | True | OFFLINE_PASS | FAIL | FAIL | NOT_RUN | FAIL | requested=3 completed=1 successful=0 failure_class=BRIDGE_HEALTH |

## Run `20260922T172317Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T172317Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:lifecycle | True | OFFLINE_PASS | LIVE_EXERCISED | LIVE_EXERCISED | NOT_RUN | LIVE_EXERCISED |  |

## Run `20260922T173539Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T173539Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dialogs | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | naming=False bridge=True offline=True failure_class=NAMING_NOT_OBSERVED |

## Run `20260922T173905Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T173905Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dialogs | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | naming=False bridge=True offline=True failure_class=PLANNER_WRITES |

## Run `20260922T174432Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T174432Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dialogs | True | OFFLINE_PASS | E2E_PASS | E2E_PASS | E2E_PASS | E2E_PASS |  |

## Run `20260922T175425Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T175425Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:actions | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | required_fail=['set_forbidden'] idempotency=True failure_class=ACTION_FAIL |

## Run `20260922T175551Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T175551Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:actions | True | OFFLINE_PASS | E2E_PASS | E2E_PASS | E2E_PASS | E2E_PASS | optional_not_testable=['equipment', 'medical', 'bills'] |

## Run `20260922T180327Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T180327Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | LIVE_OBSERVED | NOT_TESTABLE | NOT_TESTABLE | NOT_TESTABLE | no_natural_threat_wave1_within_bound |

## Run `20260922T182139Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T182139Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | failure_class=PLANNER_WRITES reason=tick_stalled |

## Run `20260922T182927Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T182927Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | NOT_TESTABLE | NOT_TESTABLE | NOT_TESTABLE | NOT_TESTABLE | no_natural_threat_wave1_within_bound |

## Run `20260922T184638Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T184638Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | LIVE_OBSERVED | NOT_TESTABLE | NOT_TESTABLE | NOT_TESTABLE | hostiles_seen_but_no_draft_within_bound |

## Run `20260922T192252Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T192252Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | LIVE_OBSERVED | LIVE_EXERCISED | NOT_TESTABLE | NOT_TESTABLE | no_stand_down_within_bound |

## Run `20260922T202704Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T202704Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:combat | True | OFFLINE_PASS | LIVE_OBSERVED | LIVE_EXERCISED | E2E_PASS | E2E_PASS | waves=[1, 2] stand_down=enemies |

## Run `20260922T203602Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T203602Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:hierarchy | True | NOT_TESTABLE | LIVE_OBSERVED | LIVE_EXERCISED | E2E_PASS | E2E_PASS | grand_real=1 commander_real=3 needle_real=14 shared=1/1 |

## Run `20260922T205948Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T205948Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dashboard | True | OFFLINE_PASS | LIVE_OBSERVED | FAIL | FAIL | FAIL | failure_class=TimeoutError reasons=['TimeoutError: live_snapshot timed out after 180s last={"generated_at": "2026-09-22T21:02:54.240205Z", "run": {"run_id": "fa5c0b2e-681f-4b6c-a5cb-ef6eb1dc6933", "timeline_id": "5801ac9a-12d4-42c5-b28d-3ca8d2d069f1", "ai_mode": "hybrid", "storyteller": null, "difficulty": null, "world_seed": null, "starting_tile": null, "environment_classes": [], "started_at": "2026-09-22T20:59:52.844885+00:00", "game_day": null, "game_tick": null, "outcome": null, "ba'] |

## Run `20260922T210459Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T210459Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dashboard | True | OFFLINE_PASS | LIVE_OBSERVED | FAIL | FAIL | FAIL | failure_class=PERSONALITY_E2E_FAIL reasons=['PERSONALITY_E2E_FAIL', 'CADENCE_E2E_FAIL', 'KILL_DASHBOARD_ONLY_FAIL'] |

## Run `20260922T212909Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T212909Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dashboard | True | OFFLINE_PASS | LIVE_OBSERVED | LIVE_EXERCISED | FAIL | FAIL | failure_class=CADENCE_E2E_FAIL reasons=['CADENCE_E2E_FAIL'] |

## Run `20260922T220709Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T220709Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dashboard | True | OFFLINE_PASS | LIVE_OBSERVED | LIVE_EXERCISED | E2E_PASS | E2E_PASS | routes=True live=True personality=True cadence=True kill=True heartbeat=True |

## Run `20260922T222553Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T222553Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:faults | True | OFFLINE_PASS | LIVE_OBSERVED | LIVE_EXERCISED | E2E_PASS | E2E_PASS | passed=13/13 offline_ok=True live_ok=True |

## Run `20260922T223604Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T223604Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| DLC:royalty | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | offline fixtures; no natural E2E target |
| DLC:ideology | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | offline fixtures; no natural E2E target |
| DLC:biotech | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | offline fixtures; no natural E2E target |
| DLC:anomaly | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | offline fixtures; no natural E2E target |
| Live phase:dlc | True | FAIL | NOT_RUN | NOT_RUN | NOT_RUN | FAIL | failure_class=AttributeError reasons=["AttributeError: 'Settings' object has no attribute 'rimapi_base_url'"] |

## Run `20260922T223618Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260922T223618Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| DLC:royalty | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | offline fixtures; no natural E2E target |
| DLC:ideology | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | offline fixtures; no natural E2E target |
| DLC:biotech | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | offline fixtures; no natural E2E target |
| DLC:anomaly | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | offline fixtures; no natural E2E target |
| Live phase:dlc | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS | offline_ok=True live_ok=False royalty=OFFLINE_PASS ideology=OFFLINE_PASS biotech=OFFLINE_PASS anomaly=OFFLINE_PASS |

## Run `20260922T224448Z`

- READY_FOR_GATE_9B: `true`
- artifact: `artifacts/qualification/20260922T224448Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:five-day | True | NOT_TESTABLE | LIVE_OBSERVED | LIVE_EXERCISED | E2E_PASS | E2E_PASS | status=PASS completed=6/6 controller=0 gameplay_loss=0 gameplay_pass=6 |

## Run `20260923T033636Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260923T033636Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dashboard | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | failure_class=RuntimeError reasons=['RuntimeError: dashboard server failed to start'] |

## Run `20260923T034809Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260923T034809Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:cloud | True | OFFLINE_PASS | LIVE_EXERCISED | LIVE_EXERCISED | NOT_RUN | LIVE_EXERCISED |  |
| Live phase:lifecycle | True | OFFLINE_PASS | LIVE_EXERCISED | LIVE_EXERCISED | NOT_RUN | LIVE_EXERCISED |  |
| Live phase:dialogs | True | OFFLINE_PASS | E2E_PASS | E2E_PASS | E2E_PASS | E2E_PASS |  |
| Live phase:actions | True | OFFLINE_PASS | E2E_PASS | E2E_PASS | E2E_PASS | E2E_PASS | optional_not_testable=['equipment', 'medical', 'bills'] |
| Live phase:combat | True | OFFLINE_PASS | FAIL | FAIL | FAIL | FAIL | failure_class=BRIDGE_HEALTH reason=stale_pid |

## Run `20260923T152647Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260923T152647Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Isolated ModsConfig / bridge disk | True | OFFLINE_PASS | NOT_RUN | NOT_RUN | NOT_RUN | OFFLINE_PASS |  |

## Run `20260923T162001Z`

- READY_FOR_GATE_9B: `false`
- artifact: `artifacts/qualification/20260923T162001Z`

| Feature | Implemented | Offline | Live observed | Live exercised | E2E | Result | Known limitation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live phase:dialogs | True | OFFLINE_PASS | E2E_PASS | E2E_PASS | E2E_PASS | E2E_PASS |  |
