# P50 Worktree Setup

Created by **P50-CONTRACT-00**. Feature work for P50-01..04 runs offline in sibling worktrees. Live RIMAPI is intentionally unreachable from these envs.

## Layout

| Lane | Branch | Worktree path | Runtime root | Dashboard port |
|------|--------|---------------|--------------|----------------|
| Integration | `p50/integration` | `D:\Rim_worldplayer` | `runtime/p50_00/` | default / as needed |
| P50-01 | `p50/01-intelligence-runtime` | `D:\Rim_worldplayer-p50-01` | `runtime/p50_01/` | fixture UI **8781** if needed |
| P50-02 | `p50/02-strategic-quality` | `D:\Rim_worldplayer-p50-02` | `runtime/p50_02/` | — |
| P50-03 | `p50/03-survival-closure` | `D:\Rim_worldplayer-p50-03` | `runtime/p50_03/` | — |
| P50-04 | `p50/04-command-center-truth` | `D:\Rim_worldplayer-p50-04` | `runtime/p50_04/` | dashboard **8784** |

Relative `Settings` paths resolve per-cwd, so each worktree’s `runtime/p50_0X/` is naturally isolated.

## Per-worktree directories

```
runtime/p50_0X/
  data/          # RIMWORLD_SAVEDATA_DIR
  logs/
  tmp/
  rimplayer.sqlite3   # created on first run; path set in .env (gitignored)
```

## `.env` (gitignored)

Each worktree has a local `.env` (not committed) with at least:

```
RIMAPI_URL=http://127.0.0.1:18765
RIMPLAYER_DB=runtime/p50_0X/rimplayer.sqlite3
RIMWORLD_SAVEDATA_DIR=runtime/p50_0X/data
```

`18765` is an **unreachable sentinel** so offline agents cannot hit live RIMAPI (`8765`).

P50-04 may also set dashboard bind/port to **8784**. P50-01 fixture UI, if used, binds **8781**.

Copy from `.env.example` and override the isolation keys; never commit secrets or live API keys into worktrees’ tracked files.

## Agent note

Coordinator creates worktrees only. Other Cursor agents should open the absolute worktree path themselves (`move_agent_to_root` is operator/agent choice — not done by CONTRACT-00).

## Standing freezes

- Combat: FROZEN_PASS (regression only)
- Semantic RAG: FROZEN_OFF
- Gate 9B: untouched
- No soak / no live qualification in worktrees

## Dual env on integration tree

- `.env` — live-oriented (from `.env.example`; may point at `http://localhost:8765`). Used for serial live phases only.
- `.env.p50` — offline sentinel (`http://127.0.0.1:18765`, `runtime/p50_00/`). Prefer this for offline coordinator work.

Feature worktrees (p50-01..04) use sentinel `.env` only.
