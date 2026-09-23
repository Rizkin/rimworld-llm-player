# Needle optimization quality sample

- runtime: `REAL_LOCAL_AI_16L` layers=16
- median_ms: 739.2719999999999 (prior 20L 1913.2)
- p95_ms: 1051.43365 (prior 20L 4053.7)
- schema_valid_rate: 1.0
- mean_context_reduction_pct: 69.3717
- LoRA: DEFERRED

## 1. NORMAL_RIMWORLD-026

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Hold a wood buffer for the next roof
DEPENDENCY Research a survival weapon only after meals are stable
CONCERN bleed=1 downed=0
STATE day=12 food_days=8.00 pop=3 temp=31 bleed=1 downed=0 backlog=0 combat=0 medicine=0
PEOPLE Ellis: bruised unavailable; Otto: hungry unavailable
RECENT last:growing
RECENT last:rese
```

- selected_tool: `prioritize_power`
- confidence: 0.8752
- latency_ms: 936.937
- context_chars: 532
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 2. NORMAL_RIMWORLD-021

### Compact input
```
DOMAIN RESEARCH
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Research a survival weapon only after meals are stable
DEPENDENCY Hold a wood buffer for the next roof
CONCERN project=RecurveBow
STATE day=9 food_days=8.00 pop=3 temp=8 bleed=0 downed=0 backlog=0 combat=0 project=RecurveBow
PEOPLE Sable: bruised unavailable; Quin: hungry unavailable
RECENT last:constructing
RECENT last:res
```

- selected_tool: `prioritize_power`
- confidence: 0.9367
- latency_ms: 751.456
- context_chars: 528
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 3. NORMAL_RIMWORLD-048

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Keep the freezer above freezing
DEPENDENCY Research a survival weapon only after meals are stable
CONCERN bleed=1 downed=0
STATE day=10 food_days=1.50 pop=3 temp=16 bleed=1 downed=0 backlog=0 combat=0 medicine=0
PEOPLE Moss: hungry unavailable
RECENT last:growing
RECENT last:constructing
RECENT last:researching
```

- selected_tool: `prioritize_power`
- confidence: 0.587
- latency_ms: 771.162
- context_chars: 499
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 4. NORMAL_RIMWORLD-071

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Research a survival weapon only after meals are stable
DEPENDENCY Do not expand the dining room this epoch
CONCERN bleed=1 downed=0
STATE day=4 food_days=1.50 pop=3 temp=22 bleed=1 downed=0 backlog=0 combat=0 medicine=8
PEOPLE Cora: bruised unavailable; Kael: bruised unavailable; Moss: hungry unavailable
RECENT 
```

- selected_tool: `prioritize_power`
- confidence: 0.847
- latency_ms: 818.097
- context_chars: 556
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 5. NORMAL_RIMWORLD-079

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Keep medicine stocked for one wound each
DEPENDENCY Hold a wood buffer for the next roof
CONCERN bleed=1 downed=0
STATE day=12 food_days=8.00 pop=3 temp=8 bleed=1 downed=0 backlog=0 combat=0 medicine=8
PEOPLE Ellis: bruised unavailable; Dain: hungry unavailable
RECENT last:mining
RECENT last:constructing
RECENT 
```

