# COLONY-INTELLIGENCE-01 / WAVE 1 Agent E (PAWNS) — SHARED_CHANGE_REQUESTS
#
# Agent E made no edits to shared runtime modules (observer/state/loop/ledger/…).
# Coordinator: accept new intelligence/models + collectors only.

## SCR-INTEL-E-001 — Inventory GET probe (equipment / apparel)
Matrix #60–#61 NEEDS_PROBE. Documented GET-only inventory routes exist but are not
in Observer strategic polls and were not present on v2 detailed wrap.
Request (GET only, documented query params only — never guess bare 404 routes):
- Capture live schema for `/api/v1/colonist/inventory` and/or `/api/v1/pawns/inventory`
  with the query shape from bundled requests/Bruno (do not invent query keys).
- Optionally `/api/v1/outfits` for apparel policy labels.
- If schema verified: add to STRATEGIC_ROUTES (or event-driven refresh) and merge into
  flattened pawn rows under `equipment` / `apparel` lists.
- Until then PawnDossier.equipment/apparel stay null + Provenance UNKNOWN.

## SCR-INTEL-E-002 — Opinions / friend-rival edges
Matrix #63 PARTIAL. `social_info.direct_relations` covers Parent/Lover/Bond.
Friend/rival need GET `/api/v1/pawns/opinions` (documented query only).
- Probe once; if usable, feed RelationshipGraph edges with relation_kind friend/rival.
- Mutation POSTs for relations remain forbidden.

## SCR-INTEL-E-003 — Backstories probe
Matrix #48 NEEDS_PROBE. Absent from v2 `detailes`. Candidates:
`/api/v1/colonists/detailed` (v1 wrap), `/api/v1/colonist/detailed`, `/api/v1/pawns/details`
— bare routes 404 per colonist_schema; only probe with documented query.
Leave PawnDossier.backstories null until verified.

## SCR-INTEL-E-004 — Ledger pawn_dossiers table (Agent J)
Defer to WAVE 2 persistence: additive `pawn_dossiers` + observation_tick/provenance.

## SCR-INTEL-E-005 — Do not decode WorkTags bitflags yet
`disabled_work_tags` ints are stored as observed on skills/traits. Do not invent
RimWorld WorkTags enum mapping without a live/def probe confirming bit meanings.
Incapabilities currently DERIVED only from `work_priorities.is_totally_disabled` and
skill permanently/totally_disabled flags.

## SCR-INTEL-E-006 — Shared models.common reconciliation (applied by Agent E)
Parallel WAVE 1 agents left `models/common.py` incomplete vs C/G imports
(`ProvenancedFloat`, `BottleneckKind`, `ResourceBand`, `IntelModel`, …).
Agent E extended `common.py` additively so package imports resolve. Coordinator
should treat this as the shared WAVE 1 common baseline; further enum additions
belong here, not forked per-agent helpers.
