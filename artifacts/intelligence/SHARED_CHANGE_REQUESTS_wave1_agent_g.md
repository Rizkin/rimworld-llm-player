# COLONY-INTELLIGENCE-01 / WAVE 1 Agent G — SHARED_CHANGE_REQUESTS
#
# Agent G made no edits to shared runtime modules (observer/state/loop/ledger/etc.).
# Coordinator: apply only if accepted; do not treat as done by Agent G.

## SCR-INTEL-G-001 — Surface colony_wealth onto ColonyState
Observer `_apply_fast` reads `/api/v1/game/state` but does not copy `colony_wealth`.
Intel collector already falls back to `raw_fast["/api/v1/game/state"].colony_wealth` (live-proven)
and `resources.wealth` when present. Prefer an explicit `ColonyState.colony_wealth: float | None`
(or `resources["wealth"]` from game/state) so Grand/dossier/dashboard share one path.
No mutation; GET-only.

## SCR-INTEL-G-002 — Poll storages/summary (capacity)
Matrix #88 PARTIAL: `GET /api/v1/resources/storages/summary` is listed but not in
`STRATEGIC_ROUTES`. Add GET-only poll (with map_id if required) after live schema probe.
Do not invent capacity from zone counts alone.

## SCR-INTEL-G-003 — Wealth category breakdown live probe
Matrix #124 NEEDS_PROBE: confirm whether game/state or resources/summary exposes wealth
category allocation. If not exposed, leave UNKNOWN (already the intel default).

## SCR-INTEL-G-004 — time-assignments / outfits (Agent H / later)
Schedules (#94) and outfits (#91) remain NEEDS_PROBE / PARTIAL — owned by Agent H for
schedules/policies; Agent G left UNKNOWN stubs. No policy mutation unless allowlisted.

## SCR-INTEL-G-005 — Ledger wealth history (Agent J)
Wealth delta / growth (matrix #123) needs WAVE 2 snapshot persistence. Collector accepts
optional `previous_wealth=` until store exists.
