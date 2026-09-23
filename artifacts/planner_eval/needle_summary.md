# Needle eval

runtime=heuristic
count=12
schema_valid_rate=1.0
legal_tool_rate=1.0
tool_correct_rate=1.0
empty_call_rate=0.0
p95_latency_ms=0.047
confidence_cutoff=None
ok=True

Live escalation still has no hardcoded Needle confidence cutoff.

- critical_food: tools=['prioritize_food_infrastructure'] correct=True latency_ms=0.071
- stable_food_idle_research: tools=['choose_research_goal'] correct=True latency_ms=0.044
- winter_approaching: tools=['prioritize_temperature_control'] correct=True latency_ms=0.034
- low_power: tools=['prioritize_power'] correct=True latency_ms=0.032
- injured_workforce: tools=['delay_expansion'] correct=True latency_ms=0.027
- construction_overload: tools=['delay_expansion'] correct=True latency_ms=0.031
- research_overload: tools=['choose_research_goal'] correct=True latency_ms=0.028
- weak_defense: tools=['prioritize_defenses'] correct=True latency_ms=0.047
- wood_scarcity: tools=['delay_expansion'] correct=True latency_ms=0.039
- farming_impossible: tools=['prioritize_temperature_control'] correct=True latency_ms=0.035
- thermal_emergency_recovering: tools=['choose_research_goal'] correct=True latency_ms=0.036
- post_raid_recovery: tools=['delay_expansion'] correct=True latency_ms=0.042
