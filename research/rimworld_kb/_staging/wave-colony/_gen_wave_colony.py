#!/usr/bin/env python3
"""Generate wave-colony KB records. Run once from repo; not part of corpus."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STAGING = Path(__file__).resolve().parent
ACCESSED = "2026-09-23"

# URL short keys used in notes
U = {
    "health": "https://rimworldwiki.com/wiki/Health",
    "mood": "https://rimworldwiki.com/wiki/Mood",
    "work": "https://rimworldwiki.com/wiki/Work",
    "combat": "https://rimworldwiki.com/wiki/Combat",
    "raider": "https://rimworldwiki.com/wiki/Raider",
    "power": "https://rimworldwiki.com/wiki/Power",
    "research": "https://rimworldwiki.com/wiki/Research",
    "wealth_mgmt": "https://rimworldwiki.com/wiki/Wealth_management",
    "wealth": "https://rimworldwiki.com/wiki/Wealth",
    "skills": "https://rimworldwiki.com/wiki/Skills",
    "traits": "https://rimworldwiki.com/wiki/Traits",
    "prisoner": "https://rimworldwiki.com/wiki/Prisoner",
    "temperature": "https://rimworldwiki.com/wiki/Temperature",
    "food": "https://rimworldwiki.com/wiki/Food",
    "basics": "https://rimworldwiki.com/wiki/Basics",
    "defense_tactics": "https://rimworldwiki.com/wiki/Defense_tactics",
    "reddit_kb15": "https://www.reddit.com/r/RimWorld/comments/1ca727c/kill_box_help_in_15/",
    "reddit_kb_improve": "https://www.reddit.com/r/RimWorld/comments/1jt3zp8/any_tips_on_how_to_improve_my_killbox_design/",
    "reddit_kb_best": "https://www.reddit.com/r/RimWorld/comments/1k1tblb/best_killbox_design_for_my_base/",
    "reddit_anomaly_kb": "https://www.reddit.com/r/RimWorld/comments/1bfz2py/anomaly_rimworld_15_will_killboxes_be_redundant/",
    "steam_kb_path": "https://steamcommunity.com/app/294100/discussions/0/2969524117990403279/",
}


def note(*keys: str, extra: str = "") -> str:
    urls = "; ".join(U[k] for k in keys)
    base = f"source_urls: {urls}. Final SRC- IDs assigned at merge."
    return f"{base} {extra}".strip()


def dump_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"wrote {len(rows):3d} -> {path.relative_to(ROOT)}")


def mech(
    mid: str,
    name: str,
    category: str,
    description: str,
    *,
    urls: tuple[str, ...] = (),
    formula: str | None = None,
    thresholds: list | None = None,
    ai: str = "HIGH",
    conf: float = 0.9,
    evidence: str = "MECHANIC_FACT",
    dlc: list | None = None,
    version_notes: str | None = None,
    extra: str = "",
    interactions: list | None = None,
    inputs: list | None = None,
    outputs: list | None = None,
) -> dict:
    return {
        "id": mid,
        "name": name,
        "category": category,
        "description": description,
        "versions": ["1.5"],
        "dlc_required": dlc or [],
        "mechanic_type": category,
        "formula": formula,
        "thresholds": thresholds or [],
        "inputs": inputs or [],
        "outputs": outputs or [],
        "interactions": interactions or [],
        "exceptions": [],
        "important_for_ai": ai in ("CRITICAL", "HIGH"),
        "ai_importance": ai,
        "ai_implications": [],
        "evidence_type": evidence,
        "confidence": conf,
        "source_ids": [],
        "version_notes": version_notes,
        "notes": note(*urls, extra=extra) if urls else note("basics", extra=extra),
        "threshold_source_supported": bool(thresholds or formula),
    }


def strat(
    sid: str,
    name: str,
    category: str,
    *,
    urls: tuple[str, ...],
    layer: list[str],
    evidence: str,
    description: str,
    conditions: list | None = None,
    objectives: list | None = None,
    recommended_actions: list | None = None,
    avoid: list | None = None,
    benefits: list | None = None,
    costs: list | None = None,
    risks: list | None = None,
    phase: list | None = None,
    ai: str = "HIGH",
    conf: float = 0.75,
    related_mechs: list | None = None,
    version_notes: str | None = None,
    extra: str = "",
) -> dict:
    return {
        "id": sid,
        "name": name,
        "category": category,
        "description": description,
        "layer": layer,
        "versions": ["1.5"],
        "dlc_required": [],
        "colony_phase": phase or ["EARLY", "MID", "LATE"],
        "biomes": [],
        "storytellers": [],
        "difficulty_context": [],
        "conditions": conditions or [],
        "objectives": objectives or [],
        "recommended_actions": recommended_actions or [],
        "avoid": avoid or [],
        "exit_conditions": [],
        "fallbacks": [],
        "benefits": benefits or [],
        "costs": costs or [],
        "risks": risks or [],
        "failure_signals": [],
        "synergies": [],
        "conflicts": [],
        "prerequisites": [],
        "commonality": evidence,
        "ai_importance": ai,
        "confidence": conf,
        "evidence_type": evidence,
        "source_ids": [],
        "contradicting_source_ids": [],
        "related_mechanic_ids": related_mechs or [],
        "related_entity_ids": [],
        "version_notes": version_notes,
        "notes": note(*urls, extra=extra),
    }


def pawn_rec(
    pid: str,
    name: str,
    category: str,
    description: str,
    *,
    urls: tuple[str, ...],
    evidence: str,
    entity_type: str = "pawn_topic",
    ai: str = "HIGH",
    conf: float = 0.85,
    def_name: str | None = None,
    important_stats: dict | None = None,
    functions: list | None = None,
    extra: str = "",
    version_notes: str | None = None,
) -> dict:
    return {
        "id": pid,
        "def_name": def_name,
        "name": name,
        "canonical_name": name,
        "aliases": [],
        "entity_type": entity_type,
        "category": category,
        "description": description,
        "versions": ["1.5"],
        "dlc_required": [],
        "research_required": [],
        "prerequisites": [],
        "construction_cost": {},
        "work_to_build": None,
        "power_consumption": None,
        "power_generation": None,
        "capacity": {},
        "important_stats": important_stats or {},
        "functions": functions or [],
        "production_inputs": [],
        "production_outputs": [],
        "placement_considerations": [],
        "synergies": [],
        "risks": [],
        "failure_modes": [],
        "early_game_value": None,
        "mid_game_value": None,
        "late_game_value": None,
        "ai_relevance": [],
        "ai_importance": ai,
        "confidence": conf,
        "source_ids": [],
        "evidence_type": evidence,
        "version_notes": version_notes,
        "notes": note(*urls, extra=extra),
    }


# ---------------------------------------------------------------------------
# Sources staging (no SRC- IDs)
# ---------------------------------------------------------------------------
SOURCES = [
    {
        "title": t,
        "url": u,
        "domain": u.split("/")[2],
        "source_type": st,
        "author": None,
        "publication_date": None,
        "last_updated": None,
        "accessed_at": ACCESSED,
        "rimworld_version": "1.5",
        "dlc_relevance": ["Core"],
        "topics": topics,
        "quality_score": qs,
        "reliability_class": rc,
        "link_status": "ACTIVE",
        "notes": "Staged by wave-colony agent; SRC- ID pending merge.",
    }
    for t, u, st, rc, qs, topics in [
        ("Health (RimWorld Wiki)", U["health"], "wiki", "A_REFERENCE", 0.95, ["health", "pain", "capacities"]),
        ("Mood (RimWorld Wiki)", U["mood"], "wiki", "A_REFERENCE", 0.95, ["mood", "mental_breaks"]),
        ("Work (RimWorld Wiki)", U["work"], "wiki", "A_REFERENCE", 0.95, ["work", "priorities", "incapabilities"]),
        ("Combat (RimWorld Wiki)", U["combat"], "wiki", "A_REFERENCE", 0.95, ["combat", "cover", "accuracy"]),
        ("Raider (RimWorld Wiki)", U["raider"], "wiki", "A_REFERENCE", 0.95, ["raids", "sappers", "siege", "breach"]),
        ("Power (RimWorld Wiki)", U["power"], "wiki", "A_REFERENCE", 0.95, ["power", "batteries", "generators"]),
        ("Research (RimWorld Wiki)", U["research"], "wiki", "A_REFERENCE", 0.95, ["research", "tech_tree"]),
        ("Wealth management (RimWorld Wiki)", U["wealth_mgmt"], "wiki", "A_REFERENCE", 0.95, ["wealth", "raid_points"]),
        ("Wealth (RimWorld Wiki)", U["wealth"], "wiki", "A_REFERENCE", 0.9, ["wealth", "storyteller_wealth"]),
        ("Skills (RimWorld Wiki)", U["skills"], "wiki", "A_REFERENCE", 0.95, ["skills", "passions", "xp"]),
        ("Traits (RimWorld Wiki)", U["traits"], "wiki", "A_REFERENCE", 0.95, ["traits"]),
        ("Prisoner (RimWorld Wiki)", U["prisoner"], "wiki", "A_REFERENCE", 0.95, ["recruitment", "prisoners"]),
        ("Temperature (RimWorld Wiki)", U["temperature"], "wiki", "A_REFERENCE", 0.95, ["temperature", "hypothermia", "heatstroke"]),
        ("Food (RimWorld Wiki)", U["food"], "wiki", "A_REFERENCE", 0.95, ["food", "nutrition", "spoilage"]),
        ("Basics (RimWorld Wiki)", U["basics"], "wiki", "A_REFERENCE", 0.95, ["pawn_selection", "work_setup"]),
        ("Defense tactics (RimWorld Wiki)", U["defense_tactics"], "wiki", "A_REFERENCE", 0.9, ["defense", "melee_block", "killbox"]),
        ("Kill box help in 1.5 (r/RimWorld)", U["reddit_kb15"], "forum", "C_EXPERIENCED_COMMUNITY", 0.65, ["killbox", "defense"]),
        ("Improve killbox design (r/RimWorld)", U["reddit_kb_improve"], "forum", "C_EXPERIENCED_COMMUNITY", 0.7, ["killbox", "1.5_patch"]),
        ("Best killbox design (r/RimWorld)", U["reddit_kb_best"], "forum", "C_EXPERIENCED_COMMUNITY", 0.7, ["killbox", "perimeter"]),
        ("Anomaly killboxes redundant? (r/RimWorld)", U["reddit_anomaly_kb"], "forum", "C_EXPERIENCED_COMMUNITY", 0.65, ["killbox", "anomaly"]),
        ("Get Raids to Enter Kill Box (Steam)", U["steam_kb_path"], "forum", "C_EXPERIENCED_COMMUNITY", 0.7, ["killbox", "pathing", "sappers"]),
    ]
]


# ---------------------------------------------------------------------------
# Mechanics
# ---------------------------------------------------------------------------
HEALTH = [
    mech(
        "MECH-HEALTH-0001",
        "Pawn health capacities overview",
        "health",
        "Biological pawns expose capacities including Consciousness, Sight, Hearing, Moving, Manipulation, Talking, Eating, Breathing, Blood Filtration, Blood Pumping, and Digestion. Some capacities are fatal if reduced to none (Consciousness, Breathing, Blood Filtration, Blood Pumping, Digestion). Mechanical pawns use alternate capacity names (Data Processing, Fluid Reprocessing, Power Generation, Communication).",
        urls=("health",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-HEALTH-0002",
        "Moving incapacitation threshold",
        "health",
        "When Moving falls below 15%, a pawn becomes incapacitated and can no longer act. They may be rescued or captured. Recovery can occur as pain falls, but blood loss may cause collapse again.",
        urls=("health",),
        thresholds=[{"name": "moving_incapacitation", "value": "below 15%", "effect": "incapacitated"}],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-HEALTH-0003",
        "Consciousness sleep threshold",
        "health",
        "Pawns below 30% Consciousness will not wake up. Surgical anesthesia also renders a pawn unconscious until it wears off.",
        urls=("health",),
        thresholds=[{"name": "consciousness_unconscious", "value": "below 30%", "effect": "will not wake"}],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-HEALTH-0004",
        "Consciousness efficiency formula",
        "health",
        "Consciousness efficiency is computed from consciousness-source efficiency, pain, blood pumping, breathing, and blood filtration. Pain below 10% does not influence consciousness; above that it reduces consciousness per the wiki formula.",
        urls=("health",),
        formula="E(C) = E(CS) * (1 - Clamp((Pain - 0.1) * 4 / 9, 0, 0.4)) * (1 - 0.2 * ΔE(BP)) * (1 - 0.2 * ΔE(Br)) * (1 - 0.1 * ΔE(BF))",
        ai="HIGH",
        conf=0.9,
        extra="Formula transcribed from wiki Health page; do not invent alternate forms.",
    ),
    mech(
        "MECH-HEALTH-0005",
        "Pain levels and mood thresholds",
        "health",
        "Pain ranges 0–100% with display levels None/Little/Moderate/Severe/Extreme. Mood penalties (default) and masochist / Pain:Idealized buffs apply at Minor (≥1%), Serious (≥15%), Intense (≥40%), Mind-shattering (≥80%). A standard pawn downs at mind-shattering pain. Wimp trait incapacitates at minor pain of 30%.",
        urls=("health",),
        thresholds=[
            {"level": "Minor", "pain_pct": 1, "mood_default": -5},
            {"level": "Serious", "pain_pct": 15, "mood_default": -10},
            {"level": "Intense", "pain_pct": 40, "mood_default": -15},
            {"level": "Mind-shattering", "pain_pct": 80, "mood_default": -20},
            {"trait": "Wimp", "incapacitation_pain_pct": 30},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-HEALTH-0006",
        "Pain calculation from injuries",
        "health",
        "Total pain is the sum of injury pain contributions, then adjusted by healthFactor (humans 1.0) and painFactor from conditions/drugs. Injury pain = severity (HP missing for cuts/burns) × pain-per-severity for injury type. Wiki examples: 30 burn damage → 56.25% pain; 30 cut damage → 37.5% pain.",
        urls=("health",),
        formula="pain_injury = severity * pain_per_severity; then / healthFactor; then * painFactor",
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0007",
        "Wound healing base rate",
        "health",
        "Humans heal wounds at a base rate of 8 damage per day before bonuses. Treatment quality (medicine, doctor skill, hospital bed, cleanliness) affects scarring and infection risk. Poor treatment may scar, slow healing, or infect.",
        urls=("health",),
        thresholds=[{"name": "base_heal_rate", "value": "8 damage/day", "subject": "humans"}],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0008",
        "Sight and eye loss",
        "health",
        "Losing one eye/sensor reduces Sight by 50%. Sight feeds shooting accuracy, melee hit chance, and nearly every work stat. Humans aged 50+ may develop cataracts that drastically reduce sight by 50%.",
        urls=("health",),
        thresholds=[{"name": "single_eye_loss", "sight_reduction": "50%"}],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0009",
        "Manipulation and bilateral arms",
        "health",
        "Each arm side contributes half of Manipulation. Total loss of shoulder/arm/radius/humerus/hand on one side reduces Manipulation by 50%. Finger loss is about 8% Manipulation penalty per finger. Consciousness multiplies Manipulation 1:1.",
        urls=("health",),
        thresholds=[
            {"name": "one_side_arm_loss", "manipulation_reduction": "50%"},
            {"name": "finger_loss", "manipulation_penalty_approx": "8% per finger"},
        ],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0010",
        "Bionic leg moving bonus",
        "health",
        "A bionic leg increases moving speed by 12.5%; a second bionic leg adds another 12.5% (25% with both).",
        urls=("health",),
        thresholds=[{"name": "bionic_leg", "moving_bonus": "12.5% each"}],
        ai="MEDIUM",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0011",
        "Cold and heat injury types",
        "health",
        "Hypothermia causes negative thoughts and can lead to loss of consciousness. Frostbite can cause limbs/digits to fall off. Heatstroke causes negative thoughts, can affect consciousness, and can set a pawn on fire. Burns cause low–medium pain and infection risk.",
        urls=("health", "temperature"),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-HEALTH-0012",
        "Surgery and medicine requirements",
        "health",
        "Operations require medicine to apply anesthetic. Success chance depends strongly on doctor Medical skill. Clean rooms and sterile tiles reduce infection risk. As of Alpha 16 there are three surgery failure categories: minor, catastrophic, and ridiculous.",
        urls=("health",),
        ai="HIGH",
        conf=0.85,
        version_notes="Failure categories documented as of Alpha 16 on wiki; confirm against live 1.5 if surgery failure taxonomy is needed for controller logic.",
    ),
]

MOOD = [
    mech(
        "MECH-MOOD-0001",
        "Mood vs mood target lag",
        "mood",
        "Needs tab shows Mood (%) and Mood Target. Mood Target jumps instantly from thoughts; Mood bar moves toward target at up to +12 per in-game hour when rising and −8 per hour when falling. Sleeping/unconscious pawns pause mood movement and mental-break risk.",
        urls=("mood",),
        thresholds=[
            {"name": "mood_rise_rate_max", "value": "+12 per hour"},
            {"name": "mood_fall_rate_max", "value": "-8 per hour"},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-MOOD-0002",
        "Base mood by difficulty",
        "mood",
        "Pawns have a base mood of 32 on default Strive to Survive. Wiki table: Peaceful/Community builder 42; Adventure story 37; Strive to Survive 32; Blood and dust 27; Losing is Fun 22. Difficulty can be changed mid-game.",
        urls=("mood",),
        thresholds=[
            {"difficulty": "Peaceful", "base_mood": 42},
            {"difficulty": "Community builder", "base_mood": 42},
            {"difficulty": "Adventure story", "base_mood": 37},
            {"difficulty": "Strive to survive", "base_mood": 32},
            {"difficulty": "Blood and dust", "base_mood": 27},
            {"difficulty": "Losing is Fun", "base_mood": 22},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-MOOD-0003",
        "Default mental break thresholds",
        "mood",
        "For a normal colonist, mental break risk lines sit at 5% (extreme), 20% (major), and 35% (minor). Traits can shift these thresholds. Mental breaks require the pawn awake and able to move.",
        urls=("mood",),
        thresholds=[
            {"break_risk": "extreme", "mood_pct": 5},
            {"break_risk": "major", "mood_pct": 20},
            {"break_risk": "minor", "mood_pct": 35},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-MOOD-0004",
        "Passion work mood bonuses",
        "mood",
        "Assigning colonists to passionate work grants mood while performing related tasks (and faster learning). Skills wiki: Interested (one flame) +8 mood; Burning (two flames) +14 mood.",
        urls=("mood", "skills"),
        thresholds=[
            {"passion": "Interested", "mood": 8},
            {"passion": "Burning", "mood": 14},
        ],
        ai="HIGH",
        conf=0.95,
    ),
    mech(
        "MECH-MOOD-0005",
        "Joywire permanent mood implant",
        "mood",
        "Joywire implant gives +30 mood at −20% Consciousness and cannot be removed. Wiki frames it as a permanent fix for permanent mood problems.",
        urls=("mood",),
        thresholds=[{"implant": "Joywire", "mood": 30, "consciousness": -0.2, "removable": False}],
        ai="MEDIUM",
        conf=0.9,
    ),
    mech(
        "MECH-MOOD-0006",
        "Prisoner mood recruitment interaction",
        "mood",
        "High prisoner mood makes recruitment easier and reduces breakout/berserk risk. Low colonist mood sustained long enough can cause colonists to leave.",
        urls=("mood", "prisoner"),
        ai="HIGH",
        conf=0.9,
    ),
]

WORK = [
    mech(
        "MECH-WORK-0001",
        "Manual priorities 1–4 ordering",
        "work",
        "Manual priorities mode assigns each work type 1 (highest) to 4 (lowest); blank means never. All available work at one priority completes before lower priorities. Leftward work types beat rightward ones at equal priority. Colonists do not optimize travel efficiency across distant tasks.",
        urls=("work",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-WORK-0002",
        "Incapable of vs skill 0",
        "work",
        "Incapabilities (Bio tab) permanently block related tasks, sourced from traits, backstories, titles, slavery, or ideoligious roles. Skill level 0 still allows the task but with extreme inefficiency/failure risk. Slavery replaces other incapabilities with its own set.",
        urls=("work",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-WORK-0003",
        "Incapable of Violent effects",
        "work",
        "Incapable of Violent blocks ranged/melee combat, hunting, wardening violence actions, slaughtering, and executions. Such pawns cannot equip even non-damaging weapons like smoke/EMP launchers or buff-only weapons such as eltex staff. They can still be drafted, use most psycasts (with listed exceptions), and command combat mechanoids as mechanitors. They will not fight back in social fights but can still murder during extreme mental breaks. They cannot slaughter animals but can euthanize via medical operation.",
        urls=("work",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-WORK-0004",
        "Dumb Labor and Hauling scope",
        "work",
        "Dumb Labor covers Hauling, Rearming, Refueling, Loading, Cremating, and Cleaning. Hauling incapability covers haul/rearm/refuel/load/cremate but does not stop incidental hauling as part of another job (e.g. delivering construction materials while building).",
        urls=("work",),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-WORK-0005",
        "Patient and Bed rest distinction",
        "work",
        "Patient sends pawns to medical beds for life-threatening conditions; wiki advises never disabling or severely deprioritizing it. Bed rest is separate and covers resting to heal injuries (not the sleep need).",
        urls=("work",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-WORK-0006",
        "Doctor workgiver internal order",
        "work",
        "Doctor work includes (in listed priority order) tending urgent patients, tending patients, emergency self-tend, tending entities, self-tend, feeding patients, humanlike operations, hemogen administration, rescuing downed allies, animal tend/feed/operate, taking patients for operations, visiting sick, and extracting bioferrite from entities.",
        urls=("work",),
        ai="HIGH",
        conf=0.85,
    ),
    mech(
        "MECH-WORK-0007",
        "Allowed area work constraint",
        "work",
        "Colonists only perform work in their allowed area. If an allowed area has disconnected parts, colonists may still traverse unallowed tiles to reach another allowed zone.",
        urls=("work",),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-WORK-0008",
        "Forced task and Shift queue",
        "work",
        "Right-click forced tasks only work for assigned work types. Holding Shift queues multiple jobs shown on the inspect pane.",
        urls=("work",),
        ai="MEDIUM",
        conf=0.9,
    ),
]

COMBAT = [
    mech(
        "MECH-COMBAT-0001",
        "Cover effectiveness basics",
        "combat",
        "Pawns automatically use adjacent cover (sandbags, chunks, etc.). Walls provide the best cover, shielding colonists from 75% of bullets; pawns lean out from walls to fire. A common strong formation is 1-tile walls interleaved with barricades/sandbags. Cover also benefits enemies.",
        urls=("combat",),
        thresholds=[{"cover": "wall", "bullet_shield": "75%"}],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-COMBAT-0002",
        "Drafted combat and melee adjacency",
        "combat",
        "Draft pawns to enter combat. Drafted ranged pawns auto-fire at visible enemies. Impassable objects block line of fire. Adjacent to an enemy, pawns always fight melee even while holding a gun. Specific targets can be assigned.",
        urls=("combat",),
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-COMBAT-0003",
        "Ranged accuracy product",
        "combat",
        "Conventional ranged accuracy is the product of Shooting Accuracy, Weapon Accuracy, and other factors (cover, smoke, weather, body size). Hits are resolved by calculation regardless of projectile visuals. Misses can land nearby and may hit other tiles/targets.",
        urls=("combat",),
        formula="Accuracy = Shooting Accuracy × Weapon Accuracy × Other factors",
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-COMBAT-0004",
        "Weapon accuracy range bands",
        "combat",
        "Each weapon has accuracy values at Touch (3), Short (12), Medium (25), and Long (40) tiles; intermediate ranges interpolate linearly.",
        urls=("combat",),
        thresholds=[
            {"band": "Touch", "tiles": 3},
            {"band": "Short", "tiles": 12},
            {"band": "Medium", "tiles": 25},
            {"band": "Long", "tiles": 40},
        ],
        ai="HIGH",
        conf=0.95,
    ),
    mech(
        "MECH-COMBAT-0005",
        "Stopping power stagger",
        "combat",
        "Stopping power staggers pawns with body size ≤ stopping power. Stopping power 1 staggers humans (body size 1). Staggered pawns move at 1/6 normal speed for 95 ticks (1.58 s).",
        urls=("combat",),
        thresholds=[
            {"name": "human_body_size", "value": 1},
            {"name": "stagger_duration", "ticks": 95, "seconds": 1.58},
            {"name": "stagger_speed_factor", "value": "1/6"},
        ],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-COMBAT-0006",
        "Friendly fire safe radius",
        "combat",
        "Allies within 5 tiles of the shooter cannot be hit by friendly fire. Beyond that, misses may hit friendlies, scaled by the Friendly Fire difficulty setting (0–100% multiplier on existing chance).",
        urls=("combat",),
        thresholds=[{"name": "friendly_fire_safe_radius", "tiles": 5}],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-COMBAT-0007",
        "Projectile interception body-size factor",
        "combat",
        "Living pawns can intercept projectiles. Chance factors include body size (40% × body size, clamped 4%–80%), distance (impossible ≤5 tiles; scales up to body-size factor by ≥12 tiles), downed status, and Friendly Fire difficulty when both shooter and interceptor are colonists.",
        urls=("combat",),
        thresholds=[
            {"name": "intercept_min_distance", "tiles": 5, "effect": "impossible"},
            {"name": "intercept_full_distance", "tiles": 12},
            {"name": "body_size_factor", "formula": "0.4 * body_size clamped 0.04..0.80"},
        ],
        ai="MEDIUM",
        conf=0.85,
    ),
    mech(
        "MECH-COMBAT-0008",
        "Pain shock as primary disable path",
        "combat",
        "Pain shock is the primary way to disable pawns in combat: enough pain downs them. Enemies downed from pain still have a chance to die. DPS measures how fast weapons inflict pain.",
        urls=("combat",),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-COMBAT-0009",
        "Melee dirt kick blinding",
        "combat",
        "Melee on dirt may kick dirt (−80% sight) or water (−50% sight) into the target's eyes briefly.",
        urls=("combat",),
        thresholds=[
            {"effect": "dirt_kick", "sight": -0.8},
            {"effect": "water_kick", "sight": -0.5},
        ],
        ai="LOW",
        conf=0.85,
    ),
    mech(
        "MECH-COMBAT-0010",
        "No ammunition for most held weapons",
        "combat",
        "RimWorld has no ammo mechanic for ordinary held weapons (including items that look finite like pila/grenades in inventory use). Doomsday and triple rocket launchers are consumed on use. Wielded weapons are not damaged by use; weapon HP does not affect combat effectiveness.",
        urls=("combat",),
        ai="MEDIUM",
        conf=0.95,
    ),
]

RAID = [
    mech(
        "MECH-RAID-0001",
        "Raid strategy types catalog",
        "raid",
        "Documented human/mech raid strategies include Immediate attack, Drop-right-on-top pods, Immediate attack smart, Preparation, Sappers, Breachers, Siege, Ambush (caravan), Multiple group attacks, Drop pod scatter, Emerge from water (mechanoids, 1.5), and weapon-specific raids (melee rush, sniper party, explosives assault).",
        urls=("raider",),
        ai="CRITICAL",
        conf=0.95,
        version_notes="Emerge from water added 1.5.4062 per wiki version history.",
    ),
    mech(
        "MECH-RAID-0002",
        "Sapper behavior",
        "raid",
        "Sappers mine/blast into the colony instead of using the open approach, targeting an assigned constructed sleeping position (named bed; free sleeping spots and unassigned beds do not qualify). Best miner digs first. They tend to avoid high-health ore and turret ranges; traps/IEDs are less avoided. They can detect one-tile defenses.",
        urls=("raider", "defense_tactics"),
        ai="CRITICAL",
        conf=0.9,
    ),
    mech(
        "MECH-RAID-0003",
        "Breacher behavior",
        "raid",
        "Breachers destroy walls on a path to assigned sleeping positions. Tools: tribal breach axes; outlander/pirate/imperial frag grenadiers; mechanoid Termites with thump cannons. They target impassable colony walls, not passable player buildings. Smart breach letters claim turret/trap awareness; wiki notes smart breachers only may avoid turret LOS and do not actually notice traps.",
        urls=("raider",),
        ai="CRITICAL",
        conf=0.9,
        version_notes="Breach raids added 1.3; prevalence adjusted in later 1.3 patches.",
    ),
    mech(
        "MECH-RAID-0004",
        "Siege setup and assault triggers",
        "raid",
        "Siegers walk to an off-base point, drop steel/components/HE+incendiary shells/cloth/meals, and build two mortars plus sandbags. Bombardment then continues with resupply. Direct assault begins after a random 1.5–3 days, or with 8% chance whenever a sieger takes damage.",
        urls=("raider",),
        thresholds=[
            {"name": "siege_timer", "value": "1.5–3 days"},
            {"name": "damage_assault_chance", "value": "8% per damaged sieger"},
            {"name": "mortar_count", "value": 2},
        ],
        ai="CRITICAL",
        conf=0.9,
    ),
    mech(
        "MECH-RAID-0005",
        "Raid type minimum raid points",
        "raid",
        "Wealth management wiki: mechanoid raids and drop-pods-right-on-top require ≥300 raid points; sieges ≥500; sappers and breachers ≥700.",
        urls=("wealth_mgmt",),
        thresholds=[
            {"raid_type": "mechanoid or drop-on-top", "min_raid_points": 300},
            {"raid_type": "siege", "min_raid_points": 500},
            {"raid_type": "sappers or breachers", "min_raid_points": 700},
        ],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-RAID-0006",
        "Human vs mechanoid persistence",
        "raid",
        "Human raiders continue until victory conditions (flee/ransom/etc.). Mechanoid raiders attack indefinitely. Surviving raiders may return in later raids/ambushes.",
        urls=("raider",),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-RAID-0007",
        "Preparation phase and early trigger",
        "raid",
        "Some raids prepare at spawn until they see a colonist or hit a preparation time limit (usually less than one day). Seeing a colonist can start the assault early—useful if prepared, dangerous if not (e.g. waiting out an eclipse while solar-dependent).",
        urls=("raider",),
        ai="HIGH",
        conf=0.85,
    ),
    mech(
        "MECH-RAID-0008",
        "Example combat power costs",
        "raid",
        "Raid points buy raiders at 1:1 with combat power. Wiki examples: weakest raider ~30; scyther 150; centipede 400; various human kinds span roughly 30–140+ depending on pawnkind.",
        urls=("raider", "wealth_mgmt"),
        thresholds=[
            {"pawn": "weakest_raider", "combat_power": 30},
            {"pawn": "scyther", "combat_power": 150},
            {"pawn": "centipede", "combat_power": 400},
        ],
        ai="MEDIUM",
        conf=0.9,
    ),
]

POWER = [
    mech(
        "MECH-POWER-0001",
        "Power grid connectivity rules",
        "power",
        "Power exists only on a grid of adjacent transporters: conduits (including hidden/waterproof), switches, batteries, and generators. Appliances do not transport power but connect within 6 tiles. Unused generated power that is not stored is wasted. Isolated grids (or grids split by an off switch) are independent.",
        urls=("power",),
        thresholds=[{"name": "appliance_connect_range", "tiles": 6}],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-POWER-0002",
        "Battery storage efficiency and leakage",
        "power",
        "Batteries store Watt-days (Wd). Each battery stores up to 600 Wd at 50% charging efficiency. Batteries lose 5 Wd per day even if disconnected/minified. Stored power is drawn only when load exceeds generation.",
        urls=("power",),
        thresholds=[
            {"name": "battery_capacity", "value": "600 Wd"},
            {"name": "charge_efficiency", "value": "50%"},
            {"name": "self_discharge", "value": "5 Wd/day"},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-POWER-0003",
        "Generator base outputs",
        "power",
        "Wiki generator table (selected): wood-fired 1000 W; chemfuel 1000 W; wind turbine up to 2300 W (variable); solar up to 1700 W (daylight); geothermal 3600 W on geysers; watermill 1100 W; toxifier 1400 W; bioferrite 4000 W; vanometric power cell 1000 W; unstable power cell 400 W.",
        urls=("power",),
        thresholds=[
            {"generator": "Wood-fired", "watts": 1000},
            {"generator": "Chemfuel", "watts": 1000},
            {"generator": "Wind turbine", "watts_max": 2300, "variable": True},
            {"generator": "Solar", "watts_max": 1700, "variable": True},
            {"generator": "Geothermal", "watts": 3600},
            {"generator": "Watermill", "watts": 1100},
            {"generator": "Toxifier", "watts": 1400},
            {"generator": "Bioferrite", "watts": 4000},
            {"generator": "Vanometric power cell", "watts": 1000},
        ],
        ai="HIGH",
        conf=0.9,
        version_notes="Toxifier/Bioferrite/Gravcore entries are DLC-linked on the power page; treat as version/DLC-sensitive when selecting builds.",
    ),
    mech(
        "MECH-POWER-0004",
        "Short circuit exposure",
        "power",
        "Powered conduits can randomly short circuit. Many power buildings/appliances can also short in rain or snow.",
        urls=("power",),
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-POWER-0005",
        "Colony mechanoid recharger draw",
        "power",
        "Player-controlled mechanoids need power. Mech rechargers draw 200 W continuous; large mech rechargers 400 W; both restore 50% mechanoid power per day and produce toxic wastepacks while charging. Active mechs lose 10% power/day; idle non-working 3%/day; dormant self-charge restores 1%/day.",
        urls=("power",),
        dlc=["Biotech"],
        thresholds=[
            {"building": "mech recharger", "watts": 200, "restore_per_day": "50%"},
            {"building": "large mech recharger", "watts": 400, "restore_per_day": "50%"},
        ],
        ai="MEDIUM",
        conf=0.85,
    ),
]

RESEARCH = [
    mech(
        "MECH-RESEARCH-0001",
        "Research progress sharing rules",
        "research",
        "Only one project researched at a time, but projects can be switched freely with progress retained. Multiple researchers and multiple benches contribute without penalty.",
        urls=("research",),
        ai="HIGH",
        conf=0.95,
    ),
    mech(
        "MECH-RESEARCH-0002",
        "Research points per tick formula",
        "research",
        "Research points per tick = 0.00825 × Pawn Research Speed × Building Research Speed Factor × Difficulty Factor. Bench factors: simple ×0.75; hi-tech ×1.00; hi-tech+multi-analyzer ×1.10; not in laboratory ×0.8.",
        urls=("research",),
        formula="0.00825 × PawnResearchSpeed × BuildingFactor × DifficultyFactor",
        thresholds=[
            {"bench": "simple", "factor": 0.75},
            {"bench": "hi-tech", "factor": 1.0},
            {"bench": "hi-tech+multi-analyzer", "factor": 1.1},
            {"room": "not laboratory", "factor": 0.8},
        ],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-RESEARCH-0003",
        "Tribal tech-level research cost multipliers",
        "research",
        "New Tribes (Neolithic tech level) pay 1.5× for Medieval projects and 2× for Industrial or higher. New Arrivals (Industrial) pay base costs. Both starts unlock some projects already researched.",
        urls=("research",),
        thresholds=[
            {"faction_tech": "Neolithic", "medieval_mult": 1.5, "industrial_plus_mult": 2.0},
        ],
        ai="HIGH",
        conf=0.95,
    ),
    mech(
        "MECH-RESEARCH-0004",
        "Difficulty research speed multipliers",
        "research",
        "Default difficulty research factors: Peaceful/Community Builder ×1.2; Adventure Story/Strive to Survive ×1; Blood and Dust ×0.95; Losing is Fun ×0.9.",
        urls=("research",),
        thresholds=[
            {"difficulty_group": "Peaceful/Community Builder", "factor": 1.2},
            {"difficulty_group": "Adventure/Strive", "factor": 1.0},
            {"difficulty_group": "Blood and Dust", "factor": 0.95},
            {"difficulty_group": "Losing is Fun", "factor": 0.9},
        ],
        ai="MEDIUM",
        conf=0.95,
    ),
    mech(
        "MECH-RESEARCH-0005",
        "Schematics research contribution",
        "research",
        "Schematics grant research points based on quality, unaffected by faction tech level, pawn research speed, or storyteller research-speed setting. Each schematic targets one or two fixed projects chosen at item generation.",
        urls=("research",),
        ai="MEDIUM",
        conf=0.85,
    ),
    mech(
        "MECH-RESEARCH-0006",
        "DLC research unlock gates",
        "research",
        "Some Royalty/Biotech projects require additional unlocks (techprints / mechanoid chips) before research can begin. Anomaly projects use entity study rather than standard research points.",
        urls=("research",),
        dlc=["Royalty", "Biotech", "Anomaly"],
        ai="MEDIUM",
        conf=0.85,
    ),
]

WEALTH = [
    mech(
        "MECH-WEALTH-0001",
        "Storyteller wealth composition",
        "wealth",
        "Storyteller Wealth = Colony Wealth (items) + Colony Wealth (people and animals) + 0.5 × Colony Wealth (buildings). This feeds raid-point calculation rather than using map wealth directly. Temporary quest colonists count toward neither wealth points nor pawn points per raid-points documentation summarized on wealth management.",
        urls=("wealth_mgmt", "wealth"),
        formula="StorytellerWealth = Items + Creatures + 0.5*Buildings",
        ai="CRITICAL",
        conf=0.9,
    ),
    mech(
        "MECH-WEALTH-0002",
        "Wealth points interpolation anchors",
        "wealth",
        "At ≤14,000 storyteller wealth → 0 wealth points. At 400,000 → 2,400 wealth points. Between those anchors, points rise by about 1/160.83 per storyteller wealth. At ≥1,000,000 storyteller wealth, wealth contribution caps (wiki: 4,200 raid points from the wealth curve at 1M+; overall raid-point cap 10,000).",
        urls=("wealth_mgmt", "wealth"),
        thresholds=[
            {"storyteller_wealth": 14000, "wealth_points": 0},
            {"storyteller_wealth": 400000, "wealth_points": 2400},
            {"storyteller_wealth_cap": 1000000, "note": "further wealth does not add raid points"},
            {"raid_points_cap": 10000},
        ],
        ai="CRITICAL",
        conf=0.85,
        extra="Full piecewise graph also has mid/high anchors on Wealth/Raid points pages; only anchors explicitly cited here were transcribed.",
    ),
    mech(
        "MECH-WEALTH-0003",
        "Combined wealth+pawn point heuristic under 400k",
        "wealth",
        "For storyteller wealth between 14k and 400k, wiki heuristic: 1 base raid point ≈ 3120 / (19.4 + colonist_count) storyteller wealth. Example: ~106 wealth per raid point at 10 colonists. Below 14k wealth has practically no impact; above 400k impact diminishes.",
        urls=("wealth_mgmt",),
        formula="wealth_per_raid_point ≈ 3120 / (19.4 + colonist_count)  [14k–400k band]",
        thresholds=[
            {"colonists": 0, "wealth_per_point_approx": 160.83},
            {"colonists": 3, "wealth_per_point_approx": 139.29},
            {"colonists": 10, "wealth_per_point_approx": 106.12},
            {"colonists": 20, "wealth_per_point_approx": 79.19},
        ],
        ai="HIGH",
        conf=0.85,
    ),
    mech(
        "MECH-WEALTH-0004",
        "Threat scale multiplies raid points",
        "wealth",
        "Difficulty threat scale multiplies processed raid points (e.g. 200% threat doubles raid points). Adaptation and other factors also apply before buying raiders.",
        urls=("wealth_mgmt", "wealth"),
        ai="HIGH",
        conf=0.9,
    ),
]

TEMPERATURE = [
    mech(
        "MECH-TEMP-0001",
        "Comfortable temperature injury onset",
        "temperature",
        "Going more than 10 °C beyond a pawn's min/max comfortable temperature starts hypothermia or heatstroke. Severity rises faster farther beyond that margin. At 150 °C above comfortable max, creatures take burn damage. Hypothermia/heatstroke are fatal at 100% severity and can kill earlier via secondary effects.",
        urls=("temperature",),
        thresholds=[
            {"name": "injury_onset_beyond_comfy", "celsius": 10},
            {"name": "burn_damage_above_comfy_max", "celsius": 150},
            {"name": "fatal_severity", "value": "100%"},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-TEMP-0002",
        "Frostbite condition",
        "temperature",
        "If hypothermia severity reaches 37% and the pawn is at ≤0 °C, frostbite damage can occur; higher hypothermia increases frostbite chance. Insectoids get hypothermic slowdown instead of hypothermia.",
        urls=("temperature",),
        thresholds=[
            {"name": "frostbite_hypothermia_min", "severity": "37%"},
            {"name": "frostbite_ambient_max", "celsius": 0},
        ],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-TEMP-0003",
        "Indoors vs outdoors temperature control",
        "temperature",
        "Fully enclosed rooms share one temperature. Outdoor tiles and rooms ≤75% roofed stay at outdoor temperature and cannot be heated/cooled by ordinary buildings. Destroying a bordering wall/door instantly equalizes to outdoors. Heat transfer through walls is cardinal-only; double walls improve insulation up to two layers.",
        urls=("temperature",),
        thresholds=[{"name": "unroofed_outdoor_threshold", "roofed_fraction_max": "75%"}],
        ai="HIGH",
        conf=0.9,
    ),
    mech(
        "MECH-TEMP-0004",
        "Freezing stops food spoilage",
        "temperature",
        "Temperatures below 0 °C stop food/corpse spoilage entirely. Above freezing, spoilage proceeds; below 10 °C spoilage slows. Outdoor deterioration of HP is separate from rotting.",
        urls=("temperature", "food"),
        thresholds=[
            {"name": "spoilage_stop", "celsius": 0},
            {"name": "spoilage_slow_below", "celsius": 10},
        ],
        ai="HIGH",
        conf=0.95,
    ),
]

FOOD = [
    mech(
        "MECH-FOOD-0001",
        "Adult human nutrition baseline",
        "food",
        "Baseline adult humans need 1.6 nutrition/day to avoid hunger and can store 1.0 nutrition. They typically begin eating at Hungry (~0.25 saturation). Rough planning baseline: ~2 meals/day or 32 units of pemmican/raw food per person.",
        urls=("food",),
        thresholds=[
            {"name": "nutrition_per_day", "value": 1.6},
            {"name": "nutrition_storage", "value": 1.0},
            {"name": "hungry_threshold_approx", "saturation": 0.25},
        ],
        ai="CRITICAL",
        conf=0.95,
    ),
    mech(
        "MECH-FOOD-0002",
        "Cooking nutrition efficiency examples",
        "food",
        "Simple meal: 0.5 nutrition ingredients → 0.9 nutrition meal (~180% conversion). Nutrient paste: 0.3 nutrition ingredients → 0.9 nutrition meal (300% efficiency) with −4 mood and zero food-poisoning chance. Raw food usually gives −7 Ate Raw Food (exceptions: milk, berries, insect jelly still risk poisoning).",
        urls=("food",),
        thresholds=[
            {"meal": "simple", "input_nutrition": 0.5, "output_nutrition": 0.9},
            {"meal": "nutrient_paste", "input_nutrition": 0.3, "output_nutrition": 0.9, "mood": -4},
            {"thought": "Ate Raw Food", "mood": -7},
        ],
        ai="HIGH",
        conf=0.95,
    ),
    mech(
        "MECH-FOOD-0003",
        "Crop roles rice corn potato",
        "food",
        "Rice grows fastest with smaller harvests (stable vs blight, more labor). Corn grows slowest with largest harvests (less labor, higher disaster impact; not hydroponics). Potatoes mid-speed with low fertility sensitivity (good on poor soil, weaker on rich/hydro). On regular soil the three yield roughly similar food/day/plant.",
        urls=("food",),
        ai="HIGH",
        conf=0.9,
        evidence="MECHANIC_FACT",
    ),
]


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------
STRAT_COMBAT = [
    strat(
        "STRAT-COMBAT-0001",
        "Always fight from cover",
        "combat",
        urls=("combat", "defense_tactics"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_CONSENSUS",
        description="Combat wiki leads with using the strongest available cover in every gunfight. Multi-layer fallback positions help when overwhelmed, at the risk that enemies may use abandoned lines.",
        recommended_actions=[
            "Place shooters adjacent to walls/sandbags/barricades",
            "Clear enemy-side chunks/trees that grant them cover when assaulting",
            "Pause frequently to retarget as fires/grenades change the fight",
        ],
        related_mechs=["MECH-COMBAT-0001"],
        conf=0.9,
    ),
    strat(
        "STRAT-COMBAT-0002",
        "Melee block at chokepoints",
        "combat",
        urls=("combat", "defense_tactics"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Place up to three melee fighters just outside a doorway/hall so only one enemy engages at a time while gunners fire past. Effective vs infestations and melee rushes. Do not counter melee rushes with your own uncontrolled melee charge.",
        recommended_actions=[
            "Open a door chokepoint and station ≤3 melee pawns outside it",
            "Keep gunners behind with friendly-fire awareness",
            "Ground-target grenades carefully to avoid hitting blockers",
        ],
        related_mechs=["MECH-COMBAT-0002", "MECH-COMBAT-0006"],
        conf=0.85,
    ),
    strat(
        "STRAT-COMBAT-0003",
        "Specialize shooters vs melee",
        "combat",
        urls=("combat",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Give long-range weapons to high Shooting pawns (skill matters more at distance) and best melee weapons to best melee fighters rather than splitting mediocre dual competence.",
        recommended_actions=[
            "Match weapon range profile to Shooting skill",
            "Equip dedicated melee with shield belts when forming a strike team",
        ],
        conf=0.8,
    ),
    strat(
        "STRAT-COMBAT-0004",
        "Field triage bleeding priority",
        "combat",
        urls=("combat",),
        layer=["NEEDLE", "REFLEX"],
        evidence="COMMON_STRATEGY",
        description="Drafted colonists can tend on the field with or without medicine. Prioritize heaviest bleeders. Medicine does not stop a single wound's bleed faster but can tend multiple wounds at once.",
        recommended_actions=[
            "Tend highest bleed rate first",
            "Rotate injured shooters out; undraft to drop weapons for reserves if needed",
        ],
        related_mechs=["MECH-HEALTH-0007"],
        conf=0.85,
        ai="CRITICAL",
    ),
    strat(
        "STRAT-COMBAT-0005",
        "Pre-fight mood and stimulant prep",
        "combat",
        urls=("combat", "mood"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Mental breaks mid-fight are lethal because the pawn stops following orders. Care for needs before combat; optional drug policy (e.g. go-juice) for major fights recognizing addiction risk.",
        recommended_actions=[
            "Ensure fighters are fed/rested/recreated before draft",
            "Consider combat drugs only with addiction management plan",
        ],
        risks=["Go-juice addiction", "Mental break while drafted"],
        conf=0.8,
    ),
]

STRAT_DEFENSE = [
    strat(
        "STRAT-DEFENSE-0001",
        "Perimeter wall with single pathable entrance",
        "defense",
        urls=("defense_tactics", "reddit_kb_best", "steam_kb_path"),
        layer=["GRAND", "COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Community and wiki pathing practice: enclose the colony so ordinary raiders path to one intentionally open entrance. Keep a path that is actually walkable; powered turret coverage on the 'open' path can make advanced raiders treat it as non-clear. Sappers/breachers/drop pods/sieges bypass this.",
        recommended_actions=[
            "Build continuous perimeter walls",
            "Leave one clear entrance leading into prepared defenses",
            "Maintain interior fallback chokepoints for bypass raids",
        ],
        risks=["Sappers", "Breachers", "Drop pods", "Sieges", "Anomaly threats"],
        conf=0.8,
    ),
    strat(
        "STRAT-DEFENSE-0002",
        "Killbox funneling — contested",
        "defense",
        urls=("defense_tactics", "reddit_kb15", "reddit_kb_improve", "reddit_kb_best", "reddit_anomaly_kb", "steam_kb_path"),
        layer=["GRAND", "COMMANDER"],
        evidence="CONTESTED",
        description="Killboxes (corridor + open fire room, shotgun corridors, trap mazes, burn boxes) remain widely used in 1.5, but community debate is sharp: some call them necessary on high threat, others prefer open defense/no-trap play. Singularity killbox designs are reported patched/broken in 1.5. Killboxes do not solve sappers, drop pods, infestations, or many Anomaly threats; fallback depth is required.",
        recommended_actions=[
            "If using a killbox: break LOS until engagement range; deny raider cover inside; ensure pathing bait",
            "Do not rely on patched singularity designs",
            "Always keep mobile response for bypass raid types",
        ],
        avoid=["Treating killbox as universal defense", "Assuming all raids will enter the box"],
        risks=["False sense of security", "Sapper/breach/droppod bypass"],
        conf=0.75,
        version_notes="1.5 pathing/singularity changes discussed in community threads; treat design details as version-sensitive.",
        extra="Documented as CONTESTED per plan; see CONFLICTS_AND_DISAGREEMENTS.md.",
    ),
    strat(
        "STRAT-DEFENSE-0003",
        "Counter-siege options",
        "defense",
        urls=("raider", "defense_tactics"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Vs sieges: assault early before mortars finish; snipe builders/mortars/shells; wait under overhead mountain (immune to mortar hits); dig a panic room; counter-battery with own mortars (HE for clumps, incendiary to force firefighting, EMP to stun mortars).",
        recommended_actions=[
            "Decide assault vs turtle based on approach cover and mountain roof",
            "Prioritize unfinished mortars and shell piles if assaulting",
        ],
        related_mechs=["MECH-RAID-0004"],
        conf=0.85,
    ),
    strat(
        "STRAT-DEFENSE-0004",
        "Mechanoid role counters",
        "defense",
        urls=("raider",),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Wiki guidance: scythers outrun centipedes—kill scythers first. Lancers/pikemen are weak in melee. Scythers excel in melee vs gunners—peel with melee. Centipedes are durable AOE; engage in melee to silence heavy guns; beware inferno fire spread—prefer nonflammable structures.",
        recommended_actions=[
            "Focus fire scythers before centipedes arrive",
            "Melee-collapse lancers/pikemen when safe",
            "Use multiple melee attackers on centipedes; manage fires",
        ],
        conf=0.85,
    ),
    strat(
        "STRAT-DEFENSE-0005",
        "Tribal raid crowd control",
        "defense",
        urls=("raider",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Tribal raids trade gear quality for numbers. Prefer LMGs/miniguns, explosives, and cover; clear rock chunks that give them cover. Archers/pila volleys are the main threat.",
        recommended_actions=[
            "Bring area-fire weapons",
            "Remove enemy-side chunks",
            "Hold strong cover against massed bows",
        ],
        conf=0.8,
    ),
]

STRAT_POWER = [
    strat(
        "STRAT-POWER-0001",
        "Hybrid generation plus batteries",
        "power",
        urls=("power",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Combine variable renewables (solar/wind) with fuel/geothermal baseload and batteries for night/eclipse. Account for 50% battery charge efficiency and 5 Wd/day leakage when sizing storage. Roof or waterproof sensitive gear against rain shorts.",
        recommended_actions=[
            "Size batteries for night load knowing 50% charge loss",
            "Keep a fueled backup for eclipse/calm wind",
            "Use switches to isolate critical subgrids",
        ],
        related_mechs=["MECH-POWER-0001", "MECH-POWER-0002", "MECH-POWER-0003"],
        conf=0.8,
    ),
    strat(
        "STRAT-POWER-0002",
        "Geothermal when geysers available",
        "power",
        urls=("power",),
        layer=["GRAND", "COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Geothermal provides steady 3600 W on steam geysers without fuel, at large footprint and research/build cost—common midgame power target when map allows.",
        conditions=["Accessible steam geysers", "Geothermal research complete"],
        related_mechs=["MECH-POWER-0003"],
        conf=0.8,
        phase=["MID", "LATE"],
    ),
    strat(
        "STRAT-POWER-0003",
        "Protect and switch critical grids",
        "power",
        urls=("power", "raider"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Raiders prioritize setting fires to power and infrastructure. Keep generation behind defenses; use power switches so a shorted wing does not black out freezers/turrets.",
        recommended_actions=[
            "Separate freezer/turret/research onto switchable subgrids",
            "Place generators inside defended envelope",
        ],
        conf=0.75,
    ),
]

STRAT_RESEARCH = [
    strat(
        "STRAT-RESEARCH-0001",
        "Early industrial unlocks for survival",
        "research",
        urls=("research", "basics", "food"),
        layer=["COMMANDER"],
        evidence="CONTESTED",
        description="Common early priorities on industrial starts include electricity/refrigeration, medicine, and basic weapons/defense (often via smithing). Exact order is biome/scenario dependent and debated—strategy not universal fact.",
        recommended_actions=[
            "Stand up a research bench early",
            "Park idle pawns on Research priority 4",
            "Prefer projects unlocking food safety, medicine, and weapons before luxury",
        ],
        avoid=["Treating any single order as universal best"],
        conf=0.7,
        phase=["EARLY"],
        extra="Early research order is a known contested topic.",
    ),
    strat(
        "STRAT-RESEARCH-0002",
        "Multi-bench parallel research",
        "research",
        urls=("research", "basics"),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Because multiple benches/researchers stack without penalty, build additional benches and assign low-priority research to idle hands to accelerate the tree.",
        related_mechs=["MECH-RESEARCH-0001"],
        conf=0.85,
    ),
    strat(
        "STRAT-RESEARCH-0003",
        "Hi-tech bench and multi-analyzer upgrade",
        "research",
        urls=("research",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Upgrade from simple (×0.75) to hi-tech (×1.0) and add multi-analyzer (×1.10) plus a proper laboratory room to remove the ×0.8 non-lab penalty.",
        related_mechs=["MECH-RESEARCH-0002"],
        phase=["MID", "LATE"],
        conf=0.85,
    ),
]

STRAT_WEALTH = [
    strat(
        "STRAT-WEALTH-0001",
        "Wealth control vs wealth investment",
        "wealth",
        urls=("wealth_mgmt",),
        layer=["GRAND", "COMMANDER"],
        evidence="CONTESTED",
        description="Wiki splits approaches: (1) wealth control/minimization—limit production, destroy/gift surplus, park wealth in caravans; (2) wealth investment—convert market value into combat power (rockets, armor, components). Analysis notes wealth management matters most on high threat scales; on Strive or below gains are often small vs micro cost.",
        recommended_actions=[
            "On high threat: avoid stockpiling unused high-value goods",
            "Prefer buying consumable combat power over idle silver piles",
            "Smelt/burn excess weapons/corpses if not needed",
        ],
        related_mechs=["MECH-WEALTH-0001", "MECH-WEALTH-0002", "MECH-WEALTH-0003"],
        conf=0.8,
    ),
    strat(
        "STRAT-WEALTH-0002",
        "Avoid overproduction of food and drugs",
        "wealth",
        urls=("wealth_mgmt", "food"),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Do not stockpile extreme food or harvest organs 'for later' on high difficulties—inventory wealth raises raid points. Size farms to colony needs (wiki notes rough tile heuristics under Losing is Fun).",
        recommended_actions=[
            "Produce near-term needs, not indefinite stockpiles",
            "Gift or destroy surplus that will not be used soon",
        ],
        conf=0.8,
        phase=["EARLY", "MID", "LATE"],
    ),
    strat(
        "STRAT-WEALTH-0003",
        "Invest trader profits into defense consumables",
        "wealth",
        urls=("wealth_mgmt",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Trading usually nets market-value loss, which itself reduces wealth. Reinvest into doomsday/triple rockets, better weapons/armor, components, and mortar barrels that either protect or are consumed.",
        recommended_actions=[
            "Buy combat consumables before luxury furniture when raids hurt",
            "Treat silver stockpiles as temporary, not a goal",
        ],
        conf=0.8,
        phase=["MID", "LATE"],
    ),
]

STRAT_HEALTH = [
    strat(
        "STRAT-HEALTH-0001",
        "Medical priority and hospital setup",
        "health",
        urls=("health", "combat", "work"),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Keep best doctors available for surgery/critical tends; use clean rooms, hospital beds, and appropriate medicine. Prefer field tend for bleeders then move to medical beds. Never leave Patient work disabled.",
        recommended_actions=[
            "Patient/Doctor high priority on capable pawns",
            "Reserve glitterworld/medicine for surgery and critical cases when scarce",
            "Amputate infected limbs when necessary to save the pawn",
        ],
        related_mechs=["MECH-HEALTH-0007", "MECH-WORK-0005"],
        conf=0.85,
        ai="CRITICAL",
    ),
    strat(
        "STRAT-HEALTH-0002",
        "Keep elite doctors out of unnecessary frontline risk",
        "health",
        urls=("combat",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="Combat wiki: ideally keep best doctors out of direct combat, but an extra shooter often matters—balance by not being overly risky with them.",
        conf=0.75,
    ),
]

STRAT_MOOD = [
    strat(
        "STRAT-MOOD-0001",
        "Shared impressive dining and recreation room",
        "mood",
        urls=("mood",),
        layer=["COMMANDER"],
        evidence="COMMON_STRATEGY",
        description="A large combined dining/recreation space gives colony-wide impressiveness mood efficiently compared with only upgrading private bedrooms.",
        recommended_actions=[
            "Invest early in shared dining+rec impressiveness",
            "Spread recreation schedule across the day",
        ],
        conf=0.85,
    ),
    strat(
        "STRAT-MOOD-0002",
        "Maslow-style mood triage",
        "mood",
        urls=("mood",),
        layer=["COMMANDER", "NEEDLE"],
        evidence="COMMON_STRATEGY",
        description="Wiki mood management mirrors needs hierarchy: fix hunger/rest/shelter/safety first, then environment beauty, then social/recreation/passion work, then short-term lavish/drugs for crises.",
        recommended_actions=[
            "Clear Hungry/Tired/Outdoor exposure before luxury mood projects",
            "Use lavish meals/drugs as temporary stress buffers",
        ],
        conf=0.85,
        ai="CRITICAL",
    ),
    strat(
        "STRAT-MOOD-0003",
        "Break-risk containment for unrecoverable mood",
        "mood",
        urls=("mood",),
        layer=["NEEDLE", "REFLEX"],
        evidence="NICHE_STRATEGY",
        description="If a pawn remains in extreme break risk despite best conditions, wiki extreme measures include forced sleep, anesthesia/neural-heat dump/blood-loss KO, cryptosleep, or immobilizing surgery. Use only when ordinary mood tools fail.",
        risks=["Ethical/mood fallout", "Long-term pawn disablement"],
        conf=0.7,
    ),
]


# ---------------------------------------------------------------------------
# Pawns (entity schema)
# ---------------------------------------------------------------------------
PAWN_SELECTION = [
    pawn_rec(
        "ENTITY-PAWN-0001",
        "Starting colonist skill coverage consensus",
        "pawn_selection",
        "Basics wiki: every colony should cover Shooting, Construction, Plants, and Medical with at least skill 5 and one passion flame each among starters. Other skills useful but secondary for immediate survival.",
        urls=("basics",),
        evidence="COMMON_CONSENSUS",
        entity_type="selection_guideline",
        important_stats={"min_skill_with_passion": 5, "priority_skills": ["Shooting", "Construction", "Plants", "Medical"]},
        conf=0.85,
    ),
    pawn_rec(
        "ENTITY-PAWN-0002",
        "Passion over raw level bias",
        "pawn_selection",
        "Community/wiki guidance prefers passions (faster XP + mood) over slightly higher starting levels for long-run specialists, especially given post-10 skill decay.",
        urls=("basics", "skills"),
        evidence="COMMON_CONSENSUS",
        entity_type="selection_guideline",
        conf=0.8,
    ),
    pawn_rec(
        "ENTITY-PAWN-0003",
        "Avoid pyromaniac and critical incapabilities early",
        "pawn_selection",
        "Beginner-oriented guidance treats Pyromaniac as a high-risk starter trait (fire on mental break). Also avoid starters incapable of key early work (plants/cooking/construction/doctoring/violence depending on colony plan).",
        urls=("basics", "traits", "work"),
        evidence="COMMON_STRATEGY",
        entity_type="selection_guideline",
        conf=0.75,
        extra="Trait severity lists are large; do not invent rankings beyond sourced claims.",
    ),
    pawn_rec(
        "ENTITY-PAWN-0004",
        "Age and health screening",
        "pawn_selection",
        "Basics example and community guides prefer avoiding serious preexisting conditions and very elderly starters because aging ailments appear later; young adults trade peak starting skills for longer healthy years.",
        urls=("basics",),
        evidence="COMMON_STRATEGY",
        entity_type="selection_guideline",
        conf=0.75,
    ),
]

SKILLS = [
    pawn_rec(
        "ENTITY-SKILL-0001",
        "Skill XP and passion multipliers",
        "skills",
        "Real XP = Global Learning Factor × Passion Multiplier × Base XP. Passion None ×35%; Interested ×100% with +8 mood; Burning ×150% with +14 mood. Soft cap ~4000 net XP/skill/day then ×20% thereafter (skilltrainers exempt).",
        urls=("skills",),
        evidence="MECHANIC_FACT",
        entity_type="skill_system",
        important_stats={
            "passion_none_xp": 0.35,
            "passion_interested_xp": 1.0,
            "passion_burning_xp": 1.5,
            "daily_xp_soft_cap": 4000,
            "post_cap_xp_factor": 0.2,
        },
        conf=0.95,
    ),
    pawn_rec(
        "ENTITY-SKILL-0002",
        "Skill decay above level 10",
        "skills",
        "Above level 10, XP continuously decays. Level loss requires falling to 0 XP then losing 1000 more XP (hysteresis). Level 20 is very hard without dedicated work.",
        urls=("skills",),
        evidence="MECHANIC_FACT",
        entity_type="skill_system",
        important_stats={"decay_starts_after_level": 10, "level_loss_hysteresis_xp": 1000},
        conf=0.95,
    ),
    pawn_rec(
        "ENTITY-SKILL-0003",
        "Construction success vs skill",
        "skills",
        "Construction base success chance starts at 75% and rises about 3% per skill level to 100% at skill 8 (botches waste resources and progress).",
        urls=("skills",),
        evidence="MECHANIC_FACT",
        entity_type="skill",
        def_name=None,
        important_stats={"success_base": 0.75, "success_per_level_approx": 0.03, "guaranteed_at_level": 8},
        conf=0.85,
    ),
]

TRAITS = [
    pawn_rec(
        "ENTITY-TRAIT-0001",
        "Trait incapability interactions",
        "traits",
        "Work wiki: incapabilities interact with traits (example: non-violent pawns never have Brawler). Traits are a primary source of incapabilities listed on the Bio tab.",
        urls=("traits", "work"),
        evidence="MECHANIC_FACT",
        entity_type="trait_system",
        conf=0.85,
    ),
    pawn_rec(
        "ENTITY-TRAIT-0002",
        "Wimp pain shock threshold",
        "traits",
        "Wimp trait incapacitates at only minor pain of 30% (vs mind-shattering pain for standard pawns).",
        urls=("health", "traits"),
        evidence="MECHANIC_FACT",
        entity_type="trait",
        important_stats={"pain_incapacitation_pct": 30},
        conf=0.95,
    ),
    pawn_rec(
        "ENTITY-TRAIT-0003",
        "Masochist and Pain:Idealized invert pain mood",
        "traits",
        "Masochist trait and Pain:Idealized precept invert pain mood into buffs; painstopper is usually undesirable for them.",
        urls=("health", "mood"),
        evidence="MECHANIC_FACT",
        entity_type="trait",
        conf=0.9,
    ),
]

WORK_TYPES = [
    pawn_rec(
        "ENTITY-WORKTYPE-0001",
        "Core work types list",
        "work_types",
        "Major work types include Firefight, Patient, Doctor, Bed rest, Childcare, Basic, Warden, Handle, Cook, Hunt, Construct, Grow, Mine, Plant cut, Smith, Tailor, Art, Craft, Fish, Haul, Clean, Dark study, Research. Within a type, listed subtasks have internal priority order.",
        urls=("work",),
        evidence="MECHANIC_FACT",
        entity_type="work_system",
        conf=0.9,
    ),
    pawn_rec(
        "ENTITY-WORKTYPE-0002",
        "Idle research priority habit",
        "work_types",
        "Basics wiki recommends setting Research to priority 4 even for weak intellectuals so idle time advances the tech tree; research cannot fail.",
        urls=("basics", "research"),
        evidence="COMMON_STRATEGY",
        entity_type="work_practice",
        conf=0.85,
    ),
]

INCAP = [
    pawn_rec(
        "ENTITY-INCAP-0001",
        "Incapable of Caring",
        "incapabilities",
        "Blocks doctoring, nursing, and surgery on humans or animals.",
        urls=("work",),
        evidence="MECHANIC_FACT",
        entity_type="incapability",
        conf=0.95,
    ),
    pawn_rec(
        "ENTITY-INCAP-0002",
        "Incapable of Social",
        "incapabilities",
        "Blocks trading (including caravans/bases), recruiting prisoners, and wardening.",
        urls=("work",),
        evidence="MECHANIC_FACT",
        entity_type="incapability",
        conf=0.95,
    ),
    pawn_rec(
        "ENTITY-INCAP-0003",
        "Incapable of Plants exception for ordered tree cut",
        "incapabilities",
        "Incapable of Plants blocks growing/sowing/harvesting/plant cutting, but pawns can still cut trees if ordered as construction via Architect > Orders.",
        urls=("work",),
        evidence="MECHANIC_FACT",
        entity_type="incapability",
        conf=0.9,
    ),
]

PASSIONS = [
    pawn_rec(
        "ENTITY-PASSION-0001",
        "Passion tiers",
        "passions",
        "Three tiers: None (no flame, 35% XP), Interested (one flame, 100% XP, +8 mood), Burning (two flames, 150% XP, +14 mood). Adult passions typically fixed; children can gain at growth moments; skill-aptitude xenogenes can alter passions.",
        urls=("skills",),
        evidence="MECHANIC_FACT",
        entity_type="passion_system",
        important_stats={"none": 0.35, "interested": 1.0, "burning": 1.5},
        conf=0.95,
    ),
]

ROLES = [
    pawn_rec(
        "ENTITY-ROLE-0001",
        "Generalist vs specialist work assignment",
        "roles",
        "Assign high priority to passionate strengths; leave emergency works (Patient, Firefight, Doctor if capable) enabled broadly. Avoid forcing low-skill work that triggers the crunch warning unless necessary.",
        urls=("work", "basics"),
        evidence="COMMON_STRATEGY",
        entity_type="role_doctrine",
        conf=0.8,
    ),
]

RECRUITMENT = [
    pawn_rec(
        "ENTITY-RECRUIT-0001",
        "Resistance then recruit chance flow",
        "recruitment",
        "Prisoners start with resistance that must reach 0 before recruitment attempts. Wardens reduce resistance based on prisoner mood, Negotiation Ability (Social), and opinion. After resistance 0, join chance depends on recruitment difficulty %, mood, faction, colonist count, and storyteller. Reduce Resistance chats without recruiting.",
        urls=("prisoner",),
        evidence="MECHANIC_FACT",
        entity_type="recruitment_system",
        conf=0.9,
    ),
    pawn_rec(
        "ENTITY-RECRUIT-0002",
        "Unwaveringly loyal gate",
        "recruitment",
        "Unwaveringly loyal prisoners have no resistance and cannot be recruited normally. Brainwipe psychic ritual can remove loyalty (Anomaly). Joining the player faction by other means also clears loyalty. Setting can be disabled in storyteller options.",
        urls=("prisoner",),
        evidence="MECHANIC_FACT",
        entity_type="recruitment_system",
        conf=0.9,
        version_notes="Brainwipe path requires Anomaly content.",
    ),
    pawn_rec(
        "ENTITY-RECRUIT-0003",
        "Capture requirements and downed death chance",
        "recruitment",
        "Need an enclosed prison with a free prisoner bed/spot. Downed pawns capture at 100% without draft. Raiders downed by pain may die on downing; alternate downs (shock lance, blood loss, tox gas) avoid that pain-down death chance.",
        urls=("prisoner",),
        evidence="MECHANIC_FACT",
        entity_type="recruitment_system",
        conf=0.9,
    ),
    pawn_rec(
        "ENTITY-RECRUIT-0004",
        "Prison mood improves recruitment",
        "recruitment",
        "Higher prisoner mood speeds resistance reduction and improves join chance; also lowers breakout/berserk risk. Provide temperature, food, and impressiveness accordingly.",
        urls=("prisoner", "mood"),
        evidence="MECHANIC_FACT",
        entity_type="recruitment_system",
        conf=0.85,
    ),
]

COMBAT_ROLES = [
    pawn_rec(
        "ENTITY-CROLE-0001",
        "Primary shooter role",
        "combat_roles",
        "High Shooting + passion, longer-range accurate weapons, fights from cover. Avoid unnecessary melee adjacency.",
        urls=("combat", "skills"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.8,
    ),
    pawn_rec(
        "ENTITY-CROLE-0002",
        "Melee blocker / brawler role",
        "combat_roles",
        "High Melee, dedicated melee weapon, often shield belt; holds chokepoints and peels scythers/melee rushes off gunners.",
        urls=("combat", "defense_tactics"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.8,
    ),
    pawn_rec(
        "ENTITY-CROLE-0003",
        "Combat medic role",
        "combat_roles",
        "Capable of Doctor + Violent; carries medicine; field-tends bleeders then escorts wounded to beds. Ideally not first into enemy fire.",
        urls=("combat", "work"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.8,
    ),
]

MEDICAL_ROLES = [
    pawn_rec(
        "ENTITY-MROLE-0001",
        "Chief surgeon",
        "medical_roles",
        "Highest Medical skill for operations; works in clean hospital with best medicine. Keep Patient enabled. Self-tend is weaker—prefer second doctor when possible.",
        urls=("health", "work"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.85,
    ),
    pawn_rec(
        "ENTITY-MROLE-0002",
        "Ward nurse / animal doctor",
        "medical_roles",
        "Secondary Medical pawns cover routine tends, feeding patients, and animal medicine so the surgeon stays free for operations.",
        urls=("work",),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.75,
    ),
]

SPECIALIST = [
    pawn_rec(
        "ENTITY-SROLE-0001",
        "Researcher specialist",
        "specialist_roles",
        "High Intellectual + passion; assigned Research; benefits from hi-tech bench, multi-analyzer, and laboratory room.",
        urls=("research", "skills"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.85,
    ),
    pawn_rec(
        "ENTITY-SROLE-0002",
        "Warden / negotiator",
        "specialist_roles",
        "High Social for recruitment resistance reduction, trading prices, and arrest success. Incapable of Social cannot fill this role.",
        urls=("prisoner", "work", "skills"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.85,
    ),
    pawn_rec(
        "ENTITY-SROLE-0003",
        "Grower / cook pair for food security",
        "specialist_roles",
        "Passionate Plants grower plus dedicated Cook reduces starvation and food-poisoning risk; early colonies often fail from unprioritized cooking rather than combat.",
        urls=("basics", "food", "work"),
        evidence="COMMON_STRATEGY",
        entity_type="role",
        conf=0.8,
    ),
]


def main() -> None:
    dump_jsonl(STAGING / "sources.jsonl", SOURCES)

    dump_jsonl(ROOT / "mechanics" / "health_mechanics.jsonl", HEALTH)
    dump_jsonl(ROOT / "mechanics" / "mood_mechanics.jsonl", MOOD)
    dump_jsonl(ROOT / "mechanics" / "work_mechanics.jsonl", WORK)
    dump_jsonl(ROOT / "mechanics" / "combat_mechanics.jsonl", COMBAT)
    dump_jsonl(ROOT / "mechanics" / "raid_mechanics.jsonl", RAID)
    dump_jsonl(ROOT / "mechanics" / "power_mechanics.jsonl", POWER)
    dump_jsonl(ROOT / "mechanics" / "research_mechanics.jsonl", RESEARCH)
    dump_jsonl(ROOT / "mechanics" / "wealth_mechanics.jsonl", WEALTH)
    dump_jsonl(ROOT / "mechanics" / "temperature_mechanics.jsonl", TEMPERATURE)
    dump_jsonl(ROOT / "mechanics" / "food_mechanics.jsonl", FOOD)

    dump_jsonl(ROOT / "strategy" / "combat.jsonl", STRAT_COMBAT)
    dump_jsonl(ROOT / "strategy" / "defense.jsonl", STRAT_DEFENSE)
    dump_jsonl(ROOT / "strategy" / "power.jsonl", STRAT_POWER)
    dump_jsonl(ROOT / "strategy" / "research.jsonl", STRAT_RESEARCH)
    dump_jsonl(ROOT / "strategy" / "wealth_control.jsonl", STRAT_WEALTH)
    dump_jsonl(ROOT / "strategy" / "health.jsonl", STRAT_HEALTH)
    dump_jsonl(ROOT / "strategy" / "mood.jsonl", STRAT_MOOD)

    dump_jsonl(ROOT / "pawns" / "pawn_selection.jsonl", PAWN_SELECTION)
    dump_jsonl(ROOT / "pawns" / "skills.jsonl", SKILLS)
    dump_jsonl(ROOT / "pawns" / "traits.jsonl", TRAITS)
    dump_jsonl(ROOT / "pawns" / "work_types.jsonl", WORK_TYPES)
    dump_jsonl(ROOT / "pawns" / "incapabilities.jsonl", INCAP)
    dump_jsonl(ROOT / "pawns" / "passions.jsonl", PASSIONS)
    dump_jsonl(ROOT / "pawns" / "roles.jsonl", ROLES)
    dump_jsonl(ROOT / "pawns" / "recruitment.jsonl", RECRUITMENT)
    dump_jsonl(ROOT / "pawns" / "combat_roles.jsonl", COMBAT_ROLES)
    dump_jsonl(ROOT / "pawns" / "medical_roles.jsonl", MEDICAL_ROLES)
    dump_jsonl(ROOT / "pawns" / "specialist_roles.jsonl", SPECIALIST)

    counts = {
        "sources": len(SOURCES),
        "mechanics": sum(
            len(x)
            for x in [
                HEALTH,
                MOOD,
                WORK,
                COMBAT,
                RAID,
                POWER,
                RESEARCH,
                WEALTH,
                TEMPERATURE,
                FOOD,
            ]
        ),
        "strategies": sum(
            len(x)
            for x in [
                STRAT_COMBAT,
                STRAT_DEFENSE,
                STRAT_POWER,
                STRAT_RESEARCH,
                STRAT_WEALTH,
                STRAT_HEALTH,
                STRAT_MOOD,
            ]
        ),
        "pawns": sum(
            len(x)
            for x in [
                PAWN_SELECTION,
                SKILLS,
                TRAITS,
                WORK_TYPES,
                INCAP,
                PASSIONS,
                ROLES,
                RECRUITMENT,
                COMBAT_ROLES,
                MEDICAL_ROLES,
                SPECIALIST,
            ]
        ),
    }
    print("TOTALS", counts)


if __name__ == "__main__":
    main()
