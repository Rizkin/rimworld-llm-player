#!/usr/bin/env python3
"""Generate wave-doctrine corpus (Batches 13-15). Writes under research/rimworld_kb/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ["1.5"]
V = VERSIONS

# Real discovered URLs (no invented links). Merger assigns SRC- IDs later.
URL = {
    "basics": "https://www.rimworldwiki.com/wiki/Basics",
    "quickstart": "https://www.rimworldwiki.com/wiki/Quickstart_guide",
    "food": "https://www.rimworldwiki.com/wiki/Food",
    "paste": "https://www.rimworldwiki.com/wiki/Nutrient_paste_meal",
    "paste_disp": "https://www.rimworldwiki.com/wiki/Nutrient_paste_dispenser",
    "wealth": "https://www.rimworldwiki.com/wiki/Wealth",
    "raid_points": "https://www.rimworldwiki.com/wiki/Raid_points",
    "defense": "https://www.rimworldwiki.com/wiki/Defense_tactics",
    "endgame": "https://www.rimworldwiki.com/wiki/Advanced_Endgame_Guide",
    "events": "https://www.rimworldwiki.com/wiki/Events_Guide",
    "solar": "https://www.rimworldwiki.com/wiki/Solar_flare",
    "toxic": "https://www.rimworldwiki.com/wiki/Toxic_fallout",
    "caravan": "https://www.rimworldwiki.com/wiki/Caravan",
    "prisoner": "https://www.rimworldwiki.com/wiki/Prisoner",
    "battery": "https://www.rimworldwiki.com/wiki/Batteries",
    "anomaly_guide": "https://www.rimworldwiki.com/wiki/The_Anomaly_Guide",
    "containment": "https://www.rimworldwiki.com/wiki/Containment",
    "plants_table": "https://www.rimworldwiki.com/wiki/Template:Plants_Per_Pawn_Table",
    "steam_beginner": "https://steamcommunity.com/sharedfiles/filedetails/?id=2779784000",
    "pcgamer": "https://www.pcgamer.com/rimworld-guide/",
    "reddit_rice": "https://www.reddit.com/r/RimWorld/comments/1jvdp7d/how_much_rice_tiles_do_you_need_using_nutrient/",
    "b3_first_days": "https://www.bigbossbattle.com/first-days-rimworld/",
}


def dump_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def dump_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def strat(
    sid: str,
    name: str,
    category: str,
    layer: list[str],
    *,
    phase: list[str] | None = None,
    conditions: list[str] | None = None,
    objectives: list[str] | None = None,
    recommended: list[str] | None = None,
    avoid: list[str] | None = None,
    benefits: list[str] | None = None,
    costs: list[str] | None = None,
    risks: list[str] | None = None,
    alternatives: list[str] | None = None,
    failure_signals: list[str] | None = None,
    exit_conditions: list[str] | None = None,
    evidence: str = "COMMON_STRATEGY",
    importance: str = "HIGH",
    confidence: float = 0.72,
    urls: list[str] | None = None,
    dlc: list[str] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "id": sid,
        "name": name,
        "category": category,
        "layer": layer,
        "versions": list(V),
        "dlc_required": dlc or [],
        "colony_phase": phase or [],
        "conditions": conditions or [],
        "objectives": objectives or [],
        "recommended_actions": recommended or [],
        "avoid": avoid or [],
        "benefits": benefits or [],
        "costs": costs or [],
        "risks": risks or [],
        "alternatives": alternatives or [],
        "failure_signals": failure_signals or [],
        "exit_conditions": exit_conditions or [],
        "threshold_source_supported": False,
        "commonality": evidence,
        "evidence_type": evidence,
        "ai_importance": importance,
        "confidence": confidence,
        "source_ids": [],
        "cited_urls": urls or [],
        "version_notes": notes,
    }
    return rec


def playbook(
    pid: str,
    name: str,
    *,
    triggers: list[str],
    severity: list[Any],
    immediate: list[str],
    priority: list[str],
    responses: list[str],
    branches: list[dict[str, Any]],
    do_not: list[str],
    failure: list[str],
    exits: list[str],
    followup: list[str],
    layer: list[str],
    importance: str = "HIGH",
    confidence: float = 0.7,
    urls: list[str] | None = None,
    dlc: list[str] | None = None,
    grand: list[str] | None = None,
    commander: list[str] | None = None,
    needle: list[str] | None = None,
    reflex: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": pid,
        "name": name,
        "trigger_conditions": triggers,
        "severity_levels": severity,
        "immediate_objectives": immediate,
        "priority_order": priority,
        "valid_responses": responses,
        "conditional_branches": branches,
        "do_not_do": do_not,
        "failure_signals": failure,
        "exit_conditions": exits,
        "followup_actions": followup,
        "grand_implications": grand or [],
        "commander_implications": commander or [],
        "needle_implications": needle or [],
        "reflex_implications": reflex or [],
        "layer": layer,
        "ai_importance": importance,
        "versions": list(V),
        "dlc_required": dlc or [],
        "source_ids": [],
        "cited_urls": urls or [],
        "confidence": confidence,
        "threshold_source_supported": False,
        "evidence_type": "COMMON_STRATEGY",
    }


def failure(
    fid: str,
    name: str,
    category: str,
    severity: str,
    *,
    warnings: list[str],
    causes: list[str],
    immediate: list[str],
    medium: list[str],
    prevention: list[str],
    mistakes: list[str],
    importance: str = "CRITICAL",
    confidence: float = 0.74,
    urls: list[str] | None = None,
    dlc: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": fid,
        "name": name,
        "category": category,
        "severity": severity,
        "warning_signs": warnings,
        "likely_causes": causes,
        "immediate_response": immediate,
        "medium_term_response": medium,
        "prevention": prevention,
        "common_mistakes": mistakes,
        "related_mechanics": [],
        "related_strategies": [],
        "ai_importance": importance,
        "versions": list(V),
        "dlc_required": dlc or [],
        "source_ids": [],
        "cited_urls": urls or [],
        "confidence": confidence,
        "threshold_source_supported": False,
        "evidence_type": "COMMON_CONSENSUS",
    }


def doctrine(
    did: str,
    name: str,
    layer: list[str],
    *,
    long_term: str,
    risk: str,
    wealth: str,
    food: str,
    research: str,
    defense: str,
    recruitment: str,
    trade: str,
    expansion: str,
    transitions: list[str],
    failures: list[str],
    evidence: str = "COMMON_STRATEGY",
    importance: str = "HIGH",
    confidence: float = 0.68,
    urls: list[str] | None = None,
    dlc: list[str] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    return {
        "id": did,
        "name": name,
        "layer": layer,
        "long_term_objective": long_term,
        "risk_tolerance": risk,
        "wealth_philosophy": wealth,
        "food_philosophy": food,
        "research_philosophy": research,
        "defense_philosophy": defense,
        "recruitment_philosophy": recruitment,
        "trade_philosophy": trade,
        "expansion_philosophy": expansion,
        "dlc_priorities": dlc or [],
        "transition_conditions": transitions,
        "failure_conditions": failures,
        "ai_importance": importance,
        "versions": list(V),
        "dlc_required": [],
        "evidence_type": evidence,
        "confidence": confidence,
        "source_ids": [],
        "cited_urls": urls or [],
        "notes": notes,
        "threshold_source_supported": False,
    }


def rel(
    rid: str,
    relation_type: str,
    subject: str,
    object_: str,
    *,
    note: str,
    urls: list[str] | None = None,
    confidence: float = 0.7,
) -> dict[str, Any]:
    return {
        "id": rid,
        "name": f"{subject} {relation_type} {object_}",
        "category": "RELATION",
        "layer": ["COMMANDER", "NEEDLE"],
        "versions": list(V),
        "confidence": confidence,
        "evidence_type": "COMMON_STRATEGY",
        "source_ids": [],
        "cited_urls": urls or [],
        "relation_type": relation_type,
        "subject": subject,
        "object": object_,
        "notes": note,
        "ai_importance": "MEDIUM",
        "threshold_source_supported": False,
    }


def build_strategies() -> dict[str, list[dict[str, Any]]]:
    early = [
        strat(
            "STRAT-EARLY-0001",
            "Crashlanded Day-0 Shelter First",
            "EARLY_GAME",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY"],
            conditions=[
                "Crashlanded or similar start with scattered supplies",
                "No roofed sleeping space yet",
            ],
            objectives=[
                "Establish roofed shelter and beds before night mood/temperature pressure",
                "Centralize allowed stockpile near base site",
            ],
            recommended=[
                "Pause on landing; allow nearby starting supplies",
                "Assign starting weapons by shooting/melee competence",
                "Build compact roofed room with beds and indoor stockpile",
                "Set firefight/patient/bed rest as high-priority work",
            ],
            avoid=[
                "Spreading construction across distant map corners on day 0",
                "Ignoring forbid marks on crash supplies",
            ],
            benefits=["Reduces exposure and early mood hits from outdoors sleeping"],
            costs=["Delays farms and research benches"],
            risks=["Unroofed stockpiles deteriorate; outdoor sleep worsens mood"],
            alternatives=["Reuse existing ruins if structurally sound and nearby"],
            failure_signals=["Colonists sleeping outdoors; spoiling starting meals"],
            exit_conditions=["All colonists have roofed beds; primary stockpile roofed"],
            evidence="COMMON_CONSENSUS",
            importance="CRITICAL",
            confidence=0.85,
            urls=[URL["basics"], URL["quickstart"], URL["pcgamer"], URL["b3_first_days"]],
        ),
        strat(
            "STRAT-EARLY-0002",
            "Early Rice Bridge Then Diversify",
            "EARLY_GAME",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY"],
            conditions=[
                "Growing season active or year-round temperate start",
                "Food buffer LOW or INSUFFICIENT",
            ],
            objectives=["Shorten time-to-first-harvest; then reduce grower labor"],
            recommended=[
                "Plant rice on fertile soil for fast first harvests",
                "After buffer stabilizes, shift acreage toward corn where labor scarce",
                "Use potatoes if forced onto gravel/poor fertility",
            ],
            avoid=[
                "Claiming a single crop as universally optimal",
                "Planting only corn when an immediate food crisis is already underway",
            ],
            benefits=["Rice recovers food crises faster; corn saves labor long-term"],
            costs=["Rice is labor-heavy; corn is disaster-concentrated"],
            risks=["Blight/fire hurts corn more; rice burns grower time"],
            alternatives=["Hunting plus berries as temporary bridge; nutrient paste later"],
            failure_signals=["Malnutrition rising before first harvest"],
            exit_conditions=["Stable cooked/paste meals and non-critical malnutrition"],
            evidence="COMMON_STRATEGY",
            importance="CRITICAL",
            confidence=0.82,
            urls=[URL["food"], URL["basics"], URL["reddit_rice"]],
        ),
        strat(
            "STRAT-EARLY-0003",
            "Manual Work Priorities Over Defaults",
            "EARLY_GAME",
            ["NEEDLE", "COMMANDER"],
            phase=["EARLY"],
            conditions=["Default checkbox work tab still active"],
            objectives=["Prevent skilled pawns from drowning in hauling/cleaning"],
            recommended=[
                "Enable manual priorities",
                "Keep firefight/patient/doctoring elevated",
                "Assign grower/cook/constructor priorities to capable pawns",
            ],
            avoid=["Leaving everyone on equal checkbox priorities"],
            benefits=["Faster shelter, food, and medical response"],
            costs=["Requires occasional rebalancing as colony grows"],
            risks=["Mis-set priorities strand research or cleaning"],
            alternatives=["Keep defaults only on very small tutorial colonies"],
            urls=[URL["basics"], URL["quickstart"], URL["b3_first_days"]],
            confidence=0.8,
        ),
        strat(
            "STRAT-EARLY-0004",
            "Battery Plus Mixed Generation Before Power Sprawl",
            "EARLY_GAME",
            ["COMMANDER"],
            phase=["EARLY", "MID"],
            conditions=["Electricity researched; relying on wind/solar alone"],
            objectives=["Reduce blackout risk for coolers and lights"],
            recommended=[
                "Research Battery early when using solar/wind",
                "Keep batteries roofed; isolate battery rooms against fire spread",
                "Pair solar and wind rather than depending on one",
            ],
            avoid=["Unroofed batteries; pure turbine grids without storage"],
            benefits=["Smooths night/eclipse/wind lulls"],
            costs=["Steel/components; short-circuit fire risk"],
            risks=["Zzzt events discharge stored energy as fire risk"],
            alternatives=["Wood/chemfuel generators as flare-resistant backups"],
            evidence="CONTESTED",
            urls=[URL["battery"], URL["events"], URL["quickstart"]],
            confidence=0.75,
            notes="Battery timing is contested vs rushing other tech; see CONFLICTS.",
        ),
    ]

    mid = [
        strat(
            "STRAT-MID-0001",
            "Defense Investment Tracks Wealth Growth",
            "MID_GAME",
            ["GRAND", "COMMANDER"],
            phase=["MID"],
            conditions=["Storyteller wealth rising; raids becoming lethal"],
            objectives=["Keep defensive capability matched to threat scaling"],
            recommended=[
                "Prioritize cover, chokepoints, and fallback fighting positions",
                "Improve weapons/armor before luxury wealth spikes",
                "Plan for sapper/breach/droppod failure modes of static defenses",
            ],
            avoid=["Decorating heavily while fighting positions remain incomplete"],
            benefits=["Reduces wipe risk as raid points climb with wealth"],
            costs=["Steel, components, colonist combat time"],
            risks=["Overbuilding turrets creates flare/EMP dependency"],
            alternatives=["Wealth control / decluttering instead of larger killboxes"],
            evidence="COMMON_CONSENSUS",
            importance="CRITICAL",
            urls=[URL["wealth"], URL["raid_points"], URL["defense"]],
            confidence=0.84,
        ),
        strat(
            "STRAT-MID-0002",
            "Kitchen Cleanliness and Cook Skill Before Fine Meals",
            "MID_GAME",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID"],
            conditions=["Food poisoning events recurring; cook skill LOW"],
            objectives=["Stabilize nutrition without cascading mood/health hits"],
            recommended=[
                "Separate kitchen from butcher dirt; keep cooking room clean",
                "Prefer simple meals or paste until cook competence improves",
                "Escalate to fine meals when mood buffer needs investment",
            ],
            avoid=["Rushing lavish meals while poisoning rate remains high"],
            benefits=["Fewer food-poison downtime cascades"],
            costs=["Paste mood penalty; fine meals need more ingredients"],
            risks=["Paste + low recreation can compound breaks"],
            alternatives=["Nutrient paste as labor/poisoning bypass"],
            urls=[URL["food"], URL["paste"]],
            confidence=0.8,
        ),
        strat(
            "STRAT-MID-0003",
            "Recruit Selectively Against Labor Gaps",
            "MID_GAME",
            ["COMMANDER", "GRAND"],
            phase=["MID"],
            conditions=["Critical work types uncovered OR prisoner with strong passions"],
            objectives=["Fill missing Medical/Plants/Construction/Research before vanity recruits"],
            recommended=[
                "Reduce resistance then recruit when mood and social support allow",
                "Prefer passion coverage over raw headcount",
                "Reject unwaveringly loyal if recruitment is the only goal",
            ],
            avoid=["Recruiting every raider; ignoring pawn-point raid scaling"],
            benefits=["Closes capability holes"],
            costs=["Food, beds, mood management, higher raid pressure"],
            risks=["Overexpansion collapses food/mood/defense"],
            alternatives=["Trade for services; temporary quest helpers"],
            evidence="CONTESTED",
            urls=[URL["prisoner"], URL["wealth"], URL["basics"]],
            confidence=0.7,
        ),
        strat(
            "STRAT-MID-0004",
            "Trade Beats Caravan Risk When Local Visitors Suffice",
            "MID_GAME",
            ["COMMANDER"],
            phase=["MID"],
            conditions=["Orbital/faction traders visit; caravan combat readiness LOW"],
            objectives=["Acquire components/medicine without losing caravans"],
            recommended=[
                "Stock trade goods (drugs, apparel, excess spoilage-safe items)",
                "Use visiting traders first; caravan when map lacks needed goods",
            ],
            avoid=["Sending underarmed essential pawns on long caravans"],
            benefits=["Safer component/medicine acquisition"],
            costs=["Lower buy prices than skilled caravan trading sometimes"],
            risks=["Waiting too long during component shortage"],
            alternatives=["Deep drills / scavenging ruins; quest rewards"],
            urls=[URL["caravan"], URL["basics"]],
            confidence=0.72,
        ),
    ]

    late = [
        strat(
            "STRAT-LATE-0001",
            "Endgame Defense Depth Over Single Killbox Faith",
            "LATE_GAME",
            ["GRAND", "COMMANDER"],
            phase=["LATE"],
            conditions=["High wealth; mechanoid/sapper/droppod pressure"],
            objectives=["Survive raid compositions that bypass frontal funnels"],
            recommended=[
                "Layer walls, fallback rooms, EMP options for mechanoids",
                "Keep melee blockers / animal release as optional tools",
                "Pre-build ship site defenses if pursuing spaceship ending",
            ],
            avoid=["Assuming one killbox solves all raid arrival modes"],
            benefits=["Resilience to sappers, breaches, and pods"],
            costs=["Large material and planning overhead"],
            risks=["Complexity increases micromanagement during raids"],
            alternatives=["Wealth minimization/low-pop doctrines"],
            evidence="COMMON_STRATEGY",
            importance="CRITICAL",
            urls=[URL["defense"], URL["endgame"]],
            confidence=0.78,
        ),
        strat(
            "STRAT-LATE-0002",
            "Ship Prep Logistics Before Final Assault",
            "LATE_GAME",
            ["GRAND", "COMMANDER"],
            phase=["LATE"],
            conditions=["Spaceship ending pursued; ship parts vulnerable on map"],
            objectives=["Protect ship construction from raid destruction"],
            recommended=[
                "Stage stone blocks, defenses, and supplies before vulnerable builds",
                "Avoid starting critical ship parts without a defense plan",
            ],
            avoid=["Leaving unfinished critical ship modules undefended"],
            benefits=["Preserves one-shot endgame investment"],
            costs=["Huge material caravans/prep"],
            risks=["Raid during construction can soft-lock ending progress"],
            alternatives=["Royalty/Ideology/Anomaly endings if available"],
            urls=[URL["endgame"]],
            confidence=0.76,
            dlc=[],
        ),
        strat(
            "STRAT-LATE-0003",
            "Anomaly Containment Before Aggressive Harvesting",
            "LATE_GAME",
            ["GRAND", "COMMANDER"],
            phase=["MID", "LATE"],
            conditions=["Anomaly entities held; bioferrite/power harvesting desired"],
            objectives=["Keep containment strength above escape risk while studying"],
            recommended=[
                "Prefer fewer entities per room for higher containment",
                "Add inhibitors before heavy harvester use",
                "Isolate pawns injured by certain entities pending metalhorror risk",
            ],
            avoid=["Stacking many platforms in one weak room; harvesting without inhibitors"],
            benefits=["Steady dark research with fewer escapes"],
            costs=["Space, components, power for inhibitors"],
            risks=["Electroharvesting raises activity and lowers containment"],
            alternatives=["Kill/study without long-term holding"],
            urls=[URL["containment"], URL["anomaly_guide"]],
            confidence=0.74,
            dlc=["Anomaly"],
            importance="HIGH",
        ),
    ]

    food = [
        strat(
            "STRAT-FOOD-0001",
            "Nutrient Paste When Labor or Poisoning Dominates",
            "FOOD",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID", "LATE"],
            conditions=[
                "Cook skill LOW OR kitchen cleanliness poor OR labor CRITICAL",
                "Mood buffer can absorb paste penalty OR ideology accepts paste",
            ],
            objectives=["Maximize nutrition per raw food; eliminate meal poisoning"],
            recommended=[
                "Use paste dispenser + hoppers for colony staples",
                "Keep better meals for mental-break-risk pawns if needed",
            ],
            avoid=["Forcing paste during already cascading mood crises without mitigation"],
            benefits=["~300% nutrition efficiency; no cooking poisoning"],
            costs=["Mood penalty; poor caravan food; power dependency"],
            risks=["Solar flare disables dispenser; mood stack with other negatives"],
            alternatives=["Simple meals with clean kitchen; pemmican for travel"],
            evidence="CONTESTED",
            urls=[URL["paste"], URL["paste_disp"], URL["food"]],
            confidence=0.8,
        ),
        strat(
            "STRAT-FOOD-0002",
            "Freezer Reliability Before Large Harvest Surpluses",
            "FOOD",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID"],
            conditions=["Warm biome; meal/raw surplus above short-term consumption"],
            objectives=["Prevent spoil cascades"],
            recommended=[
                "Build cooler freezer with safety margin below freezing",
                "Airlock doors; stone walls; backup passive coolers/campfires for flares",
                "Keep emergency packaged meals/pemmican for blackouts",
            ],
            avoid=["Giant freezers on fragile single cooler/power"],
            benefits=["Preserves harvests and raid loot food"],
            costs=["Power draw; components"],
            risks=["Heat wave + power loss spoils entire stock"],
            alternatives=["Smaller just-in-time farming; paste from raw as needed"],
            urls=[URL["food"], URL["events"]],
            confidence=0.78,
        ),
        strat(
            "STRAT-FOOD-0003",
            "Winter Reserve Before Growing Season Ends",
            "FOOD",
            ["COMMANDER", "GRAND"],
            phase=["EARLY", "MID"],
            conditions=["Seasonal growing biome; winter approaching"],
            objectives=["Enter winter with INSUFFICIENT risk removed"],
            recommended=[
                "Expand last-season rice for fast calories if buffer LOW",
                "Hydroponics/sunlamps only if power reliable",
                "Hunt and butcher while wildlife remains available",
            ],
            avoid=["Starting winter with only green crops and no frozen/stored meals"],
            benefits=["Avoids winter starvation spiral"],
            costs=["Grower labor spike pre-winter"],
            risks=["Toxic fallout or blight during reserve build"],
            alternatives=["Caravan food buy; relocate to year-round tile"],
            urls=[URL["food"], URL["events"]],
            confidence=0.77,
        ),
    ]

    economy = [
        strat(
            "STRAT-ECON-0001",
            "Component Conservation Economy",
            "ECONOMY",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID"],
            conditions=["Components LOW; advanced buildings queued"],
            objectives=["Keep critical power/medical/comms online"],
            recommended=[
                "Defer noncritical component sinks (extra turrets, vanity tech)",
                "Trade drugs/apparel/art for components",
                "Scavenge ancient dangers carefully when combat ready",
            ],
            avoid=["Building redundant powered furniture during shortage"],
            benefits=["Prevents stalled repairs and dead grids"],
            costs=["Slower tech/defense expansion"],
            risks=["Underdefense if turret plan was the only plan"],
            alternatives=["Deep drilling + fabrication long-term"],
            urls=[URL["basics"], URL["steam_beginner"]],
            confidence=0.7,
        ),
        strat(
            "STRAT-ECON-0002",
            "Wealth Hygiene Versus Growth Spiral",
            "ECONOMY",
            ["GRAND", "COMMANDER"],
            phase=["MID", "LATE"],
            conditions=["Difficulty HIGH; defenses lagging wealth"],
            objectives=["Slow raid-point growth until combat posture catches up"],
            recommended=[
                "Sell or destroy low-value clutter; avoid unused gold furniture",
                "Prefer useful combat wealth over decorative wealth",
            ],
            avoid=["Claiming zero-wealth play as mandatory on all difficulties"],
            benefits=["Buys time for defense research and training"],
            costs=["Slower beauty/comfort investment"],
            risks=["Expectations moodlets if rooms stay barren"],
            alternatives=["Lean into wealth and overbuild defenses"],
            evidence="CONTESTED",
            urls=[URL["wealth"], URL["raid_points"]],
            confidence=0.73,
        ),
    ]

    base_design = [
        strat(
            "STRAT-BASE-0001",
            "Compact Hub Near Fertile Soil and Defensible Terrain",
            "BASE_DESIGN",
            ["COMMANDER", "GRAND"],
            phase=["EARLY", "MID"],
            conditions=["New colony site selection or major rebuild"],
            objectives=["Minimize haul paths; retain expansion corridors"],
            recommended=[
                "Place early base near rich soil and not too far from crash loot",
                "Use hills/mountain edges optionally for natural walls",
                "Keep kitchen, freezer, dining, barracks as a short loop",
            ],
            avoid=["Sprawling wood shacks with long outdoor walks in extreme temps"],
            benefits=["Faster work cycles; easier early defense"],
            costs=["Less scenic/roleplay sprawl"],
            risks=["Mountain bases trade infestation risk for defense"],
            alternatives=["Open plains killbox-oriented layouts"],
            urls=[URL["basics"], URL["steam_beginner"]],
            confidence=0.76,
        ),
        strat(
            "STRAT-BASE-0002",
            "Firebreaks and Stone for Critical Rooms",
            "BASE_DESIGN",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID", "LATE"],
            conditions=["Wood-heavy early base; fire risk rising"],
            objectives=["Prevent base-wide burn"],
            recommended=[
                "Replace wooden walls on freezers/batteries/hospitals with stone",
                "Create firefoam or empty tile breaks around power rooms",
            ],
            avoid=["Battery farms in continuous wood complexes"],
            benefits=["Limits Zzzt and raid fire cascading"],
            costs=["Stonecutting labor"],
            risks=["Stone doors slow emergency response"],
            alternatives=["Firefoam poppers; firefighting animals"],
            urls=[URL["battery"], URL["defense"]],
            confidence=0.74,
        ),
    ]

    trade = [
        strat(
            "STRAT-TRADE-0001",
            "Always-On Trade Good Pipeline",
            "TRADE",
            ["COMMANDER"],
            phase=["MID", "LATE"],
            conditions=["Recurring component/medicine needs"],
            objectives=["Convert surplus labor into trader-attractive goods"],
            recommended=[
                "Produce lightweight high-value goods suited to ideology/DLC",
                "Keep a silver reserve for emergency buys",
            ],
            avoid=["Selling critical medicine/weapons during shortage"],
            benefits=["Smooths resource spikes"],
            costs=["Labor diversion from construction/research"],
            risks=["Drug economies create addiction management load"],
            alternatives=["Quest rewards; raiding outposts"],
            urls=[URL["basics"], URL["caravan"]],
            confidence=0.68,
        ),
    ]

    caravans = [
        strat(
            "STRAT-CARAVAN-0001",
            "Caravan Only With Combat Surplus and Pack Animals",
            "CARAVAN",
            ["COMMANDER", "NEEDLE"],
            phase=["MID", "LATE"],
            conditions=["Needed goods absent from visitors; map travel required"],
            objectives=["Complete trip without losing essential pawns"],
            recommended=[
                "Send expendable combat-capable pawns when possible",
                "Pack animals for mass; bring spoilage-safe food",
                "Avoid departing with the only doctor/grower if crises likely",
            ],
            avoid=["Caravans that leave base undefended during high threat periods"],
            benefits=["Access distant traders/quests/materials"],
            costs=["Ambush risk; lost caravan is total loss"],
            risks=["Mental breaks can lose entire caravan"],
            alternatives=["Wait for orbital trader; raise settlement limit and move"],
            urls=[URL["caravan"], URL["events"]],
            confidence=0.74,
        ),
    ]

    recruitment = [
        strat(
            "STRAT-RECRUIT-0001",
            "Resistance Then Recruit With Mood Support",
            "RECRUITMENT",
            ["COMMANDER", "NEEDLE"],
            phase=["EARLY", "MID", "LATE"],
            conditions=["Prisoner recruitable (not unwaveringly loyal); colony needs skills"],
            objectives=["Convert prisoner without prison-break cascade"],
            recommended=[
                "Reduce resistance before recruit attempts",
                "Keep prisoner mood adequate; assign capable warden",
                "Prepare bed/food capacity before success",
            ],
            avoid=["Recruiting into food/bed CRITICAL shortages"],
            benefits=["Targeted skill acquisition"],
            costs=["Warden time; prisoner food; escape risk"],
            risks=["Each colonist increases raid pressure"],
            alternatives=["Release for goodwill; organ/medical only playstyles"],
            evidence="COMMON_STRATEGY",
            urls=[URL["prisoner"]],
            confidence=0.78,
        ),
    ]

    library_index = []
    for i, s in enumerate(early + mid + late + food + economy + base_design + trade + caravans + recruitment, start=1):
        library_index.append(
            strat(
                f"STRAT-CATALOG-{i:04d}",
                f"Catalog: {s['name']}",
                "LIBRARY_INDEX",
                ["GRAND", "COMMANDER"],
                phase=s.get("colony_phase") or [],
                conditions=[f"Index pointer to {s['id']}"],
                objectives=[s.get("objectives", ["See referenced strategy"])[0] if s.get("objectives") else "See referenced strategy"],
                recommended=[f"Load full record {s['id']}"],
                avoid=["Treat catalog row as a second copy of mechanics"],
                benefits=["Stable merge index across topic files"],
                costs=[],
                risks=[],
                alternatives=[],
                evidence="INFERENCE",
                importance="LOW",
                confidence=0.9,
                urls=s.get("cited_urls") or [],
                notes=f"catalog_ref={s['id']}",
            )
        )
        library_index[-1]["catalog_ref"] = s["id"]

    library_index.append(
        strat(
            "STRAT-LIB-0001",
            "Conditional Doctrine Selection Over Fixed Build Order",
            "LIBRARY",
            ["GRAND"],
            phase=["EARLY", "MID", "LATE"],
            conditions=["Any colony; AI planner selecting long-horizon posture"],
            objectives=["Choose doctrines by biome, DLC, storyteller, and failure risk"],
            recommended=[
                "Map colony phase risks to playbooks before optimizing wealth",
                "Prefer reversible choices early (rice bridge, wood then stone)",
            ],
            avoid=["Universal best-build checklists"],
            benefits=["Adapts to Randy variance and DLC systems"],
            costs=["Requires monitoring warning signs"],
            risks=["Vacillation without exit criteria"],
            alternatives=["Human preset doctrines (survivalist, tech rush, etc.)"],
            evidence="INFERENCE",
            urls=[URL["basics"], URL["wealth"], URL["food"]],
            confidence=0.65,
            importance="CRITICAL",
        )
    )

    return {
        "strategy_library.jsonl": library_index,
        "early_game.jsonl": early,
        "mid_game.jsonl": mid,
        "late_game.jsonl": late,
        "food.jsonl": food,
        "economy.jsonl": economy,
        "base_design.jsonl": base_design,
        "trade.jsonl": trade,
        "caravans.jsonl": caravans,
        "recruitment.jsonl": recruitment,
    }


def build_playbooks() -> dict[str, dict[str, Any]]:
    u_early = [URL["basics"], URL["quickstart"], URL["pcgamer"], URL["b3_first_days"]]
    u_food = [URL["food"], URL["paste"], URL["events"]]
    u_raid = [URL["defense"], URL["raid_points"], URL["wealth"]]
    u_temp = [URL["events"], URL["toxic"], URL["solar"]]
    books: dict[str, dict[str, Any]] = {}

    books["crashlanded_day0.json"] = playbook(
        "PLAYBOOK-CRASH_DAY0-0001",
        "Crashlanded Day 0",
        triggers=["New Crashlanded map; colonists just landed"],
        severity=[{"level": "CRITICAL", "meaning": "No shelter/food plan yet"}],
        immediate=[
            "Pause and survey fertile soil, cover, threats",
            "Allow nearby supplies; equip weapons by competence",
            "Choose compact base site",
        ],
        priority=["Survive night", "Centralize loot", "Draft only if immediate threat"],
        responses=["Build roofed room + beds", "Indoor stockpile", "Set manual work priorities"],
        branches=[
            {
                "if": "Existing ruins nearby and intact",
                "then": "Claim/repair ruins instead of full new build",
                "else": "Construct new wood shelter near soil",
            },
            {
                "if": "Extreme temperature biome",
                "then": "Prioritize sealed room and heat/cool source sooner",
                "else": "Shelter then rice growing zones",
            },
        ],
        do_not=["Send all pawns exploring before beds exist", "Leave meals unroofed in heat"],
        failure=["Outdoor sleep; hypothermia/heatstroke; spoiling starter food"],
        exits=["Roofed beds for all; primary stockpile created"],
        followup=["Plant starter crops; plan power path"],
        layer=["COMMANDER", "NEEDLE", "REFLEX"],
        importance="CRITICAL",
        confidence=0.84,
        urls=u_early,
        grand=["Bias toward survivalist doctrine until food buffer exists"],
        commander=["Delay vanity builds"],
        needle=["Hauling + construction focus"],
        reflex=["Draft if manhunter/raid appears during setup"],
    )

    books["crashlanded_days1_3.json"] = playbook(
        "PLAYBOOK-CRASH_D1_3-0001",
        "Crashlanded Days 1-3",
        triggers=["Shelter exists; first 1-3 days"],
        severity=[{"level": "HIGH", "meaning": "Food and power foundations undecided"}],
        immediate=["Secure growing zones", "Stand up cooking or paste path", "Basic recreation"],
        priority=["Food production", "Hygiene of kitchen", "Minimal recreation to avoid early breaks"],
        responses=["Rice on rich soil", "Campfire/stove meals", "Horseshoe/table/dining"],
        branches=[
            {
                "if": "Skilled cook available",
                "then": "Simple meals from stove; keep kitchen clean",
                "else": "Rush nutrient paste research/build if electricity available",
            },
            {
                "if": "Year-round growing",
                "then": "Steady rice/corn plan",
                "else": "Overplant relative to summer length; plan winter reserve early",
            },
        ],
        do_not=["Hunt dangerous predators casually", "Ignore firefighting priority"],
        failure=["Malnutrition rising", "Food poisoning cascade", "No recreation mood spiral"],
        exits=["Stable meal source; crops planted; mood not CRITICAL"],
        followup=["Power + freezer planning"],
        layer=["COMMANDER", "NEEDLE"],
        urls=u_early + [URL["food"]],
        confidence=0.8,
    )

    books["crashlanded_week1.json"] = playbook(
        "PLAYBOOK-CRASH_WEEK1-0001",
        "Crashlanded Week 1",
        triggers=["Approximately first week; basic shelter/food online"],
        severity=[{"level": "HIGH"}],
        immediate=["Power reliability", "Freezer if warm", "Research bench online"],
        priority=["Power", "Food storage", "Battery/solar research if wind/solar path"],
        responses=["Wood gen or turbine+battery", "Cooler freezer", "Stonecutting start"],
        branches=[
            {
                "if": "Warm biome spoilage risk",
                "then": "Freezer before large hunting surplus",
                "else": "Natural cold storage may delay coolers",
            },
            {
                "if": "Components scarce",
                "then": "Defer extra turrets; prioritize cooler/comms essentials",
                "else": "Consider basic turret coverage",
            },
        ],
        do_not=["Overexpand rooms before defenses/food buffer"],
        failure=["Spoiled harvests", "Blackouts during heat"],
        exits=["Powered critical rooms; research progressing"],
        followup=["Perimeter planning"],
        layer=["COMMANDER"],
        urls=u_early + [URL["battery"], URL["food"]],
        confidence=0.78,
    )

    books["crashlanded_weeks1_2.json"] = playbook(
        "PLAYBOOK-CRASH_W1_2-0001",
        "Crashlanded Weeks 1-2",
        triggers=["Past first week; first raids likely depending on storyteller"],
        severity=[{"level": "HIGH"}],
        immediate=["Fighting positions", "Medicine stock awareness", "Hospital bed"],
        priority=["Defense feasibility", "Medical readiness", "Mood furniture"],
        responses=["Sandbags/cover", "Trap hallway optional", "Draft rehearsal"],
        branches=[
            {
                "if": "Phoebe low threat",
                "then": "Lean into production/research",
                "else": "Invest earlier in cover and weapons",
            },
            {
                "if": "Mountain base",
                "then": "Plan infestation response space",
                "else": "Open-field choke planning",
            },
        ],
        do_not=["Ignore wealth spike from loot without defense update"],
        failure=["Undersized first serious raid", "Untended bleeds"],
        exits=["Documented fallback fighting plan exists"],
        followup=["Trade good production; recruitment criteria"],
        layer=["COMMANDER", "GRAND"],
        urls=u_early + u_raid,
        confidence=0.75,
    )

    def emerg(name_id: str, file_stem: str, title: str, **kwargs: Any) -> None:
        books[f"{file_stem}.json"] = playbook(name_id, title, **kwargs)

    emerg(
        "PLAYBOOK-LOW_FOOD-0001",
        "low_food",
        "Low Food",
        triggers=["Food buffer LOW; malnutrition risk emerging"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "No harvest soon"}],
        immediate=["Stop luxury meals", "Survey raw nutrition", "Force grower focus"],
        priority=["Calories now", "Preserve seed crops", "Trade/hunt bridge"],
        responses=["Rice emergency plant", "Hunt safe animals", "Buy food from traders"],
        branches=[
            {"if": "Raw food available but no meals", "then": "Cook simple or enable paste", "else": "Hunt/forage/trade"},
            {"if": "Growing season ending", "then": "Prioritize fast rice last harvest", "else": "Balance rice/corn labor"},
        ],
        do_not=["Start lavish meal bills", "Slaughter all breeders immediately without plan"],
        failure=["Progression into starvation playbook"],
        exits=["Food buffer restored above LOW qualitative level"],
        followup=["Fix freezer/power root cause"],
        layer=["COMMANDER", "NEEDLE", "REFLEX"],
        urls=u_food,
        importance="CRITICAL",
        confidence=0.8,
    )

    emerg(
        "PLAYBOOK-STARVATION-0001",
        "starvation",
        "Starvation",
        triggers=["Active malnutrition on colonists; food CRITICAL"],
        severity=[{"level": "CRITICAL"}],
        immediate=["Emergency nutrition from any safe source", "Down work nonessential"],
        priority=["Feed weakest first", "Protect growers/hunters", "Shelter sick"],
        responses=["Raw food if needed", "Paste if powered", "Butchering raids/animals", "Caravan buy"],
        branches=[
            {"if": "Powered paste available", "then": "Paste for efficiency", "else": "Any edible including carefully managed raw"},
            {"if": "Prisoners present", "then": "Reallocate food policies carefully", "else": "Focus colonists"},
        ],
        do_not=["Draft starving pawns into optional fights", "Ignore children/babies if Biotech"],
        failure=["Deaths; mental breaks; cannibalism cascades if ideology forbids"],
        exits=["Malnutrition clearing; meal pipeline restored"],
        followup=["After-action on freezer/farm failure"],
        layer=["REFLEX", "NEEDLE", "COMMANDER"],
        urls=u_food,
        importance="CRITICAL",
        confidence=0.82,
        dlc=[],
    )

    emerg(
        "PLAYBOOK-MEDICAL_CRISIS-0001",
        "medical_crisis",
        "Medical Crisis",
        triggers=["Multiple casualties; disease outbreak; doctor unavailable"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "Bleeding uncontrolled"}],
        immediate=["Tend bleeds", "Assign best doctor", "Clean hospital beds"],
        priority=["Bleeding", "Infection risk wounds", "Disease immunity support"],
        responses=["Draft nonessential to firefight/rescue", "Use best medicine on lethal cases"],
        branches=[
            {"if": "No doctor capable", "then": "Anyone with Medical does emergency tend; recruit/capture doctor ASAP", "else": "Specialize wards"},
            {"if": "Medicine LOW", "then": "Reserve herbal for minor; glitter/industrial for surgeries/lethal", "else": "Standard tend"},
        ],
        do_not=["Elective surgeries during crisis", "Leave patients in filthy rooms"],
        failure=["Deaths from bleed-out; infection cascade"],
        exits=["No critical untreated bleeds; diseases trending down"],
        followup=["Restock medicine; train medical"],
        layer=["REFLEX", "NEEDLE", "COMMANDER"],
        urls=[URL["basics"], URL["defense"]],
        importance="CRITICAL",
        confidence=0.76,
    )

    emerg(
        "PLAYBOOK-RAID-0001",
        "raid",
        "Raid Response",
        triggers=["Hostile raid arrived or imminent"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "Points exceed defensive readiness"}],
        immediate=["Draft fighters", "Position behind cover", "Animals/turrets as planned"],
        priority=["Hold chokepoint", "Protect colonists not gear", "EMP for mechanoids"],
        responses=["Killbox funnel if prepared", "Kiting in open", "Retreat to inner keep"],
        branches=[
            {"if": "Sapper/breacher AI", "then": "Reposition to threatened wall; do not wait at unused funnel", "else": "Hold primary choke"},
            {"if": "Drop pods inside", "then": "Interior melee/ranged response; extinguish fires", "else": "Perimeter plan"},
            {"if": "Mechanoids", "then": "EMP stun windows; prioritize lancers/centipedes", "else": "Standard focus fire"},
        ],
        do_not=["Scatter unequipped pawns", "Chase routing enemies into fog without medic"],
        failure=["Downed majority; base breach fire"],
        exits=["Map clear of hostiles or threat fled"],
        followup=["Enter post-raid recovery"],
        layer=["REFLEX", "NEEDLE", "COMMANDER"],
        urls=u_raid,
        importance="CRITICAL",
        confidence=0.8,
    )

    emerg(
        "PLAYBOOK-POST_RAID-0001",
        "post_raid_recovery",
        "Post-Raid Recovery",
        triggers=["Raid ended; casualties/loot/fires remain"],
        severity=[{"level": "HIGH"}],
        immediate=["Rescue downed", "Tend wounds", "Extinguish fires"],
        priority=["Life saving", "Contain fire", "Secure weapons", "Haul corpses"],
        responses=["Hospital triage", "Forbid dangerous areas briefly", "Strip enemy gear"],
        branches=[
            {"if": "Wealth spike from loot", "then": "Sell/destroy clutter if defenses lag", "else": "Store useful gear"},
            {"if": "Infection risk high", "then": "Clean rooms; monitor immunity", "else": "Standard tend"},
        ],
        do_not=["Immediately undraft everyone into hauling while bleeds remain"],
        failure=["Bleed-outs after 'victory'", "Mood break cascade"],
        exits=["No untreated critical injuries; fires out"],
        followup=["Rebuild defenses; burial/cremation mood care"],
        layer=["NEEDLE", "COMMANDER", "REFLEX"],
        urls=u_raid,
        confidence=0.78,
    )

    emerg(
        "PLAYBOOK-FIRE-0001",
        "fire",
        "Active Fire",
        triggers=["Fire spreading in colony structures or crops"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "Battery/power room or barracks burning"}],
        immediate=["Assign firefighting", "Create firebreaks", "Draft to beat flames if needed"],
        priority=["Save pawns", "Protect power/food rooms", "Then fields"],
        responses=["Firefoam if available", "Deconstruct paths", "Rain wait if safe"],
        branches=[
            {"if": "Battery short-circuit fire", "then": "Fight fire; consider isolating battery grids later", "else": "Standard firefight"},
            {"if": "Crop fire with low food", "then": "Prioritize saving harvest-critical fields", "else": "Accept field loss to save base"},
        ],
        do_not=["Open battery rooms carelessly during electrical fires without plan"],
        failure=["Base-wide wood conflagration"],
        exits=["No spreading fire cells in critical areas"],
        followup=["Stone upgrades; foam poppers"],
        layer=["REFLEX", "NEEDLE"],
        urls=[URL["battery"], URL["defense"]],
        importance="CRITICAL",
        confidence=0.77,
    )

    emerg(
        "PLAYBOOK-POWER_FAILURE-0001",
        "power_failure",
        "Power Failure",
        triggers=["Brownout/blackout; critical powered life support offline"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "Extreme temp or frozen food thawing"}],
        immediate=["Identify cause (fuel, solar flare, broken gen, short)"],
        priority=["Life support temperature", "Food cold chain", "Medical devices"],
        responses=["Fuel generators", "Campfires/passive coolers", "Harvest threatened hydroponics"],
        branches=[
            {"if": "Solar flare", "then": "Expect electronics dead briefly; use non-electric heat/cool; pause turret defense plans", "else": "Repair generators/batteries"},
            {"if": "Food thawing", "then": "Rush cook/paste consumption of threatened stacks", "else": "Stabilize power first"},
        ],
        do_not=["Assume batteries work during solar flare"],
        failure=["Mass spoil; heatstroke/hypothermia"],
        exits=["Critical rooms powered or non-electric mitigation stable"],
        followup=["Add redundant generation; separate grids"],
        layer=["REFLEX", "NEEDLE", "COMMANDER"],
        urls=[URL["events"], URL["solar"], URL["battery"]],
        importance="CRITICAL",
        confidence=0.8,
    )

    emerg(
        "PLAYBOOK-HEAT_WAVE-0001",
        "heat_wave",
        "Heat Wave",
        triggers=["Heat wave event or lethal outdoor heat"],
        severity=[{"level": "HIGH"}],
        immediate=["Keep pawns indoors in cooled rooms", "Check cooler capacity"],
        priority=["Prevent heatstroke", "Protect freezer"],
        responses=["Extra coolers", "Strip parkas", "Reduce outdoor work"],
        branches=[
            {"if": "Power unstable", "then": "Passive cooling and reduced freezer size priority", "else": "Increase cooler output"},
        ],
        do_not=["Long outdoor hauling in parkas"],
        failure=["Heatstroke downs; meal spoil"],
        exits=["Event ended or indoor temps safe"],
        followup=["Insulate walls; backup power"],
        layer=["NEEDLE", "REFLEX"],
        urls=u_temp,
        confidence=0.74,
    )

    emerg(
        "PLAYBOOK-COLD_SNAP-0001",
        "cold_snap",
        "Cold Snap",
        triggers=["Cold snap or lethal cold exposure risk"],
        severity=[{"level": "HIGH"}],
        immediate=["Heaters/campfires; parkas; restrict outdoors"],
        priority=["Hypothermia prevention", "Crop frost if unexpected"],
        responses=["Force indoor work", "Harvest vulnerable crops if dying"],
        branches=[
            {"if": "Powered heaters down", "then": "Campfires in safe stone rooms", "else": "Electric heaters"},
        ],
        do_not=["Leave prisoners/animals without heat"],
        failure=["Hypothermia deaths; crop wipe"],
        exits=["Temps safe for pawns"],
        followup=["Clothing stockpile; redundant heat"],
        layer=["NEEDLE", "REFLEX"],
        urls=u_temp,
        confidence=0.74,
    )

    emerg(
        "PLAYBOOK-TOXIC_FALLOUT-0001",
        "toxic_fallout",
        "Toxic Fallout",
        triggers=["Toxic fallout weather active"],
        severity=[{"level": "CRITICAL"}],
        immediate=["Keep humans/animals under roof", "Cancel outdoor work"],
        priority=["Avoid toxic buildup", "Secure food if crops dying"],
        responses=["Roofed hydroponics with sunlamps if power allows", "Caravan off-map if second tile option exists"],
        branches=[
            {"if": "Food crops dying and no indoor grow", "then": "Rely on frozen stores/trade/hunt roofed pathing", "else": "Indoor grow"},
            {"if": "Multi-colony option enabled", "then": "Consider temporary relocation caravan", "else": "Shelter in place"},
        ],
        do_not=["Casual outdoor recreation", "Ignore animals outdoors"],
        failure=["Toxic buildup deaths; total crop loss into starvation"],
        exits=["Fallout ended; toxicity declining"],
        followup=["Replant; bury rot"],
        layer=["COMMANDER", "NEEDLE", "REFLEX"],
        urls=[URL["toxic"], URL["events"]],
        importance="CRITICAL",
        confidence=0.82,
    )

    emerg(
        "PLAYBOOK-MENTAL_BREAK-0001",
        "mental_break_risk",
        "Mental Break Risk",
        triggers=["Mood CRITICAL or multiple pawns near break"],
        severity=[{"level": "HIGH"}],
        immediate=["Reduce labor pressure", "Improve recreation/food/environment"],
        priority=["Prevent break cascade", "Separate volatile social fights"],
        responses=["Fine/lavish meals if affordable", "Recreation buildings", "Tian'an / joy schedules"],
        branches=[
            {"if": "Paste mood penalty contributing", "then": "Temporary better meals for at-risk pawns", "else": "Fix other mood drains"},
            {"if": "Break already active", "then": "Draft/arrest per break type; protect others", "else": "Preventive mood care"},
        ],
        do_not=["Force painful surgery on near-break pawns without need"],
        failure=["Mental break cascade; destructive breaks in power rooms"],
        exits=["Moods stabilized above break risk qualitative band"],
        followup=["Address root: beauty, space, recreation, drugs policy"],
        layer=["NEEDLE", "COMMANDER", "REFLEX"],
        urls=[URL["basics"], URL["food"]],
        confidence=0.72,
    )

    emerg(
        "PLAYBOOK-INFECTION-0001",
        "infection",
        "Infection",
        triggers=["Infected injury; immunity race failing"],
        severity=[{"level": "HIGH"}, {"level": "CRITICAL", "if": "Immunity behind severity"}],
        immediate=["Bed rest", "Best available tend quality", "Clean environment"],
        priority=["Maximize tend quality", "Support immunity"],
        responses=["Industrial/glitter medicine on lethal infections", "Amputate if limb infection otherwise fatal and surgery viable"],
        branches=[
            {"if": "Doctor skill LOW", "then": "Wait for best doctor; avoid botched surgery unless last resort", "else": "Consider surgical options"},
        ],
        do_not=["Ignore infection until coma"],
        failure=["Pawn death; outbreak of multiple infections post-raid"],
        exits=["Infection cleared or safely amputated"],
        followup=["Improve hospital cleanliness"],
        layer=["NEEDLE", "REFLEX"],
        urls=[URL["basics"]],
        confidence=0.7,
    )

    emerg(
        "PLAYBOOK-WINTER_PREP-0001",
        "winter_preparation",
        "Winter Preparation",
        triggers=["Growing season nearing end in seasonal biome"],
        severity=[{"level": "HIGH"}],
        immediate=["Audit food buffer vs winter length qualitatively"],
        priority=["Calories", "Heat", "Clothing"],
        responses=["Expand fast crops", "Hunt", "Sew parkas", "Fuel stock"],
        branches=[
            {"if": "Food buffer LOW", "then": "Emergency rice + hunting", "else": "Maintain corn labor efficiency"},
            {"if": "Hydroponics available with reliable power", "then": "Indoor winter grow optional", "else": "Stored food strategy"},
        ],
        do_not=["Start winter depending only on unharvested slow crops"],
        failure=["Winter food failure mode"],
        exits=["Stored nutrition judged SUFFICIENT for winter"],
        followup=["Schedule mid-winter trade if thin"],
        layer=["COMMANDER", "GRAND"],
        urls=u_food,
        confidence=0.76,
    )

    emerg(
        "PLAYBOOK-COMPONENT_SHORTAGE-0001",
        "component_shortage",
        "Component Shortage",
        triggers=["Components INSUFFICIENT for repairs/critical builds"],
        severity=[{"level": "HIGH"}],
        immediate=["Freeze noncritical component bills"],
        priority=["Keep power/medical/comms repairable"],
        responses=["Trade", "Deconstruct unused powered buildings", "Scavenge when safe"],
        branches=[
            {"if": "Traders soon", "then": "Prepare trade goods", "else": "Caravan or raid quest for components"},
        ],
        do_not=["Build vanity turrets during shortage"],
        failure=["Unrepairable grid; stalled colony"],
        exits=["Component stockpile above qualitative LOW"],
        followup=["Fabrication research long-term"],
        layer=["COMMANDER", "NEEDLE"],
        urls=[URL["basics"], URL["steam_beginner"]],
        confidence=0.7,
    )

    emerg(
        "PLAYBOOK-WEALTH_SPIKE-0001",
        "wealth_spike",
        "Wealth Spike",
        triggers=["Sudden loot/quest/golden furniture wealth jump"],
        severity=[{"level": "HIGH"}],
        immediate=["Compare defensive readiness to new wealth"],
        priority=["Defense upgrade OR wealth reduction"],
        responses=["Sell clutter", "Upgrade weapons/armor", "Avoid further decoration"],
        branches=[
            {"if": "Defenses already strong", "then": "Absorb wealth; invest in combat gear", "else": "Aggressively declutter and fortify"},
        ],
        do_not=["Ignore raid-point coupling of wealth"],
        failure=["Underdefended wealth wipe"],
        exits=["Defense posture matches threat expectation"],
        followup=["Update grand doctrine wealth tolerance"],
        layer=["GRAND", "COMMANDER"],
        urls=[URL["wealth"], URL["raid_points"]],
        confidence=0.77,
    )

    emerg(
        "PLAYBOOK-RECRUIT_OPP-0001",
        "recruitment_opportunity",
        "Recruitment Opportunity",
        triggers=["Prisoner or join event with useful skills"],
        severity=[{"level": "MEDIUM"}],
        immediate=["Evaluate passions, traits, incapabilities, loyalty"],
        priority=["Colony need fit", "Food/bed capacity", "Raid-point impact"],
        responses=["Reduce resistance then recruit", "Reject/release if unfit"],
        branches=[
            {"if": "Unwaveringly loyal", "then": "Cannot recruit; choose other prisoner goals", "else": "Standard recruit path"},
            {"if": "Food CRITICAL", "then": "Delay recruitment", "else": "Proceed if skills justify"},
        ],
        do_not=["Auto-recruit every downed raider"],
        failure=["Overexpansion failure mode"],
        exits=["Decision recorded; prisoner agenda set"],
        followup=["Integrate work priorities and apparel"],
        layer=["COMMANDER", "NEEDLE"],
        urls=[URL["prisoner"], URL["wealth"]],
        confidence=0.75,
    )

    emerg(
        "PLAYBOOK-CARAVAN_PREP-0001",
        "caravan_preparation",
        "Caravan Preparation",
        triggers=["Need to form caravan for trade/quest/relocation"],
        severity=[{"level": "MEDIUM"}, {"level": "HIGH", "if": "Long dangerous route"}],
        immediate=["Select non-critical pawns", "Pack food/medicine/weapons"],
        priority=["Base still defended", "Caravan combat viable", "Pack capacity"],
        responses=["Add pack animals", "Bring spoilage-safe food", "Check weather/season"],
        branches=[
            {"if": "Toxic fallout on home map", "then": "Relocation caravan may be survival tool", "else": "Standard trade caravan"},
            {"if": "Only doctor would leave", "then": "Abort or wait", "else": "Proceed"},
        ],
        do_not=["Send all fighters leaving base empty during high alert"],
        failure=["Caravan lost; base raid while gone"],
        exits=["Caravan launched with checklist complete"],
        followup=["Monitor ambush readiness"],
        layer=["COMMANDER", "NEEDLE"],
        urls=[URL["caravan"], URL["events"]],
        confidence=0.74,
    )

    return books


def build_failures() -> dict[str, list[dict[str, Any]]]:
    specs: list[tuple[str, str, str, str, list[str]]] = [
        ("FOOD_COLLAPSE", "Food production and storage cascade failure", "FOOD", "CRITICAL", [URL["food"], URL["events"]]),
        ("STARVATION", "Colonists dying or near death from malnutrition", "FOOD", "CRITICAL", [URL["food"]]),
        ("FREEZER_FAILURE", "Cold chain lost; mass spoilage", "FOOD", "CRITICAL", [URL["food"], URL["events"]]),
        ("POWER_FAILURE", "Critical grid down", "POWER", "CRITICAL", [URL["events"], URL["solar"], URL["battery"]]),
        ("COMPONENT_SHORTAGE", "Cannot repair or build essential powered tech", "ECONOMY", "HIGH", [URL["basics"]]),
        ("STEEL_SHORTAGE", "Construction/defense stalled for metal", "ECONOMY", "HIGH", [URL["basics"]]),
        ("MEDICINE_SHORTAGE", "Cannot tend lethal injuries/diseases well", "HEALTH", "CRITICAL", [URL["basics"]]),
        ("DOCTOR_UNAVAILABLE", "No capable medical pawn", "HEALTH", "CRITICAL", [URL["basics"]]),
        ("INFECTION", "Wound infection winning immunity race", "HEALTH", "CRITICAL", [URL["basics"]]),
        ("DISEASE_OUTBREAK", "Multiple disease cases overwhelming care", "HEALTH", "CRITICAL", [URL["basics"]]),
        ("MASS_BLEEDING", "Multiple untreated bleeding pawns", "HEALTH", "CRITICAL", [URL["defense"]]),
        ("FIRE", "Uncontrolled fire event", "DISASTER", "HIGH", [URL["battery"], URL["defense"]]),
        ("BASE_BURNING", "Structural conflagration threatening colony core", "DISASTER", "CRITICAL", [URL["defense"]]),
        ("MENTAL_BREAK_CASCADE", "Chained mental breaks", "MOOD", "CRITICAL", [URL["basics"], URL["food"]]),
        ("LOW_MOOD", "Chronic near-break colony mood", "MOOD", "HIGH", [URL["basics"]]),
        ("WEALTH_SPIKE", "Sudden wealth without defense match", "WEALTH", "HIGH", [URL["wealth"], URL["raid_points"]]),
        ("UNDERDEFENDED_WEALTH", "High wealth, weak combat posture", "WEALTH", "CRITICAL", [URL["wealth"], URL["defense"]]),
        ("RAID_WIPE", "Raid defeated colony", "COMBAT", "CRITICAL", [URL["defense"], URL["raid_points"]]),
        ("MECHANOID_FAILURE", "Mechanoid raid overwhelmed defenses", "COMBAT", "CRITICAL", [URL["defense"], URL["endgame"]]),
        ("MANHUNTER_LOCKDOWN", "Manhunter pack denies outdoor work", "COMBAT", "HIGH", [URL["events"], URL["defense"]]),
        ("INFESTATION", "Insect infestation in mountain/base", "COMBAT", "CRITICAL", [URL["defense"]]),
        ("TEMPERATURE_EXTREME", "Lethal heat/cold exposure", "ENVIRONMENT", "CRITICAL", [URL["events"]]),
        ("TOXIC_FALLOUT", "Fallout poisoning outdoors and killing plants", "ENVIRONMENT", "CRITICAL", [URL["toxic"], URL["events"]]),
        ("WINTER_FOOD_FAILURE", "Seasonal biome food ran out in winter", "FOOD", "CRITICAL", [URL["food"]]),
        ("NO_RECREATION", "No joy sources causing mood failure", "MOOD", "HIGH", [URL["basics"]]),
        ("NO_SLEEP", "Rest deprivation / bed shortage", "MOOD", "HIGH", [URL["basics"]]),
        ("WORK_PRIORITY_FAILURE", "Wrong work priorities stall survival tasks", "WORK", "HIGH", [URL["basics"], URL["quickstart"]]),
        ("NO_COOK", "No cooking path and no paste", "FOOD", "HIGH", [URL["food"], URL["paste"]]),
        ("NO_GROWER", "No capable grower during farm dependence", "FOOD", "HIGH", [URL["food"]]),
        ("NO_CONSTRUCTOR", "Cannot build/repair critical structures", "WORK", "HIGH", [URL["basics"]]),
        ("NO_RESEARCHER", "Research stalled indefinitely", "RESEARCH", "MEDIUM", [URL["basics"]]),
        ("RECRUITMENT_OVEREXPANSION", "Too many mouths/raid points after recruits", "RECRUITMENT", "HIGH", [URL["prisoner"], URL["wealth"]]),
        ("ANIMAL_FOOD_COLLAPSE", "Tamed animals starving / competing with colonists", "FOOD", "HIGH", [URL["food"]]),
        ("CARAVAN_FAILURE", "Caravan destroyed or lost", "CARAVAN", "HIGH", [URL["caravan"]]),
        ("PRISON_BREAK", "Prisoners escaped violently", "SECURITY", "HIGH", [URL["prisoner"]]),
        ("BATTERY_FIRE", "Zzzt/short circuit battery fire", "POWER", "HIGH", [URL["battery"]]),
        ("SOLAR_FLARE_DEPENDENCY", "Colony plan assumes electronics during flare", "POWER", "HIGH", [URL["solar"], URL["events"]]),
        ("POLLUTION_FAILURE", "Biotech pollution harms colony systems", "BIOTECH", "HIGH", [URL["basics"]],),
        ("MECH_CONTROL_FAILURE", "Mechanitor bandwidth/control collapse", "BIOTECH", "HIGH", [URL["basics"]],),
        ("ANOMALY_CONTAINMENT_FAILURE", "Contained entity escape / metalhorror surprise", "ANOMALY", "CRITICAL", [URL["containment"], URL["anomaly_guide"]]),
    ]

    clean_specs: list[tuple[str, str, str, str, list[str]]] = list(specs)

    modes: list[dict[str, Any]] = []
    topic_counters: dict[str, int] = {}
    for key, title, cat, sev, urls in clean_specs:
        topic = {
            "FOOD": "FOOD",
            "POWER": "POWER",
            "ECONOMY": "ECON",
            "HEALTH": "HEALTH",
            "DISASTER": "DISASTER",
            "MOOD": "MOOD",
            "WEALTH": "WEALTH",
            "COMBAT": "COMBAT",
            "ENVIRONMENT": "ENV",
            "WORK": "WORK",
            "RESEARCH": "RESEARCH",
            "RECRUITMENT": "RECRUIT",
            "CARAVAN": "CARAVAN",
            "SECURITY": "SECURITY",
            "BIOTECH": "BIOTECH",
            "ANOMALY": "ANOMALY",
        }[cat]
        topic_counters[topic] = topic_counters.get(topic, 0) + 1
        n = topic_counters[topic]
        dlc = []
        conf = 0.74
        if key in {"POLLUTION_FAILURE", "MECH_CONTROL_FAILURE"}:
            dlc = ["Biotech"]
            conf = 0.55
        if key == "ANOMALY_CONTAINMENT_FAILURE":
            dlc = ["Anomaly"]

        warn = [f"Emerging risk pattern for {key}", "Capability or buffer trending INSUFFICIENT"]
        causes = [f"Pathway associated with {key}", "Phase pressure exceeded redundancy"]
        imm = ["Stabilize life-critical systems", "Select matching emergency playbook"]
        med = ["Repair root cause", "Adjust recruitment/wealth/defense posture"]
        prev = ["Keep qualitative buffers", "Train backup pawns for critical roles"]
        mistakes = ["Single points of failure", "Ignoring warning signs"]

        if key == "FOOD_COLLAPSE":
            warn = ["Meals dwindling", "Fields damaged", "Hauling backlog on harvests"]
            causes = ["Blight/fire/fallout", "No grower", "Freezer/power loss"]
            imm = ["Emergency food acquisition", "Protect remaining crops"]
        if key == "STARVATION":
            warn = ["Malnutrition hediffs rising", "No meals in stockpile"]
            imm = ["Any safe nutrition now", "Protect growers"]
        if key == "FREEZER_FAILURE":
            warn = ["Freezer above freezing", "Coolers off", "Door left open in heat wave"]
            causes = ["Power loss", "Insufficient coolers", "Solar flare"]
        if key == "TOXIC_FALLOUT":
            warn = ["Fallout active", "Outdoor toxic buildup", "Crops dying"]
            urls = [URL["toxic"], URL["events"]]
            imm = ["Roof colonists/animals", "Indoor food plan"]
        if key == "ANOMALY_CONTAINMENT_FAILURE":
            warn = ["Containment strength inadequate", "Entity activity HIGH", "Harvester without inhibitors"]
            causes = ["Overcrowded platforms", "Powered containment devices offline"]
            imm = ["Recapture", "Isolate metalhorror suspects", "Restore containment gear"]
            urls = [URL["containment"], URL["anomaly_guide"]]
        if key == "RAID_WIPE":
            warn = ["Incoming points exceed prior successful defense", "Weapons outdated"]
        if key == "SOLAR_FLARE_DEPENDENCY":
            warn = ["No non-electric temperature tools", "Turret-only defense"]
            urls = [URL["solar"], URL["events"]]
        if key == "BATTERY_FIRE":
            urls = [URL["battery"]]
            warn = ["Large battery bank", "Wood surroundings", "Unroofed battery"]
        if key == "RECRUITMENT_OVEREXPANSION":
            warn = ["Beds/food tight after joins", "Raid difficulty jumping with pop"]
            urls = [URL["prisoner"], URL["wealth"]]
        if key == "CARAVAN_FAILURE":
            urls = [URL["caravan"]]
            warn = ["Undermanned caravan", "Essential-only roster traveling"]
        if key in {"POLLUTION_FAILURE", "MECH_CONTROL_FAILURE"}:
            warn = [f"DLC-specific degradation pattern ({key})", "Bandwidth/pollution pressure rising"]
            mistakes = ["Engaging Biotech systems without fallback labor"]

        modes.append(
            failure(
                f"FAILURE-{topic}-{n:04d}",
                f"{key}: {title}",
                cat,
                sev,
                warnings=warn,
                causes=causes,
                immediate=imm,
                medium=med,
                prevention=prev,
                mistakes=mistakes,
                urls=urls,
                dlc=dlc,
                confidence=conf,
            )
        )
        # stash key for colony killers filter
        modes[-1]["failure_key"] = key

    killers = []
    for i, m in enumerate(modes, start=1):
        if m["severity"] != "CRITICAL":
            continue
        k = dict(m)
        k["id"] = f"FAILURE-KILL-{i:04d}"
        k["name"] = f"Colony killer view: {m['name']}"
        k["category"] = "COLONY_KILLER"
        k["canonical_failure_id"] = m["id"]
        killers.append(k)
    warnings = []
    prevention = []
    for i, m in enumerate(modes, start=1):
        warnings.append(
            failure(
                f"FAILURE-WARN-{i:04d}",
                f"Warning signs bundle: {m['failure_key']}",
                "WARNING_SIGN",
                "MEDIUM",
                warnings=m["warning_signs"],
                causes=m["likely_causes"],
                immediate=["Increase monitoring frequency", "Pre-stage playbook"],
                medium=["Fix underlying buffer"],
                prevention=m["prevention"],
                mistakes=["Waiting until CRITICAL"],
                urls=m["cited_urls"],
                dlc=m["dlc_required"],
                confidence=m["confidence"],
                importance="HIGH",
            )
        )
        prevention.append(
            failure(
                f"FAILURE-PREV-{i:04d}",
                f"Prevention pattern: {m['failure_key']}",
                "PREVENTION",
                "MEDIUM",
                warnings=m["warning_signs"],
                causes=m["likely_causes"],
                immediate=m["prevention"],
                medium=["Institutionalize redundancy in doctrine"],
                prevention=m["prevention"],
                mistakes=m["common_mistakes"],
                urls=m["cited_urls"],
                dlc=m["dlc_required"],
                confidence=m["confidence"],
                importance="HIGH",
            )
        )

    # strip helper key from modes
    for m in modes:
        m.pop("failure_key", None)

    return {
        "failure_modes.jsonl": modes,
        "colony_killers.jsonl": killers,
        "warning_signs.jsonl": warnings,
        "prevention_patterns.jsonl": prevention,
    }


def build_doctrines() -> dict[str, list[dict[str, Any]]]:
    grand_names = [
        ("SURVIVALIST", "Prioritize buffers and redundancy over expansion"),
        ("BALANCED", "Keep food, defense, research, and mood advancing together"),
        ("TECH_RUSH", "Accept early risk to unlock power/defense tech faster"),
        ("WEALTH_CONTROL", "Throttle market value until combat posture is ready"),
        ("DEFENSE_FIRST", "Invest in fortifications and weapons ahead of luxury"),
        ("BUILDER", "Expand infrastructure and rooms as primary progress metric"),
        ("TRADE_ECONOMY", "Specialize production for traders and caravans"),
        ("SELF_SUFFICIENT", "Minimize caravan reliance; local loops for food/power"),
        ("CRAFTING_ECONOMY", "Quality crafting as wealth and equipment engine"),
        ("MILITARIST", "Combat readiness and raid loot as growth path"),
        ("EXPANSIONIST", "Grow population and map control when buffers allow"),
        ("LOW_LABOR", "Prefer paste, automation, animals/mechs to save pawn time"),
        ("MECH_FOCUSED", "Biotech mechanitor labor substitution when DLC present"),
        ("ROYALTY_FOCUSED", "Empire titles/psycasts as strategic spine"),
        ("IDEOLOGY_FOCUSED", "Align production and mood with precepts"),
        ("BIOTECH_ARCHITECT", "Genes/children/mechs as long-horizon design"),
        ("ANOMALY_SCHOLAR", "Controlled anomaly study with containment discipline"),
    ]
    grands = []
    for i, (name, goal) in enumerate(grand_names, start=1):
        dlc = []
        if "MECH" in name or "BIOTECH" in name:
            dlc = ["Biotech"]
        if "ROYALTY" in name:
            dlc = ["Royalty"]
        if "IDEOLOGY" in name:
            dlc = ["Ideology"]
        if "ANOMALY" in name:
            dlc = ["Anomaly"]
        grands.append(
            doctrine(
                f"DOCTRINE-{i:04d}",
                name,
                ["GRAND"],
                long_term=goal,
                risk="LOW" if name in {"SURVIVALIST", "WEALTH_CONTROL", "DEFENSE_FIRST"} else "MEDIUM",
                wealth="Minimize non-combat wealth" if name == "WEALTH_CONTROL" else "Grow wealth only with defense margin",
                food="Large qualitative buffers; paste acceptable under labor stress",
                research="Survival tech first; then doctrine specialties",
                defense="Never trail raid-point growth",
                recruitment="Fill critical skills; avoid vanity headcount",
                trade="Use traders before risky caravans unless doctrine is TRADE_ECONOMY",
                expansion="Only after food/power/defense buffers SUFFICIENT",
                transitions=[
                    "Advance phase when food and defense buffers are SUFFICIENT",
                    "Retreat to SURVIVALIST behaviors on CRITICAL failure signs",
                ],
                failures=["Food CRITICAL", "Underdefended wealth", "Mood cascade"],
                urls=[URL["basics"], URL["wealth"], URL["food"], URL["defense"]],
                dlc=dlc,
                confidence=0.66,
                evidence="COMMON_STRATEGY",
                notes="Named doctrines are reusable postures, not mandatory labels.",
            )
        )

    commander = [
        playbook(
            "PLAYBOOK-COMMANDER-0001",
            "Commander: Stabilize Early Colony",
            triggers=["EARLY phase; survival systems incomplete"],
            severity=[{"level": "HIGH"}],
            immediate=["Shelter", "Food path", "Work priorities"],
            priority=["Life support", "Food", "Power", "Defense"],
            responses=["Apply crashlanded playbooks conditionally"],
            branches=[{"if": "Food LOW", "then": "Low food playbook", "else": "Continue week1 plan"}],
            do_not=["Rigid single build order"],
            failure=["Any CRITICAL failure mode"],
            exits=["EARLY exit criteria met"],
            followup=["Select mid doctrine"],
            layer=["COMMANDER"],
            urls=[URL["basics"], URL["quickstart"]],
            confidence=0.75,
        ),
        playbook(
            "PLAYBOOK-COMMANDER-0002",
            "Commander: Match Defense to Wealth",
            triggers=["MID/LATE wealth rising"],
            severity=[{"level": "HIGH"}],
            immediate=["Audit raid readiness"],
            priority=["Weapons", "Cover", "Medicine", "Then luxury"],
            responses=["Fortify or declutter"],
            branches=[{"if": "Wealth spike", "then": "Wealth spike playbook", "else": "Steady upgrades"}],
            do_not=["Ignore sapper/droppod contingencies"],
            failure=["UNDERDEFENDED_WEALTH"],
            exits=["Defense posture judged matched"],
            followup=["Resume economy goals"],
            layer=["COMMANDER", "GRAND"],
            urls=[URL["wealth"], URL["defense"]],
            confidence=0.78,
        ),
        playbook(
            "PLAYBOOK-COMMANDER-0003",
            "Commander: Seasonal Food Planning",
            triggers=["Seasonal biome"],
            severity=[{"level": "HIGH"}],
            immediate=["Winter prep timeline"],
            priority=["Calories", "Heat", "Clothing"],
            responses=["Winter preparation playbook"],
            branches=[{"if": "Toxic fallout", "then": "Fallout playbook overrides"}, {"if": "Year-round tile", "then": "Skip winter reserve intensity"}],
            do_not=["Assume summer farms cover winter automatically"],
            failure=["WINTER_FOOD_FAILURE"],
            exits=["Winter reserve SUFFICIENT"],
            followup=["Replant spring"],
            layer=["COMMANDER"],
            urls=[URL["food"], URL["events"]],
            confidence=0.76,
        ),
        playbook(
            "PLAYBOOK-COMMANDER-0004",
            "Commander: Recruitment Gate",
            triggers=["Recruitment opportunity"],
            severity=[{"level": "MEDIUM"}],
            immediate=["Skill/trait audit"],
            priority=["Needs fit", "Buffers", "Raid-point impact"],
            responses=["Recruitment opportunity playbook"],
            branches=[{"if": "Buffers LOW", "then": "Delay", "else": "Recruit if passions fill gaps"}],
            do_not=["Recruit into CRITICAL food"],
            failure=["RECRUITMENT_OVEREXPANSION"],
            exits=["Decision committed"],
            followup=["Integrate pawn"],
            layer=["COMMANDER"],
            urls=[URL["prisoner"]],
            confidence=0.74,
        ),
    ]

    reflex_specs = [
        ("Active fire", "CRITICAL", "Extinguish and stop spread", ["Assign firefighting intent", "Create firebreaks"], ["Ignore fire to finish hauling"], "No spreading fire in critical rooms"),
        ("Critical bleed", "CRITICAL", "Stop life-threatening bleeding", ["Rescue to bed", "Immediate tend intent"], ["Elective tasks first"], "Bleeding controlled or pawn dead"),
        ("Pawn downed in danger", "CRITICAL", "Extract downed ally from threat", ["Rescue/draft escort intent"], ["Leave downed in fire/hostiles"], "Pawn in safe bed or lost"),
        ("Active hostile threat", "CRITICAL", "Survive engagement", ["Draft fighters", "Take cover positions"], ["Scatter unarmed"], "Hostiles gone"),
        ("Manhunter pack", "HIGH", "Deny outdoor exposure", ["Stay indoors until safe corridor"], ["Casual hunting outside"], "Pack gone or safely cleared"),
        ("Imminent starvation", "CRITICAL", "Acquire emergency nutrition", ["Any safe feeding intent"], ["Start nonfood construction projects"], "Malnutrition trend reversing"),
        ("Lethal heat", "CRITICAL", "Shelter from heatstroke", ["Move indoors to cooled space", "Remove hot apparel"], ["Long outdoor hauls"], "Safe body temperature"),
        ("Lethal cold", "CRITICAL", "Shelter from hypothermia", ["Heated room", "Warm apparel"], ["Unprotected outdoor work"], "Safe body temperature"),
        ("Catastrophic power loss affecting survival", "CRITICAL", "Restore life support without electronics if needed", ["Non-electric heat/cool intents", "Protect thawing food"], ["Wait passively in lethal rooms"], "Survival temps/food stable"),
        ("Dangerous mental state requiring immediate action", "HIGH", "Contain break harm", ["Arrest/draft response per break type", "Protect others"], ["Socialize into violent break"], "Break ended"),
        ("Containment breach", "CRITICAL", "Resecure entity without unnecessary kill", ["Recapture intent", "Alert fighters"], ["Ignore escape"], "Entity held or neutralized"),
    ]
    reflexes = []
    for i, (trig, sev, obj, resp, dont, exit_c) in enumerate(reflex_specs, start=1):
        reflexes.append(
            playbook(
                f"PLAYBOOK-REFLEX-{i:04d}",
                f"Reflex: {trig}",
                triggers=[trig],
                severity=[{"level": sev}],
                immediate=[obj],
                priority=[obj],
                responses=resp,
                branches=[{"if": "Threat to multiple pawns", "then": "Prioritize group survival intents", "else": "Focus single casualty"}],
                do_not=dont + ["Issue raw RIMAPI/controller mutation instructions"],
                failure=["Escalation into colony killer failure mode"],
                exits=[exit_c],
                followup=["Hand off to Needle/Commander for recovery"],
                layer=["REFLEX"],
                urls=[URL["basics"], URL["defense"], URL["events"], URL["containment"]],
                importance="CRITICAL",
                confidence=0.7,
                reflex=[obj],
            )
        )

    needle_names = [
        "FOOD_LOW",
        "NO_MEALS",
        "RAW_FOOD_AVAILABLE",
        "PAWN_IDLE",
        "CONSTRUCTION_BLOCKED",
        "POWER_MARGIN_LOW",
        "BATTERY_LOW",
        "RESEARCH_IDLE",
        "DOCTOR_NEEDED",
        "FIRE_ACTIVE",
        "HOSTILE_ACTIVE",
        "POST_RAID",
        "WINTER_CLOSE",
        "RECREATION_LOW",
        "BED_SHORTAGE",
        "MEDICINE_LOW",
    ]
    needles = []
    for i, name in enumerate(needle_names, start=1):
        needles.append(
            playbook(
                f"PLAYBOOK-NEEDLE-{i:04d}",
                f"Needle card: {name}",
                triggers=[name],
                severity=[{"level": "MEDIUM"}] if "ACTIVE" not in name and name not in {"FOOD_LOW", "DOCTOR_NEEDED"} else [{"level": "HIGH"}],
                immediate=[f"Resolve short-horizon condition {name}"],
                priority=["Safety", "Survival needs", "Productivity"],
                responses=[f"Select conditional tactics for {name} without long-horizon replanning"],
                branches=[
                    {"if": "Escalates to emergency", "then": "Escalate matching playbook/reflex", "else": "Local tactical fix"}
                ],
                do_not=["Open new grand strategy mid-card unless failure"],
                failure=[f"{name} unresolved into failure mode"],
                exits=[f"{name} cleared"],
                followup=["Return to commander queue"],
                layer=["NEEDLE"],
                urls=[URL["basics"], URL["food"], URL["events"], URL["defense"]],
                confidence=0.68,
                importance="HIGH",
                needle=[name],
            )
        )

    return {
        "grand_strategy_doctrines.jsonl": grands,
        "commander_playbooks.jsonl": commander,
        "reflex_rules.jsonl": reflexes,
        "needle_decision_cards.jsonl": needles,
    }


def build_relations() -> dict[str, list[dict[str, Any]]]:
    syn = [
        rel("STRAT-REL-0001", "SYNERGIZES_WITH", "geothermal_power", "stable_freezer", note="Reliable power supports cold chain.", urls=[URL["food"], URL["battery"]]),
        rel("STRAT-REL-0002", "SYNERGIZES_WITH", "nutrient_paste", "low_cook_skill_colony", note="Paste bypasses cooking labor and poisoning.", urls=[URL["paste"]]),
        rel("STRAT-REL-0003", "SYNERGIZES_WITH", "hospital_cleanliness", "medical_outcomes", note="Clean tends reduce infection/poisoning risk.", urls=[URL["basics"]]),
        rel("STRAT-REL-0004", "SYNERGIZES_WITH", "battery_storage", "solar_wind_mix", note="Storage smooths intermittent generation.", urls=[URL["battery"], URL["events"]]),
        rel("STRAT-REL-0005", "SYNERGIZES_WITH", "stone_walls", "fire_resilience", note="Stone limits fire cascade vs wood.", urls=[URL["battery"], URL["defense"]]),
    ]
    conf = [
        rel("STRAT-REL-0101", "CONFLICTS_WITH", "wealth_growth", "underdeveloped_defense", note="Wealth raises raid points; weak defense fails.", urls=[URL["wealth"], URL["raid_points"]]),
        rel("STRAT-REL-0102", "CONFLICTS_WITH", "turret_reliance", "solar_flare", note="Flares disable powered turrets.", urls=[URL["solar"], URL["events"]]),
        rel("STRAT-REL-0103", "CONFLICTS_WITH", "hydroponics_food_plan", "unreliable_power", note="Indoor farms die when power dies.", urls=[URL["events"], URL["food"]]),
        rel("STRAT-REL-0104", "CONFLICTS_WITH", "killbox_only_defense", "sapper_droppod_raids", note="Arrival modes can bypass funnels.", urls=[URL["defense"]]),
        rel("STRAT-REL-0105", "CONFLICTS_WITH", "recruitment_spree", "food_buffer_low", note="More mouths deepen food crises.", urls=[URL["prisoner"], URL["food"]]),
    ]
    pre = [
        rel("STRAT-REL-0201", "REQUIRES", "hydroponics", "high_power_reliability", note="Sunlamps/basins need steady electricity.", urls=[URL["food"], URL["events"]]),
        rel("STRAT-REL-0202", "REQUIRES", "battery_buildings", "battery_research", note="Battery project unlocks construction.", urls=[URL["battery"]]),
        rel("STRAT-REL-0203", "REQUIRES", "recruitment_attempts", "resistance_reduced_or_zero", note="Resistance must be handled before recruit.", urls=[URL["prisoner"]]),
        rel("STRAT-REL-0204", "REQUIRES", "safe_anomaly_harvesting", "containment_margin_and_inhibitors", note="Harvesters cut containment strength.", urls=[URL["containment"]]),
        rel("STRAT-REL-0205", "REQUIRES", "caravan_success", "combat_capable_escort_and_food", note="Lost caravans are total losses.", urls=[URL["caravan"]]),
    ]
    counters = [
        rel("STRAT-REL-0301", "COUNTERS", "nutrient_paste", "cooking_labor_demand", note="Paste reduces cook workload.", urls=[URL["paste"]]),
        rel("STRAT-REL-0302", "COUNTERS", "emp_tools", "mechanoid_burst_windows", note="EMP stuns create damage windows.", urls=[URL["defense"], URL["endgame"]]),
        rel("STRAT-REL-0303", "COUNTERS", "roof_restriction", "toxic_fallout_exposure", note="Roofing blocks fallout exposure.", urls=[URL["toxic"]]),
        rel("STRAT-REL-0304", "COUNTERS", "wealth_declutter", "raid_point_pressure", note="Lowering clutter slows wealth points.", urls=[URL["wealth"]]),
        rel("STRAT-REL-0305", "COUNTERS", "passive_cooler_campfire", "solar_flare_temp_risk", note="Non-electric temp tools work in flares.", urls=[URL["solar"], URL["events"]]),
    ]
    transitions = [
        rel("STRAT-REL-0401", "TRANSITIONS_TO", "EARLY_survival", "MID_defense_economy", note="Exit early when food/power/defense buffers SUFFICIENT.", urls=[URL["basics"], URL["wealth"]]),
        rel("STRAT-REL-0402", "TRANSITIONS_TO", "MID_stable", "LATE_endgame_prep", note="Late when wealth high and ending path chosen.", urls=[URL["endgame"]]),
        rel("STRAT-REL-0403", "TRANSITIONS_TO", "any_phase", "SURVIVALIST_doctrine", note="Drop to survivalist on CRITICAL failure signs.", urls=[URL["food"], URL["defense"]]),
        rel("STRAT-REL-0404", "TRANSITIONS_TO", "rice_bridge", "corn_labor_efficiency", note="After buffer stable, shift acreage if labor scarce.", urls=[URL["food"], URL["reddit_rice"]]),
        rel("STRAT-REL-0405", "TRANSITIONS_TO", "visitor_trade", "caravan_expedition", note="Caravan when visitors cannot supply needs.", urls=[URL["caravan"]]),
    ]
    return {
        "synergies.jsonl": syn,
        "conflicts.jsonl": conf,
        "prerequisites.jsonl": pre,
        "counters.jsonl": counters,
        "transitions.jsonl": transitions,
    }


def build_sources_staging() -> list[dict[str, Any]]:
    rows = []
    for key, url in URL.items():
        domain = url.split("/")[2]
        rows.append(
            {
                "staging_key": key,
                "url": url,
                "domain": domain,
                "title_hint": key,
                "reliability_class_guess": "A_REFERENCE" if "rimworldwiki.com" in domain else "C_EXPERIENCED_COMMUNITY",
                "wave": "wave-doctrine",
                "accessed_note": "Discovered during wave-doctrine research; merger assigns SRC- IDs",
            }
        )
    return rows


def write_conflicts_md() -> None:
    path = ROOT / "CONFLICTS_AND_DISAGREEMENTS.md"
    body = """# Conflicts and Disagreements

