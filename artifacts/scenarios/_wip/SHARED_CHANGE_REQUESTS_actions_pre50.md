# SHARED_CHANGE_REQUESTS — essential actions (PRE50 Track G)

Track G ownership: offline `ACTION_CERTIFICATION.json` only. No production code edits this wave. Combat FROZEN. Gate 9B untouched.

Certification artifact: `artifacts/pre50/ACTION_CERTIFICATION.json` (PARTIAL — live bill/equip deferred).

## Evidence reused (do not re-run)

| Capability | Status | Artifact |
| --- | --- | --- |
| draft on/off | EFFECT_VERIFIED | `artifacts/scenarios/20260923T121015Z/survival-pack/combat/` (FROZEN) |
| medical_tend | EFFECT_VERIFIED | `artifacts/scenarios/20260923T064242Z/medical/` |
| pause/speed/save/forbidden/stockpile/growing/blueprint/research/work_priority/goto | LIVE | `artifacts/diagnostic/20260923T033727Z/10_actions/` |
| harvest/hunt | OFFLINE only | food pack zero designations — Track B |
| seek_temperature_safety | LIVE_PENDING | temperature pack blocked — Track C |
| toggle_building_power | OFFLINE | production emits; power detect miss — Track A |
| equip | LIVE_PENDING | combat emits; diagnostic NOT_TESTABLE — **P006** |
| bill_add | DEAD_PATH | allowlist gap — **shared fix then optional P005** |

## Shared requests (coordinator)

### 1. `authorization.py` + `models.py` — bill_add building target (blocks cook bills)

**Fact:** `AllowedMutation` for `POST /api/v1/buildings/bills/add` has `request_model=BillAddRequest` and **`query_model=None`**. Live/playbook intents pass `query.building_id` (see `playbooks/crashlanded.py`, `qualification/actions.py`). Authorize rejects unknown query → permanent DEAD_PATH. `production.py` correctly refuses to emit bills until this is fixed.

**Request (coordinator / shared-file owner):**

1. Add a strict DTO, e.g. `BillAddQuery`, with **`building_id: StrictInt`** (or the exact live query key confirmed from Bruno/docs — do not invent alternate names). Prefer integer IDs per project rules.
2. Register it as `query_model` on the existing `bill_add` `AllowedMutation`.
3. Keep `BillAddRequest` `extra="forbid"`; no god-mode fields.
4. After merge: focused unit test that `authorize(..., semantic="bill_add", query={"building_id": N}, body={recipe...})` succeeds and unknown query keys fail.
5. Do **not** expose raw routes to Needle/cloud.

**Then (still coordinator live):** P005 once — qualification may place a stove (G010); production/playbook `bill_add` via ActionExecutor (G011); GET bill/buildings readback (G012); harness must not create cooked meals (G013).

**Not requested from Track G:** un-hiding Needle `increase_meal_production` (C-10) until P005 EFFECT_VERIFIED.

### 2. No combat / executor / observer patches from Track G

- Combat frozen — equip live check is **P006 only** (qual may place weapon; ActionExecutor `equip_generic_job`; equipment readback). Do not edit `combat.py`.
- Observer scoped plants remain Track B / prior food SHARED_CHANGE_REQUESTS — Track G does not duplicate that patch.

## Live microchecks for coordinator (section 9)

| ID | When | Pass criteria |
| --- | --- | --- |
| P005 | After shared bill_add query allowlist | stove present → bill create/update → read confirms bill → no harness cook |
| P006 | Anytime (equip used by combat) | unequipped pawn + known weapon → equip via ActionExecutor → equipment readback changes |

## Not requested

- Gate 9B, normal Ludeon profile, vector RAG, combat unfreeze.
- Full `pytest -q` (Track G ran focused: `test_c10_meal_bill_tools_hidden_while_bill_add_rejects_building_id`, `test_autopilot` — PASS).
- Treating HTTP 200 / priority SUCCESS as harvest/hunt/bill EFFECT.
