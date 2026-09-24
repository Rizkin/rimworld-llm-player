ARCHIVED TRACKER — current state is PROJECT_STATE.md

---
name: RimWorld AFK LLM Player
overview: >
  Build a resilient Python AFK player for RimWorld 1.5.4063 on Windows 11
  using the live local RIMAPI installation. Deterministic systems own lifecycle,
  safety, food, medical care, combat, spatial reasoning, verification, and
  recovery. Needle 3 provides a local low-latency strategy/router layer.
  LangGraph orchestrates AI planning only. A cloud LLM handles complex
  strategic decisions when Needle 3 escalates. The AI subsystem never writes
  directly to RimWorld. All mutations pass through a single verified executor.

todos:
  - id: gate-0a-readonly-probe
    content: Bootstrap repo, strict transport, doctor CLI, read-only RIMAPI discovery, cache map, and live docs capture
    status: completed

  - id: gate-05-isolated-session
    content: Windows launcher with isolated RimWorld data folder and disposable bot-owned test colony
    status: completed

  - id: gate-0b-write-probe
    content: Live write probes for drafting, priorities, growing, construction, equipment, jobs, medical, bills, pause, save/load, tree harvest, and cache behavior. Equip, medical, and bills stayed NOT_RUN (no target).
    status: pending

  - id: gate-1-lifecycle
    content: Full launch/start/load/save/dialog/restart lifecycle with bounded recovery and verified rolling checkpoints
    status: completed

  - id: gate-2-observer
    content: Fast safety snapshot, strategic snapshot, world cache, SSE wakeups, polling fallback, and derived colony metrics
    status: completed

  - id: gate-3-executor
    content: Deny-by-default mutation allowlist, serialized executor, priority arbitration, two-phase verification, idempotency, circuit breakers, and rollback-safe SQLite ledger
    status: completed

  - id: gate-4-day0
    content: Generic spatial analyst and idempotent adaptive Crashlanded Day-0 survival state machine
    status: completed

  - id: gate-5-autopilot
    content: Deterministic food, production, work, medical, fire, temperature, and watchdog systems that function with all AI disabled
    status: completed

  - id: gate-6-combat
    content: Equipment assignment, drafting, movement, defensive positioning, raid handling, and post-combat recovery
    status: completed

  - id: gate-7a-needle
    content: Needle 3 local planner for low-risk semantic strategy proposals with confidence-based escalation
    status: completed

  - id: gate-7b-cloud
    content: Cloud strategist for complex multi-factor planning through normalized provider adapters
    status: completed

  - id: gate-7c-langgraph
    content: LangGraph AI planning workflow routing deterministic/no-plan, Needle 3, validation, and cloud escalation
    status: completed

  - id: gate-8-fixed-regressions
    content: Repeatable 15-day regression scenarios covering normal and hostile survival conditions
    status: completed

  - id: gate-9a-random-smoke
    content: Random-tile development smoke tests across climates and resource profiles
    status: completed

  - id: gate-9b-generalization
    content: Pre-registered 12-run generalization benchmark, at most 15 days each. Optional 30+ statistical set is Gate 9C. Hive day-1 smoke passed 2026-09-21; series 3 is not registered.
    status: pending

isProject: true
---

# RimWorld AFK LLM Player

Living status is `CHECKLIST.md`, `IMPLEMENTATION_STATUS.md`, and `ERROR_LOG.md` (synced 2026-09-22). Hierarchy: User → Grand Strategist (`openai/gpt-5.6-sol-pro`, 120d doctrine) → Commander (`deepseek/deepseek-flash-latest`, ~20d) → Needle 16L → Reflexes → ActionExecutor → RimWorld. Grand Strategy offline PASS in `src/rimplayer/grand_strategy/` (ERROR_LOG §16); live compressed smoke and live 3-day acceptance **not** run. Production Needle 16L PASS (ERROR_LOG §15; `needle3_16L.cact`); 20L archive retained. Needle 20L latency baseline PASS (ERROR_LOG §13: median 2341.9 / P95 5424.9; NORMAL 1913.2 / 4053.7). Needle 20v16 A/B aborted (ERROR_LOG §14). OpenRouter latency incomplete — no `artifacts/latency/openrouter/` REPORT.md (ERROR_LOG §17). Canonical alert pipeline offline PASS (ERROR_LOG §19). Operations-deck UI redesign offline PASS (`UI_REDESIGN_NOTES.md`; Vitest 7, dashboard pytest 11). Blocking Dialog Manager offline-landed, **not** a live PASS (ERROR_LOG §18); `/dialogs` card is spectator only. Optional dedicated `/alerts` page not built. 1-day strategic epoch PASS (ERROR_LOG §12); 3-day attach STOPPED — not a PASS. Gate 9B series 3 not started. Offline suite re-verified: pytest **321 passed**, 1 skipped. RimWorld LoRA DEFERRED. **next_exact_step:** `python -m rimplayer run --grand-strategy-days 2 --strategic-epoch-days 1`.

## 1. Mission

Build a Python controller that plays live Steam RimWorld through RIMAPI.

Target environment:

- Windows 11
- RimWorld **1.5.4063**
- 4 gameplay DLCs enabled
- Bonus OST installed but ignored by gameplay logic
- Harmony enabled
- RIMAPI enabled
- no other third-party gameplay mods during acceptance tests
- RimWorld and controller on the same PC
- RIMAPI default URL: `http://127.0.0.1:8765`
- storyteller: Randy Random
- default difficulty: Adventure Story, resolved to the verified live difficulty DefName
- generic/random colonists
- arbitrary settleable world tiles

User priorities:

1. colony survival
2. immediate safety
3. food / medical / shelter / temperature
4. defense
5. viable population
6. infrastructure
7. research
8. expansion
9. optional content
10. aesthetics

Deaths are acceptable if the colony survives.

