ARCHIVED TRACKER — current state is PROJECT_STATE.md

# Needle tool matrix

PENDING-04 catalogue closure. Unrouted tools stay registered in `SEMANTIC_REGISTRY` but are never offered to Needle.

- Registered: **93**
- Presented-eligible (routed + complete path): **18**
- Candidate set size: normal 4–8, complex ≤10
- Always offered: `hold_current_plan`
- Preferred meta: `mark_objective_blocked`, `request_strategic_review`
- Invariant: `unrouted_visible_to_Needle = 0`
- DUPLICATE aliases are registered but **not presented** (one concept = one name)
- `increase_meal_production` / `prioritize_food_infrastructure` hidden until `bill_add` accepts `building_id` (C-10)

## Classification legend

| Class | Meaning |
| --- | --- |
| PRODUCTION_READY | Routed, validator→router→ActionIntent→executor path complete; may be presented |
| DUPLICATE | Legacy alias of a newer tool; registered, never presented |
| UNROUTED | Registered stub; router returns []; never presented |
| DEPRECATED | Legacy underspecified tool; unrouted; never presented |
| FUTURE | DLC-domain stub; unrouted; never presented |
| OFFLINE_ONLY | Offline-exercised without live executor certification (none today) |
| UNSAFE | Must not be offered (none today) |
| HIDDEN_BROKEN | Capability path incomplete/broken; hidden from Needle until fixed |

## Matrix

| tool | domain | registered | currently presented | validator | router | ActionIntent | executor capability | verification | offline test | live evidence | production eligible | class |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `expand_crops` | FOOD | yes | eligible (retrieval) | yes | capability_router | growing_zone_create + set_work_priority | AllowedMutation `growing_zone_create` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `change_crop_mix` | FOOD | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `increase_meal_production` | FOOD | yes | no | legal name only | stub `[]` | - | AllowedMutation `bill_add` (no building_id query) | - | test_defect_reaudit | none | no | HIDDEN_BROKEN |
| `start_hunting` | FOOD | yes | eligible (retrieval) | yes | capability_router | safe_hunt + set_work_priority | AllowedMutation `safe_hunt` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `reduce_food_consumption_pressure` | FOOD | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `increase_food_stockpile` | FOOD | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `protect_food_supply` | FOOD | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `rebalance_work` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `protect_critical_specialist` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `assign_backup_role` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `reduce_low_value_work` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `increase_hauling` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `increase_cleaning` | LABOUR | yes | eligible (retrieval) | yes | capability_router | set_work_priority | AllowedMutation `set_work_priority` | verification.py | test_semantic_tools | none | yes | PRODUCTION_READY |
| `hold_current_plan` | META | yes | eligible (retrieval) | yes | META_NOOP | (meta noop — no ActionIntent) | n/a | n/a | test_semantic_tools | none | yes | PRODUCTION_READY |
| `mark_objective_blocked` | META | yes | eligible (retrieval) | yes | META_NOOP | (meta noop — no ActionIntent) | n/a | n/a | test_semantic_tools | none | yes | PRODUCTION_READY |
| `request_strategic_review` | META | yes | eligible (retrieval) | yes | META_NOOP | (meta noop — no ActionIntent) | n/a | n/a | test_semantic_tools | none | yes | PRODUCTION_READY |
| `request_grand_review` | META | yes | eligible (retrieval) | yes | META_NOOP | (meta noop — no ActionIntent) | n/a | n/a | test_semantic_tools | none | yes | PRODUCTION_READY |
| `prioritize_treatment` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_doctor_coverage` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_medical_beds` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `conserve_medicine` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `isolate_medical_risk` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_patient_workload` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `expand_shelter` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `build_bed_capacity` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_storage` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_workshop` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_hospital` | MEDICAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_construction_scope` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_repairs` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `strengthen_defense` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_firing_positions` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `create_fallback_position` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_weapon_readiness` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_armor` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_exposure` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prepare_for_threat` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_generation` | POWER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_storage` | POWER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_power_load` | POWER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `add_power_redundancy` | POWER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_power_repairs` | POWER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `change_research_priority` | RESEARCH | yes | eligible (retrieval) | yes + allowlist | capability_router | set_research | AllowedMutation `set_research` | verification.py | test_defect_reaudit | none | yes | PRODUCTION_READY |
| `accelerate_current_research` | RESEARCH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_survival_tech` | RESEARCH | yes | eligible (retrieval) | yes + allowlist | capability_router | set_research | AllowedMutation `set_research` | verification.py | test_defect_reaudit | none | yes | PRODUCTION_READY |
| `prioritize_industry_tech` | RESEARCH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_military_tech` | RESEARCH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_component_production` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_weapon_production` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_apparel_production` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `increase_material_processing` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_production_backlog` | PRODUCTION | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prepare_recruitment` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `pause_recruitment` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_candidate` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_prisoner_conditions` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `release_low_value_prisoner` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `protect_key_pawn` | RECRUITMENT | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `reduce_work_pressure` | MOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_recreation` | MOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_sleep_conditions` | MOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `improve_dining` | MOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `address_urgent_mood_risk` | MOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prepare_trade_goods` | TRADE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `preserve_silver` | TRADE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_resource_purchase` | TRADE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `prioritize_equipment_purchase` | TRADE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `liquidate_surplus` | TRADE | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | UNROUTED |
| `advance_royalty_goal` | ROYALTY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `prepare_royal_requirements` | ROYALTY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `prioritize_psycast_development` | ROYALTY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `prepare_ritual` | IDEOLOGY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `resolve_ideology_pressure` | IDEOLOGY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `improve_ideology_facilities` | IDEOLOGY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `advance_mechanitor_goal` | BIOTECH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `improve_mech_capacity` | BIOTECH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `advance_gene_goal` | BIOTECH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `prepare_biotech_infrastructure` | BIOTECH | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `increase_containment` | ANOMALY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `reduce_anomaly_risk` | ANOMALY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `advance_anomaly_research` | ANOMALY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `prepare_anomaly_response` | ANOMALY | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | FUTURE |
| `choose_research_goal` | RESEARCH | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `set_expansion_posture` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | DEPRECATED |
| `set_labour_emphasis` | LABOUR | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `set_food_buffer_target` | FOOD | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | DEPRECATED |
| `prioritize_defenses` | DEFENSE | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `prioritize_power` | POWER | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `prioritize_temperature_control` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `prioritize_food_infrastructure` | FOOD | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `prioritize_base_expansion` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `delay_expansion` | SHELTER | yes | no | legal name only | stub `[]` | - | - | - | test_defect_reaudit | none | no | DUPLICATE |
| `set_risk_posture` | GENERAL | yes | no | legal name only | stub `[]` | - | - | - | none | none | no | DEPRECATED |

## Counts by class

| Class | Count |
| --- | --- |
| DEPRECATED | 3 |
| DUPLICATE | 8 |
| FUTURE | 14 |
| HIDDEN_BROKEN | 1 |
| PRODUCTION_READY | 18 |
| UNROUTED | 49 |

## Invariant

```text
presented_to_Needle
→ validator exists
→ router exists
→ ActionIntent exists (or META noop)
→ executor/capability path exists (or META noop)

unrouted_visible_to_Needle = 0
DUPLICATE aliases not presented
```

Retrieval: `src/rimplayer/planner/tool_retrieval.py`. Native Needle `tools=` catalogue: `NEEDLE_CATALOGUE_TOOLS` in `src/rimplayer/planner/tools.py`.
