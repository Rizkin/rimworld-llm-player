# RimWorld AFK LLM Player

Python controller that plays live Steam RimWorld 1.5.4063 through RIMAPI on Windows 11.

Deterministic systems own lifecycle, safety, food, medical care, combat, and recovery. Current strategy path: Guardian Council → FiveDayDirective → Needle → `ActionIntent`; P0/P1 Reflex is a parallel safety path into intents (not upstream of Council). Only `ActionExecutor` mutates the game. LangGraph ends at `list[ActionIntent]`. Legacy Grand → Commander remains only when Council is off.

**Status:** see [PROJECT_STATE.md](PROJECT_STATE.md) (single source of truth). Do not add parallel STATUS / CHECKLIST / ERROR_LOG trackers at repo root.

**Posture:** project is parked (`PROJECT_POSTURE=PAUSED_BY_OPERATOR`, `NO_AUTORUN=true`). Next engineering phase is V2.1 Phase 0.5 (measure first), only on explicit operator GO. Canonical branch is `main`; rollback tag `pre-refactor-20260927`. See "V2.1 POSTURE (PARKED) AND RESUMPTION ORDER" in [PROJECT_STATE.md](PROJECT_STATE.md).

## Requirements

- Python >= 3.11
- Windows 11
- RimWorld 1.5.4063 with Harmony + RIMAPI (+ Royalty, Ideology, Biotech, Anomaly in isolated ModsConfig)
- Same PC as the game
- RIMAPI default URL: `http://127.0.0.1:8765` (live often uses `http://localhost:8765`)

## Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Optional extras: `openai`, `needle`, `rag`, `dev`.

Copy `.env.example` to `.env` and set paths/keys.

Dashboard UI (after checkout):

```bash
cd dashboard
npm install
npm run build
```

## Main commands

```bash
python -m rimplayer doctor
python -m rimplayer probe
python -m rimplayer run --no-ai
python -m rimplayer run --hybrid-ai --max-days 2
python -m rimplayer qualify intelligence
python -m rimplayer qualify intelligence-runtime
python -m rimplayer qualify pre50
python -m rimplayer dashboard
python -m rimplayer dashboard-check
python -m rimplayer report <run-id>
python -m rimplayer diagnose full
```

Top-level commands (11): `doctor`, `probe`, `observe`, `run`, `benchmark`, `report`, `dashboard`, `dashboard-check`, `qualify`, `diagnose`, `capabilities`.

`run` refuses unless the isolated session is `BOT_DISPOSABLE_TEST`. `qualify pre50` checks readiness only — it never starts the 50-day soak. `dashboard` is read-only against SQLite at `http://127.0.0.1:8787`.

Static references (not living status): `DASHBOARD_SPEC.md`, `UI_REDESIGN_NOTES.md`. Historical trackers live under `archive/pre_pod/2026-09-24/docs/tracking/`.
