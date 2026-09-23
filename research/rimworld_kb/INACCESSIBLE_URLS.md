# Inaccessible / Unverified URLs for Manual Collection

Generated: 2026-09-23
Project: `research/rimworld_kb/` (RimWorld 1.5.4063 knowledge base)

Use this file to download or archive pages the automated research agents could not fully access (Cloudflare blocks, dead links, unverified link status, or rejected-but-relevant mirrors).

## How to use

1. Start with **Priority A** (confirmed access problems).
2. Then grab **Priority B** biome disease tables.
3. Optionally bulk-save **Priority C** (all `UNKNOWN` link_status sources — never confirmed ACTIVE).
4. Plain URL dump for tools: [`INACCESSIBLE_URLS.txt`](INACCESSIBLE_URLS.txt)

---


## Update — 2026-09-23 user extract dump

User supplied concatenated extracts for dump-listed wiki/other pages (plus 3 Steam guide bodies). Matching `source_index` rows marked `ACTIVE` with notes; raw dump is **not** stored under `research/rimworld_kb/`. Newly indexed: Pollution (`SRC-000190`), Reddit rice/paste (`SRC-000183`). Ideology URL fixed on `SRC-000085`. Cotton (`SRC-000037`) resolved via Cotton plant page. Plants Per Pawn template (`SRC-000149`) activated. Priority A/B items below that are now supplied should be treated as collected.

---

## Priority A (historical — many now supplied) — Confirmed fetch failures / broken / dead

### Dead links (`link_status: DEAD`)

- None remaining after extract pass (Cotton `SRC-000037` reactivated via Cotton plant resolve).

### Explicit Cloudflare / intermittent fetch notes

- **SRC-000004** — Arid shrubland (`ACTIVE`)
  - URL: https://rimworldwiki.com/wiki/Arid_shrubland
  - Notes: URL cited; full page fetch intermittent via Cloudflare | waves=wave-world-dlc

- **SRC-000085** — Ideology (DLC) (`UNKNOWN`)
  - URL: https://rimworldwiki.com/wiki/Ideology_(DLC
  - Notes: Cloudflare blocked some fetches; cross-checked Ideoligion + fandom | waves=wave-world-dlc

- **SRC-000152** — Time - RimWorld Wiki (`UNKNOWN`)
  - URL: https://rimworldwiki.com/wiki/Time
  - Notes: Primary time/tick reference; Cloudflare intermittently blocked full fetch; values cross-checked via search snippets of same page. | waves=wave-core

### Documented gaps not fully captured / broken index URLs

- **Pollution (Biotech)** — SUPPLIED 2026-09-23 as `SRC-000190` (ACTIVE).
  - URL: https://rimworldwiki.com/wiki/Pollution

- **Pollution (www variant)** — priority HIGH
  - URL: https://www.rimworldwiki.com/wiki/Pollution
  - Reason: Same page; try both host variants if one is blocked.
  - In source index: False

- **Ideology (DLC)** — SUPPLIED 2026-09-23; `SRC-000085` URL corrected to Ideology_(DLC).

### Rejected but still relevant for manual collection

- URL: https://rimworld.fandom.com/wiki/Ideology_DLC
  - Reason rejected: rejected_domain:fandom.com
  - Wave: wave-world-dlc
  - Why collect: may hold Ideology meme/precept catalog details when official wiki overview was blocked.

---

## Priority B — Biome pages with incomplete disease tables

Agents reported Cloudflare on individual biome pages; disease commonality tables left PARTIAL. Please save full page HTML/PDF for each:

- Arid shrubland disease / commonality tables
  - https://rimworldwiki.com/wiki/Arid_shrubland

- Arid shrubland (www)
  - https://www.rimworldwiki.com/wiki/Arid_shrubland

- Desert disease tables
  - https://rimworldwiki.com/wiki/Desert

- Extreme desert disease tables
  - https://rimworldwiki.com/wiki/Extreme_desert

- Boreal forest disease tables
  - https://rimworldwiki.com/wiki/Boreal_forest

