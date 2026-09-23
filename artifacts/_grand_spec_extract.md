# RimWorld AFK Player

## Grand Strategy Layer

## Goal

Add a new intelligence layer above the existing Strategic Commander.

Final hierarchy:

```text
USER PERSONALITY / CONFIGURATION
               ↓
       GRAND STRATEGIST
       GPT-5.6 SOL PRO
            120 days
               ↓
        GRAND DOCTRINE
               ↓
      STRATEGIC COMMANDER
       20-day planning
               ↓
          NEEDLE 3 16L
      operational planning
               ↓
    DETERMINISTIC REFLEXES
               ↓
        ACTION EXECUTOR
               ↓
            RIMWORLD
```

The Grand Strategist performs deep, infrequent, colony-wide strategic analysis.

It does NOT emit ActionIntents.

It does NOT access RIMAPI.

It does NOT micromanage pawns.

It does NOT replace the 20-day Commander.

---

# 1. Grand Strategist model

Use OpenRouter:

```text
model = openai/gpt-5.6-sol-pro
```

Keep configurable:

```text
GRAND_STRATEGY_MODEL
```

Default:

```text
openai/gpt-5.6-sol-pro
```

Use structured output / JSON schema.

Do not use free-form output parsing when schema-constrained output is available.

---

# 2. Cadence

Default:

```text
GRAND_STRATEGY_DAYS = 120
```

Convert to:

```text
7,200,000 RimWorld ticks
```

because:

```text
120 * 60,000 = 7,200,000
```

Run at:

```text
Day 0
Day 120
Day 240
Day 360
...
```

Use tick arithmetic.

Do not depend on displayed calendar dates.

---

# 3. Relationship with 20-day Commander

Default Commander epoch:

```text
20 days
```

Therefore:

```text
1 Grand Strategy cycle
=
6 Commander epochs
```

Ideal sequence:

```text
DAY 0

PAUSE

Grand Strategist
      ↓
Grand Doctrine 0–120
      ↓
Commander
      ↓
Commander Epoch 0–20
      ↓
Needle brief

RESUME
```

Then:

```text
Day 20  Commander
Day 40  Commander
Day 60  Commander
Day 80  Commander
Day 100 Commander
```

At:

```text
DAY 120
```

do NOT perform two independent pause cycles.

Do:

```text
PAUSE ONCE
     ↓
Grand Strategy Review
     ↓
new Grand Doctrine
     ↓
Commander Review
     ↓
new 20-day Epoch Plan
     ↓
Needle Brief
     ↓
RESUME ONCE
```

---

# 4. Authority hierarchy

Use:

```text
IMMEDIATE SURVIVAL / REFLEX
        >
USER CONFIGURATION
        >
GRAND STRATEGY HARD DOCTRINE
        >
COMMANDER HARD CONSTRAINT
        >
COMMANDER STRATEGIC OBJECTIVE
        >
NEEDLE OPERATIONAL CHOICE
```

Immediate life-saving behavior may override doctrine.

Every such override should be recorded.

---

# 5. Grand Strategist responsibility

Grand Strategist answers:

> What kind of colony should this become over the next 120 days given everything we currently know?

It should reason about:

```text
population composition
pawn talents
pawn weaknesses
traits
health
relationships
age
incapabilities

map geography
terrain
fertility
resource distribution
defensibility
chokepoints
temperature
water
geothermal
buildable space
existing layout

food capacity
production capacity
construction capacity
medical capability

research
technology
power

weapons
armor
defenses

wealth

prisoners
recruitment potential

trade
factions
quests

Ideology
Royalty
Biotech
Anomaly

recent strategic history

Commander performance

Needle performance

previous failures

colony risks

long-term opportunities
```

---

# 6. GrandStrategyDossier

Create:

```text
src/rimplayer/grand_strategy/dossier.py
```

Define strict:

