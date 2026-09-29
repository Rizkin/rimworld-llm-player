# Actionability mapping (commitments act)

Source of truth: `docs/adr/ADR-V2_1-HIERARCHY-THAW-03.md` §4.5, implemented in
`src/rimplayer/commitments/actionability.py`. Build: RIMAPI 1.10.0 DLL `daa5163c…7304`; save
`v21_base_manualprio`.

| Objective (predicate) | Action path (Needle tool → intent) | Evidence | Actionable |
| --- | --- | --- | --- |
| `workforce.work_type_covered:W` | `rebalance_work{emphasis=W}` / `assign_backup_role{role=W}` → `set_work_priority(W, 2)`; plus fixed-work tools whose routed work is W (`protect_critical_specialist` / `reduce_food_consumption_pressure` → Cooking; `increase_hauling` / `increase_food_stockpile` / `protect_food_supply` → Hauling) | `set_work_priority` VERIFIED_EFFECT (ranked, manual mode, outcome-fixes addendum). The 0→n enable sub-case (`work_type_toggle`) is ROUTE_PRESENT_UNVERIFIED | only when the observed mode is MANUAL_OBSERVED. A linked VERIFIED_EFFECT in the run is the first live toggle evidence; repeated failures → BLOCKED `ACTION_PATH_INEFFECTIVE` |
| `research.any_target_active` | `change_research_priority{project ∈ allowlist}` / `prioritize_survival_tech` → `set_research` | VERIFIED_LIVE (both modes) | when the research allowlist is non-empty |
| `logistics.no_forbidden_food` | none: no Needle tool routes `set_forbidden` (unforbid is owned by food/day-0/equip, locked) | — | no (`NO_VERIFIED_ACTION_PATH`) |
| `food.days_at_least:*` | indirect only (crop/hunt labour, `growing_zone_create`, `safe_hunt` SUBMITTED_UNVERIFIED) | — | no |
| `food.meals_at_least:*` | `bill_add` GAME_REJECTED / unrouted | — | no |
| `medical.medicine_at_least:*` | none | — | no |
| `population.none_downed` | tend / bed-rest are medical-reflex writes, not Needle | — | no |

Rules:

- Candidates with no verified path are not offered to the Council; they are recorded as exclusions
  with reason `NO_VERIFIED_ACTION_PATH`.
- A commitment that is already open and loses its path (for example, the work mode is no longer
  manual) moves to BLOCKED `NO_VERIFIED_ACTION_PATH: <detail>`; it is not silently EXPIRED.
- After 3 linked NO_EFFECT / GAME_REJECTED outcomes and 0 VERIFIED_EFFECT, the commitment moves to
  BLOCKED `ACTION_PATH_INEFFECTIVE` (sticky).

Operator flag: work coverage counts as actionable because `set_work_priority` has VERIFIED_EFFECT on
this build and mode. Enabling a work type from 0 (the 0→n sub-case) has no live evidence yet. The
run records whether linked 0→n writes verify.