- Tundra disease tables
  - https://rimworldwiki.com/wiki/Tundra

---

## Priority C — All unverified sources (`link_status: UNKNOWN`) — 114 URLs

These were cited and indexed but link checks did not confirm ACTIVE during merge. Many may open fine in a browser; collect any that fail for you.

### bigbossbattle.com (1)

- `SRC-000178` b3_first_days
  - https://bigbossbattle.com/first-days-rimworld

### pcgamer.com (1)

- `SRC-000179` pcgamer
  - https://pcgamer.com/rimworld-guide

### reddit.com (1)

- `SRC-000183` reddit_rice
  - https://reddit.com/r/RimWorld/comments/1jvdp7d/how_much_rice_tiles_do_you_need_using_nutrient

### rimworldgame.com (1)

- `SRC-000185` RimWorld Biotech official page
  - https://rimworldgame.com/biotech

### rimworldwiki.com (107)

- `SRC-000051` End table
  - https://rimworldwiki.com/wiki/End_table
- `SRC-000052` Events - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Events
- `SRC-000053` events
  - https://rimworldwiki.com/wiki/Events_Guide
- `SRC-000054` Extreme desert
  - https://rimworldwiki.com/wiki/Extreme_desert
- `SRC-000055` Faction - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Faction
- `SRC-000056` Fine meal
  - https://rimworldwiki.com/wiki/Fine_meal
- `SRC-000057` Fire - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Fire
- `SRC-000058` Flak helmet
  - https://rimworldwiki.com/wiki/Flak_helmet
- `SRC-000059` Flak jacket
  - https://rimworldwiki.com/wiki/Flak_jacket
- `SRC-000060` Flak pants
  - https://rimworldwiki.com/wiki/Flak_pants
- `SRC-000061` Flak vest
  - https://rimworldwiki.com/wiki/Flak_vest
- `SRC-000062` Flake
  - https://rimworldwiki.com/wiki/Flake
- `SRC-000064` Fueled stove
  - https://rimworldwiki.com/wiki/Fueled_stove
- `SRC-000065` Genes
  - https://rimworldwiki.com/wiki/Genes
- `SRC-000066` Geothermal generator
  - https://rimworldwiki.com/wiki/Geothermal_generator
- `SRC-000067` Gladius
  - https://rimworldwiki.com/wiki/Gladius
- `SRC-000068` Glitterworld medicine
  - https://rimworldwiki.com/wiki/Glitterworld_medicine
- `SRC-000069` Go-juice
  - https://rimworldwiki.com/wiki/Go-juice
- `SRC-000070` Gold
  - https://rimworldwiki.com/wiki/Gold
- `SRC-000071` Haygrass
  - https://rimworldwiki.com/wiki/Haygrass
- `SRC-000072` Healroot
  - https://rimworldwiki.com/wiki/Healroot
- `SRC-000074` Heater
  - https://rimworldwiki.com/wiki/Heater
- `SRC-000075` Herbal medicine - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Herbal_medicine
- `SRC-000076` Hi-tech research bench
  - https://rimworldwiki.com/wiki/Hi-tech_research_bench
- `SRC-000077` Hoopstone ring
  - https://rimworldwiki.com/wiki/Hoopstone_ring
- `SRC-000078` Hopper
  - https://rimworldwiki.com/wiki/Hopper
- `SRC-000079` Horse
  - https://rimworldwiki.com/wiki/Horse
- `SRC-000080` Horseshoes pin
  - https://rimworldwiki.com/wiki/Horseshoes_pin
- `SRC-000081` Hospital bed
  - https://rimworldwiki.com/wiki/Hospital_bed
- `SRC-000082` Hydroponics basin
  - https://rimworldwiki.com/wiki/Hydroponics_basin
- `SRC-000083` Ice sheet
  - https://rimworldwiki.com/wiki/Ice_sheet
- `SRC-000084` Ideoligion
  - https://rimworldwiki.com/wiki/Ideoligion
- `SRC-000085` Ideology (DLC)
  - https://rimworldwiki.com/wiki/Ideology_(DLC