Fact disagreements and strategy contests are recorded here after research.
Batch 1: empty skeleton. Wave-doctrine seeds contested topics below.

## Contested strategy topics

### Killboxes
- Status: CONTESTED
- Versions: 1.5 (tactics also discussed across 1.4–1.5 guides)
- Positions:
  - A: Killboxes are a common, effective way to concentrate fire and deny enemy cover for large raids.
  - B: Killbox-only plans fail against sappers, breachers, drop pods, and some mechanoid compositions; diversified defense is required.
- Supporting cited_urls:
  - A/B: https://www.rimworldwiki.com/wiki/Defense_tactics
  - A: https://www.rimworldwiki.com/wiki/Advanced_Endgame_Guide
- Notes: Treat as conditional tool, not universal best. `threshold_source_supported: false` for any “minimum killbox size” claims without formula citation.
- Playstyle dependency: high-wealth late game vs low-pop wealth-control colonies.

### Rice vs corn
- Status: CONTESTED (strategy) / partially SETTLED_FACT (crop tradeoffs)
- Versions: 1.5
- Positions:
  - Fact half: Rice is faster/more labor; corn is slower/less labor and cannot use hydroponics; potatoes tolerate poor soil.
  - Strategy half: Players disagree on default midgame crop mix and exact tiles-per-pawn (community numbers vary).
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Food
  - https://www.reddit.com/r/RimWorld/comments/1jvdp7d/how_much_rice_tiles_do_you_need_using_nutrient/
