# COLONY-INTELLIGENCE-01 / WAVE 1 Agent I — SHARED_CHANGE_REQUESTS
#
# Agent I made no edits to observer/state/loop/ledger/dashboard/grand_strategy.
# Coordinator: merge intelligence package __init__ exports across WAVE 1 agents.

## SCR-INTEL-I-001 — Observer STARTUP_ONCE mods/list
Poll `GET /api/v1/mods/list` once at FULL_STARTUP (or attach) and stash raw rows
on ColonyState (e.g. `state.mods` / GameContext) so DLC install flags are
OBSERVED without each collector calling transport.
Do not call `POST /api/v1/mods/configure` (ADMIN_FORBIDDEN / no god-mode).

## SCR-INTEL-I-002 — Package export merge
`src/rimplayer/intelligence/__init__.py` and `collectors/__init__.py` /
`models/__init__.py` are contested by parallel WAVE 1 agents. Re-export:
- Agent I: `collect_dlc_surfaces`, `collect_dlc_from_state`, `DlcSurfaces`, dossiers
- plus B/C/D/E/G symbols after each agent lands.
Do not drop sibling exports during merge.

## SCR-INTEL-I-003 — common.py Provenanced* / IntelModel (Agent G / C)
`models/economy.py` and `colony_systems.py` expect `ProvenancedFloat|Int|Str`,
`BottleneckKind`, `ReserveBand`, etc. on `models/common.py`. `local_map.py` /
`resources.py` expect `IntelModel` on common (or re-export from provenance).
Agent I did not invent those symbols — coordinator/Agent G should complete common.

## SCR-INTEL-I-004 — Grand/Commander DLC briefs (Agent K, WAVE 3)
Wire `DlcSurfaces` into GrandStartupBrief DLC section: posture DEFER when
availability is NOT_EXPOSED; never auto-progress (I105). Needle: immediate
constraint only (empty until ideology exposed).

## SCR-INTEL-I-005 — Live probes (WAVE 6, GET only)
If RIMAPI ever gains ideology/royalty/biotech/anomaly GETs, capture schemas
before upgrading matrix NOT_EXPOSED → AVAILABLE. Until then keep UNKNOWN.
Mechanitor (#117) / anomaly hediffs (#069): incidental GET probes only —
creatures/summary, map/pawns, buildings, colonist hediff DefNames — no mutation.