```python
class GrandStrategyDossier(BaseModel):
    run_id: str
    timeline_id: str

    current_tick: int
    colony_day: float

    user_personality: StrategyProfile

    environment: EnvironmentDossier
    map: StrategicMapDossier

    pawns: list[GrandPawnDossier]

    resources: ResourceDossier
    economy: EconomyDossier
    infrastructure: InfrastructureDossier

    food: FoodDossier
    medicine: MedicalDossier
    power: PowerDossier

    research: ResearchDossier
    defense: DefenseDossier

    diplomacy: DiplomacyDossier

    ideology: IdeologyDossier | None
    royalty: RoyaltyDossier | None
    biotech: BiotechDossier | None
    anomaly: AnomalyDossier | None

    strategic_history: StrategicHistoryDossier

    commander_history: CommanderHistoryDossier
    needle_history: NeedleHistoryDossier

    major_events: list[MajorEvent]

    current_risks: list[StrategicRisk]

    previous_grand_strategy: GrandStrategySummary | None
```

Use:

```text
extra = forbid
```

---

# 7. Character information

Grand Strategist receives significantly more character information than Needle.

For every colonist include:

```text
name / stable ID

age

health summary

injuries
chronic conditions

traits

passions

skills

incapabilities

work capabilities

combat capabilities

equipment

social relationships

ideology role if relevant

Royalty status if relevant

genes/xenotype if relevant

mechanitor status if relevant

important mood tendencies

assigned/current strategic role
```

Do not include meaningless transient internal fields merely because they exist.

The requirement is:

```text
all strategically meaningful character information
```

not serialized engine garbage.

---

# 8. Pawn strategic assessment

Python should derive useful facts before model invocation.

Example:

```text
MARA

Best roles:
doctor
social

Secondary:
research

Risks:
only skilled doctor
low construction
abrasive trait

Strategic importance:
HIGH

Replacement difficulty:
HIGH
```

Grand Strategist still receives underlying relevant attributes.

Do not force the model to rediscover obvious metrics from raw fields alone.

---

# 9. Map dossier

Grand Strategist receives the most complete strategic map representation available.

Include:

```text
map dimensions

biome

temperature profile

growing season

terrain regions

fertility distribution

water

mountains
caves

natural chokepoints

map edges / approach paths

geothermal vents

resource deposits

mineable resources

trees

wildlife summary

existing buildings

rooms

zones

stockpiles

farms

power infrastructure

production infrastructure

defenses

medical area

prison

ritual areas

Anomaly containment

Royalty structures

Biotech infrastructure

unused buildable areas

major pathing constraints

major fire risks

known hostile structures/entities
```

---

# 10. Do not dump every tile as prose

"Complete map information" does NOT mean:

```text
250,000 individual tile descriptions
```

unless required.

Create a deterministic strategic map analyser.

Represent map spatially through:

```text
regions
clusters
bounding boxes
points of interest
resource deposits
fertility zones
defensive lanes
distance matrices
```

Preserve strategically meaningful information while avoiding enormous redundant token use.

If a raw compact map representation already exists, it may be attached as a structured annex.

---

# 11. Spatial summary

Create:

```text
StrategicMapAnalysis
```

including:

```text
best expansion zones

best agricultural zones

best defensive zones

weak approach vectors

fallback defensive position

resource clusters

high-value geothermal locations

potential killbox/defense opportunities

base congestion

travel inefficiencies

future hospital location candidates

future industry location candidates
```

These are observations.

Grand Strategist decides doctrine.

---

# 12. Resource dossier

Include exhaustive strategic resource totals.

Example:

```text
food
medicine
wood
steel
components
advanced components
silver
textiles
stone blocks
chemfuel
weapons
armor
trade goods
special resources
DLC resources
```

Also include trends:

```text
current amount
20-day change
60-day change
120-day change where available

production rate
consumption rate
days of supply
```

---

# 13. Strategic history

Grand Strategist should know what has happened.

Include approximately the previous:

```text
120 days
```

in summarized structured form.

Include:

```text
population trajectory

deaths
recruits

major illnesses

raids

major combat losses

wealth trend

food trend

construction progression

research progression

power progression

major quests

trade outcomes

DLC progression

Commander objectives

objective success rates

repeated blocked objectives

Needle escalations

repeated operational failures

reflex emergencies
```

Do not send raw action logs.

---

# 14. Previous doctrine review

At Day 120+, Grand Strategist evaluates its previous plan.

Every previous Grand objective receives:

```text
SUCCESS
PARTIAL
FAILED
INVALIDATED
ABANDONED
```