- Notes: Encode as conditional: rice for crises/starts; corn when labor scarce; do not invent a single best tile count. Qualitative buffers only unless citing wiki tables.

### Nutrient paste
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Best nutrition efficiency and anti-poisoning; strong when labor/cook skill is weak.
  - B: Mood penalty and power dependence make paste dangerous during mood crises and flares; meals preferred when cook/kitchen are good.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Nutrient_paste_meal
  - https://www.rimworldwiki.com/wiki/Food
- Notes: Ideology precepts can flip acceptance. Caravan use is generally poor due to spoil/micro.

### Wealth minimization
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Actively cull wealth to slow raid points until defenses mature.
  - B: Unnecessary on many difficulties; better to grow combat power and accept wealth.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Wealth
  - https://www.rimworldwiki.com/wiki/Raid_points
- Notes: Buildings count less than items for storyteller wealth; still do not invent numeric “safe wealth” caps here without copying sourced formulas into Fact KB.

### Batteries
- Status: CONTESTED (timing) / SETTLED_FACT (need roof; short-circuit risk)
- Versions: 1.5
- Positions:
  - A: Rush Battery with solar/wind for stable coolers and lights.
  - B: Delay batteries to avoid Zzzt fires and component sinks; use fueled gens.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Battery
  - https://www.rimworldwiki.com/wiki/Events_Guide
