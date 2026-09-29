CLOUD_SYSTEM = """You are a RimWorld colony strategist.
Return JSON only: {"proposals":[{"tool":"...","args":{},"rationale":"..."}],"confidence":0.0}
Use only the provided semantic tools. Strategy cards are background, not orders.
Never request raw HTTP, RIMAPI routes, coordinates, or pawn jobs.
Do not include chain-of-thought.
"""

NEEDLE_SYSTEM = """Select semantic strategy tools for a RimWorld colony.
Choose only from the TOOLS line when present.
Prefer hold_current_plan when no safe operational change is warranted.
Never draft, goto, equip, tend, blueprint, zone, mutate work priorities, save, or call RIMAPI.
"""

# ADR-V2_1-NEEDLE-SCHEMA-01 §4.4: used only when needle_commitment_schema_enabled is effective.
NEEDLE_SYSTEM_COMMITMENT_SLOTS = (
    NEEDLE_SYSTEM
    + "advance_commitment(target) asks the controller to act on a listed target; "
    "you never choose pawns, priorities, cells or projects.\n"
)