Include:

```text
expected outcome
actual outcome
evidence
```

Compute deterministic metrics before model call whenever possible.

---

# 15. Grand strategy output

Create strict:

```python
class GrandStrategyPlan(BaseModel):
    grand_strategy_id: str

    start_tick: int
    target_end_tick: int

    personality: str

    strategic_thesis: str

    colony_identity: ColonyStrategicIdentity

    doctrine_vector: GrandDoctrineVector

    primary_goals: list[GrandObjective]

    hard_constraints: list[GrandConstraint]

    strategic_preferences: list[str]

    population_doctrine: PopulationDoctrine
    pawn_development_doctrine: PawnDevelopmentDoctrine

    economy_doctrine: EconomyDoctrine
    resource_doctrine: ResourceDoctrine

    infrastructure_doctrine: InfrastructureDoctrine
    base_layout_doctrine: BaseLayoutDoctrine

    research_doctrine: ResearchDoctrine

    defense_doctrine: DefenseDoctrine

    recruitment_doctrine: RecruitmentDoctrine
    diplomacy_doctrine: DiplomacyDoctrine
    trade_doctrine: TradeDoctrine

    ideology_doctrine: Doctrine | None
    royalty_doctrine: Doctrine | None
    biotech_doctrine: Doctrine | None
    anomaly_doctrine: Doctrine | None

    wealth_doctrine: WealthDoctrine

    strategic_risks: list[GrandStrategicRisk]

    assumptions: list[StrategicAssumption]

    invalidation_conditions: list[GrandInvalidationCondition]

    phase_guidance: list[TwentyDayPhaseGuidance]

    commander_brief: str

    analysis_summary: str
```

No ActionIntents.

No RIMAPI routes.

No exact coordinates as actions.

---

# 16. 120-day goals

Use approximately:

```text
4–10 Grand objectives
```

Examples:

```text
population 5 → 9 sustainably

establish food system capable of 15-day reserve

complete transition to advanced power

establish redundant medical coverage

develop defensible southern approach

reach fabrication technology

establish mechanitor capability

pursue Royalty progression

contain Anomaly activity conservatively
```

These are long-term outcomes.

---

# 17. Six-phase guidance

Because normal Commander epochs are 20 days:

```text
120 / 20 = 6
```

Grand Strategist may produce guidance for:

```text
Phase 1: Days 0–20
Phase 2: Days 20–40
Phase 3: Days 40–60
Phase 4: Days 60–80
Phase 5: Days 80–100
Phase 6: Days 100–120
```

These are directional.

They are NOT binding detailed plans.

Example:

```text
Phase 1
stabilize food and medicine

Phase 2
expand productive capacity

Phase 3
accelerate research

Phase 4
upgrade defenses

Phase 5
grow population

Phase 6
consolidate and prepare next cycle
```

Commander remains responsible for each actual epoch.

---

# 18. Commander integration

Every Commander review receives:

```text
active GrandStrategyPlan
```

But not necessarily the full original Grand dossier.

Commander receives:

```text
strategic thesis

Grand objectives

hard constraints

relevant doctrine sections

current 20-day phase guidance

Grand risk register

Grand invalidation conditions
```

This should remain reasonably compact.

---

# 19. Commander may adapt tactics

Commander can change:

```text
20-day priorities
objective ordering
resource allocation
research sequencing
recruitment timing
construction focus
```

within Grand doctrine.

Commander cannot silently violate:

```text
Grand hard constraints
```

---

# 20. Commander disagreement

If Commander determines Grand doctrine is no longer feasible:

```text
GrandDoctrineStatus =
AT_RISK
or
INVALIDATED
```

Persist:

```text
GrandStrategyReviewRequest
```

Do not let Commander silently rewrite Grand strategy.

---

# 21. Early Grand reviews

Default scheduled cadence remains:

```text
120 days
```

Allow early Grand review only for major doctrine invalidation.

Examples:

```text
colony nearly destroyed

map relocation

major population regime shift

fundamental DLC transformation

Grand hard assumptions become false

user changes strategic personality
```

Add dashboard toggle:

```text
Allow Emergency Grand Strategy Reviews
```

Recommended default:

```text
ON
```

