# Quality Report

Generated: 2026-09-23 (merge-QA Batches 16–18).

## Sources

| Metric | Value |
|--------|-------|
| Number of sources | 189 |
| By reliability class | A_REFERENCE=178, B_HIGH_QUALITY_GUIDE=1, C_EXPERIENCED_COMMUNITY=10 |
| Unique domains | 6 |
| Domains | rimworldwiki.com=177, reddit.com=5, steamcommunity.com=4, bigbossbattle.com=1, pcgamer.com=1, rimworldgame.com=1 |
| Link status | ACTIVE=74, DEAD=1, UNKNOWN=114 |

## Content quality flags

| Flag | Count |
|------|-------|
| Mechanics citing A_REFERENCE sources | 147 |
| Strategies/records with multiple sources | 451 |
| Single-source claims | 499 |
| Records missing source_ids | 0 |
| Records with confidence < 0.5 | 0 |
| Unknown/missing versions field | 0 |
| Contested evidence_type rows | 7 |
| Uncertain formulas (`threshold_source_supported: false`) | 301 |

## Validator

Run: `python research/rimworld_kb/scripts/validate_kb.py`

Result: must be PASS after merge (unique IDs, resolvable `source_ids`, confidence range, schemas).

## Notes

- Dead/redirect links remain indexed with status; content already read is retained.
- No invented DefNames, formulas, or URLs during merge.
