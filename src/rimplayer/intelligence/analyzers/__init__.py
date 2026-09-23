"""Intelligence analyzers (WAVE 1–2 multi-agent merge surface).

Prefer leaf imports when mid-merge. Additive exports only — do not drop sibling agents.
"""

from __future__ import annotations

from rimplayer.intelligence.analyzers.calendar import (
    analyze_calendar,
    analyze_policies,
    analyze_schedules,
    commander_deadline_list,
    needle_near_term_deadlines,
)
from rimplayer.intelligence.analyzers.construction import (
    analyze_construction,
    annotate_deferred_reasons,
    deferred_reason_code,
    derive_expansion_phase,
    explain_portfolio,
    planner_construction_view,
    portfolio_collective_cost,
)
from rimplayer.intelligence.analyzers.defense import analyze_defense, planner_defense_view
from rimplayer.intelligence.analyzers.dlc import analyze_dlc_semantics
from rimplayer.intelligence.analyzers.human_capital import (
    analyze_human_capital,
    build_capability_matrix,
    build_development_plans,
    derive_recruitment_needs,
    evaluate_recruit_candidates,
    explain_colony_role_fitness,
    explain_role_fitness,
    marginal_recruit_value,
    score_role_fitness,
)
from rimplayer.intelligence.analyzers.resources import analyze_resources
from rimplayer.intelligence.analyzers.synthesis import synthesize
from rimplayer.intelligence.analyzers.topology import (
    analyze_topology,
    apply_geothermal_power_scores,
    clear_topology_cache,
    map_fingerprint,
    planner_candidate_views,
)
from rimplayer.intelligence.analyzers.wildlife import analyze_wildlife_strategy
from rimplayer.intelligence.analyzers.world import (
    approximate_world_distance,
    assess_caravan_readiness,
    derive_nearby_settlements,
    derive_world_summaries,
    evaluate_quest,
    evaluate_quests,
    faction_posture_from_observed,
    faction_summary_from_goodwill,
    grand_quest_posture,
)

__all__ = [
    "analyze_calendar",
    "analyze_construction",
    "analyze_defense",
    "analyze_dlc_semantics",
    "analyze_human_capital",
    "analyze_policies",
    "analyze_resources",
    "analyze_schedules",
    "analyze_topology",
    "analyze_wildlife_strategy",
    "annotate_deferred_reasons",
    "apply_geothermal_power_scores",
    "approximate_world_distance",
    "assess_caravan_readiness",
    "build_capability_matrix",
    "build_development_plans",
    "clear_topology_cache",
    "commander_deadline_list",
    "deferred_reason_code",
    "derive_expansion_phase",
    "derive_nearby_settlements",
    "derive_recruitment_needs",
    "derive_world_summaries",
    "evaluate_quest",
    "evaluate_quests",
    "evaluate_recruit_candidates",
    "explain_colony_role_fitness",
    "explain_portfolio",
    "explain_role_fitness",
    "faction_posture_from_observed",
    "faction_summary_from_goodwill",
    "grand_quest_posture",
    "map_fingerprint",
    "marginal_recruit_value",
    "needle_near_term_deadlines",
    "planner_candidate_views",
    "planner_construction_view",
    "planner_defense_view",
    "portfolio_collective_cost",
    "score_role_fitness",
    "synthesize",
]