But use a very high threshold.

Ordinary raids/recruits/research do NOT summon Grand Strategist.

Commander handles those.

---

# 22. Personality change

User personality remains above every AI layer.

If:

```text
Aggressive
→ Survivalist
```

then:

```text
PAUSE

Grand Strategy review
       ↓
new Grand Doctrine

Commander review
       ↓
new 20-day plan

Needle brief

RESUME
```

Do not retain a Grand doctrine generated for the old personality.

---

# 23. Grand review sequence

At boundary:

```text
Grand boundary reached
        ↓
enter GrandReviewMode
        ↓
pause through ActionExecutor
        ↓
verify pause
        ↓
fresh detailed state collection
        ↓
GrandStrategyDossier
        ↓
retrieve relevant knowledge
        ↓
GPT-5.6 Sol Pro
        ↓
structured-output validation
        ↓
Grand doctrine validation
        ↓
persist GrandStrategyPlan
        ↓
run Commander immediately
        ↓
persist Commander epoch
        ↓
brief Needle
        ↓
resume
```

---

# 24. One pause owner

Extend:

```python
PauseOwner
```

with:

```text
GRAND_STRATEGY_REVIEW
```

At a 120-day boundary:

```text
GRAND_STRATEGY_REVIEW
```

owns the pause.

Commander review occurs inside that pause.

Do NOT transition:

```text
resume
→ pause again
```

between Grand and Commander.

---

# 25. GameLoop ordering

High-level:

```text
observe

P0 lifecycle

immediate survival

Grand Strategy boundary?
    YES
      → Grand + Commander combined review

Commander boundary?
    YES
      → Commander review

blocking dialog?

reflexes

Needle operational planning

actions
```

Respect existing safety ordering if implementation already requires blocker/lifecycle checks earlier.

---

# 26. Grand strategy tick manager

Create:

```text
src/rimplayer/grand_strategy/manager.py
```

Use:

```python
GRAND_STRATEGY_TICKS = 120 * 60_000
```

State:

```text
UNINITIALIZED
INITIAL_REVIEW_REQUIRED
ACTIVE
BOUNDARY_DUE
REVIEWING
DEGRADED
```

---

# 27. Grand strategy persistence

Add tables:

```text
grand_strategy_cycles
grand_strategy_objectives
grand_strategy_reviews
grand_strategy_requests
```

Link:

```text
strategic_epochs.grand_strategy_id
```

Every 20-day Commander epoch must know which Grand doctrine governed it.

---

# 28. grand_strategy_cycles

Persist:

```text
grand_strategy_id

run_id
timeline_id

start_tick
end_tick
planned_end_tick

personality

model
provider

dossier_hash

strategic_thesis

doctrine_json

risk_register_json

phase_guidance_json

analysis_summary

status

created_at
closed_at
```

---

# 29. Grand strategy history

Never delete old doctrine.

Dashboard should eventually support:

```text
Grand Cycle 1
Days 0–120

Grand Cycle 2
Days 120–240
```

and comparisons.

---

# 30. Model context budget

GPT-5.6 Sol Pro supports ~1.05M context.

Do NOT intentionally fill the entire context.

Set an internal target:

```text
GRAND_INPUT_TARGET <= 500,000 tokens
```

Hard safety ceiling:

```text
<= 750,000 tokens
```

Leave ample room for:

```text
instructions
schema
reasoning
output
```

Normal Grand dossiers should preferably be dramatically smaller.

---

# 31. Dossier priority

If dossier becomes too large, retain in this order:

```text
1. user personality
2. all colonist strategic attributes
3. Grand history
4. resources/economy
5. map strategic representation
6. infrastructure
7. defense
8. research
9. DLC state
10. diplomacy
11. detailed history
```

Never silently truncate JSON.

Use deterministic section compaction.

---

# 32. Grand knowledge retrieval

Grand Strategist may use broader strategy cards than Commander.

Categories:

```text
long-term colony growth

base planning

wealth management

research arcs

population composition

defense evolution

economy

trade/diplomacy

Royalty

Ideology

Biotech

Anomaly
```

Grand Strategist can receive:

```text
10–30 highly relevant cards
```

if context permits.

---

# 33. Do not give tools

