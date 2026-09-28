# ADR-V2_1-STEWARD-BILLS-01 — Steward ownership of bills / stock targets

| Field | Value |
| --- | --- |
| Status | **DEFERRED** — missing `CAPABILITY=VERIFIED_LIVE`, `READBACK`, and deterministic `PRECONDITIONS` (no workbench on the pinned saves). Meal bills / food stock targets additionally need a `food` thaw |
| Task | `V2_1-STEWARD-OWNERSHIP-ADR-01` (Phase 3A, docs only) |
| Parent rules | ADR-V2.1-004, ADR-V2.1-005 ("stock/bill targets", only after live proof), ADR-V2.1-006, spec §15 "Bills/stock", §16 A, §33, §39 |
| Ownership table | `docs/adr/STEWARD_OWNERSHIP_TABLE.md` §2.5 |
| Baseline | `main` @ `cd96173` |
| Phase 2 dependency | None blocking (capability fails first) |

## 1. Context

- **Day-0** adds `CookMealSimple` (Forever) when a stove exists and no bill is present, with a
  `building_id` query (`src/rimplayer/playbooks/crashlanded.py:204-234`, `P6_DAY0`).
- **Needle** `_increase_meal_production` adds the same bill **without** a `building_id` query
  (`src/rimplayer/planner/capability_router.py:168-186`, `P8`; known gap C-10 / `B-C10`).
- No bill or stock mutation exists in Series-4 or Gate B history (`MF/STEWARD_OPPORTUNITY_REPORT.json`
  "capability gap, not low demand"; `SS/PRODUCTION_RELIANCE.json` 0 uses).

## 2. Capability

| Capability | Status | Evidence |
| --- | --- | --- |
| `bill_update` / `bill_suspend` / `bill_delete` | **GAME_REJECTED** ×3 with the current DTO (`load_id`); RIMAPI requires `building_id` (+ `bill_id`) from the query | LP-03, `OF/LIVE_CHECKS.json`; `B-REQ-SHAPE-LATENT`; fix SS-FIX-06/09 **not authorized** |
| `bill_add` | ROUTE_PRESENT_UNVERIFIED; success path never exercised | 1C `bills` |
| Bill readback `GET /api/v1/buildings/bills?building_id` | never exercised: 0 work tables on the save (404 param missing) | 1C |
| `stockpile_update` (stock filters) | silent no-op: sends `allowed_item_*`, RIMAPI reads `add_item_*` / `remove_item_*` | `SS/EVIDENCE/DTO_SHAPE_SCAN.json`; `B-REQ-SHAPE-LATENT` |
| Readback spec | `bill_update` / `bill_suspend` / `bill_delete` / `stockpile_update` = none (`src/rimplayer/mutation_outcome.py:77-81`) | code |

## 3. Decision

| Condition | Result |
| --- | --- |
| CAPABILITY = VERIFIED_LIVE | **No** |
| CHANGE_POLICY explicitly allowed | Meal bills / food stock: **no** (`food` LOCKED). Non-food bills: NORMAL but unproven |
| READBACK available | **No** (never read live) |
| PRECONDITIONS deterministic | **No** (no workbench on `gateb_frozen_base` / `v21_base_manualprio` as recorded) |
| OWNER unambiguous | Day-0 (meal bill once) vs Needle (meal bill without building target) |

## 4. Ownership answers (§33)

| Question | Answer |
| --- | --- |
| Who owns it today? | Day-0 (first meal bill), Needle (meal bill, broken target) |
| Is the domain locked? | Meal bills and food stock targets: yes (`food`). Other bills: no |
| Can the Steward act? | No — the routes fail loudly or silently today |
| Who vetoes? | Would be Day-0 / Needle for meal bills; food reflex / production food chain for food stock |
| How is override leased? | Would be a Steward-local `(building_id, bill_id)` lease: a bill edited by anyone else is not re-edited |
| What readback proves effect? | None today; would be `GET /api/v1/buildings/bills?building_id` showing the bill's count / suspended state |
| What causes rollback? | (when admitted) bill count / suspend oscillation, edits on bills the Steward did not create, `NO_EFFECT` |

## 5. Required before re-evaluation

1. SS-FIX-06 / SS-FIX-09 (bill DTO wire names, `stockpile_update` field names) under their own GO.
2. A live probe on a save that has a workbench: add → read → update → read → suspend → read → remove,
   each `VERIFIED_EFFECT`, restored.
3. Scope split: non-food bills (NORMAL) may be re-evaluated after 1–2; meal bills and food stock targets
   need a `food` thaw scoped to "Steward sets meal-bill counts / food stock targets", including the
   interplay with the food reflex and the production food chain.
4. Resolve the Needle meal-bill building-target gap (C-10, `hierarchy` LOCKED) or declare Needle out of
   bill ownership.