V1 does not aim to:

- beat RimWorld
- perfect combat kiting
- optimize every DLC system
- run sophisticated caravans
- complete complex quests
- maximize aesthetics
- use screenshot or mouse automation

---

# 2. Non-negotiable architecture

Only one runtime component may mutate RimWorld:

`ActionExecutor`

No other module may call RIMAPI mutation endpoints directly.

```text
RimWorld + RIMAPI
        │
   REST + SSE
        │
        ▼
    Observer
        │
 ┌──────┼──────────────────────────────┐
 ▼      ▼                              ▼
Reflex  Playbooks              Strategic Trigger
 │      │                              │
 │      │                              ▼
 │      │                   AI Planning Layer
 │      │         ┌────────────┼────────────┐
 │      │         ▼            ▼            ▼
 │      │   Grand Strategist  Needle 3   Cloud / Commander
 │      │   (doctrine only)      │            │
 │      │         │              └──────┬─────┘
 │      │         └─────────────────────┤
 │      │                               ▼
 │      │                          Validator
 │      │                               │
 └──────┴───────────────────────────────┘
        │
        ▼
   ActionIntent
        │
        ▼
   IntentArbiter
        │
        ▼
  ActionExecutor
        │
        ▼
      RIMAPI
        │
        ▼
    Verifier
        │
        ▼
 SQLite + JSONL
```

Intended strategy hierarchy (2026-09-22+): User → Grand Strategist (`openai/gpt-5.6-sol-pro`, **~10d**) → Strategist/Commander (`deepseek/deepseek-flash-latest`, **~2d**) → Needle (**6h** async) → Reflexes → ActionExecutor → RimWorld. Historical production cadence was 120d/20d. Grand writes doctrine only; it never emits `ActionIntent` or calls RIMAPI.

Modules forbidden from direct writes:

- `brain.py`
- `planner/*`
- `grand_strategy/*`
- `reflexes.py`
- `combat.py`
- `medical.py`
- `production.py`
- `map_analyst.py`
- `playbooks/*`
- `watchdog.py`
- `observer.py`

They emit intents only.

---

# 3. AI architecture

The project has three intelligence levels.

## L0 — deterministic survival layer

Implemented in Python.

Owns:

- lifecycle
- save/load/restart
- blocking UI
- raids
- medical emergencies
- fire
- starvation
- lethal temperature
- Day-0 guarantees
- basic food production
- work safety floors
- action verification
- crash recovery

No model is required.

## L1 — Needle 3 local strategy

Needle 3 is an optional local model used for:

- routine low-risk macro decisions
- structured tool selection
- argument extraction
- local offline planning
- deciding whether a request is uncertain enough to escalate

Needle 3 never receives raw RIMAPI mutation functions.

Needle 3 may only propose semantic strategic intents.

## L2 — cloud strategist

Used when:

- Needle escalates
- Needle confidence is below the configured threshold
- Needle output fails validation
- the state is too complex for the local planner
- the strategic decision spans several competing objectives

Cloud output is still only a semantic proposal.

It does not write to RIMAPI.

---

# 4. LangChain / LangGraph scope

Do not use LangChain as the global RimWorld runtime.

The main game controller remains custom:

- `asyncio`
- Pydantic
- SQLite
- explicit state machines
- explicit executor
- explicit watchdog

Use **LangGraph only inside the AI planning subsystem**.

The planner graph:

```text
START
  │
  ▼
StrategicSnapshot
  │
  ▼
Need planning?
  │
  ├── no ──────────────► END
  │
  ▼
Needle 3
  │
  ▼
Validate
  │
  ├── high confidence + valid ─────► Final proposal
  │
  └── escalate
          │
          ▼
      Cloud planner
          │
          ▼
       Validate
          │
          ▼
     Final proposal
          │
          ▼
         END
```

LangGraph ends at:

`list[ActionIntent]`

RIMAPI execution is outside LangGraph.

Do not duplicate game-state truth into LangGraph persistence.

RimWorld is the source of truth for game state.

SQLite is the source of truth for controller execution history.

LangGraph state is only for the current planning workflow.

---

# 5. Global priority hierarchy

Use:

```text
P0 lifecycle / API / game recovery
P1 immediate lethal danger
P2 hostile combat
P3 bleeding / downed / urgent medical
P4 fire / starvation / lethal temperature
P5 critical food / shelter / power failure
P6 Day-0 bootstrap
P7 deterministic maintenance
P8 strategic AI planning
P9 optional opportunities / aesthetics
```

Higher priorities own affected pawns/resources.

Example:

```text
AI intent:
  pawn 17 research

Combat:
  pawn 17 drafted

Result:
  DEFERRED
  reason=pawn_owned_by_combat
```

---

# 6. Player-legality boundary

Use deny-by-default mutation authorization.

Each allowed mutation must specify:

- exact HTTP method
- exact route
- typed request DTO
- permitted fields
- field constraints
- allowed semantic action
- optional allowed enum/DefName set

Example:

```python
AllowedMutation(
    method="POST",
    route="/api/v1/pawn/edit/status",
    request_model=DraftStatusRequest,
    semantics={"set_draft"},
)
```

`DraftStatusRequest` may expose only:

- `pawn_id`
- `is_drafted`

Production code must be structurally unable to serialize unrelated destructive fields.

All mutation DTOs:

```python
model_config = ConfigDict(extra="forbid")
```

IDs must be integers.

Unknown fields fail locally.

---

# 7. Forbidden gameplay actions

Never permit:

- health editing
- needs editing
- stat editing
- skill editing
- instant healing
- resurrection
- admin kill
- teleportation
- pawn spawning
- item/resource spawning
- incident spawning
- weather modification
- goodwill editing
- direct faction conversion
- instant construction
- arbitrary destroy/repair
- map paste
- development cheats
- arbitrary mod configuration

