# Research Summary

Merge-QA complete (2026-09-23). Target: RimWorld **1.5.4063** (Core + Royalty + Ideology + Biotech + Anomaly).

## Counts

| Kind | Count |
|------|------:|
| Sources reviewed (indexed) | 189 |
| Unique domains | 6 |
| Mechanics | 147 |
| Entities | 180 |
| Strategies | 105 |
| Playbooks | 62 |
| Failure modes | 139 |
| Doctrines | 17 |
| Retrieval cards | 300 |

## Coverage by DLC

- **Core:** GOOD across mechanics, entities, production, pawns, combat, economy.
- **Royalty / Ideology / Biotech / Anomaly:** GOOD overview records in `dlc/*`; deep numeric tables often PARTIAL.

## Coverage by game phase

- **Early (Crashlanded):** GOOD playbooks day0→weeks1–2 + early strategies.
- **Mid:** GOOD mid_game / economy / recruitment / defense expansion.
- **Late:** GOOD late_game, Royalty ascent, Anomaly late containment themes.

## Strongest consensus areas

- Shelter/food/medical triage early priorities.
- Cover and raid-type awareness in combat.
- Power redundancy for freezers/heaters.
- Storyteller identity differences at a high level.

## Most contested areas

- Killboxes; wealth minimization vs investment; early research order; rice vs corn; nutrient paste; batteries (see `CONFLICTS_AND_DISAGREEMENTS.md`).

## Largest knowledge gaps

- Exhaustive DefName catalogs; full precept/gene/anomaly stat tables; some biome disease rates; animals_mechanics file empty.

## Major version-sensitive topics

- Storyteller density history; Biotech children defaults; Anomaly as 1.5 DLC; Odyssey biomes out of scope (`VERSION_MATRIX.md`).

## Recommended next steps

1. Fill `mechanics/animals_mechanics.jsonl` from wiki Animals pages.
2. Expand contested OPEN topics with 2–5 community sources each.
3. Sample-verify high-importance numeric thresholds in-game or against defs dumps.
4. Optionally embed `retrieval/retrieval_cards.jsonl` using `embeddings_manifest.json`.