- Notes: Fact: unroofed batteries short; stored energy worsens short-circuit events.

### Early research order
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Battery/solar path first for power stability.
  - B: Microelectronics/comms/defense tech priority depends on biome and storyteller.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Quickstart_guide
  - https://www.rimworldwiki.com/wiki/Basics
- Notes: No universal order; gate on power fragility and component stock.

### Turrets
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Early turrets save colonist lives.
  - B: Turrets burn components, add wealth, and fail in solar flares; pawns+cover preferred.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Defense_tactics
  - https://www.rimworldwiki.com/wiki/Events_Guide
- Notes: Conditional on component economy and flare risk.

### Animals
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Pack animals and combat animals are force multipliers.
  - B: Animals compete for food, add wealth/raid complexity, and training labor.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Food
  - https://www.rimworldwiki.com/wiki/Defense_tactics
  - https://www.rimworldwiki.com/wiki/Caravan
- Notes: Separate hauling pets vs war animals vs food herds.

### Recruitment thresholds
- Status: CONTESTED
- Versions: 1.5
- Positions:
  - A: Recruit aggressively for labor and combat.
  - B: Strict skill/passion gates; each pawn raises raid pressure and food need.
- Supporting cited_urls:
  - https://www.rimworldwiki.com/wiki/Prisoner
  - https://www.rimworldwiki.com/wiki/Wealth