- `SRC-000086` Lavish meal
  - https://rimworldwiki.com/wiki/Lavish_meal
- `SRC-000087` Longsword
  - https://rimworldwiki.com/wiki/Longsword
- `SRC-000088` Machining table
  - https://rimworldwiki.com/wiki/Machining_table
- `SRC-000089` Marine armor
  - https://rimworldwiki.com/wiki/Marine_armor
- `SRC-000091` Meat
  - https://rimworldwiki.com/wiki/Meat
- `SRC-000092` Mechanitor
  - https://rimworldwiki.com/wiki/Mechanitor
- `SRC-000093` Medicine
  - https://rimworldwiki.com/wiki/Medicine
- `SRC-000094` Mini-turret
  - https://rimworldwiki.com/wiki/Mini-turret
- `SRC-000096` Mortar
  - https://rimworldwiki.com/wiki/Mortar
- `SRC-000097` Muffalo
  - https://rimworldwiki.com/wiki/Muffalo
- `SRC-000098` Need - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Need
- `SRC-000099` Nutrient paste dispenser - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Nutrient_paste_dispenser
- `SRC-000100` paste
  - https://rimworldwiki.com/wiki/Nutrient_paste_meal
- `SRC-000101` Nutrifungus
  - https://rimworldwiki.com/wiki/Nutrifungus
- `SRC-000102` Nutrition - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Nutrition
- `SRC-000103` Orbital trade beacon
  - https://rimworldwiki.com/wiki/Orbital_trade_beacon
- `SRC-000104` Packaged survival meal
  - https://rimworldwiki.com/wiki/Packaged_survival_meal
- `SRC-000105` Pants
  - https://rimworldwiki.com/wiki/Pants
- `SRC-000106` Parka
  - https://rimworldwiki.com/wiki/Parka
- `SRC-000107` Passive cooler
  - https://rimworldwiki.com/wiki/Passive_cooler
- `SRC-000108` Pemmican
  - https://rimworldwiki.com/wiki/Pemmican
- `SRC-000109` Penoxycyline
  - https://rimworldwiki.com/wiki/Penoxycyline
- `SRC-000110` Plasteel
  - https://rimworldwiki.com/wiki/Plasteel
- `SRC-000111` Plate armor
  - https://rimworldwiki.com/wiki/Plate_armor
- `SRC-000112` Poker table
  - https://rimworldwiki.com/wiki/Poker_table
- `SRC-000113` Potato - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Potato
- `SRC-000115` Power conduit
  - https://rimworldwiki.com/wiki/Power_conduit
- `SRC-000117` Psychite tea
  - https://rimworldwiki.com/wiki/Psychite_tea
- `SRC-000118` Pump shotgun
  - https://rimworldwiki.com/wiki/Pump_shotgun
- `SRC-000120` quickstart
  - https://rimworldwiki.com/wiki/Quickstart_guide
- `SRC-000125` Revolver
  - https://rimworldwiki.com/wiki/Revolver
- `SRC-000126` Rice - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Rice
- `SRC-000127` Royalty (DLC)
  - https://rimworldwiki.com/wiki/Royalty
- `SRC-000128` Sandbags
  - https://rimworldwiki.com/wiki/Sandbags
- `SRC-000129` Saturation - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Saturation
- `SRC-000130` Shelf
  - https://rimworldwiki.com/wiki/Shelf
- `SRC-000131` Short bow
  - https://rimworldwiki.com/wiki/Short_bow
- `SRC-000132` Silver
  - https://rimworldwiki.com/wiki/Silver
- `SRC-000133` Simple meal
  - https://rimworldwiki.com/wiki/Simple_meal
- `SRC-000136` Slavery
  - https://rimworldwiki.com/wiki/Slavery
- `SRC-000137` Sleeping spot
  - https://rimworldwiki.com/wiki/Sleeping_spot
- `SRC-000138` solar
  - https://rimworldwiki.com/wiki/Solar_flare
- `SRC-000140` Steel - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Steel
- `SRC-000141` Stone blocks
  - https://rimworldwiki.com/wiki/Stone_blocks
