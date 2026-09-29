"""Needle commitment slots (ADR-V2_1-NEEDLE-SCHEMA-01 §4.2, §4.3, §5).

Pure helpers: bind this cycle's actionable commitment targets to the opaque slots ``T1..T3``, validate
``advance_commitment{target}`` proposals deny-by-default, and expand a valid one into exactly one
existing routed proposal on the commitment's verified action path. No I/O, no routing, no RIMAPI.
Needle never sees a commitment id, pawn, cell, route or DefName; the controller binds all of them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rimplayer.commitments.actionability import (
    ACTION_PATH_INEFFECTIVE,
    NO_VERIFIED_ACTION_PATH,
    SURVIVAL_TECH_DEFAULT_PROJECT,
    actionability,
    matching_path,
    primary_label,
)
from rimplayer.commitments.linkage import ACTIVE_STATUSES, Target
from rimplayer.commitments.models import Commitment
from rimplayer.planner.semantic_registry import (
    ADVANCE_COMMITMENT_TOOL,
    COMMITMENT_SLOT_TOKENS,
    reserved_work_issue,
)
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState, research_project_allowlist
from rimplayer.work_policy import work_type_blocked

SLOT_ARG = "target"
OWNER_KEY = "owning_commitment_id"

ILLEGAL_TOOL = f"illegal_tool:{ADVANCE_COMMITMENT_TOOL}"
OUT_OF_CANDIDATES = f"out_of_candidates:{ADVANCE_COMMITMENT_TOOL}"
INVALID_ARGS = f"invalid_args:{ADVANCE_COMMITMENT_TOOL}"
COMMITMENT_UNKNOWN = "COMMITMENT_UNKNOWN"
COMMITMENT_NOT_ACTIVE = "COMMITMENT_NOT_ACTIVE"
DUPLICATE_SLOT = "duplicate_slot"

WORK_PREDICATE = "workforce.work_type_covered"
RESEARCH_PREDICATE = "research.any_target_active"

# ADR-V2_1-HIERARCHY-THAW-06.
NO_CAPABLE_PAWN = "NO_CAPABLE_PAWN"
# WorkTypeDef relevantSkills from the installed game data (RimWorld 1.5.4063 Core, Biotech, Anomaly).
# Work types without relevant skills are absent and fall back to the reflex check alone.
WORK_TYPE_SKILLS: dict[str, tuple[str, ...]] = {
    "Doctor": ("Medicine",),
    "Warden": ("Social",),
    "Handling": ("Animals",),
    "Cooking": ("Cooking",),
    "Hunting": ("Shooting", "Animals"),
    "Construction": ("Construction",),
    "Growing": ("Plants",),
    "Mining": ("Mining",),
    "PlantCutting": ("Plants",),
    "Smithing": ("Crafting",),
    "Tailoring": ("Crafting",),
    "Art": ("Artistic",),
    "Crafting": ("Crafting",),
    "Research": ("Intellectual",),
    "Childcare": ("Social",),
    "DarkStudy": ("Intellectual",),
}


def schema_requested(settings: Any) -> bool:
    return bool(getattr(settings, "needle_commitment_schema_enabled", False))


def schema_effective(settings: Any) -> bool:
    """§6: effective only when commitments, commitment actions and the schema flag are all on."""
    return (
        schema_requested(settings)
        and bool(getattr(settings, "commitments_enabled", False))
        and bool(getattr(settings, "commitment_actions_enabled", False))
    )


@dataclass(frozen=True)
class SlotBinding:
    slot: str
    commitment_id: str
    objective_id: str
    predicate_id: str
    bound_path: str


@dataclass(frozen=True)
class CycleBinding:
    """The only binding used to validate one Needle cycle's output."""

    cycle: int
    slots: tuple[SlotBinding, ...] = ()

    @property
    def presented(self) -> bool:
        return bool(self.slots)

    def get(self, slot: str) -> SlotBinding | None:
        return next((item for item in self.slots if item.slot == slot), None)

    def cleared(self) -> CycleBinding:
        return CycleBinding(cycle=self.cycle)

    def as_dict(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "slots": {
                item.slot: {
                    "commitment_id": item.commitment_id,
                    "objective_id": item.objective_id,
                    "bound_path": item.bound_path,
                }
                for item in self.slots
            },
        }