- Notes: Unwaveringly loyal cannot be recruited. Do not invent numeric “recruit if chance > X” without sourced formula.

## Template

```md
### <topic>
- Status: CONTESTED | SETTLED_FACT | OPEN
- Versions: ...
- Positions: ...
- Supporting source_ids: ...
- Notes: ...
```
"""
    path.write_text(body, encoding="utf-8")


def append_changelog_coverage(counts: dict[str, int]) -> None:
    cl = ROOT / "CHANGELOG.md"
    prev = cl.read_text(encoding="utf-8")
    entry = f"""
## [0.2.0-wave-doctrine] — 2026-09-23

### Added (Batches 13–15)

- Conditional strategy library under `strategy/` (early/mid/late, food, economy, base, trade, caravans, recruitment).
- Crashlanded + emergency playbooks under `playbooks/` (conditional branches; not rigid build orders).
- Failure mode library covering FOOD_COLLAPSE through ANOMALY_CONTAINMENT_FAILURE, plus warning/prevention bundles.
- Grand doctrines, commander playbooks, reflex rules (intent-only), needle decision cards.
- Relations JSONL: synergies, conflicts, prerequisites, counters, transitions.
- Seeded `CONFLICTS_AND_DISAGREEMENTS.md` contested topics.
- Staging sources: `_staging/wave-doctrine/sources.jsonl` (real URLs; no final SRC- IDs).