Never expose to Needle or cloud models:

- raw HTTP
- raw RIMAPI route
- arbitrary JSON body
- arbitrary coordinates
- unrestricted DefNames

---

# 8. Direct pawn jobs

Do not use forced pawn jobs for routine colony logistics.

Avoid direct jobs for:

- hauling
- construction
- farming
- cooking
- cleaning
- research

Reserve direct jobs for live-tested cases such as:

- drafted movement
- equipment fallback
- narrowly scoped emergency movement
- direct combat jobs
- other proven emergency primitives

---

# 9. Repository layout

```text
pyproject.toml
README.md
PLAN.md
IMPLEMENTATION_STATUS.md
.env.example
.gitignore

.cursor/
  rules/
    rimplayer.mdc

runtime/
  rimworld_data/
  data/
  logs/

artifacts/
  rimapi_live/
  probes/
  runs/
  planner_eval/

src/
  rimplayer/
    __init__.py
    __main__.py

    config.py
    cli.py
    logging.py

    transport.py
    authorization.py
    capabilities.py
    models.py

    launcher.py
    lifecycle.py
    saves.py
    dialogs.py

    observer.py
    state.py
    world_cache.py
    map_analyst.py

    intents.py
    arbiter.py
    executor.py
    verification.py
    ledger.py

    reflexes.py
    medical.py
    combat.py
    production.py
    work_policy.py
    watchdog.py

    planner/
      __init__.py
      graph.py
      state.py
      router.py
      tools.py
      validators.py
      needle.py
      cloud.py
      providers.py
      prompts.py
      memory.py

    playbooks/
      __init__.py
      crashlanded.py

    reporting.py
    benchmark.py
    loop.py

tests/
  unit/
  integration/
  fixtures/
  live/
  live_support/
  planner/
```

---

# 10. Dependencies

Base runtime:

- Python >= 3.11
- `httpx`
- `httpx-sse`
- `pydantic`
- `pydantic-settings`

Cloud optional:

- `openai`

Needle optional:

- `cactus-needle`

Planning optional:

- `langchain`
- `langchain-core`
- `langgraph`
- `langchain-openai`

Development:

- `pytest`
- `pytest-asyncio`
- `respx`
- `ruff`
- `mypy`

Use Python stdlib `sqlite3`.

Do not require:

- Docker
- Redis
- Celery
- message broker
- vector database
- web frontend

Example optional dependencies:

```toml
[project.optional-dependencies]

needle = [
  "cactus-needle"
]

planner = [
  "langchain",
  "langchain-core",
  "langgraph",
  "langchain-openai"
]

dev = [
  "pytest",
  "pytest-asyncio",
  "respx",
  "ruff",
  "mypy"
]
```

The project must run in these modes:

```bash
python -m rimplayer run --no-ai
python -m rimplayer run --local-ai
python -m rimplayer run --cloud-ai
python -m rimplayer run --hybrid-ai
```

---

# 11. Configuration

`.env.example`:

```env
RIMAPI_URL=http://127.0.0.1:8765

RIMWORLD_VERSION=1.5.4063
RIMWORLD_STEAM_APP_ID=294100
RIMWORLD_EXECUTABLE=
RIMWORLD_STEAM_EXECUTABLE=
RIMWORLD_SAVEDATA_DIR=runtime/rimworld_data

RIMPLAYER_DB=runtime/data/rimplayer.sqlite3
RIMPLAYER_SAVE_PREFIX=rimplayer_

STORYTELLER=Randy
DIFFICULTY_DISPLAY_NAME=Adventure Story
DIFFICULTY_DEF_NAME=
MAP_SIZE=250

FAST_POLL_SECONDS=1.5
STRATEGIC_MIN_WALL_INTERVAL_SECONDS=20
STRATEGIC_REFRESH_GAME_TICKS=3000

AI_MODE=hybrid
# none | needle | cloud | hybrid

NEEDLE_ENABLED=true
NEEDLE_GENERATION=3
NEEDLE_WEIGHTS=
NEEDLE_MIN_CONFIDENCE=
NEEDLE_TELEMETRY=0
DO_NOT_TRACK=1

CLOUD_ENABLED=true
CLOUD_PROVIDER=openai
OPENAI_API_KEY=
OPENAI_MODEL=gpt-5.6-luna
OPENAI_BASE_URL=
LLM_API_MODE=auto
LLM_REASONING_EFFORT=low

PLANNER_MIN_WALL_INTERVAL_SECONDS=20
PLANNER_GAME_TICKS_INTERVAL=15000
PLANNER_ESCALATE_ON_LOW_CONFIDENCE=true
PLANNER_ESCALATE_ON_EMPTY_CALL=true
PLANNER_ESCALATE_ON_VALIDATION_FAILURE=true

SAVE_INTERVAL_GAME_TICKS=30000

MAX_RIMWORLD_RELAUNCH_ATTEMPTS=3
MAX_LOAD_ATTEMPTS_PER_SAVE=2

LOG_LEVEL=INFO
```

Do not invent a Needle confidence threshold before benchmarking.

---

# 12. Cursor implementation protocol

Cursor must execute gates sequentially.

At every gate:

1. run `ruff check .`
2. run `mypy src/rimplayer`
3. run `pytest -q`
4. run gate-specific integration tests
5. run live test when required
6. update `IMPLEMENTATION_STATUS.md`
7. save discovered live facts
8. record selected fallbacks
9. only then mark PASS

Never mark a live test passed because code "looks correct."

Never guess undocumented API behavior.

Never use an unbounded retry loop.

---

# 13. IMPLEMENTATION_STATUS.md

Always contain:

```text
current_gate:
status: NOT_STARTED | IN_PROGRESS | BLOCKED_LIVE | PASS | FAIL

last_successful_command:
last_failed_command:
failure_reason:

rimworld_version:
rimapi_version:

isolated_savedatafolder:
current_test_session:

selected_fallbacks:
known_missing_capabilities:

needle_status:
cloud_status:
planner_mode:

next_exact_step:
```