Grand Strategist should initially have:

```text
NO GAMEPLAY TOOLS
```

It produces structured doctrine only.

This simplifies safety significantly.

No:

```text
build
draft
research mutation
work priority
recruit
HTTP
RIMAPI
```

---

# 34. Structured output

Use OpenRouter's supported:

```text
response_format = JSON schema
```

for `GrandStrategyPlan`.

Reject:

```text
unknown fields
invalid doctrine
invalid objective categories
bad ranges
RIMAPI references
```

Retry once with validation error summary if necessary.

Then fallback.

---

# 35. Model parameters

Initial:

```text
model:
openai/gpt-5.6-sol-pro
```

Do not manually downgrade its reasoning mode.

Use the Pro model as intended.

Use bounded output.

Suggested maximum output:

```text
12,000–20,000 tokens
```

but normal structured output should be much shorter.

Do not encourage essays.

---

# 36. Grand Strategy fallback

If OpenRouter/model fails at Day 120:

```text
retain previous Grand doctrine
```

unless it is known invalid.

Status:

```text
GRAND_STRATEGY_DEGRADED
```

Then Commander may continue conservatively.

For Day 0 with no previous doctrine:

construct deterministic:

```text
BASELINE_GRAND_DOCTRINE
```

from:

```text
user personality
survival requirements
current colony state
```

Then allow Commander to continue.

Never leave RimWorld paused indefinitely.

---

# 37. Staleness

Because the game is paused during the Grand call, state drift should be minimal.

Still verify before installing:

```text
timeline_id
map_id
population identity set
current tick
personality version
```

If material mismatch:

```text
discard
rebuild dossier
retry bounded
```

---

# 38. Grand strategy evaluation

At every 120-day boundary calculate:

```text
Grand objectives succeeded
partial
failed

population change

wealth change

food-resilience change

technology progression

defensive progression

pawn-role redundancy

major strategic failures
```

This becomes the previous-cycle scorecard.

---

# 39. Grand strategy rationale

Persist:

```text
analysis_summary
```

containing:

```text
evidence considered
major strategic conclusions
key tradeoffs
important assumptions
selected doctrine
high-level alternatives rejected
major risks
```

Do NOT request or persist hidden chain-of-thought.

---

# 40. Dashboard hierarchy

Eventually display prominently:

```text
GRAND STRATEGY
━━━━━━━━━━━━━━━━━━━━━
Cycle 2 · Days 120–240

Doctrine:
Technology-led resilient expansion

Long-term goals:
• population 8–10
• fabrication
• redundant medicine
• northern defense line
• mechanitor progression

Next review:
Day 240

        ↓

COMMANDER
━━━━━━━━━━━━━━━━━━━━━
Epoch 8 · Days 140–160

Current focus:
Power redundancy + fabrication

        ↓

NEEDLE 3 · 16L
━━━━━━━━━━━━━━━━━━━━━
Current operational focus:
Component production

        ↓

REFLEX
━━━━━━━━━━━━━━━━━━━━━
NORMAL
```

---

# 41. Grand dashboard page

Add later:

```text
/grand-strategy
```

Show:

```text
strategic thesis

120-day timeline

Grand objectives

six 20-day phase guides

doctrines

colony composition analysis

map analysis

long-term risks

previous Grand-cycle scorecard

Grand model status

last inference latency

input tokens

output tokens

cost
```

---

# 42. Model observability

Persist every Grand call:

```text
model
provider
input_tokens
cached_tokens
output_tokens

TTFT
total latency

cost

schema validation

retry count
```

Given the infrequent cadence, cost and latency are informational, not operational bottlenecks.

---

# 43. Prompt caching

The Grand system instructions and schema will be very stable.

Preserve OpenRouter/provider caching where supported.

Track:

```text
cached_tokens
```

Do not alter stable prompt prefixes unnecessarily.

Large stable policy/knowledge prefixes may benefit substantially.

---

# 44. Testing without waiting 120 days

Grand Strategy cadence must be configurable for tests.

Production:

```text
120 days
```

Integration smoke:

```text
2 days
```

or:

```text
3 days
```

Example:

```powershell
python -m rimplayer run `
  --grand-strategy-days 2 `
  --strategic-epoch-days 1
```