- selected_tool: `prioritize_power`
- confidence: 0.5758
- latency_ms: 749.239
- context_chars: 512
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 6. NORMAL_RIMWORLD-023

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Keep medicine stocked for one wound each
DEPENDENCY Keep food above four days
CONCERN bleed=1 downed=0
STATE day=12 food_days=8.00 pop=3 temp=31 bleed=1 downed=0 backlog=0 combat=0 medicine=6
PEOPLE Cora: hungry unavailable; Nia: hungry unavailable
RECENT last:hauling
RECENT last:constructing
RECENT last:researc
```

- selected_tool: `prioritize_power`
- confidence: 0.6835
- latency_ms: 715.273
- context_chars: 504
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 7. NORMAL_RIMWORLD-076

### Compact input
```
DOMAIN RESEARCH
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Research a survival weapon only after meals are stable
DEPENDENCY Do not expand the dining room this epoch
CONCERN project=RecurveBow
STATE day=10 food_days=8.00 pop=3 temp=8 bleed=0 downed=0 backlog=0 combat=0 project=RecurveBow
PEOPLE Cora: bruised unavailable; Dain: bruised unavailable
RECENT last:growing
RECENT last:coo
```

- selected_tool: `prioritize_power`
- confidence: 0.7157
- latency_ms: 722.09
- context_chars: 528
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 8. NORMAL_RIMWORLD-039

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Hold a wood buffer for the next roof
DEPENDENCY Finish a bedroom for each colonist
CONCERN bleed=1 downed=0
STATE day=8 food_days=1.50 pop=3 temp=22 bleed=1 downed=0 backlog=0 combat=0 medicine=5
PEOPLE Cora: bruised unavailable; Reed: hungry unavailable; Sable: hungry unavailable
RECENT last:cooking
RECENT last
```

- selected_tool: `prioritize_power`
- confidence: 0.5168
- latency_ms: 757.132
- context_chars: 532
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 9. NORMAL_RIMWORLD-082

### Compact input
```
DOMAIN DEFENSE
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Keep the freezer above freezing
DEPENDENCY Do not expand the dining room this epoch
CONCERN hostiles=0 combat_capable=0
STATE day=7 food_days=3.00 pop=3 temp=8 bleed=0 downed=0 backlog=0 combat=0 hostiles=0
PEOPLE Cora: hungry unavailable
RECENT last:constructing
RECENT last:researching
RECENT last:mining
```

- selected_tool: `prioritize_power`
- confidence: 0.7375
- latency_ms: 544.313
- context_chars: 480
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 10. NORMAL_RIMWORLD-086

### Compact input
```
DOMAIN MEDICAL
SAFE bleed=1
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Keep medicine stocked for one wound each
DEPENDENCY Keep food above four days
CONCERN bleed=1 downed=0
STATE day=9 food_days=1.50 pop=3 temp=8 bleed=1 downed=0 backlog=0 combat=0 medicine=0
PEOPLE Asha: hungry unavailable; Glen: hungry unavailable
RECENT last:hauling
RECENT last:cooking
RECENT last:growing
```

- selected_tool: `prioritize_power`
- confidence: 0.9112
- latency_ms: 748.911
- context_chars: 494
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 11. NORMAL_RIMWORLD-051

### Compact input
```
DOMAIN RESEARCH
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Research a survival weapon only after meals are stable
DEPENDENCY Keep the freezer above freezing
CONCERN project=Smithing
STATE day=12 food_days=3.00 pop=3 temp=16 bleed=0 downed=0 backlog=0 combat=0 project=Smithing
PEOPLE Hana: bruised unavailable
RECENT last:mining
RECENT last:constructing
RECENT last:growing
```

- selected_tool: `prioritize_power`
- confidence: 0.8982
- latency_ms: 701.543
- context_chars: 489
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}

## 12. NORMAL_RIMWORLD-080

### Compact input
```
DOMAIN DEFENSE
HARD No recruitment until the food buffer is stable.
HARD Do not pursue hostiles away from the home area.
HARD Do not hoard wealth while floors are thin.
GOAL Research a survival weapon only after meals are stable
DEPENDENCY Hold a wood buffer for the next roof
CONCERN hostiles=0 combat_capable=0
STATE day=5 food_days=8.00 pop=3 temp=22 bleed=0 downed=0 backlog=0 combat=0 hostiles=0
PEOPLE Tess: bruised unavailable; Lark: hungry unavailable
RECENT last:growing
RECENT last:research
```

- selected_tool: `prioritize_power`
- confidence: 0.53
- latency_ms: 755.693
- context_chars: 522
- validation: {"schema_valid": true, "semantic_valid": true, "policy_valid": true, "empty": false}