---

# 14. Gate 0A — read-only RIMAPI discovery

Goal: discover the actual installed API before implementing gameplay assumptions.

Implement:

- configuration
- logging
- API response models
- transport
- capability discovery
- CLI doctor

Commands:

```bash
python -m rimplayer doctor
python -m rimplayer probe
```

Read-only probe captures:

- RimWorld version
- RIMAPI version
- endpoint list
- live docs/schema where available
- mods
- settings
- cache configuration
- game state
- relevant defs

Artifacts:

```text
artifacts/rimapi_live/endpoints.json
artifacts/rimapi_live/docs.*
artifacts/rimapi_live/mods.json
artifacts/rimapi_live/settings.json
artifacts/rimapi_live/cache_report.json
artifacts/probes/capabilities_readonly.json
```

Implementation source precedence:

1. live endpoint discovery
2. live exported docs/schema
3. official bundled requests/Bruno collection
4. public docs
5. guessing is forbidden

Gate 0A must perform no gameplay mutation.

---

# 15. Transport rules

Low-level transport:

```python
async def request(
    method,
    route,
    *,
    query=None,
    json_body=None,
    timeout=None,
):
    ...
```

Support unusual endpoint shapes, including GET-with-body if the live API requires them.

Do not automatically snake-case query parameter names.

Classify responses by:

1. network result
2. JSON parse
3. RIMAPI envelope
4. `success`
5. `errors`
6. `warnings`
7. HTTP status as secondary metadata

Categories:

```text
TRANSPORT_SUCCESS
API_FAILURE
PARTIAL_ACCEPTANCE
NETWORK_FAILURE
UNPARSEABLE_RESPONSE
UNKNOWN_RESULT
```

A parsed `success=false` is not automatically a server outage.

Parsed API refusal is not automatically retried.

Read retries:

- max 2
- bounded exponential backoff

Mutation retry:

- never blindly retry uncertain writes
- re-observe first
- retry only if non-application is established

---

# 16. Gate 0.5 — isolated Windows test environment

Use a bot-owned RimWorld data folder.

Preferred launch:

```text
RimWorld executable
  -savedatafolder=<absolute runtime/rimworld_data>
```

Alternative:

```text
steam.exe -applaunch 294100 ...
```

Steam URI is fallback only.

The bot-owned profile should own:

- Saves
- Config
- Prefs
- ModsConfig

Never modify the user's normal RimWorld profile.

Create a disposable colony and mark:

```text
session_provenance=BOT_DISPOSABLE_TEST
```

Only disposable sessions may run mutation probes.

---

# 17. Gate 0B — live write probe

On the disposable colony only.

For every mutation:

```text
observe before
→ one write
→ verify acceptance
→ verify completion if needed
→ restore state where practical
```

Probe:

Lifecycle:
- speed
- pause
- save
- load
- run in background
- window close

Work:
- work priority
- work priority behavioral effectiveness

Spatial:
- stockpile create/update
- growing zone create
- blueprint placement
- zone validation
- designations

Pawn:
- draft
- Goto
- generic pawn job
- equipment
- medical tend
- bed rest

Production:
- bill list/add/update/suspend/delete

Events:
- SSE connect/disconnect/reconnect

Other:
- tree harvest through harvest designation
- cache behavior
- pause API safety

Generate:

`artifacts/probes/capabilities.json`

Unknown values stay `null`.

---

# 18. Equipment fallback

Test specialized equipment route.

If it fails, test the generic legal Equip job.

If generic Equip works:

```json
{
  "equip": {
    "selected_mode": "generic_job"
  }
}
```

Do not continue hammering the broken specialized route.

---

# 19. Cache awareness

Record per endpoint:

- cached?
- TTL?
- immediate-verification safe?
- real-time alternative?

Do not verify fresh mutations through stale cached bulk endpoints.

Prefer narrow real-time routes.

---

# 20. Pause capability

Live probe:

```text
set speed 0
→ harmless read
→ reversible harmless mutation
→ verify
→ restore speed
```

If unsafe:

- controller never intentionally pauses

If safe:

implement `PauseLease`:

- owner
- acquired time
- max wall seconds
- previous speed

Use only for short critical coordination.

---

# 21. Gate 1 — lifecycle

Goal:

```text
cold state
→ launch
→ RIMAPI
→ start/load
→ handle blockers
→ play
→ save
→ restart
→ recover
```

Every wait has a timeout.

Distinguish:

- process absent
- process present/API absent
- main menu
- world generation
- map loaded
- API hung

Startup strategies:

A. normal `/game/start`

B. clean generated starter save

C. minimal companion startup helper

After startup verify:

- player map exists
- starting population viable
- legal starting supplies
- storyteller
- difficulty
- world seed
- tile
- DLC state
- no blocking dialog
- normal orders work

Target **RimWorld 1.5 only**.

Do not implement 1.6/Odyssey-specific assumptions.

---

# 22. Save architecture

Use:

```text
rimplayer_A
rimplayer_B
rimplayer_C
rimplayer_D
```

Save:

- every 30,000 game ticks
- after stable Day 0
- after raid recovery
- before planned restart
- before risky lifecycle changes

A save is not a recovery point until verified.

Save protocol:

```text
SAVE_REQUESTED
→ API responsive
→ save file exists
→ file non-empty/stable
→ optional completion event confirms
→ VERIFIED_SAVE
```

Recovery attempts are bounded.

---

# 23. Gate 2 — observation

Two tiers.

## Fast safety view

~1.5 seconds:

- game tick
- speed
- pause
- living colonists
- downed pawns
- urgent health
- bleeding
- positions
- hostiles
- fire
- alerts
- food emergency
- blocking windows
- temperature danger