def bind_slots(targets: Sequence[Target], cycle: int) -> CycleBinding:
    """T1..Tn in THAW-03 target order (already priority-ordered and capped at three)."""
    return CycleBinding(
        cycle=cycle,
        slots=tuple(
            SlotBinding(
                slot=token,
                commitment_id=target.commitment.commitment_id,
                objective_id=target.commitment.objective_id,
                predicate_id=target.commitment.completion_predicate_id,
                bound_path=primary_label(target.actionability),
            )
            for token, target in zip(COMMITMENT_SLOT_TOKENS, targets, strict=False)
        ),
    )


def slot_arg_issue(args: object) -> str | None:
    """V2 / V3: args must be exactly ``{"target": "T1"|"T2"|"T3"}``; nothing is stripped or coerced."""
    if not isinstance(args, Mapping) or set(args) != {SLOT_ARG}:
        return INVALID_ARGS
    target = args[SLOT_ARG]
    if not isinstance(target, str) or target not in COMMITMENT_SLOT_TOKENS:
        return INVALID_ARGS
    return None


def expansion_candidates(commitment: Commitment, state: ColonyState) -> list[tuple[str, dict[str, str]]]:
    """§4.3 table, in order. Only existing routed tools; the argument comes from the commitment."""
    predicate = commitment.completion_predicate_id
    if predicate == WORK_PREDICATE:
        work = str(commitment.completion_args.get("work") or "")
        if not work:
            return []
        return [("rebalance_work", {"emphasis": work}), ("assign_backup_role", {"role": work})]
    if predicate == RESEARCH_PREDICATE:
        allowlist = research_project_allowlist(state)
        if not allowlist:
            return []
        if SURVIVAL_TECH_DEFAULT_PROJECT in allowlist:
            return [("prioritize_survival_tech", {})]
        # The live allowlist is an unordered set; sorted order keeps the pick deterministic.
        return [("change_research_priority", {"project": sorted(allowlist)[0]})]
    return []


