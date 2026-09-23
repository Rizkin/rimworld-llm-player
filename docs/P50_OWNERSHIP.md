# P50 Ownership & SCR Protocol

## Ownership table

| Lane | Branch / worktree | Owns (write) | Must not write |
|------|-------------------|--------------|----------------|
| **P50-01** INTELLIGENCE-RUNTIME | `p50/01-intelligence-runtime` → `D:\Rim_worldplayer-p50-01` | `src/rimplayer/intelligence/**` (except analyzers claimed by 02), `tests/intelligence/runtime/**`, artifacts under `artifacts/pre50/intelligence_runtime/` | `loop.py`, `observer.py`, `state.py`, `ledger.py`, `config.py`, `combat.py`, `dashboard/**`, survival modules |
| **P50-02** STRATEGIC-QUALITY | `p50/02-strategic-quality` → `D:\Rim_worldplayer-p50-02` | `src/rimplayer/intelligence/analyzers/**`, `tests/intelligence/quality/**`, `tests/strategy_eval/**`, `artifacts/pre50/strategic_quality/` | Integrator files, survival, dashboard, combat |
| **P50-03** SURVIVAL-CLOSURE | `p50/03-survival-closure` → `D:\Rim_worldplayer-p50-03` | `production.py` (food/power paths), `power.py`, `temperature_safety.py`, survival scenario flows, `tests/survival/**`, `artifacts/pre50/survival/` | `combat.py` (FROZEN), intelligence core runtime, dashboard app |
| **P50-04** COMMAND-CENTER-TRUTH | `p50/04-command-center-truth` → `D:\Rim_worldplayer-p50-04` | `dashboard/**`, `src/rimplayer/dashboard/**`, dashboard tests, `artifacts/pre50/dashboard/` | Controller loop mutations, combat, intelligence collectors |
| **Integration** | `p50/integration` in `D:\Rim_worldplayer` | Merge + apply SCRs; pairwise tests; `FROZEN.json` / task board updates | Feature work that belongs in 01–04 |

### Integrator-only (never edited in parallel worktrees)

- `src/rimplayer/loop.py`
- `src/rimplayer/observer.py`
- `src/rimplayer/state.py`
- `src/rimplayer/ledger.py`
- `src/rimplayer/config.py`
- Shared models / migrations that cross lanes
- `src/rimplayer/combat.py` — **FROZEN** (regression only)

### Standing rules

- Only `ActionExecutor` may call RIMAPI mutation endpoints.
- Intelligence / dashboard / planners emit intents or read-only views only.
- Live RIMAPI is unreachable from worktree `.env` sentinels (see `docs/P50_WORKTREE_SETUP.md`).

---

## SCR format (Shared Change Request)

Drop files in `artifacts/pre50/scr/` named:

`SCR-P50-<NN>-<short-slug>.md`

Example: `SCR-P50-01-loop-intelligence-hooks.md`

### Required sections

1. **ID / title**
2. **Author lane** (P50-01..04)
3. **Contract impact** — which frozen interfaces change (or “none”)
4. **Files to touch** — exact paths under integrator ownership
5. **API / schema diff** — additive columns, new fields, enums
6. **Apply steps** — ordered, small
7. **Tests** — offline tests the integrator must run after apply
8. **Rollback** — how to revert safely
9. **Dependencies** — other SCRs that must land first

Integrator applies SCRs only on `p50/integration` during Phase 2. Authors do not merge their own SCRs into integrator files in feature worktrees.

Template: `artifacts/pre50/scr/README.md`