## Strategic view

Refresh only when both:

- enough game ticks elapsed
- wall-clock floor elapsed

Include:

- skills
- incapabilities
- mood/needs
- health
- work priorities
- current jobs
- equipment
- resources
- buildings
- zones
- farms/crops
- research
- production bills
- power
- rooms
- weather
- temperature
- threats

## Static cache

Fetch once per map unless invalidated:

- terrain
- fertility
- water
- mountains
- tile/environment
- map dimensions
- relevant defs

SSE is a wake-up hint, never the source of truth.

Polling remains authoritative.

---

# 24. Derived metrics

Python computes:

- living colonists
- combat-capable colonists
- doctor candidates
- builder candidates
- grower candidates
- cook candidates
- edible nutrition
- food days
- medicine
- bed capacity
- shelter capacity
- hostile presence
- bleeding count
- fire emergency
- temperature emergency
- power margin
- crop food projection
- unfinished critical construction
- colony phase

Models do not calculate these.

---

# 25. Gate 3 — executor

ActionIntent:

```python
class ActionIntent(BaseModel):
    intent_id: str
    source: str
    priority: int
    kind: str
    args: dict

    idempotency_key: str
    created_game_tick: int
    expires_game_tick: int | None = None
    target_pawn_ids: list[int] = []
    cooldown_game_ticks: int = 0
```

Mutation flow:

```text
intent
→ authorization
→ strict DTO validation
→ priority ownership
→ current preconditions
→ idempotency
→ one API write
→ response classification
→ acceptance verification
→ SUCCESS or ACCEPTED_PENDING
→ completion monitor
→ durable result
```

Concurrency:

- reads <= 4
- writes = 1

---

# 26. Two-phase verification

Action classes:

- IMMEDIATE
- DESIGNATION
- JOB
- LONG_RUNNING
- LIFECYCLE

Results:

- SUCCESS
- ACCEPTED_PENDING
- ALREADY_SATISFIED
- PARTIAL_ACCEPTANCE
- DEFERRED
- REJECTED
- FAILED_VERIFIED
- TIMED_OUT
- UNKNOWN_RESULT
- CAPABILITY_MISSING
- CIRCUIT_OPEN
- INVALIDATED_BY_ROLLBACK

Examples:

Equip:
- accepted when Equip job is accepted
- completed when equipment state changes

Goto:
- accepted when movement job appears
- completed when target radius reached

Blueprint:
- accepted when blueprint exists
- completed when building exists

Tend:
- accepted when tend action starts
- completed when treatment state advances

Do not open circuit breakers for legitimate pending work.

---

# 27. SQLite ledger and rollback

Tables:

- runs
- timelines
- actions
- pending_actions
- planner_decisions
- capability_probes
- save_checkpoints
- failures

Gameplay rows include where relevant:

- run_id
- timeline_id
- game_tick
- map_id
- world_seed
- starting_tile

Loading an older save creates a new timeline.

Invalidate future:

- cooldowns
- pending actions
- temporary ownership
- breaker state
- recent planner decisions
- volatile IDs
- failure suppression

Historical data remains for debugging.

---

# 28. Gate 4 — map analyst and Day 0

Generate named candidates:

- `starter_shelter_A`
- `starter_shelter_B`
- `stockpile_A`
- `farm_A`
- `farm_B`
- `kitchen_A`
- `defense_rally_A`
- `defense_rally_B`

Each candidate includes:

- rectangle/cells
- validity
- score
- reasons

Environment classification from observed map data:

- TEMPERATE
- HOT
- ARID
- COLD
- EXTREME_COLD
- LOW_FERTILITY
- NO_PRACTICAL_FARMING
- WOOD_SCARCE

Do not use biome label alone.

Day 0 is an idempotent state machine.

Guarantees:

1. starting supplies accessible
2. starting weapons assigned
3. practical storage exists
4. construction resources identified
5. immediate food strategy exists
6. growing zone created only if viable
7. sleeping capacity >= living colonists
8. enclosed shelter capacity >= living colonists
9. safe work policy configured
10. meal production path created
11. survival-relevant research selected when lower priorities are stable

Re-running Day 0 should produce mostly `ALREADY_SATISFIED`.

---

# 29. Tree and hunting safety

Do not assume a chop-tree rectangle command.

Probe harvest-on-tree behavior first.

If working, target selected trees.

Never blindly harvest large map rectangles.

Hunting:

- inspect candidate animal
- filter dangerous species/conditions
- designate only specific acceptable animals
- avoid broad unsafe hunt rectangles

---

# 30. Gate 5 — deterministic autopilot

Must function with:

```env
AI_MODE=none
```

Food thresholds:

```text
<0.5 days = CRITICAL
<1.5 days = LOW
<3 days = BUILD_BUFFER
>=3 days = STABLE
```

Critical responses may:

- raise cooking
- raise hauling
- ensure meal bill
- harvest mature crops
- safe wild harvest
- safe hunting
- stop nonessential construction
- expand viable farming

Medical:

- bleeding first
- downed stabilization
- tending
- bed rest
- routine disease

Rescue prefers normal RimWorld behavior:

```text
threat clear
→ undraft caregivers
→ ensure treatment bed
→ prioritize doctor/patient/bed-rest
→ allow normal rescue
→ monitor
```

Fire and temperature are deterministic reflexes.

Mood is usually strategic, not an emergency.

---

# 31. Watchdog

Detect:

- RIMAPI unreachable
- RimWorld process exit
- frozen game tick
- unexpected pause
- blocking dialog
- SSE disconnect
- AI unavailable
- repeated mutation failures
- save failure
- zero population

Do not restart the game because of one failed request.

Use thresholds and bounded retries.

---

# 32. Gate 6 — combat

State machine:

```text
NO_THREAT
→ THREAT_DETECTED
→ PREPARE
→ DRAFT
→ RALLY
→ ENGAGE
→ THREAT_CLEAR
→ RECOVERY
→ NO_THREAT
```

Avoid drafting:

- incapable of violence
- downed
- critically ill, unless extinction risk demands it

Defensive positions prefer:

- cover
- practical weapon range
- retreat path
- low exposure
- distance from fire/explosion risks

Prefer normal drafted combat.

Use direct Goto/Attack jobs only if live-proven and needed.

Threat-clear requires multiple safe observations or a tick window.

Recovery:

- undraft
- rescue/tend
- firefighting
- restore normal work
- recover equipment
- save when stable

---

# 33. Gate 7A — Needle 3 local planner

Needle 3 is optional.

It must never receive direct RIMAPI tools.

Needle may propose only semantic strategy.

Suggested tools:

- `choose_research_goal`
- `set_expansion_posture`
- `set_labour_emphasis`
- `set_food_buffer_target`
- `prioritize_defenses`
- `prioritize_power`
- `prioritize_temperature_control`
- `prioritize_food_infrastructure`
- `prioritize_base_expansion`
- `delay_expansion`
- `set_risk_posture`

Do not give it:

- draft pawn
- Goto
- equip
- tend
- create blueprint
- create zone
- raw work priority mutations
- save/load
- close windows
- raw RIMAPI

Needle output must normalize into internal proposal models.

---

# 34. Needle confidence and escalation

Needle confidence is advisory.

Do not execute directly because confidence is high.

Flow:

```text
Needle output
→ schema validation
→ policy validation
→ conflict validation
→ confidence check
→ accept proposal OR escalate
```

Escalate when:

- confidence below configured threshold
- empty tool selection
- invalid args
- conflicting actions
- strategic state is complex
- uncertainty flag indicates escalation
- proposal violates deterministic safety floors

Do not hardcode the threshold before evaluation.

---

# 35. Needle planner evaluation

Before live use, build a dataset of strategic snapshots.

Include states such as:

- critical food
- stable food + idle research
- winter approaching
- low power
- injured workforce
- construction overload
- research overload
- weak defense
- wood scarcity
- farming impossible
- thermal emergency recovering
- post-raid recovery

Measure:

- tool-selection correctness
- schema validity
- argument validity
- empty-call rate
- confidence calibration
- latency
- escalation rate

Persist:

```text
artifacts/planner_eval/needle_eval.jsonl
artifacts/planner_eval/needle_summary.md
```

Needle enters live gameplay only after offline evaluation passes.

---

# 36. Gate 7B — cloud strategist

Cloud planner handles multi-factor decisions.

Provider protocol:

```python
class BrainProvider(Protocol):
    async def decide(
        self,
        observation: PlannerObservation,
        tools: list[ToolDefinition],
    ) -> PlannerDecision:
        ...
```

Support:

- OpenAI Responses
- OpenAI Chat Completions where appropriate
- OpenAI-compatible providers
- OpenRouter-style providers

`LLM_API_MODE`:

- auto
- responses
- chat_completions

No provider-specific object escapes provider code.

Cloud model default is configurable.

Never hardcode the model outside config.

---

# 37. Gate 7C — LangGraph hybrid planner

Graph responsibilities only:

```text
snapshot
→ do we need model planning?
→ Needle
→ validate
→ cloud escalation if needed
→ validate
→ return semantic intent proposals
```

Graph must never:

- call RIMAPI mutation
- manage saves
- own combat
- own medical reflexes
- restart RimWorld
- bypass ActionExecutor

LangGraph state may include:

- snapshot ID
- observation tick
- Needle proposal
- Needle confidence
- escalation reason
- cloud proposal
- validation results
- final semantic intents

Do not use LangGraph as the authoritative game-state store.

---

# 38. Planner wake policy

Do not call models on every short timer.

Planner wakes when:

- enough strategic game time passed
- current strategic objective completed
- current strategic objective failed
- important non-emergency strategic state changed

Starting target:

- approximately 2–4 strategic planning passes per in-game day
- additional calls on meaningful strategic events

Enforce wall-clock minimums.

Emergency reflexes never wait for a model.

---

# 39. Planner freshness

Every planner request includes:

- `planner_request_id`
- `observation_game_tick`

When the response returns, compare current state.

Discard stale decisions if material changes occurred:

- raid
- fire
- colonist down
- population change
- starvation
- major production collapse
- significant temperature emergency

Tool preconditions are rechecked regardless.

---

# 40. Planner observation

Provide compact structured data:

- priorities
- day/tick
- environment
- population
- food days
- health
- mood risks
- resources
- shelter
- production
- power
- research
- defenses
- threats
- named spatial candidates
- unresolved tasks
- recent strategic decisions
- suppressed failures
- semantic tools

Do not dump the full map.

Do not expose arbitrary coordinates.

---

# 41. LLM / Needle failure handling

Needle unavailable:

- use deterministic autopilot
- optionally use cloud directly in hybrid mode

Cloud unavailable:

- use Needle if valid
- otherwise deterministic autopilot

Both unavailable:

- deterministic autopilot continues indefinitely

Invalid model output:

- one repair/normalization attempt where appropriate
- otherwise discard
- never stop the colony

---

# 42. Strategic memory

Persist only operational memory.

Strategic:

- current objectives
- constraints
- planned infrastructure

Recent decisions:

- proposal
- short rationale
- result

Failure suppression:

- unsupported capability
- invalid candidate
- repeated failed strategic idea

Do not store hidden/private chain-of-thought.

---

# 43. Gate 8 — fixed regressions

Maintain deterministic scenarios for:

- ordinary temperate colony
- arid/resource-poor
- cold start
- wood scarcity
- farming unavailable
- starvation recovery
- medical emergency
- raid
- fire
- heat
- cold
- RIMAPI restart
- RimWorld restart
- rollback
- Needle outage
- cloud outage
- full AI outage

