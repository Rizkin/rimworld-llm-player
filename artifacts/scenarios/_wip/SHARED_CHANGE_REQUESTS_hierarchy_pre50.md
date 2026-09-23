# SHARED_CHANGE_REQUESTS — hierarchy / dialog / RAG (PRE50 Track H)

Track H ownership (Wave 1 offline): `qualification/hierarchy.py`, `blocking_dialog/*`,
focused hierarchy/dialog/RAG unit tests. Live hierarchy smoke + dialog live deferred to
coordinator Gate 3. No Gate 9B. No 50-day. `cab98cb4` is never PASS evidence.

## Done offline (owned files)

- Hierarchy `_evaluate` now requires: `planner_decisions > 0`, Grand+Commander SHADOW
  retrieval rows, Needle inject count 0, no orphan pause (`pause > resume`), and rejects
  run ids prefixed `cab98cb4` (`HISTORICAL_FAIL_RUN_NOT_PASS_EVIDENCE`).
- Qualify hierarchy phase forces smoke RAG: Grand/Commander SHADOW, Needle OFF,
  `rag_vector_enabled=False` (does not rely on `.env`).
- `dialog_speed_resume_allowed(...)` helper in `blocking_dialog/manager.py` encoding H029.
- RED/GREEN unit coverage in `tests/unit/test_hierarchy_pre50.py` (+ dialog resume test).

## Shared requests (coordinator only)

### 1. `loop.py` — use `dialog_speed_resume_allowed` before dialog-resume `set_speed`

Current logic at the dialog-resume branch already checks `other_pause_owner` (Grand /
Commander / lifecycle). Request: call
`dialog_speed_resume_allowed(held_pause=..., blocks_planning=..., still_blocking=...,
other_pause_owner=...)` so the predicate is single-sourced with the unit tests.

Do not change pause ownership semantics — only centralize the guard.

### 2. `cli.py` — align `cmd_smoke_hierarchy` with qualify evaluation

`python -m rimplayer smoke hierarchy` must:

- Force `AiMode.HYBRID` (already) **and** `smoke_rag_settings()` (SHADOW/SHADOW/OFF +
  vector false).
- After `loop.run`, count `planner_decisions`, Grand/Commander SHADOW `rag_retrievals`,
  and reject PASS if `is_disqualified_pass_evidence(run_id)`.
- Prefer calling `qualification.hierarchy._evaluate` (or shared metrics builder) so CLI
  smoke and qualify hierarchy cannot diverge.

### 3. `config.py` (optional, PRE50 policy) — default `rag_vector_enabled=False`

`.env.example` still has `RAG_VECTOR_ENABLED=true`. PRE50 plan keeps vector OFF.
Recommend flipping Settings default + example to `false` so lexical SHADOW cannot
accidentally wire a vector index. Hierarchy smoke already forces false via
`smoke_rag_settings()` once request #2 lands.

### 4. Qualification-only known-dialog fixture (H026) if live P007 needs inject

Live naming already uses natural `Dialog_NamePlayerFactionAndSettlement`. For a
**deterministic INFO letter** microcheck (detect → close → gone → resume only if dialog
owns pause), add a RimPlayerBridge / `rimplayer-test` window inject used only by
`qualify dialogs` / Gate-3 harness — never allowlisted on `ActionExecutor`, never exposed
to Needle/cloud.

If live P007 can reuse natural naming + offline INFO fixtures, skip this inject.

## Not requested

- No `combat.py` / combat-wave edits.
- No Gate 9B / soak50 / survival-pack rerun from Track H.
- No ACTIVE RAG, no Needle RAG, no vector ON.
- No edits to shared files from this agent.

## Live deferred (Gate 3)

- H003–H018 hierarchy smoke (cloud preflight, hybrid, 3-day bound, Day-0, persist
  Grand/Commander/Needle, shared pause).
- H027/H028 live dialog microchecks (P007/P008).
- Artifacts: `artifacts/pre50/HIERARCHY_LIVE_REPORT.json`, `DIALOG_LIVE_REPORT.json`.