- `SRC-000142` Stonecutter%27s table
  - https://rimworldwiki.com/wiki/Stonecutter%27s_table
- `SRC-000143` Strawberry
  - https://rimworldwiki.com/wiki/Strawberry
- `SRC-000144` Sun lamp
  - https://rimworldwiki.com/wiki/Sun_lamp
- `SRC-000145` Table
  - https://rimworldwiki.com/wiki/Table
- `SRC-000146` Telescope
  - https://rimworldwiki.com/wiki/Telescope
- `SRC-000147` Temperate forest
  - https://rimworldwiki.com/wiki/Temperate_forest
- `SRC-000149` plants_table
  - https://rimworldwiki.com/wiki/Template:Plants_Per_Pawn_Table
- `SRC-000150` anomaly_guide
  - https://rimworldwiki.com/wiki/The_Anomaly_Guide
- `SRC-000151` Thrumbo
  - https://rimworldwiki.com/wiki/Thrumbo
- `SRC-000152` Time - RimWorld Wiki
  - https://rimworldwiki.com/wiki/Time
- `SRC-000153` Titles
  - https://rimworldwiki.com/wiki/Titles
- `SRC-000154` toxic
  - https://rimworldwiki.com/wiki/Toxic_fallout
- `SRC-000155` Toxifier generator
  - https://rimworldwiki.com/wiki/Toxifier_generator
- `SRC-000156` Toxipotato
  - https://rimworldwiki.com/wiki/Toxipotato
- `SRC-000159` Trap
  - https://rimworldwiki.com/wiki/Trap
- `SRC-000160` Tribalwear
  - https://rimworldwiki.com/wiki/Tribalwear
- `SRC-000161` Tropical rainforest
  - https://rimworldwiki.com/wiki/Tropical_rainforest
- `SRC-000162` Tube television
  - https://rimworldwiki.com/wiki/Tube_television
- `SRC-000163` Tundra
  - https://rimworldwiki.com/wiki/Tundra
- `SRC-000164` Tuque
  - https://rimworldwiki.com/wiki/Tuque
- `SRC-000165` Uranium
  - https://rimworldwiki.com/wiki/Uranium
- `SRC-000166` Wake-up
  - https://rimworldwiki.com/wiki/Wake-up
- `SRC-000167` Wall
  - https://rimworldwiki.com/wiki/Wall
- `SRC-000168` Warg
  - https://rimworldwiki.com/wiki/Warg
- `SRC-000169` Watermill generator
  - https://rimworldwiki.com/wiki/Watermill_generator
- `SRC-000172` Wind turbine
  - https://rimworldwiki.com/wiki/Wind_turbine
- `SRC-000173` Wood
  - https://rimworldwiki.com/wiki/Wood
- `SRC-000174` Wood-fired generator
  - https://rimworldwiki.com/wiki/Wood-fired_generator
- `SRC-000176` World generation
  - https://rimworldwiki.com/wiki/World_generation
- `SRC-000177` Yayo
  - https://rimworldwiki.com/wiki/Yayo

### steamcommunity.com (3)

- `SRC-000187` A beginner detailed guide (Steam)
  - https://steamcommunity.com/sharedfiles/filedetails?id=2779784000
- `SRC-000188` How to get started in Rimworld (Steam)
  - https://steamcommunity.com/sharedfiles/filedetails?id=2923403066
- `SRC-000189` Basic Rimworld Start (Steam)
  - https://steamcommunity.com/sharedfiles/filedetails?id=932615648

---

## Summary counts

| Category | Count |
|---|---|
| DEAD | 1 |
| Cloudflare-noted in index | 3 |
| Manual gap URLs listed | 3 |
| Rejected-but-relevant | 1 |
| Biome disease targets | 6 |
| UNKNOWN (unverified) | 114 |
| Unique URLs in plain dump | 123 |

Source: `sources/source_index.json`, `sources/rejected_sources.json`, `_staging/*/sources.jsonl`, `COVERAGE_GAPS.md`.

