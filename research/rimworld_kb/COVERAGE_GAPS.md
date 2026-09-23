# Coverage Gaps

Honest gaps after merge-QA (2026-09-23). Target: RimWorld 1.5.4063.

## Missing or weak source coverage

- Some wiki pages intermittently Cloudflare-blocked during research; values cross-checked via search snippets of the same URLs where noted in source `notes`.
- `mechanics/animals_mechanics.jsonl` is empty (animal entity stubs exist under `entities/animals.jsonl` instead).
- Per-biome disease commonality tables filled for arid shrubland, desert, extreme desert, boreal forest, and tundra from user extract (2026-09-23); other biomes may still be thin.
- Biotech pollution: core creation/spread/smog/mitigation filled from Pollution wiki extract; wiki stub still omits exact acidic-smog chance % and wastepack-cocoon chance (left null).
- Anomaly progression chains are stage-summarized, not exhaustive event catalogs.

## Weakly sourced / unmapped records

- Records with empty `source_ids` after merge: **0** (often biomes/storytellers/relations that cite sources narratively or inherit wiki pages without URL fields).
- Confidence < 0.5: **0**.
- `threshold_source_supported: false` qualitative advice rows: **301**.

## Version uncertainty

- Corpus locks to **1.5**; 1.4/1.6 notes appear only in `VERSION_MATRIX.md` when labeled.
- Odyssey (1.6) biomes explicitly out of scope.
- Steam guides may be labeled for older versions; treated as COMMON_STRATEGY, not game data.

## Missing DLC depth

- Royalty: title room requirement magnitudes not fully tabulated.
- Ideology: individual precept mood values not exhaustively listed.
- Biotech: gene impact tables incomplete.
- Anomaly: entity containment stats incomplete.

## Strategy areas needing more multi-source triangulation

- Rice vs corn and nutrient paste: wiki tile/efficiency facts + Reddit conditional strategy now sourced; battery risk tolerance, turret reliance, animal husbandry ROI, recruitment numeric thresholds still need triangulation.

## Entities not fully normalized

- Many entities have `def_name: null` (correct when unverified).
- Apparel/weapon/armor stubs are representative, not complete Def catalogs.

## Contradictions requiring manual review

- See `CONFLICTS_AND_DISAGREEMENTS.md` (killboxes, wealth control, early research, rice/corn, paste; batteries/turrets/animals/recruitment still OPEN).

## Remaining extract gaps (post 2026-09-23 dump)

- Pollution wiki stub: acidic smog trigger chance and insect cocoon chance still unknown.
- Reddit corn tile follow-up unanswered—no corn tiles/pawn community figure recorded.
- Many entities still `def_name: null` (extracts did not state DefNames).
- Steam guide bodies in dump not re-ingested where KB already had equivalent strategy.
- Fandom Ideology mirror kept rejected; official Ideology page preferred.
