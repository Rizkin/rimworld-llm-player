# HUD asset licenses — COUNCIL-DASHBOARD-REVAMP-02

All production files live under `dashboard/public/assets/hud/`. No npm icon packages. No watermarked stock.

## Summary

| Path pattern | Source | License | Attribution |
| --- | --- | --- | --- |
| `guardians/*.svg` | [Tabler Icons](https://github.com/tabler/tabler-icons) outline SVG | MIT | Copyright (c) 2020-2024 Paweł Kuna / Tabler |
| `status/status-alert.svg`, `status/status-check.svg` | Tabler Icons outline SVG | MIT | Same |
| `hud-reticle.svg`, `hud-divider.svg`, `hud-bracket.svg`, `hud-frame.svg` | Tabler Icons outline SVG | MIT | Same |
| `hud-shield.svg` | [Game-icons.net](https://game-icons.net/) / lorc `checked-shield` | CC BY 3.0 | Icons by Lorc under CC BY 3.0 |
| `hud-corner.svg` | Game-icons.net / delapouite `plain-square` | CC BY 3.0 | Icons by Delapouite under CC BY 3.0 |
| `hud-corners.svg`, `hud-separator.svg` | Original RimPlayer harvest | CC0 1.0 | Public domain dedication |
| `textures/tex-grid.svg`, `textures/tex-noise.svg` | Original RimPlayer harvest | CC0 1.0 | Public domain dedication |

## Rejected / not used

| Candidate | Why rejected |
| --- | --- |
| Kenney UI Pack Sci-Fi ZIP (OpenGameArt / kenney.nl) | Download hung past harvest budget (10–12 min); CC0 approved but timed out |
| Game-icons `bracket` / `angle-brackets` / `death-skull` | 404 on raw GitHub paths tried |
| SVG Repo bulk browse | Not needed once Tabler + Game-icons covered guardians / motifs |
| Shutterstock / commercial HUD rips | Moodboard only; watermarks forbidden |
| npm `@tabler/icons-react` / icon UI packages | Hard ban — raw SVG only |
| RimWorld Unity assetbundle unpack (REVAMP-03) | Hard stop; textures packed; no loose colonist portraits |
| DLC/mod `About/Preview.png` as colonist face | Wrong identity — not a pawn portrait |

## REVAMP-03 additions

| Path | Source | License | Attribution |
| --- | --- | --- | --- |
| `silhouettes/pawn-default.svg` | Original RimPlayer silhouette | CC0 1.0 | Public domain dedication |

`PORTRAIT_SOURCE=SILHOUETTE_FALLBACK` recorded in `artifacts/council_dashboard_revamp_03/*/RIMWORLD_LOCAL_ASSET_MANIFEST.json`.

## Inspiration (do not copy layouts)

1. kenney.nl/assets/ui-pack-sci-fi — corner frames, panel chrome (CC0 motifs only)
2. tabler.io/icons — semantic outline icons for domains
3. game-icons.net — silhouette motifs; always attribute CC BY
4. Classic CRT / CIC board aesthetics — grid + cyan accent, not photographic wallpaper
5. Naval CIC status boards — large stress number + labeled bands
6. Sci-fi HUD demos (generic) — reticle / bracket language; no brand logos
7. Existing RimPlayer dashboard tokens — keep cyan Council identity
8. Reduced-motion ops UIs — pulse only on active stress band

## Normalization

SVGs stripped of HTML comment metadata where present; `stroke`/`fill` forced to `currentColor` when source used `#000`/`#fff`; `viewBox` retained.