### Research notes

- Target version tagged `1.5`; strategies marked STRATEGY/COMMON_STRATEGY/CONTESTED as appropriate.
- Numeric thresholds avoided unless grounded; `threshold_source_supported: false` on qualitative advice.
- `source_ids` left empty for merge-qa; records carry `cited_urls`.

### Counts (this wave)

- Strategies: {counts.get('strategies', 0)}
- Playbooks (json files): {counts.get('playbooks', 0)}
- Failure-mode records (all failure files): {counts.get('failures', 0)}
- Doctrines/commander/reflex/needle records: {counts.get('doctrines', 0)}
- Relation records: {counts.get('relations', 0)}
- Staged source URLs: {counts.get('sources', 0)}
"""
    if "## [0.2.0-wave-doctrine]" not in prev:
        cl.write_text(prev.rstrip() + "\n" + entry, encoding="utf-8")

    cov = ROOT / "COVERAGE_REPORT.md"
    text = cov.read_text(encoding="utf-8")
    # Append update section rather than wipe
    appendix = f"""

## Update — wave-doctrine (2026-09-23)

Append-only status for topics owned by Batches 13–15:

| Topic | Status | Notes |
|-------|--------|-------|
| Early game | GOOD | Conditional crashlanded strategies + day0–weeks1_2 playbooks |
| Midgame | GOOD | Wealth/defense/recruit/trade strategies |
| Lategame | PARTIAL | Endgame defense/ship/anomaly; endings beyond ship less deep |
| Failure modes | GOOD | Minimum failure list covered FOOD_COLLAPSE→ANOMALY_CONTAINMENT_FAILURE |
| Grand doctrines | GOOD | Named postures seeded as conditional doctrines |
| Commander playbooks | GOOD | Medium-horizon commander JSONL playbooks |
| Reflex rules | GOOD | Intent/objective only; no RIMAPI actions |
| Needle decision cards | GOOD | Short-horizon cards seeded |
| Strategy library (food/econ/base/trade/caravan/recruit) | GOOD | Conditional records; contested topics flagged |
| Relations graph | PARTIAL | Core synergies/conflicts/prereqs/counters/transitions seeded |
| Conflicts file | GOOD | Contested topics seeded with real URLs |
| Retrieval cards | NOT_STARTED | Deferred to merge-qa |
| Source index final SRC- IDs | NOT_STARTED | URLs staged only |
"""
    if "wave-doctrine (2026-09-23)" not in text:
        cov.write_text(text.rstrip() + "\n" + appendix, encoding="utf-8")


def main() -> None:
    strat_map = build_strategies()
    for name, rows in strat_map.items():
        dump_jsonl(ROOT / "strategy" / name, rows)

    books = build_playbooks()
    for name, obj in books.items():
        dump_json(ROOT / "playbooks" / name, obj)

    fail_map = build_failures()
    for name, rows in fail_map.items():
        dump_jsonl(ROOT / "failures" / name, rows)

    doc_map = build_doctrines()
    for name, rows in doc_map.items():
        dump_jsonl(ROOT / "doctrines" / name, rows)

    rel_map = build_relations()
    for name, rows in rel_map.items():
        dump_jsonl(ROOT / "relations" / name, rows)

    staging_dir = ROOT / "_staging" / "wave-doctrine"
    staging_dir.mkdir(parents=True, exist_ok=True)
    sources = build_sources_staging()
    dump_jsonl(staging_dir / "sources.jsonl", sources)

    # Optional: stage mirror of record ID→URL map for merger
    cite_index = []
    for folder, maps in (
        ("strategy", strat_map),
        ("failures", fail_map),
        ("doctrines", {k: v for k, v in doc_map.items()}),
        ("relations", rel_map),
    ):
        for fname, rows in maps.items():
            for r in rows:
                if isinstance(r, dict) and r.get("id"):
                    cite_index.append(
                        {
                            "id": r["id"],
                            "file": f"{folder}/{fname}",
                            "cited_urls": r.get("cited_urls", []),
                        }
                    )
    for fname, obj in books.items():
        cite_index.append(
            {"id": obj["id"], "file": f"playbooks/{fname}", "cited_urls": obj.get("cited_urls", [])}
        )
    dump_jsonl(staging_dir / "record_citations.jsonl", cite_index)

    write_conflicts_md()

    counts = {
        "strategies": sum(
            len(v)
            for k, v in strat_map.items()
            if k != "strategy_library.jsonl"
        ),
        "strategy_catalog_rows": len(strat_map["strategy_library.jsonl"]),
        "playbooks": len(books),
        "failures": sum(len(v) for v in fail_map.values()),
        "doctrines": sum(len(v) for v in doc_map.values()),
        "relations": sum(len(v) for v in rel_map.values()),
        "sources": len(sources),
    }
    append_changelog_coverage(counts)

    summary = {
        "wave": "wave-doctrine",
        "counts": counts,
        "files_strategy": list(strat_map),
        "files_playbooks": list(books),
        "files_failures": list(fail_map),
        "files_doctrines": list(doc_map),
        "files_relations": list(rel_map),
    }
    dump_json(staging_dir / "wave_summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
