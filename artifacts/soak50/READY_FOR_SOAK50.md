# READY FOR SOAK50 — STOP for operator GO

**AWAITING_OPERATOR_GO=true**  
**PRE50_READY=true**  
**soak50_lock=false** · **runs_started=false** · **Gate 9B=UNTOUCHED**

Proposal machine record: [`SOAK50_PROPOSAL.json`](SOAK50_PROPOSAL.json)

## P50 track status

| Track | Result |
| --- | --- |
| P50-01 INTELLIGENCE-RUNTIME | **PASS** (LIVE_PASS, 0 intel mutations) |
| P50-02 STRATEGIC-QUALITY | **PASS** (Tier-1 offline); Tier-2 **NOT_RUN** (`OPENAI_API_KEY` empty) |
| P50-03 SURVIVAL-CLOSURE | **PASS** (LIVE_PASS; selective food/temp/power 3/3) |
| P50-04 COMMAND-CENTER-TRUTH | **PASS** (LIVE_PASS; HTTP/WS/`dashboard-check`; no browser MCP) |
| P50-05 pre-soak | **PRE50_READY=true** |

## Pre-soak checks

| Check | Result |
| --- | --- |
| Hierarchy | **PASS** (REUSED_FROZEN + P50-01 tip) |
| Dialogs | **PASS** (REUSED_FROZEN) |
| Dashboard | **PASS** (P50-04 live; `http://127.0.0.1:8787` / `runtime/data/rimplayer.sqlite3`) |
| Save endurance | **PASS** (lifecycle 3/3) |
| Watchdogs | **PASS** (offline + P50-04 live supplement) |

## Known limitations (open, accepted for proposal)

- P50-02 Tier-2 real OpenRouter sample **NOT_RUN** (budget path unused; no API key).
- P50-04 live browser used HTTP/WS/`dashboard-check` — **no IDE browser MCP**.
- Compressed ≤3-day hierarchy live was tip-supplemented from frozen smoke + P50-01 hooks (not a fresh multi-day hierarchy soak).
- Semantic RAG / vector remain **OFF**; Needle RAG **OFF**.

## Proposed run params

- World seed `backgammon`, tile `101923` (temperate / TemperateForest; revalidate on live grid at GO)
- Storyteller `Randy`, difficulty `Medium` (Adventure Story)
- DLCs: Royalty, Ideology, Biotech, Anomaly (isolated ModsConfig order frozen)
- `AI_MODE=hybrid`
- Cadence: Grand **10d** / Commander **2d** / Needle **6h**
- RAG: Grand **SHADOW** / Commander **SHADOW** / Needle **OFF** / vector **OFF**
- Target: 50 days / 3_000_000 ticks
- Dashboard: `http://127.0.0.1:8787` · DB `runtime/data/rimplayer.sqlite3`
- Expected wall time: ~8–24 h nominal ~14 h (speed 3; pauses/cloud dominate pure sim ~4.6 h)

## GO policy (not executed now)

On explicit operator GO: revalidate controller/KB/intelligence fingerprints + ModsConfig + versions → **refuse on drift** → immutable `soak50_lock.json` → dashboard up → ONE 50-day colony. `reroll_after_start=false`. One attempt only.

## STOP

Do **not** write `soak50_lock.json`. Do **not** start the 50-day run. Do **not** set `runs_started`. Gate 9B stays untouched until a separate operator decision.
