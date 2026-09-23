# Version Matrix

Target reference build: **RimWorld 1.5.4063 rev1072**.

Records may cite other versions only when labeled. This matrix documents known
deltas after research.

| Topic / mechanic | 1.4 | 1.5 | 1.6 | Notes | cited_urls (pre-merge) |
|------------------|-----|-----|-----|-------|------------------------|
| Phoebe incident density | changed earlier | same identity | — | Wiki: 0.14.1238 reduced Phoebe density vs Cassandra | https://www.rimworldwiki.com/wiki/AI_Storytellers |
| Randy event density | changed earlier | ~same as Cassandra density; distribution still random | — | Wiki: 0.14.1241 reduced Randy from ~1.5× Cassandra | https://www.rimworldwiki.com/wiki/AI_Storytellers |
| Difficulty names | renamed in 1.1 era | Peaceful → Losing is fun set | — | Current six names documented on AI Storytellers page | https://www.rimworldwiki.com/wiki/AI_Storytellers |
| Custom playstyle / wealth-independent mode | 1.2+ | present | — | Wealth-independent mode + years-until-max slider | https://www.rimworldwiki.com/wiki/AI_Storytellers |
| Biotech children aging defaults | introduced 1.4 | defaults documented (child 400%, vat 20×) | — | Children wiki | https://www.rimworldwiki.com/wiki/Children |
| Anomaly DLC | — | present (released 2024; used in 1.5 corpus) | — | Monolith/ambient modes | https://www.rimworldwiki.com/wiki/Anomaly |
| Odyssey biomes | — | — | Odyssey adds Glowforest etc. | Out of scope for this 1.5 eight-biome batch; listed only as wiki awareness | https://www.rimworldwiki.com/wiki/Biomes |
| Steam beginner guides | often 1.4-labeled | strategy still cited as COMMON_STRATEGY | — | Do not treat guide numbers as 1.5 game data | https://steamcommunity.com/sharedfiles/filedetails/?id=2779784000 |

## Rules

- Do not silently mix versions in one record.
- Prefer separate records or explicit `version_notes` when behavior changes.
- Mod-only behavior must be tagged `MODDED_ONLY`.

## Merge confirmation

- Reviewed during merge-QA (2026-09-23); citations should resolve via `sources/source_index.json`.