Run unattended.

---

# 44. Gameplay outcomes

`HEALTHY_COLONY_PASS`

Requirements:

- day >= 15
- living colonists >= 3
- food_days >= 1
- controller operational
- verified save exists
- no manual intervention
- no forbidden actions

`SURVIVAL_PASS`

Requirements:

- day >= 15
- living colonists >= 1
- controller operational
- verified save exists
- no manual intervention
- no forbidden actions

`COLONY_WIPE`

- living colonists == 0

A two-survivor Day-15 colony is a survival success, not an engineering failure.

---

# 45. Engineering failure categories

Every terminal failure must be classified:

- CONTROLLER_CRASH
- RIMAPI_FAILURE
- RIMWORLD_CRASH
- MOD_CONFIGURATION_FAILURE
- LIFECYCLE_BLOCK
- UNHANDLED_DIALOG
- SAVE_FAILURE
- SAVE_RECOVERY_FAILURE
- COMBAT_FAILURE
- STARVATION
- TEMPERATURE
- MEDICAL
- MENTAL_BREAK_CASCADE
- RESOURCE_DEADLOCK
- BAD_SPATIAL_PLAN
- BAD_WORK_POLICY
- NEEDLE_BAD_STRATEGY
- NEEDLE_UNAVAILABLE
- CLOUD_BAD_STRATEGY
- CLOUD_UNAVAILABLE
- PLANNER_ROUTING_FAILURE
- COLONY_WIPE
- OTHER_CLASSIFIED

No terminal failure may remain unclassified without diagnostic state.

---

# 46. Gate 9A — random-tile smoke

Exercise:

- temperate
- tropical
- arid
- desert
- boreal
- tundra
- extreme hot/resource-poor
- extreme cold/resource-poor

No production code may contain seed/tile-specific logic.

If world generation requires:

```text
generate world
→ inspect tiles
→ select settleable tile
→ restart/start same seed on selected tile
```

implement that flow.

If RIMAPI cannot automate it reliably, a minimal startup-only companion helper is allowed.

---

# 47. Gate 9B — generalization benchmark

Use a pre-registered cumulative benchmark:

`N = 12` for Gate 9B (at most 15 in-game days each). The optional 30+ statistical comparison is Gate 9C, and it starts only after 9B PASS.

Before starting, lock:

- code commit
- configuration
- AI mode
- Needle version
- Needle weights
- cloud model
- storyteller
- difficulty
- tile selection rules
- success criteria

Every attempted run counts.

No rerolls.

Report:

- HEALTHY_COLONY_PASS rate
- SURVIVAL_PASS rate
- COLONY_WIPE rate
- engineering failure rate
- median population
- median food days
- research progression
- API failure count
- restarts
- save recoveries
- Needle calls
- Needle latency
- Needle escalation rate
- cloud calls
- cloud token usage
- approximate cloud cost

---

# 48. Baselines

For representative cases compare:

1. deterministic controller only
2. deterministic + Needle
3. deterministic + cloud
4. deterministic + Needle + cloud hybrid

Optional idle/no-controller baseline for scenario experiments.

Needle remains in the runtime only if it demonstrates:

- low latency
- high schema/tool correctness
- reduced cloud usage
- no survival regression

LangGraph remains only if it improves clarity/reliability without introducing orchestration failures.

---

# 49. Companion-mod policy

Fallback order:

1. live RIMAPI capability
2. another legal existing route
3. deterministic normal-player workaround
4. tiny companion mod
5. RIMAPI fork only if necessary

Acceptable companion scope:

- unattended startup blocker
- essential missing growing action
- random-tile startup helper
- other essential normal-player action absent from API

Never add cheats.

---

# 50. API drift

At startup compare:

- current RimWorld version
- current RIMAPI version
- endpoint fingerprint
- saved tested capability fingerprint

If changed:

- rerun safe read-only discovery
- invalidate incompatible assumptions
- warn clearly

Do not automatically run destructive write probes.

Explicit mutation probe command:

```bash
python -m rimplayer probe --live-write
```

---

# 51. CLI

Final CLI:

```bash
python -m rimplayer doctor

python -m rimplayer probe
python -m rimplayer probe --live-write

python -m rimplayer observe

python -m rimplayer smoke lifecycle
python -m rimplayer smoke day0
python -m rimplayer smoke combat

python -m rimplayer planner-eval needle
python -m rimplayer planner-eval cloud
python -m rimplayer planner-eval compare

python -m rimplayer run --no-ai
python -m rimplayer run --local-ai
python -m rimplayer run --cloud-ai
python -m rimplayer run --hybrid-ai
python -m rimplayer run --max-days 15

python -m rimplayer benchmark --runs 12 --random-tiles
python -m rimplayer benchmark --runs 30 --random-tiles

python -m rimplayer report <run-id>
```

Engineering failures return non-zero exit codes.

---

# 52. Terminal dashboard

Display:

- game day/time
- speed
- population
- food days
- outside temperature
- hostiles
- medical emergencies
- highest-priority intent
- current strategy
- planner route: none / Needle / cloud
- Needle confidence if applicable
- AI health
- last verified save
- last action
- watchdog state

No web UI in V1.

---

# 53. Required tests

Unit/integration coverage must include:

Transport:
- strict DTO rejection
- unknown-field rejection
- integer ID validation
- response envelope parsing
- partial acceptance
- HTTP 500 with normal API refusal
- GET retry
- mutation timeout reconciliation

Authorization:
- forbidden route rejection
- forbidden field rejection
- draft DTO cannot serialize kill/resurrect

Verification:
- cache-safe verification
- immediate actions
- pending actions
- deadlines
- completion
- timeout