Test sequence:

```text
Day 0:
Grand + Commander

Day 1:
Commander

Day 2:
Grand + Commander
```

This proves nested scheduling.

---

# 45. Required unit tests

Test:

```text
120-day tick calculation

Day-0 Grand review occurs before Commander

Commander cannot start without active Grand doctrine

Grand hard constraints propagate

Needle never receives full Grand dossier

120-day boundary triggers one pause

Grand boundary + Commander boundary merge

Grand failure falls back

timeline rollback invalidates future Grand doctrine

personality change invalidates Grand doctrine

Grand review never emits ActionIntent
```

---

# 46. Combined-review test

At tick:

```text
7,200,000
```

both:

```text
Grand boundary
Commander boundary
```

are due.

Expected:

```text
one pause

one Grand call

one Commander call

one Needle brief

one resume
```

Not:

```text
pause
Grand
resume
pause
Commander
resume
```

---

# 47. Timeline rollback

If a save rolls back from Day 150 to Day 100:

future:

```text
Grand Cycle 120–240
```

must not silently govern the rolled-back timeline.

Use timeline-aware retrieval.

If appropriate active Grand doctrine exists for the restored timeline, reload it.

Otherwise:

```text
require new Grand review
```

---

# 48. Initial implementation order

Do NOT implement this before the current Needle/OpenRouter latency experiments finish.

After those:

```text
1. Blocking Dialog Manager

2. Grand Strategy domain models

3. Grand dossier builder

4. Grand persistence

5. GPT-5.6 Sol Pro provider path

6. Grand Strategy Manager

7. Commander inheritance of Grand doctrine

8. combined Grand + Commander review

9. compressed 2-day Grand cadence test

10. 1-day Commander / real Needle test

11. normal 120-day configuration
```

If it is cleaner to wire the Grand layer before the live Commander epoch test, that is acceptable because Day-0 ordering is easier to validate from the beginning.

---

# 49. Acceptance test

Compressed:

```text
grand_strategy_days = 2
strategic_epoch_days = 1
```

Run at least 3 days.

PASS requires:

```text
Day 0 Grand Strategist called

Grand dossier contains full pawn strategic information

Grand dossier contains strategic map analysis

Grand dossier contains complete resource summary

Grand doctrine persisted

Commander receives doctrine

Commander generates subordinate plan

Needle receives Commander plan, not raw Grand dossier

Day 1 Commander review works

Day 2 Grand boundary works

Day 2 Grand + Commander share same pause

No direct Grand RIMAPI access

No direct Commander RIMAPI access

Needle remains semantic only

deterministic reflexes remain independent

game resumes automatically

no duplicate review calls
```

---

# 50. Production configuration

Final default:

```text
Grand Strategist:
openai/gpt-5.6-sol-pro

Grand cadence:
120 days

Strategic Commander:
deepseek/deepseek-flash-latest

Strategic cadence:
20 days

Operational AI:
Needle 3 16L

Operational context:
<2K chars

Emergency reflex:
deterministic
```

---

# 51. Product interpretation

The layers answer different questions.

Grand Strategist:

> What should this colony become?

Commander:

> What should we accomplish in the next 20 days?

Needle:

> What should we do operationally now?

Reflex system:

> What must happen immediately to keep the colony alive?

```

That separation is the core architecture.

One extra recommendation: **do not downgrade the DeepSeek Commander just because the Grand Strategist is strong.** The hierarchy works better if GPT-5.6 Sol Pro sets a rich 120-day doctrine and DeepSeek performs cheap, frequent 20-day adaptations. A 120-day model trying to directly manage six epochs would become stale; the intermediate Commander is valuable.

I’d also keep **Claude Opus 5** as an optional later A/B Grand Strategist. OpenRouter currently reports very strong reasoning/agentic metrics for it, including GPQA Diamond around the low-90s depending on effort, and it has 1M context. But for production I’d start with **GPT-5.6 Sol Pro** because it combines the huge context you need with native structured output and substantially lower per-token cost.
```] Implement the grand strategy layer with 120 day value can be changed from UI itself. 
Also testing should start after benchmarking and 16 vs 20 L testing. Do all other changes.
</user_query>