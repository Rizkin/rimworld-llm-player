# COLONY-INTELLIGENCE-01 / WAVE 1 Agent C — SHARED_CHANGE_REQUESTS
#
# Agent C primary work is new modules under intelligence/{models,collectors,analyzers}.
# Coordinator: apply only the items below to shared surfaces.

## SCR-INTEL-C-001 — Package `__init__.py` additive exports
Add (do not replace sibling agent exports):
- `collect_local_map`, `collect_map_resources`
- `LocalMapDossier`, `BaseSiteCandidate`, `ResourceDossier`, `ResourceCluster`
Current package `__init__` may only export Agent I DLC symbols after parallel writes.

## SCR-INTEL-C-002 — `models/__init__.py` additive exports
Export LOCAL_MAP / MAP_RESOURCES models alongside WORLD/DLC:
- `LocalMapDossier`, `BaseSiteCandidate`, `MapRegionSummary`, `RegionBounds`
- `ResourceDossier`, `ResourceCluster`, `ResourceCategorySummary`
- `ResourceAccessClass`, `ResourceBand` (already on `models.common`)

## SCR-INTEL-C-003 — `analyzers/__init__.py` merge (applied by Agent C)
Keep WORLD analyzers **and** map/resource analyzers:
- `analyze_topology`, `analyze_resources`, `map_fingerprint`, `planner_candidate_views`, `clear_topology_cache`
Do not revert to WORLD-only exports.

## SCR-INTEL-C-004 — `models/common.py` ProvenanceKind alias
Keep a single `ProvenanceKind = FieldProvenance` alias for Agent E compatibility.
Deduplicate any parallel-agent redefinitions.

## SCR-INTEL-C-005 — Observer / WorldCache (do NOT apply in Agent C)
No Observer changes required for topology (uses WorldCache terrain already fetched).
Optional later: persist a live `/map/ore` sample artifact for deposit labels (`NEEDS_PROBE`).
Never add unbounded `/map/plants` polling.
Never call `zone_validate` / builder check-zone from intelligence.

## SCR-INTEL-C-006 — Ledger (Agent J)
When persistence lands: store `map_candidate_regions` by fingerprint + candidate_id summaries
(not full cell grids). Resource dossier category bands are STRATEGIC_POLL refresh.

## SCR-INTEL-C-007 — map_analyst.py (do NOT fork)
`MapAnalyst` remains Day0 spatial candidates for ActionExecutor.
Intelligence `BaseSiteCandidate` is a separate strategic dossier; coordinator may later
ground Grand/Commander on intel candidates without deleting MapAnalyst.
