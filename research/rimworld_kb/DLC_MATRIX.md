# DLC Matrix

Target DLCs: Core, Royalty, Ideology, Biotech, Anomaly.

Mark dependence as:

- `REQUIRED`
- `OPTIONAL_INTERACTION`
- `NO_DEPENDENCY`

| Topic / entity / strategy | Core | Royalty | Ideology | Biotech | Anomaly | Notes |
|---------------------------|------|---------|----------|---------|---------|-------|
| Eight classic biomes (stats/fauna/disease) | REQUIRED | NO_DEPENDENCY | NO_DEPENDENCY | OPTIONAL_INTERACTION | NO_DEPENDENCY | Biotech adds polluted fauna variants on some biome pages |
| Storytellers Cassandra/Phoebe/Randy | REQUIRED | NO_DEPENDENCY | OPTIONAL_INTERACTION | OPTIONAL_INTERACTION | OPTIONAL_INTERACTION | Difficulty UI has Ideology/Biotech/Anomaly sections |
| Empire titles / honor / psycasts | — | REQUIRED | OPTIONAL_INTERACTION | OPTIONAL_INTERACTION | NO_DEPENDENCY | Titles page notes Ideology ritual buildings banned from throne rooms; Biotech/Anomaly tabs banned from throne rooms |
| Mech clusters | — | REQUIRED | NO_DEPENDENCY | OPTIONAL_INTERACTION | NO_DEPENDENCY | Distinct from Biotech player mechanitors |
| Royal Ascent / Stellarch visit | — | REQUIRED | NO_DEPENDENCY | NO_DEPENDENCY | NO_DEPENDENCY | 12-day visit (wiki) |
| Ideoligion memes/precepts/rituals/roles | — | OPTIONAL_INTERACTION | REQUIRED | OPTIONAL_INTERACTION | OPTIONAL_INTERACTION | Extra memes when Biotech/Anomaly active |
| Slavery labor system (Ideology) | — | OPTIONAL_INTERACTION | REQUIRED | OPTIONAL_INTERACTION | OPTIONAL_INTERACTION | Anomaly bliss lobotomy interaction noted on Slavery page (not fully expanded here) |
| Gauranlen / Archonexus | — | NO_DEPENDENCY | REQUIRED | NO_DEPENDENCY | NO_DEPENDENCY | |
| Children / growth vats | — | NO_DEPENDENCY | OPTIONAL_INTERACTION | REQUIRED | NO_DEPENDENCY | |
| Mechanitor / wastepacks / pollution | — | NO_DEPENDENCY | OPTIONAL_INTERACTION | REQUIRED | NO_DEPENDENCY | |
| Genes / xenotypes | — | NO_DEPENDENCY | OPTIONAL_INTERACTION | REQUIRED | NO_DEPENDENCY | Xenotype preferences precepts with Ideology |
| Void monolith / containment / dark research | — | NO_DEPENDENCY | OPTIONAL_INTERACTION | NO_DEPENDENCY | REQUIRED | Ritualist/Inhuman memes with Ideology |
| Ambient horror mode | — | NO_DEPENDENCY | NO_DEPENDENCY | NO_DEPENDENCY | REQUIRED | No monolith endgame; start-only |

## Rules

- Vanilla+DLC AI scope; do not present modded systems as vanilla.
- DLC-specific folders live under `dlc/<name>/`.

## Merge confirmation

- Reviewed during merge-QA (2026-09-23); citations should resolve via `sources/source_index.json`.
