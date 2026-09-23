# Changelog

All notable corpus milestones for `research/rimworld_kb/`.

## [1.0.1-extract-integration] — 2026-09-23

### User-supplied extract integration

- Marked dump-covered `source_index` URLs `ACTIVE`; fixed `SRC-000085` Ideology URL; activated Cotton (`SRC-000037`) via Cotton plant resolve; noted Plants Per Pawn template (`SRC-000149`).
- Added `SRC-000190` Pollution; activated existing Reddit rice/paste `SRC-000183` with user-supplied comments (live fetch 403/500).
- New facts: `MECH-FOOD-0008` plants-per-pawn Strive table; Biotech pollution mechanics `MECH-BIOTECH-0009`–`0011`; biome disease commonality tables; cotton/rice/hydro/sunlamp/paste entity patches (`RawRice` defName where stated).
- New strategy `STRAT-FOOD-0004` (community rice-paste tiles); CONFLICTS rice-vs-corn and nutrient paste sourced; retrieval cards `CARD-0301`–`0303` + indexes.
- Validator PASS required after this pass. Raw dump not stored in corpus.

## [1.0.0-merge] — 2026-09-23

### Merge-QA (Batches 16–18)

- Deduped staged URLs; assigned stable `SRC-######`; wrote `sources/source_index.{json,csv,md}` and `rejected_sources.json`.
- Mapped record `source_ids` from `source_urls` / `cited_urls` / note URLs across corpus.
- Sampled important URLs for `link_status` (ACTIVE|DEAD|REDIRECT|UNKNOWN).
- Built retrieval cards + topic/keyword/entity/strategy indexes + embeddings manifest (no embeddings).
- Finalized CONFLICTS, VERSION_MATRIX/DLC_MATRIX retained, COVERAGE_GAPS, QUALITY/COVERAGE/RESEARCH_SUMMARY/README, reports/*, master_index.json.
- Validator PASS required after merge. Staging retained under `_staging/` for provenance.


## [0.2.0-wave-colony] — 2026-09-23

### Research (Batches 5–7)

- Pawns: selection consensus, skills/passions/XP, traits, work types, incapabilities, recruitment, combat/medical/specialist roles (29 records).
- Mechanics deepening: health (12), mood (colony + restored core expectations), work, combat (10), raid types + restored raid-points/adaption, power (+ core POW), research, wealth, temperature/food gap fills.
- Strategy: combat, defense (killbox `CONTESTED`), power, research (early order `CONTESTED`), wealth_control, health, mood.
- Staging: `_staging/wave-colony/sources.jsonl` (21 real URLs). Empty `source_ids`; URLs in notes/`source_urls`.
- Documented contested killbox / wealth-control / early-research in `CONFLICTS_AND_DISAGREEMENTS.md`.
- Parallel-write collisions with wave-core resolved by append + name-unique restore (no wipe of core-unique rows).

## [0.2.0-wave-core] — 2026-09-23

### Research (Batches 2–4 style)

- Core mechanics: time/ticks/quadrums, needs/saturation/malnutrition, food/nutrition/meals/crops/spoilage, temperature/fire gates, trade/caravan/faction basics, storyteller raid-point hooks; quality + selected research unlock costs.
- Shared deepening files (mood/work/power/research/wealth/raid/temperature/food) coordinated with wave-colony IDs after parallel write collision; core-unique records retained under `MECH-TIME|NEED|FOOD|TEMP|FIRE|STORY|TRADE|CAR|FAC|QUAL|RESEARCH-0007|PROD|*`.
- Entities: 131 records across buildings, workbenches, power, defense stubs, furniture, recreation, food items, resources, weapons/armor/apparel stubs, medicine, drugs, plants, animals, research projects. `def_name` only when verified (e.g. `ElectricStove`, `Battery`, `SolarGenerator`); otherwise `null`.
- Production: cooking/crafting/construction/medicine/power chains + resource bottlenecks (18 records).
- Minimal food/power `COMMON_STRATEGY` rows conditioned on wiki facts.
- Staged URL drafts at `_staging/wave-core/sources.jsonl` (31 sources, no final `SRC-` IDs). Records use empty `source_ids` + `source_urls`.

### Notes

- Prefer rimworldwiki.com; some pages intermittently Cloudflare-blocked—values cross-checked via successful fetches/search of the same URLs.
- No combat tactics deep-dive; no DLC-system deep coverage; no biomes/doctrines.
- Generator: `_staging/wave-core/generate_wave_core.py`.

## [0.2.0-wave-world-dlc] — 2026-09-23

### Research (Batches 8–12)

- Filled all 8 `biomes/*.json` with FACT vs STRATEGY sections (temperature, growing season, soil, food, animals, diseases, materials, power, clothing, failures, adaptations, DLC interactions).
- Filled `storytellers/{cassandra,phoebe,randy,difficulty_scaling}.json` with verified mechanics separated from strategic implications; no invented raid timers.
- Populated `dlc/royalty|ideology|biotech|anomaly/{mechanics,strategies,playbooks,entities}.jsonl`.
- Staged URLs at `_staging/wave-world-dlc/sources.jsonl` (no final `SRC-` IDs).
- Updated `VERSION_MATRIX.md` and `DLC_MATRIX.md` for verified world/DLC facts.

### Notes

- Records use empty `source_ids` pending merge; cite `cited_urls` instead.
- Anomaly content marked progression-stage dependent.
- Some per-biome disease tables / Pollution page fetches hit Cloudflare; gaps recorded honestly.
- Parallel waves (core/colony/doctrine) may append other CHANGELOG sections; do not wipe them.

## [0.1.0-batch1] — 2026-09-23

### Added

- Full directory tree from the project spec (empty JSONL, placeholder JSON/MD where needed).
- JSON schemas: source, mechanic, entity, strategy, playbook, doctrine, failure_mode, retrieval_card.
- Empty source index shells: `sources/source_index.json`, `.csv`, `.md`, `rejected_sources.json`.
- Top-level report stubs and `master_index.json` zero-count skeleton.
- `_staging/` for parallel agent URL-cited drafts.
- `scripts/validate_kb.py` structural validator.

### Research

- None yet (Batch 1 is infrastructure only).

## [0.2.0-wave-doctrine] — 2026-09-23

### Added (Batches 13–15)

- Conditional strategy library under `strategy/` (early/mid/late, food, economy, base, trade, caravans, recruitment).
- Crashlanded + emergency playbooks under `playbooks/` (conditional branches; not rigid build orders).
- Failure mode library covering FOOD_COLLAPSE through ANOMALY_CONTAINMENT_FAILURE, plus warning/prevention bundles.
- Grand doctrines, commander playbooks, reflex rules (intent-only), needle decision cards.
- Relations JSONL: synergies, conflicts, prerequisites, counters, transitions.
- Seeded `CONFLICTS_AND_DISAGREEMENTS.md` contested topics.
- Staging sources: `_staging/wave-doctrine/sources.jsonl` (real URLs; no final SRC- IDs).

### Research notes

- Target version tagged `1.5`; strategies marked STRATEGY/COMMON_STRATEGY/CONTESTED as appropriate.
- Numeric thresholds avoided unless grounded; `threshold_source_supported: false` on qualitative advice.
- `source_ids` left empty for merge-qa; records carry `cited_urls`.

### Counts (this wave)

- Topic strategies (early/mid/late/food/econ/base/trade/caravan/recruit): 21
- Strategy library catalog rows (+ meta): 22
- Playbooks (json files): 21
- Failure-mode records (all failure files): 139 (40 canonical modes + killers/warnings/prevention views)
- Doctrines/commander/reflex/needle records: 48
- Relation records: 25
- Staged source URLs: 22