Executor:
- priority arbitration
- pawn ownership
- action expiry
- idempotency
- circuit breaker
- cooldowns

Lifecycle:
- save rotation
- verified save
- restart limits
- window classification
- isolated data folder

Rollback:
- timeline invalidation
- future pending-action invalidation
- candidate identity recovery

Planner:
- Needle schema validity
- Needle low-confidence escalation
- Needle invalid output
- Needle unavailable
- cloud valid output
- cloud timeout
- cloud 429
- cloud 500
- stale planner response rejection
- LangGraph routing
- no-planning path
- full AI outage

Autopilot:
- food emergency
- fire
- medical
- temperature
- LLM/Needle disabled
- survival functions continue

---

# 54. Gate PASS conditions

## Gate 0A

- live endpoint dump
- versions
- mod list
- cache report
- read-only capability report
- no gameplay mutation
- all tests green

## Gate 0.5

- isolated data directory
- disposable colony
- no user-save access
- bounded startup

## Gate 0B

Live results for:

- draft
- work priorities
- work-priority effectiveness
- growing
- blueprint
- stockpile
- equipment strategy
- Goto
- medical
- bills
- pause safety
- save/load
- SSE
- tree harvest

## Gate 1

Three consecutive:

```text
cold launch
→ colony
→ verified save
→ restart
→ load
→ continue
```

No manual clicking.

## Gate 2

One observer-only in-game day:

- no parser crash
- no API flood
- no unbounded memory
- no SSE dependency

## Gate 3

Equivalent intent replay causes:

- no duplicate zones
- no duplicate bills
- no duplicate blueprints
- no blind write retry
- no cached false failure
- no stale rollback action

## Gate 4

At least:

- temperate
- arid
- cold
- resource-constrained

One-day starts with:

- population > 0
- shelter plan
- sleep plan
- food plan
- weapons handled where possible
- no duplicate-order runaway

## Gate 5

With AI disabled:

- temperate: 3 days
- arid: 3 days
- cold: 3 days

No controller crash or manual intervention.

## Gate 6

Demonstrate:

- weapon assignment
- draft
- movement
- stable combat ownership
- threat clear
- undraft
- medical recovery

## Gate 7A

Offline Needle evaluation passes agreed thresholds for:

- schema validity
- legal tool selection
- latency
- escalation behavior

Then one live low-risk strategic decision.

## Gate 7B

One valid cloud decision and verified execution.

Cloud outage must not stop gameplay.

## Gate 7C

Hybrid route demonstrates:

- no-plan path
- Needle-only path
- Needle-to-cloud escalation
- validation rejection
- deterministic fallback

## Gate 8

Fixed regressions complete with expected classifications.

## Gate 9A

Random map smoke tests show no hardcoded assumptions.

## Gate 9B

Twelve pre-registered unattended runs completed and fully reported (at most 15 in-game days each). The optional 30+ statistical set is Gate 9C.

---

# 55. V1 Definition of Done

V1 is complete only when:

- Gate 0A PASS
- Gate 0.5 PASS
- Gate 0B PASS
- Gate 1 PASS
- Gate 2 PASS
- Gate 3 PASS
- Gate 4 PASS
- Gate 5 PASS
- Gate 6 PASS
- Gate 7A PASS
- Gate 7B PASS
- Gate 7C PASS
- Gate 8 PASS
- Gate 9A PASS
- Gate 9B completed

Additionally:

- no god-mode gameplay action
- no arbitrary model-to-RIMAPI access
- no infinite retry
- no infinite pause
- no mutation outside bot-owned data
- no duplicate write caused by uncertain retry
- no cached-read false verification
- no stale future controller state after rollback
- no unclassified terminal failure
- deterministic survival continues with all AI unavailable
- game can restart and recover from a verified rotating save

---

# 56. Cursor exact implementation order

Cursor must start in this order:

```text
1. Create repository skeleton.

2. Save this file as PLAN.md.

3. Create IMPLEMENTATION_STATUS.md.

4. Create .cursor/rules/rimplayer.mdc with:
   - single writer rule
   - no guessing API rule
   - deny-by-default mutation rule
   - no user save/config rule
   - no god-mode rule
   - gate sequencing rule
   - AI cannot mutate RIMAPI directly

5. Create pyproject.toml.

6. Configure ruff, mypy, pytest.

7. Implement config and logging.

8. Implement RIMAPI envelope models.

9. Implement transport.request().

10. Implement authorization framework.

11. Implement doctor.

12. Implement Gate 0A.

13. Run against the live RimWorld 1.5.4063 installation.

14. Persist actual endpoint/version/cache/mod information.

15. Implement isolated Windows launcher.

16. Verify -savedatafolder behavior.

17. Create disposable test colony.

18. Implement Gate 0B.

19. Produce capabilities.json.

20. Select live fallbacks:
    - equipment
    - growing
    - pause
    - tree harvest
    - work priority
    - startup

21. Implement full lifecycle.

22. Implement observer.

23. Implement executor / arbiter / verification / ledger.

24. Implement map analyst and Day 0.

25. Implement deterministic survival autopilot.

26. Implement combat.

27. Add Needle 3 integration only after deterministic survival works.

28. Build Needle offline evaluation set and benchmark.

29. Add cloud strategist.

30. Add LangGraph routing between no-plan / Needle / cloud.

31. Build fixed regression scenarios.

32. Build random-tile smoke tests.

33. Run cumulative N>=30 generalization benchmark.
```

Do not start with prompt engineering.

Do not start with LangGraph.

Do not start with Needle.

Do not start with the cloud model.

First prove the deterministic RimWorld controller.

The project-wide engineering principle is:

> Probe reality → authorize narrowly → observe current state → issue one legal intent → verify acceptance with cache-safe state → monitor completion asynchronously → persist the result → recover from actual game state → use Needle or cloud only for strategic choices that deterministic code does not already know how to make.
