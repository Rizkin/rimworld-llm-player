# COLONY-INTELLIGENCE-01 — WAVE 1 Agent I report (§68)

```
AGENT:
I — DLC SURFACES (Ideology / Royalty / Biotech / Anomaly) — I001–I012, I101–I105

DOMAINS:
DLC (matrix #111–#121), PAWNS DLC character (#64–#69), TIME ritual deadlines (#134)

OBSERVABLE_FIELDS:
- DLC install flags from GET /api/v1/mods/list package_id (when mods payload supplied)
- insectoid_count from creatures/summary or ColonyState.raw_strategic (Anomaly proxy only)

DERIVED_FIELDS:
- ProgressionPosture default DEFER when detail surfaces NOT_EXPOSED (I104)
- auto_progress_disabled=True always (I105)
- Empty IdeologyConstraint / RoleAssignmentOpportunity / RitualOpportunity lists
  (structure ready; no invented contents)

UNAVAILABLE_FIELDS (remain null / NOT_EXPOSED — no fake data):
- Ideology: ideoligion, memes, precepts, roles, rituals, certainty, preferred xenotype,
  requirements, ritual cooldown (#111–#113, #64, #134)
- Royalty: titles, honor, permits, psylinks, psycasts, Empire relation, throne reqs (#114–#115, #65)
- Biotech: genes, xenotypes, pollution, waste, bandwidth (#116, #118–#119, #66)
- Anomaly: monolith progression, entities, containment, research, rituals, escape risk (#120–#121)
- Mechanitor/mechs: NEEDS_PROBE (#117, #67) — left null
- Anomaly hediff DefNames: NEEDS_PROBE (#69) — left null

LIVE_PROBES_REQUIRED:
- None executed this wave (offline-only)
- WAVE 6 GET-only if RIMAPI adds ideology/royalty/biotech/anomaly routes
- #117 mechanitor incidental: creatures/summary, map/pawns, buildings
- #069 anomaly hediffs on colonists/detailed (DefName capture only)

MODELS_ADDED:
- IdeologyDossier, IdeologyConstraint, RoleAssignmentOpportunity, RitualOpportunity
- RoyaltyDossier, BiotechDossier, AnomalyDossier
- DlcInstallStatus, DlcSurfaces, DlcId, ProgressionPosture

ANALYZERS_ADDED:
- none (collectors only; KB implications deferred until fields OBSERVED)

FILES_CHANGED:
  src/rimplayer/intelligence/models/dlc.py
  src/rimplayer/intelligence/collectors/dlc.py
  src/rimplayer/intelligence/models/__init__.py   (DLC exports + world/common)
  src/rimplayer/intelligence/collectors/__init__.py (DLC exports; merge note)
  src/rimplayer/intelligence/__init__.py          (Agent I package exports)
  tests/unit/test_intelligence_dlc.py
  artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_i.md
  artifacts/intelligence/AGENT_I_REPORT.md

SHARED_CHANGE_REQUESTS:
  artifacts/intelligence/SHARED_CHANGE_REQUESTS_wave1_agent_i.md
  SCR-INTEL-I-001 Observer mods/list STARTUP_ONCE
  SCR-INTEL-I-002 Package __init__ merge across WAVE 1 agents
  SCR-INTEL-I-003 common.py Provenanced*/IntelModel (Agent G/C ownership)
  SCR-INTEL-I-004 Grand/Commander DLC brief wiring (Agent K / WAVE 3)
  SCR-INTEL-I-005 Future GET probes before upgrading NOT_EXPOSED

TESTS_ADDED:
  tests/unit/test_intelligence_dlc.py (8 cases)

FOCUSED_TEST_RESULT:
PASS — 8 passed (pytest -q tests/unit/test_intelligence_dlc.py)

PERFORMANCE:
N/A offline; collector is O(mods rows + constant dossier fill); no RIMAPI calls

READY_FOR_MERGE:
true (new DLC modules + focused tests; __init__ merge needed by coordinator;
no observer/state/dashboard/grand edits applied)

REMAINING_GAPS:
- Ideology/Royalty/Biotech/Anomaly detail GETs absent → stay UNKNOWN until matrix upgrades
- mods/list not on ColonyState yet (SCR-I-001)
- Mechanitor + anomaly hediff incidental probes not run
- KB constraint implications (I005) deferred until precepts OBSERVED
- Parallel WAVE 1 agents racing package __init__ / common.py — coordinator merge required
```
