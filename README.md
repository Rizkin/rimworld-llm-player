# RimWorld AFK LLM Player

Python controller that plays live Steam RimWorld 1.5.4063 through RIMAPI on Windows 11.

Deterministic systems own lifecycle, safety, food, medical care, combat, spatial reasoning, verification, and recovery. Hierarchy: User → Grand Strategist (`openai/gpt-5.6-sol-pro`, **~10d** doctrine) → Strategist/Commander (`~deepseek/deepseek-flash-latest`, **~2d**) → Needle 16L (**6h** async) → Reflexes → `ActionExecutor` → RimWorld. Historical cadence was 120d/20d. LangGraph orchestrates AI planning only and ends at `list[ActionIntent]`. The AI subsystem never writes directly to RimWorld.

See [PLAN.md](PLAN.md) for the full specification, [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for gate progress, and [CHECKLIST.md](CHECKLIST.md) / [ERROR_LOG.md](ERROR_LOG.md) for living status.

**Current tip (2026-09-23):** COLONY-INTELLIGENCE-01 COMPLETE — WAVE 0–5 offline (pytest **1086**); WAVE 6 live `python -m rimplayer qualify intelligence` **LIVE_PASS** (0 mutations); report `artifacts/intelligence/COLONY_INTELLIGENCE_01_REPORT.md`. Survival-pack REPAIR-04 still has food/temp/power OPEN (**combat FROZEN PASS**). Gate 9B series 3 REGISTERED but **on hold**. Next: isolate one open survival subsystem (see `IMPLEMENTATION_STATUS.md`); do not start Gate 9B / soak from intel.

## Requirements

- Python >= 3.11
- Windows 11
- RimWorld 1.5.4063 with Harmony + RIMAPI
- Same PC as the game
- RIMAPI default URL: `http://127.0.0.1:8765`

## Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Optional extras: `needle`, `planner`, `openai`.

Copy `.env.example` to `.env` and set paths/keys.

## Run modes

```bash
python -m rimplayer doctor
python -m rimplayer probe
python -m rimplayer run --no-ai
python -m rimplayer run --local-ai
python -m rimplayer run --cloud-ai
python -m rimplayer run --hybrid-ai --max-days 2
python -m rimplayer run --ai-mode hybrid --max-days 2 --needle-interval-hours 6
python -m rimplayer smoke hierarchy
python -m rimplayer qualify intelligence
python -m rimplayer dashboard
python -m rimplayer report <run-id>
```

`qualify intelligence` is GET-only live recon (BOT_DISPOSABLE_TEST); it must not mutate the colony.

`run` refuses unless the isolated session is `BOT_DISPOSABLE_TEST`. If colonists are already alive it continues that map. Otherwise it starts one temperate Crashlanded colony and sets speed 3, then the loop plays. `--max-days 2` writes `artifacts/rimapi_live/ai_demo_2day.json` when the loop returns.

`dashboard` is a read-only operations deck at `http://127.0.0.1:8787` (`/`, `/strategy`, `/colonists`, `/timeline`, `/dialogs`, `/system`, `/runs`, `/run/:id`). It reads the SQLite ledger (and optional `intelligence.db` for Strategy intel panels) and never calls RIMAPI. Strategy intelligence shows UNKNOWN/NO_DATA honestly — never fake zeros. The `/dialogs` card is a spectator for ledger rows, not the Blocking Dialog Manager. Optional dedicated `/alerts` page is not built. Build with `npm install` and `npm run build` inside `dashboard/` after a fresh checkout. Closing the dashboard does not stop the controller. See `DASHBOARD_SPEC.md` and `UI_REDESIGN_NOTES.md`.

Engineering principle:

> Probe reality → authorize narrowly → observe current state → issue one legal intent → verify acceptance with cache-safe state → monitor completion asynchronously → persist the result → recover from actual game state → use Needle or cloud only for strategic choices that deterministic code does not already know how to make.
