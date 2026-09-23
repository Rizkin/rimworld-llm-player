# RimWorld Strategy + Mechanics Knowledge Base

Machine-readable, source-traceable corpus for an autonomous RimWorld AI player
(Grand Strategist → Commander → Needle → Reflexes).

**Status:** Merge-QA complete (2026-09-23). Validator: `scripts/validate_kb.py`.

## Target

| Field | Value |
|-------|-------|
| Game | RimWorld |
| Build | 1.5.4063 rev1072 |
| DLCs | Core, Royalty, Ideology, Biotech, Anomaly |

Other versions and modded mechanics are stored only when explicitly labeled
(`1.4`, `1.6`, or `MODDED_ONLY`).

## What this corpus contains

- **Fact KB** — what the game does (`MECHANIC_FACT`, `GAME_DATA`, `OFFICIAL_STATEMENT`)
- **Strategy KB** — what experienced players commonly choose (conditional, never universal “best”)
- **Sources** — stable `SRC-######` IDs with real URLs
- **Retrieval cards** — short standalone prompts for LLM/RAG use (~100–500 words)

## Directory structure

```
research/rimworld_kb/
  schemas/          JSON Schema contract
  sources/          source_index + rejected_sources
  mechanics/        JSONL mechanic facts
  entities/         JSONL buildings, items, plants, animals, …
  production/       production / cooking / crafting chains
  pawns/            skills, traits, work, roles
  strategy/         conditional strategies by topic and phase
  playbooks/        emergency and medium-horizon JSON playbooks
  biomes/           per-biome notes
  storytellers/     Cassandra / Phoebe / Randy / difficulty
  dlc/              royalty, ideology, biotech, anomaly
  failures/         failure modes and prevention
  doctrines/        grand / commander / needle / reflex layers
  relations/        synergies, conflicts, prerequisites, counters
  retrieval/        cards + indexes + embeddings manifest
  reports/          human-readable summaries
  scripts/          validate_kb.py
  _staging/         research wave artifacts (retained for provenance)
```

## Schema philosophy

- Facts and strategies are **separate record types** (never merged).
- Every meaningful claim should cite `source_ids` after merge when URLs were known.
- Numeric thresholds and formulas are copied **only** when a source states them;
  otherwise use qualitative levels and `threshold_source_supported: false`.
- `def_name` is filled only after verification; otherwise `null`.

## Source quality classes

| Class | Meaning |
|-------|---------|
| A_REFERENCE | Wiki / official / game-data references |
| B_HIGH_QUALITY_GUIDE | Strong curated guides (e.g. Steam) |
| C_EXPERIENCED_COMMUNITY | Forums, Reddit, reputable articles |
| D_ANECDOTAL | Single-player anecdotes |
| E_UNVERIFIED | Unchecked claims (avoid) |

## How citations work

1. Research waves staged real URLs under `_staging/wave-*/sources.jsonl`.
2. Merge assigned `SRC-######`, wrote `sources/source_index.{json,csv,md}`.
3. Records map `source_urls` / `cited_urls` → `source_ids`.
4. Rejected pages: `sources/rejected_sources.json`.

## How to read JSONL

One JSON object per line. Validate with:

```bash
python research/rimworld_kb/scripts/validate_kb.py
```

## Retrieval cards

See `retrieval/retrieval_cards.jsonl` and indexes. Embeddings are **not** generated;
`retrieval/embeddings_manifest.json` lists card text fields and recommended filters.

## Limitations

- Not an exhaustive DefName dump.
- Some wiki fetches hit Cloudflare; link_status may be UNKNOWN/ACTIVE mixed.
- Contested strategies remain contested—do not collapse to a single “best”.
- `_staging/` retained for wave provenance; not required for consumers.

## Extending the KB

1. Add records with real URLs (empty `source_ids` OK until re-merge).
2. Do not invent URLs, DefNames, or numeric thresholds.
3. Update `COVERAGE_REPORT.md` and `CHANGELOG.md`.
4. Run `scripts/validate_kb.py`.
5. Keep all writes under `research/rimworld_kb/`.

## Key paths

- Master index: `master_index.json`
- Coverage: `COVERAGE_REPORT.md` / `COVERAGE_GAPS.md`
- Quality: `QUALITY_REPORT.md`
- Summary: `RESEARCH_SUMMARY.md`