def _skill_rows(pawn: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    raw = pawn.get("skills")
    if isinstance(raw, Mapping):
        return {str(name): row for name, row in raw.items() if isinstance(row, Mapping)}
    if isinstance(raw, list):
        return {str(row.get("name")): row for row in raw if isinstance(row, Mapping) and row.get("name")}
    return {}


def pawn_cannot_do(pawn: dict[str, Any], work: str) -> bool:
    """The reflex check (CTRL-001) plus live skill evidence (THAW-06 §2.1).

    RIMAPI lists only work rows with priority > 0, so a disabled work type never shows up as a row; the
    skill record's totally / permanently disabled flags are what the live detailed row carries.
    """
    if work_type_blocked(pawn, work):
        return True
    skills = _skill_rows(pawn)
    for name in WORK_TYPE_SKILLS.get(work, ()):
        row = skills.get(name)
        if row is not None and (row.get("totally_disabled") is True or row.get("permanently_disabled") is True):
            return True
    return False


def capable_pawn_ids(state: ColonyState, work: str) -> list[int]:
    """Living pawns that can take ``work``; dead or absent pawns are never in ``state.living()``."""
    ids: list[int] = []
    for pawn in state.living():
        pawn_id = int(pawn.get("id") or 0)
        if pawn_id > 0 and not pawn_cannot_do(pawn, work):
            ids.append(pawn_id)
    return ids


def capability_block(commitment: Commitment, state: ColonyState) -> str | None:
    """THAW-06 §2.3: block reason when no living pawn can serve a work-type commitment, else None."""
    if commitment.completion_predicate_id != WORK_PREDICATE:
        return None
    work = str(commitment.completion_args.get("work") or "")
    if not work or capable_pawn_ids(state, work):
        return None
    return f"{NO_CAPABLE_PAWN}: no living colonist can do {work}"


def capable_intents(intents: Sequence[Any], state: ColonyState) -> list[Any]:
    """THAW-06 §2.2: drop slot-routed work-priority writes to pawns that cannot take the work type."""
    kept: list[Any] = []
    for item in intents:
        if getattr(item, "kind", None) != "set_work_priority":
            kept.append(item)
            continue
        body = (getattr(item, "args", None) or {}).get("body") or {}
        work = str(body.get("work") or "")
        if work and int(body.get("id") or 0) in capable_pawn_ids(state, work):
            kept.append(item)
    return kept


def expand(commitment: Commitment, state: ColonyState) -> tuple[SemanticProposal | None, str | None]:
    """V6: first candidate whose verified-path checks pass now; never outside the commitment's paths."""
    result = actionability(commitment.completion_predicate_id, commitment.completion_args, state)
    if not result.actionable:
        return None, result.reason or NO_VERIFIED_ACTION_PATH
    reserved: str | None = None
    for tool, args in expansion_candidates(commitment, state):
        # HIERARCHY-THAW-04: a commitment path never expands to a reserved (Firefighter) write.
        issue = reserved_work_issue(args)
        if issue is not None:
            reserved = issue
            continue
        if matching_path(result, tool, args, state) is not None:
            blocked = capability_block(commitment, state)
            if blocked is not None:
                return None, blocked
            return SemanticProposal(tool=tool, args=dict(args)), None
    return None, reserved or NO_VERIFIED_ACTION_PATH


@dataclass(frozen=True)
class SlotOutcome:
    proposal: SemanticProposal
    slot: str | None = None
    binding: SlotBinding | None = None
    expanded: SemanticProposal | None = None
    reason: str | None = None

    @property
    def accepted(self) -> bool:
        return self.reason is None and self.expanded is not None


def resolve_slot_proposals(
    proposals: Sequence[SemanticProposal],
    binding: CycleBinding,
    commitments: Mapping[str, Commitment],
    state: ColonyState,
    *,
    needle_route: bool,
    candidate_names: Sequence[str] | None,
    validate: Callable[[SemanticProposal], list[str]],
) -> list[SlotOutcome]:
    """§5 V1–V9 in order; the first failure rejects. Accepted outcomes carry ``owning_commitment_id``.

    ``validate`` is the unchanged ``validate_decision`` for one expanded proposal (V7).
    """
    outcomes: list[SlotOutcome] = []
    seen: set[str] = set()
    for proposal in proposals:
        outcomes.append(
            _resolve_one(
                proposal,
                binding,
                commitments,
                state,
                seen,
                needle_route=needle_route,
                candidate_names=candidate_names,
                validate=validate,
            )
        )
    return outcomes


def _resolve_one(
    proposal: SemanticProposal,
    binding: CycleBinding,
    commitments: Mapping[str, Commitment],
    state: ColonyState,
    seen: set[str],
    *,
    needle_route: bool,
    candidate_names: Sequence[str] | None,
    validate: Callable[[SemanticProposal], list[str]],
) -> SlotOutcome:
    issue = slot_arg_issue(proposal.args)
    named = None if issue is not None else str(proposal.args[SLOT_ARG])
    if proposal.tool != ADVANCE_COMMITMENT_TOOL or not needle_route:
        return SlotOutcome(proposal, slot=named, reason=ILLEGAL_TOOL)
    if not binding.presented or candidate_names is None or ADVANCE_COMMITMENT_TOOL not in candidate_names:
        return SlotOutcome(proposal, slot=named, reason=OUT_OF_CANDIDATES)
    if issue is not None or named is None:
        return SlotOutcome(proposal, reason=issue or INVALID_ARGS)
    slot = named
    bound = binding.get(slot)
    if bound is None:
        return SlotOutcome(proposal, slot=slot, reason=COMMITMENT_UNKNOWN)
    row = commitments.get(bound.commitment_id)
    if row is None:
        return SlotOutcome(proposal, slot=slot, binding=bound, reason=COMMITMENT_UNKNOWN)
    if row.status not in ACTIVE_STATUSES:
        return SlotOutcome(
            proposal, slot=slot, binding=bound, reason=f"{COMMITMENT_NOT_ACTIVE}: {row.status.value}"
        )
    expanded, why = expand(row, state)
    if expanded is None:
        return SlotOutcome(proposal, slot=slot, binding=bound, reason=why or NO_VERIFIED_ACTION_PATH)
    issues = validate(expanded)
    if issues:
        return SlotOutcome(proposal, slot=slot, binding=bound, reason=",".join(issues))
    if slot in seen:
        return SlotOutcome(proposal, slot=slot, binding=bound, reason=DUPLICATE_SLOT)
    seen.add(slot)
    if (row.block_reason or "").startswith(ACTION_PATH_INEFFECTIVE):
        return SlotOutcome(proposal, slot=slot, binding=bound, reason=ACTION_PATH_INEFFECTIVE)
    owned = expanded.model_copy(
        update={"args": {**expanded.args, OWNER_KEY: bound.commitment_id}, "rationale": proposal.rationale}
    )
    return SlotOutcome(proposal, slot=slot, binding=bound, expanded=owned)
