# Conflicts and Disagreements

Fact disagreements and strategy contests are recorded here after research.
Batch 1: empty. wave-colony (2026-09-23) added sourced contested entries below.

## Contested strategy topics

Known debate areas. Sourced entries below; others remain OPEN until sourced:

- Killboxes — see entry below (wave-colony)
- Rice vs corn — see entry below (extract integration)
- Nutrient paste — see entry below (extract integration)
- Wealth minimization — see entry below (wave-colony)
- Batteries
- Early research priorities — see entry below (wave-colony)
- Turrets
- Animals
- Recruitment thresholds

## Sourced contested entries

### Killboxes
- Status: CONTESTED
- Versions: 1.5 (singularity designs reported broken/patched)
- Positions:
  - **Pro / still useful:** Funnel ordinary raids into a LOS-breaking corridor + fire room (shotgun corridor, Heavy SMG room, trap maze, burn box); wiki Defense tactics still describes killbox use vs sniper parties.
  - **Against / limited:** Prefer open defense or no-trap play; killboxes fail vs sappers, breachers, drop pods, infestations, sieges, and many Anomaly threats; 1.5 pathing changes frustrate old bait designs.
- Supporting URLs (merged; see source_index): https://rimworldwiki.com/wiki/Defense_tactics ; https://www.reddit.com/r/RimWorld/comments/1ca727c/kill_box_help_in_15/ ; https://www.reddit.com/r/RimWorld/comments/1jt3zp8/any_tips_on_how_to_improve_my_killbox_design/ ; https://www.reddit.com/r/RimWorld/comments/1k1tblb/best_killbox_design_for_my_base/ ; https://www.reddit.com/r/RimWorld/comments/1bfz2py/anomaly_rimworld_15_will_killboxes_be_redundant/ ; https://steamcommunity.com/app/294100/discussions/0/2969524117990403279/
- Related records: `STRAT-DEFENSE-0002`
- Notes: Record evidence_type `CONTESTED`. Do not claim a universal best design.

### Wealth control vs wealth investment
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - **Control/minimize:** Limit overproduction, destroy/gift surplus, park wealth off-map to reduce raid points.
  - **Invest:** Accept wealth growth; convert value into combat power (rockets, gear, components).
  - **Wiki analysis:** Impact often exaggerated on Strive-or-below; more material on high threat scales.
- Supporting URLs: https://rimworldwiki.com/wiki/Wealth_management
- Related records: `STRAT-WEALTH-0001`, `MECH-WEALTH-*`
- Notes: Factual raid-point formulas are not contested; strategy choice is.

### Early research order
- Status: CONTESTED
- Versions: 1.5
- Positions: Common candidates include electricity/refrigeration, medicine, and weapons/smithing paths; no single order is universal across biomes/scenarios.
- Supporting URLs: https://rimworldwiki.com/wiki/Research ; https://rimworldwiki.com/wiki/Basics ; https://rimworldwiki.com/wiki/Food
- Related records: `STRAT-RESEARCH-0001`
- Notes: Keep as strategy; research speed formulas remain facts.

## Template

```md
### <topic>
- Status: CONTESTED | SETTLED_FACT | OPEN
- Versions: ...
- Positions: ...
- Supporting source_ids: ...
- Notes: ...
```

### Rice vs corn
- Status: SOURCED_CONDITIONAL (strategy choice; crop nutrition/grow facts are SETTLED)
- Versions: 1.5
- Positions:
  - **Wiki efficiency / tiles (FACT):** Plants Per Pawn Table (Strive / 100% yield) gives rice 12.7 tiles on 100% soil for nutrient paste and 21.2 for simple meals (`MECH-FOOD-0008`). Losing is Fun cooked-simple rule of thumb remains ~25 tiles (`MECH-FOOD-0004`).
  - **Community labor / preference (STRATEGY):** Experienced players often prefer corn when season and space allow because rice is about 3–4× the grower labor; rice still favored when space is tight or calories are needed quickly (`STRAT-FOOD-0004`, Reddit SRC-000183).
  - **Community paste tiles (STRATEGY estimate):** ~12 rice tiles/pawn on 100% soil for paste; safer ~15–20; roughly double if only ~30 growing days—approximation of wiki 12.7, not a version conflict.
- Supporting source_ids: `SRC-000149`, `SRC-000183`, `SRC-000063`
- Related records: `MECH-FOOD-0004`, `MECH-FOOD-0008`, `STRAT-FOOD-0004`
- Notes: Do not invent corn tile counts; thread follow-up was unanswered.

### Nutrient paste
- Status: SOURCED_CONDITIONAL (meal nutrition facts SETTLED; paste *policy* is strategy)
- Versions: 1.5
- Positions:
  - **Wiki FACT:** Paste is ~300% nutrition efficiency (0.3 in → 0.9 out), no food poisoning, −4 mood (`MECH-FOOD-0002` / `MECH-FOOD-0006` / meal entity).
  - **Tile FACT:** 12.7 rice tiles/pawn on 100% soil under Strive table assumptions (`MECH-FOOD-0008`).
  - **STRATEGY:** Standardize paste for labor/poisoning control vs reserve for emergencies; mood cost and ideology precepts decide (`STRAT-FOOD-0001`, `STRAT-FOOD-0004`).
- Supporting source_ids: `SRC-000100`, `SRC-000099`, `SRC-000063`, `SRC-000149`, `SRC-000183`
- Related records: `STRAT-FOOD-0001`, `STRAT-FOOD-0004`, `MECH-FOOD-0008`
- Notes: Meal nutrition facts are not contested; colony paste policy is.

### Batteries (OPEN)
- Status: OPEN
- Versions: 1.5
- Positions: store surplus vs avoid chemfuel/short-circuit/fire risk; often biome and power-mix conditional.
- Notes: Battery building facts vs battery *usage policy*.

### Turrets / animals / recruitment thresholds (OPEN)
- Status: OPEN
- Versions: 1.5
- Notes: Flagged as known debate areas; need additional independent community sources before writing full contested entries. Do not invent numeric recruitment thresholds.

## Merge note

- Merge-QA (2026-09-23): source IDs assigned in `sources/source_index.json`.
- Fact side of wealth→raid points is not contested; strategy response is.

- Extract integration (2026-09-23): rice-vs-corn and nutrient paste moved from OPEN to sourced conditional entries; Plants Per Pawn + Reddit SRC-000183.
