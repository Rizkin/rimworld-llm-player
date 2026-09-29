"""Compact operational context for Needle. Does not call Needle or RIMAPI."""

from __future__ import annotations

import hashlib
import json
import re
import zlib
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rimplayer.alerts.models import CanonicalAlert
from rimplayer.alerts.summaries import needle_alert_lines
from rimplayer.planner.semantic_registry import ADVANCE_COMMITMENT_TOOL, COMMITMENT_SLOT_TOKENS
from rimplayer.planner.state import PlannerObservation
from rimplayer.state import ColonyState

MAX_NEEDLE_CONTEXT_CHARS = 2000
TARGET_NEEDLE_CONTEXT_CHARS = 1750

_SKILL_ALIASES: dict[str, str] = {
    "plants": "grow",
    "growing": "grow",
    "grow": "grow",
    "construction": "construct",
    "construct": "construct",
    "cooking": "cook",
    "cook": "cook",
    "medicine": "med",
    "medical": "med",
    "med": "med",
    "mining": "mine",
    "mine": "mine",
    "crafting": "craft",
    "craft": "craft",
    "intellectual": "research",
    "research": "research",
    "shooting": "shoot",
    "shoot": "shoot",
    "melee": "melee",
    "social": "social",
}
_SKILL_ORDER: tuple[str, ...] = (
    "cook",
    "grow",
    "med",
    "shoot",
    "melee",
    "construct",
    "mine",
    "craft",
    "research",
    "social",
)
_DOMAIN_SKILLS: dict[str, frozenset[str]] = {
    "FOOD": frozenset({"cook", "grow"}),
    "MEDICAL": frozenset({"med"}),
    "DEFENSE": frozenset({"shoot", "melee"}),
    "SHELTER": frozenset({"construct"}),
    "POWER": frozenset({"construct"}),
    "LABOUR": frozenset({"cook", "grow", "construct", "mine", "craft"}),
    "RESEARCH": frozenset({"research"}),
    "PRODUCTION": frozenset({"craft", "construct", "mine"}),
    "MOOD": frozenset({"social"}),
    "RECRUITMENT": frozenset({"social"}),
    "TRADE": frozenset({"social"}),
    "GENERAL": frozenset({"cook", "grow", "construct", "med"}),
}
_BANNED: dict[str, tuple[str, ...]] = {
    "FOOD": ("royalty", "anomaly", "bedroom", "throne", "psychic", "ritual", "ideology", "gene"),
    "MEDICAL": ("royalty", "anomaly", "throne", "bedroom impressiveness"),
    "DEFENSE": ("royalty", "anomaly", "bedroom", "research history"),
    "RESEARCH": ("royalty", "anomaly", "bedroom"),
    "RECRUITMENT": ("anomaly", "bedroom"),
}
_REVIEW_DOMAINS = frozenset(
    {"RESEARCH", "RECRUITMENT", "TRADE", "ROYALTY", "IDEOLOGY", "BIOTECH", "ANOMALY", "GENERAL"}
)
_DEFAULT_GOAL: dict[str, str] = {
    "FOOD": "Stabilize the food buffer",
    "MEDICAL": "Stabilize injuries before expansion",
    "DEFENSE": "Hold the home area",
    "SHELTER": "Restore safe shelter and temperature",
    "POWER": "Restore a non-negative power margin",
    "LABOUR": "Cover the scarce work the domain needs",
    "RESEARCH": "Advance the current survival research",
    "PRODUCTION": "Unblock the scarce production input",
    "MOOD": "Reduce the active mood risk",
    "RECRUITMENT": "Judge recruitment against the population limit",
    "TRADE": "Trade only for the missing operational input",
    "ROYALTY": "Apply the permitted royalty action",
    "IDEOLOGY": "Apply the permitted ideology action",
    "BIOTECH": "Apply the permitted biotech action",
    "ANOMALY": "Apply the permitted anomaly action",
    "GENERAL": "Choose the best permitted operational response",
}


class OperationalDomain(StrEnum):
    FOOD = "FOOD"
    MEDICAL = "MEDICAL"
    DEFENSE = "DEFENSE"
    SHELTER = "SHELTER"
    POWER = "POWER"
    LABOUR = "LABOUR"
    RESEARCH = "RESEARCH"
    PRODUCTION = "PRODUCTION"
    MOOD = "MOOD"
    RECRUITMENT = "RECRUITMENT"
    TRADE = "TRADE"
    ROYALTY = "ROYALTY"
    IDEOLOGY = "IDEOLOGY"
    BIOTECH = "BIOTECH"
    ANOMALY = "ANOMALY"
    GENERAL = "GENERAL"


class NeedleOperationalContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: OperationalDomain
    strategic_goal: str
    hard_constraints: list[str]
    state: dict[str, str]
    concerns: list[str]
    recent_relevant_changes: list[str]
    blocked_reason: str | None = None


class PawnCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    pawn_id: int | None = None
    skills: dict[str, int] = Field(default_factory=dict)
    health: str = "healthy"
    available: bool = True
    incapable: list[str] = Field(default_factory=list)

    @field_validator("pawn_id")
    @classmethod
    def _pawn_id(cls, value: int | None) -> int | None:
        if isinstance(value, bool):
            raise ValueError("pawn_id must be an integer")
        return value


class NeedleContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation: PlannerObservation
    hard_constraints: list[str] = Field(default_factory=list)
    strategic_goal: str = ""
    dependency_objective: str = ""
    pawns: list[PawnCapability] = Field(default_factory=list)
    soft_preferences: list[str] = Field(default_factory=list)
    blocked_reason: str | None = None
    recent_changes: list[str] = Field(default_factory=list)
    dlc_permissions: dict[str, bool] = Field(default_factory=dict)
    domain_override: OperationalDomain | None = None
    review_required: bool = False
    canonical_alerts: list[CanonicalAlert] = Field(default_factory=list)
    candidate_tools: list[str] = Field(default_factory=list)
    knowledge_lines: list[str] = Field(default_factory=list)
    rag_lines: list[str] = Field(default_factory=list)
    max_chars: int = MAX_NEEDLE_CONTEXT_CHARS
    target_chars: int = TARGET_NEEDLE_CONTEXT_CHARS


class BuiltNeedleContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    context_chars: int
    context_bytes: int
    domain: OperationalDomain
    oversize: bool
    call_needle: bool
    dropped_sections: list[str]
    section_chars: dict[str, int]
    operational: NeedleOperationalContext
    max_chars: int = MAX_NEEDLE_CONTEXT_CHARS

    @model_validator(mode="after")
    def _budget(self) -> BuiltNeedleContext:
        if self.context_chars != len(self.text):
            raise ValueError("context_chars must equal len(text)")
        if self.context_bytes != len(self.text.encode("utf-8")):
            raise ValueError("context_bytes must equal the utf-8 length")
        if self.oversize and self.call_needle:
            raise ValueError("an oversize context must not call Needle")
        if not self.oversize and self.context_chars > self.max_chars:
            raise ValueError("context exceeds the budget")
        return self


class NeedleSourceStamp(BaseModel):
    """Facts captured when inference starts. Tick advance alone is not a mismatch."""

    model_config = ConfigDict(extra="forbid")

    source_tick: int
    state_version: int
    timeline_id: str
    epoch_id: str
    policy_version: str
    critical_regime: str


class NeedleCallDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    context_chars: int
    context_bytes: int
    tool_count_registered: int
    needle_wall_ms: float
    prefill_tps: float | None = None
    decode_tps: float | None = None
    selected_tool: str | None = None
    confidence: float | None = None
    retrieved_tools: list[str] = Field(default_factory=list)


class _Section:
    def __init__(self, name: str, priority: int, lines: list[str], *, mandatory: bool) -> None:
        self.name = name
        self.priority = priority
        self.lines = lines
        self.mandatory = mandatory

    def text(self) -> str:
        return "\n".join(self.lines)


def score_primary_domain(observation: PlannerObservation) -> OperationalDomain:
    """Deterministic concern order. Needle is not asked what is wrong."""
    if _hostile(observation):
        return OperationalDomain.DEFENSE
    if _int_field(observation.health, "bleeding") or _int_field(observation.health, "downed"):
        return OperationalDomain.MEDICAL
    if _thermal(observation) or observation.construction_backlog >= 3 or _mentions(observation, "fire"):
        return OperationalDomain.SHELTER
    if observation.food_days < 1.5 or _mentions(observation, "starv"):
        return OperationalDomain.FOOD
    margin = _power_margin(observation)
    if margin is not None and margin < 0:
        return OperationalDomain.POWER
    wood = _wood_count(observation)
    if wood is not None and wood < 5:
        return OperationalDomain.PRODUCTION
    if observation.mood_risks:
        return OperationalDomain.MOOD
    if _research_current(observation) and observation.food_days >= 1.5:
        return OperationalDomain.RESEARCH
    brief = observation.commander_brief.lower()
    if "recruit" in brief:
        return OperationalDomain.RECRUITMENT
    if "trade" in brief or "caravan" in brief:
        return OperationalDomain.TRADE
    if "royalty" in brief or "title" in brief:
        return OperationalDomain.ROYALTY
    if "ideology" in brief or "ritual" in brief:
        return OperationalDomain.IDEOLOGY
    if "biotech" in brief or "gene" in brief or "mechanitor" in brief:
        return OperationalDomain.BIOTECH
    if "anomaly" in brief:
        return OperationalDomain.ANOMALY
    if observation.population >= 2 and observation.combat_capable <= 1:
        return OperationalDomain.DEFENSE
    if "labour" in brief or "labor" in brief:
        return OperationalDomain.LABOUR
    return OperationalDomain.GENERAL


def oversize_fallback(domain: OperationalDomain) -> str:
    if domain.value in _REVIEW_DOMAINS:
        return "request_strategic_review"
    return "deterministic_safe"


class NeedleContextBuilder:
    def build(self, request: NeedleContextRequest) -> BuiltNeedleContext:
        domain = request.domain_override or score_primary_domain(request.observation)
        goal, dependency = _goals(request, domain)
        constraints = _hard_lines(request, domain)
        pawns = list(request.pawns) or _pawns_from_observation(request.observation)
        recent = _recent(request, domain)
        concerns = _concerns(request, domain)
        state = _state_tokens(request.observation, domain)
        blocked = request.blocked_reason or _blocked_from_observation(request.observation, domain)
        soft = _soft(request, domain)
        slots_offered = ADVANCE_COMMITMENT_TOOL in request.candidate_tools
        target_rows = target_lines(request.observation.commitment_targets)
        if slots_offered:
            target_rows = slot_target_lines(target_rows)
        targets = _Section("targets", 2, target_rows, mandatory=True)
        tools = _Section(
            "tools",
            5,
            _candidate_tool_lines(request.candidate_tools),
            mandatory=bool(request.candidate_tools),
        )
        sections = [
            _Section("domain", 0, [f"DOMAIN {domain.value}"], mandatory=True),
            _Section("safety", 1, _safety_lines(request.observation), mandatory=True),
            _Section("hard", 2, [f"HARD {line}" for line in constraints], mandatory=True),
            _Section("signals", 2, signal_lines(request.observation.monitoring_signals), mandatory=True),
            targets,
            _Section("goal", 3, _goal_lines(goal, dependency), mandatory=True),
            _Section("concern", 4, [f"CONCERN {item}" for item in concerns[:1]], mandatory=True),
            tools,
            _Section(
                "commitments", 6, commitment_lines(request.observation.active_commitments), mandatory=False
            ),
            _Section("metrics", 6, _metrics_lines(state), mandatory=False),
            _Section("digest", 6, _bounded_lines(request.observation.digest_lines, 2, 160), mandatory=False),
            _Section("blocked", 7, [f"BLOCKED {blocked}"] if blocked else [], mandatory=False),
            _Section("scene", 7, _bounded_lines(request.observation.scene_lines, 3, 120), mandatory=False),
            _Section("pawns", 8, _people_lines(pawns, domain), mandatory=False),
            _Section("recent", 9, [f"RECENT {item}" for item in recent[:3]], mandatory=False),
            _Section("soft", 10, [f"SOFT {item}" for item in soft[:2]], mandatory=False),
            _Section("secondary", 11, _secondary_lines(request, domain), mandatory=False),
            # KB then RAG: highest optional priority → filled last → first dropped under TARGET.
            _Section("kb", 12, _knowledge_section_lines(request.knowledge_lines), mandatory=False),
            _Section("rag", 13, _rag_section_lines(request.rag_lines), mandatory=False),
        ]
        text, _kept, dropped, oversize = _assemble(sections, request.max_chars, request.target_chars)
        if oversize and targets.lines:
            # Targets never make an otherwise callable context oversize.
            targets.mandatory = False
            text, _kept, dropped, oversize = _assemble(sections, request.max_chars, request.target_chars)
        if slots_offered and (not targets.lines or "targets" in dropped):
            # ADR-V2_1-NEEDLE-SCHEMA-01 §4.2: no visible slot → advance_commitment is not presented,
            # and the freed space must not bring the slot lines back.
            had_targets = bool(targets.lines)
            targets.lines = []
            tools.lines = _candidate_tool_lines(
                [name for name in request.candidate_tools if name != ADVANCE_COMMITMENT_TOOL]
            )
            text, _kept, dropped, oversize = _assemble(sections, request.max_chars, request.target_chars)
            if had_targets and "targets" not in dropped:
                dropped = [*dropped, "targets"]
        encoded = text.encode("utf-8")
        operational = NeedleOperationalContext(
            domain=domain,
            strategic_goal=goal,
            hard_constraints=constraints,
            state=state,
            concerns=concerns[:5],
            recent_relevant_changes=recent[:3],
            blocked_reason=blocked,
        )
        return BuiltNeedleContext(
            text=text,
            context_chars=len(text),
            context_bytes=len(encoded),
            domain=domain,
            oversize=oversize,
            call_needle=not oversize and len(text) <= request.max_chars,
            dropped_sections=dropped,
            section_chars={section.name: len(section.text()) for section in sections if section.lines},
            operational=operational,
            max_chars=request.max_chars,
        )


def request_from_observation(
    observation: PlannerObservation,
    *,
    max_chars: int = MAX_NEEDLE_CONTEXT_CHARS,
    target_chars: int = TARGET_NEEDLE_CONTEXT_CHARS,
    canonical_alerts: list[CanonicalAlert] | None = None,
    candidate_tools: list[str] | None = None,
    knowledge_lines: list[str] | None = None,
    rag_lines: list[str] | None = None,
) -> NeedleContextRequest:
    return NeedleContextRequest(
        observation=observation,
        hard_constraints=list(observation.hard_constraints),
        canonical_alerts=list(canonical_alerts or []),
        candidate_tools=list(candidate_tools or []),
        knowledge_lines=list(knowledge_lines or []),
        rag_lines=list(rag_lines or []),
        max_chars=max_chars,
        target_chars=target_chars,
    )


MAX_SIGNAL_LINE_CHARS = 160
MAX_COMMITMENT_LINES = 4
MAX_COMMITMENT_LINE_CHARS = 72
MAX_TARGET_LINES = 3
MAX_TARGET_LINE_CHARS = 96


def signal_lines(signals: list[str]) -> list[str]:
    """One bounded SIGNAL line; the budget keeps the mandatory block from going oversize."""
    cleaned = [item.strip() for item in signals if item and item.strip()]
    if not cleaned:
        return []
    line = "SIGNAL " + "; ".join(cleaned)
    if len(line) > MAX_SIGNAL_LINE_CHARS:
        line = line[: MAX_SIGNAL_LINE_CHARS - 3].rstrip() + "..."
    return [line]


def target_lines(targets: list[str]) -> list[str]:
    cleaned = [item.strip() for item in targets if item and item.strip()]
    return [item[:MAX_TARGET_LINE_CHARS] for item in cleaned[:MAX_TARGET_LINES]]


_TARGET_REF = re.compile(r"^TARGET c\d+ ")


def slot_target_lines(lines: list[str]) -> list[str]:
    """Slot token in place of the THAW-03 ``TARGET cN`` ref, in binding order; same budget."""
    return [
        f"{token} {_TARGET_REF.sub('', line)}"[:MAX_TARGET_LINE_CHARS]
        for token, line in zip(COMMITMENT_SLOT_TOKENS, lines, strict=False)
    ]


def commitment_lines(commitments: list[str]) -> list[str]:
    cleaned = [item.strip() for item in commitments if item and item.strip()]
    return [f"COMMIT {item}"[:MAX_COMMITMENT_LINE_CHARS] for item in cleaned[:MAX_COMMITMENT_LINES]]


def _knowledge_section_lines(lines: list[str]) -> list[str]:
    cleaned = [item.strip() for item in lines if item and item.strip()]
    if not cleaned:
        return []
    return ["KB:"] + cleaned


def _rag_section_lines(lines: list[str]) -> list[str]:
    cleaned = [item.strip() for item in lines if item and item.strip()]
    if not cleaned:
        return []
    return ["RAG:"] + cleaned


def _candidate_tool_lines(names: list[str]) -> list[str]:
    cleaned = [name.strip() for name in names if name.strip()]
    if not cleaned:
        return []
    # Compact pipe list — never dump the full registry into the prompt.
    return [f"TOOLS {'|'.join(cleaned[:10])}"]


def critical_regime(state: ColonyState) -> str:
    derived = state.derived
    flags: list[str] = []
    if derived.hostile_presence or derived.under_attack:
        flags.append("hostile")
    if derived.fire_emergency:
        flags.append("fire")
    if derived.bleeding_count:
        flags.append("bleed")
    if derived.starving_colonists:
        flags.append("starve")
    if derived.temperature_emergency:
        flags.append("temp")
    if derived.food_band.value == "CRITICAL":
        flags.append("food")
    return "|".join(flags) or "calm"


def applicability_version(state: ColonyState) -> int:
    derived = state.derived
    token = f"{derived.living_colonists}|{derived.food_band.value}|{critical_regime(state)}"
    return zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF


def policy_version_token(constraints: list[str], objective_ids: list[str]) -> str:
    blob = "|".join(constraints) + "#" + "|".join(objective_ids)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def capture_needle_stamp(
    state: ColonyState,
    *,
    timeline_id: str,
    epoch_id: str,
    policy_version: str,
) -> NeedleSourceStamp:
    return NeedleSourceStamp(
        source_tick=int(state.game_tick),
        state_version=applicability_version(state),
        timeline_id=timeline_id,
        epoch_id=epoch_id,
        policy_version=policy_version,
        critical_regime=critical_regime(state),
    )


def stale_needle_reason(start: NeedleSourceStamp, current: NeedleSourceStamp) -> str | None:
    if start.timeline_id != current.timeline_id:
        return "STALE_NEEDLE_RESULT"
    if start.epoch_id != current.epoch_id:
        return "STALE_NEEDLE_RESULT"
    if start.policy_version != current.policy_version:
        return "STALE_NEEDLE_RESULT"
    if start.critical_regime != current.critical_regime:
        return "STALE_NEEDLE_RESULT"
    if start.state_version != current.state_version:
        return "STALE_NEEDLE_RESULT"
    return None


def executable_proposals(proposals: list[Any], reason: str | None) -> list[Any]:
    if reason == "STALE_NEEDLE_RESULT":
        return []
    return list(proposals)


def diagnostics_from_call(
    *,
    built: BuiltNeedleContext,
    tool_count: int,
    wall_ms: float,
    raw: dict[str, object] | None,
) -> NeedleCallDiagnostics:
    payload = raw or {}
    selected = _selected_tool(payload)
    confidence = payload.get("confidence")
    return NeedleCallDiagnostics(
        domain=built.domain.value,
        context_chars=built.context_chars,
        context_bytes=built.context_bytes,
        tool_count_registered=tool_count,
        needle_wall_ms=round(wall_ms, 3),
        prefill_tps=_optional_float(payload.get("prefill_tps")),
        decode_tps=_optional_float(payload.get("decode_tps")),
        selected_tool=selected,
        confidence=(
            float(confidence)
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
            else None
        ),
        retrieved_tools=_retrieved(payload),
    )


def _bounded_lines(rows: list[str], max_lines: int, max_chars: int) -> list[str]:
    return [str(row)[:max_chars] for row in rows[:max_lines] if str(row).strip()]


def _assemble(
    sections: list[_Section],
    max_chars: int,
    target_chars: int,
) -> tuple[str, list[str], list[str], bool]:
    mandatory = [section for section in sections if section.mandatory and section.lines]
    optional = [section for section in sections if not section.mandatory and section.lines]
    optional.sort(key=lambda section: section.priority)
    lines: list[str] = []
    kept: list[str] = []
    for section in sorted(mandatory, key=lambda section: section.priority):
        lines.extend(section.lines)
        kept.append(section.name)
    body = "\n".join(lines)
    if len(body) > max_chars:
        return body, kept, [section.name for section in optional], True
    limit = target_chars if len(body) <= target_chars else max_chars
    dropped: list[str] = []
    for section in optional:
        trial = lines + section.lines
        if len("\n".join(trial)) <= limit:
            lines = trial
            kept.append(section.name)
        else:
            dropped.append(section.name)
    return "\n".join(lines), kept, dropped, False


def _hard_lines(request: NeedleContextRequest, domain: OperationalDomain) -> list[str]:
    lines = [item.strip() for item in request.hard_constraints if item.strip()]
    if not lines:
        lines = [item.strip() for item in request.observation.hard_constraints if item.strip()]
    for pawn in request.pawns or _pawns_from_observation(request.observation):
        if not _pawn_relevant(pawn, domain) and not pawn.incapable:
            continue
        for item in pawn.incapable:
            lines.append(f"incapable {pawn.name}: {item}")
    if domain.value in {"ROYALTY", "IDEOLOGY", "BIOTECH", "ANOMALY"}:
        for name, allowed in sorted(request.dlc_permissions.items()):
            if name.lower() == domain.value.lower():
                lines.append(f"DLC {name}={'allowed' if allowed else 'denied'}")
    if request.review_required or _review_required(request.observation):
        lines.append("REVIEW required")
    deduped: list[str] = []
    for line in lines:
        if line not in deduped:
            deduped.append(line)
    return deduped


def _goals(request: NeedleContextRequest, domain: OperationalDomain) -> tuple[str, str]:
    if request.strategic_goal.strip():
        goal = _clip_words(request.strategic_goal.strip(), 240)
        dependency = _clip_words(request.dependency_objective.strip(), 160) if request.dependency_objective else ""
        return goal, dependency if _text_ok(dependency, domain) else ""
    goal, dependency = _objectives_from_brief(request.observation.commander_brief, domain)
    if not goal:
        goal = _DEFAULT_GOAL[domain.value]
    return goal, dependency


def _objectives_from_brief(brief: str, domain: OperationalDomain) -> tuple[str, str]:
    text = _strip_schema_blobs(brief)
    if "Objectives:" in text:
        text = text.split("Objectives:", 1)[1]
    parts = [part.strip(" .") for part in text.split(";") if part.strip()]
    cleaned: list[str] = []
    for part in parts:
        if part.lower().startswith("commander policy"):
            continue
        if not _text_ok(part, domain):
            continue
        cleaned.append(_clip_words(part, 240))
    if not cleaned:
        return "", ""
    matched = [part for part in cleaned if _matches_domain(part, domain)] or cleaned[:1]
    goal = matched[0]
    rest = [part for part in cleaned if part != goal]
    return goal, rest[0] if rest else ""


def _concerns(request: NeedleContextRequest, domain: OperationalDomain) -> list[str]:
    found: list[str] = []
    observation = request.observation
    if domain == OperationalDomain.FOOD:
        found.append(f"food buffer {observation.food_days:.1f}d")
    elif domain == OperationalDomain.MEDICAL:
        found.append(
            f"bleed={_int_field(observation.health, 'bleeding')} downed={_int_field(observation.health, 'downed')}"
        )
    elif domain == OperationalDomain.DEFENSE:
        found.append(f"hostiles={_hostile_count(observation)} combat_capable={observation.combat_capable}")
    elif domain == OperationalDomain.POWER:
        found.append(f"power_margin={_power_margin(observation)}")
    elif domain == OperationalDomain.RESEARCH:
        found.append(f"project={_research_current(observation) or 'none'}")
    elif domain == OperationalDomain.PRODUCTION:
        found.append(f"wood={_wood_count(observation)}")
    # Canonical alerts only — never re-parse raw RimWorld alert prose here.
    if request.canonical_alerts:
        for line in needle_alert_lines(
            request.canonical_alerts,
            domain=domain.value,
            now_tick=observation.observation_game_tick,
            max_lines=5,
        ):
            if len(found) >= 5:
                break
            found.append(line)
    else:
        for alert in _alert_labels(observation):
            if len(found) >= 5:
                break
            if _text_ok(alert, domain):
                found.append(alert)
    for task in observation.unresolved_tasks:
        if len(found) >= 5:
            break
        if _text_ok(task, domain):
            found.append(task)
    return found[:5]


def _recent(request: NeedleContextRequest, domain: OperationalDomain) -> list[str]:
    source = list(request.recent_changes) or list(request.observation.recent_strategic_decisions)
    kept = [item.strip() for item in source if item.strip() and _text_ok(item, domain)]
    return kept[:3]


def _soft(request: NeedleContextRequest, domain: OperationalDomain) -> list[str]:
    return [item.strip() for item in request.soft_preferences if item.strip() and _text_ok(item, domain)][:2]


def _safety_lines(observation: PlannerObservation) -> list[str]:
    tokens: list[str] = []
    if _hostile(observation):
        tokens.append(f"hostiles={_hostile_count(observation)}")
    bleed = _int_field(observation.health, "bleeding")
    downed = _int_field(observation.health, "downed")
    if bleed:
        tokens.append(f"bleed={bleed}")
    if downed:
        tokens.append(f"downed={downed}")
    if observation.food_days < 0.5:
        tokens.append(f"food_days={observation.food_days:.2f}")
    if _thermal(observation) and observation.temperature is not None:
        tokens.append(f"temp={_num(observation.temperature)}")
    if _mentions(observation, "fire"):
        tokens.append("fire=1")
    if not tokens:
        return []
    return [f"SAFE {' '.join(tokens)}"]


def _metrics_lines(state: dict[str, str]) -> list[str]:
    keys = (
        "day",
        "food_days",
        "pop",
        "temp",
        "bleed",
        "downed",
        "power",
        "backlog",
        "combat",
        "meals",
        "medicine",
        "wood",
        "project",
        "hostiles",
    )
    parts = [f"{key}={state[key]}" for key in keys if key in state]
    if not parts:
        return []
    return ["STATE " + " ".join(parts)]


def _goal_lines(goal: str, dependency: str) -> list[str]:
    lines = [f"GOAL {goal}"] if goal else []
    if dependency:
        lines.append(f"DEPENDENCY {dependency}")
    return lines


def _people_lines(pawns: list[PawnCapability], domain: OperationalDomain) -> list[str]:
    rendered: list[str] = []
    for pawn in pawns:
        line = _format_pawn(pawn, domain)
        if line:
            rendered.append(line)
        if len(rendered) >= 4:
            break
    if not rendered:
        return []
    return ["PEOPLE " + "; ".join(rendered)]


def _secondary_lines(request: NeedleContextRequest, domain: OperationalDomain) -> list[str]:
    if domain.value not in {"ROYALTY", "IDEOLOGY", "BIOTECH", "ANOMALY"}:
        return []
    bits = [f"{name}={'allowed' if allowed else 'denied'}" for name, allowed in sorted(request.dlc_permissions.items())]
    if not bits:
        return []
    return ["DLC " + " ".join(bits)]


def _format_pawn(pawn: PawnCapability, domain: OperationalDomain) -> str | None:
    wanted = _DOMAIN_SKILLS.get(domain.value, frozenset())
    skills = [(name, level) for name, level in pawn.skills.items() if not wanted or name in wanted]
    if not skills and not pawn.incapable and pawn.health in {"healthy", "well", ""}:
        return None
    skills.sort(key=lambda item: _SKILL_ORDER.index(item[0]) if item[0] in _SKILL_ORDER else 99)
    health = "healthy" if pawn.health in {"healthy", "well", ""} else pawn.health
    availability = "available" if pawn.available and health == "healthy" else "unavailable"
    if pawn.health in {"bleeding", "downed", "resting"}:
        availability = "unavailable"
    parts = [f"{pawn.name}:"]
    if skills:
        parts.append(" ".join(f"{name}{level}" for name, level in skills))
    if pawn.incapable:
        parts.append("incapable:" + ",".join(pawn.incapable))
    parts.append(health)
    parts.append(availability)
    return " ".join(parts)


def _pawn_relevant(pawn: PawnCapability, domain: OperationalDomain) -> bool:
    wanted = _DOMAIN_SKILLS.get(domain.value, frozenset())
    if pawn.incapable:
        return True
    if not wanted:
        return True
    return any(name in wanted for name in pawn.skills)


def _state_tokens(observation: PlannerObservation, domain: OperationalDomain) -> dict[str, str]:
    tokens: dict[str, str] = {
        "day": str(observation.day),
        "food_days": f"{observation.food_days:.2f}",
        "pop": str(observation.population),
        "bleed": str(_int_field(observation.health, "bleeding")),
        "downed": str(_int_field(observation.health, "downed")),
        "backlog": str(observation.construction_backlog),
        "combat": str(observation.combat_capable),
    }
    if observation.temperature is not None:
        tokens["temp"] = _num(observation.temperature)
    margin = _power_margin(observation)
    if margin is not None:
        tokens["power"] = _num(margin)
    if domain in {OperationalDomain.FOOD, OperationalDomain.GENERAL}:
        meals = _resource_sum(observation, ("meals", "meals_simple", "meals_fine", "pemmican"))
        if meals is not None:
            tokens["meals"] = str(meals)
    if domain == OperationalDomain.MEDICAL:
        medicine = _resource_sum(observation, ("medicine", "herbal"))
        if medicine is not None:
            tokens["medicine"] = str(medicine)
    if domain in {OperationalDomain.PRODUCTION, OperationalDomain.SHELTER, OperationalDomain.POWER}:
        wood = _wood_count(observation)
        if wood is not None:
            tokens["wood"] = str(wood)
    project = _research_current(observation)
    if domain == OperationalDomain.RESEARCH and project:
        tokens["project"] = project
    if domain == OperationalDomain.DEFENSE:
        tokens["hostiles"] = str(_hostile_count(observation))
    return tokens


def _pawns_from_observation(observation: PlannerObservation) -> list[PawnCapability]:
    pawns: list[PawnCapability] = []
    raw = observation.health.get("colonists")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                pawn = _pawn_from_mapping(item)
                if pawn is not None:
                    pawns.append(pawn)
    for card in observation.strategy_cards:
        if not isinstance(card, dict):
            continue
        pawn = _pawn_from_mapping(card)
        if pawn is not None and all(existing.name != pawn.name for existing in pawns):
            pawns.append(pawn)
    return pawns


def _pawn_from_mapping(item: dict[str, object]) -> PawnCapability | None:
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    skills: dict[str, int] = {}
    for key in ("skill", "skills", "best_skill"):
        _absorb_skills(skills, item.get(key))
    health = item.get("health")
    health_text = health.strip() if isinstance(health, str) else "healthy"
    incapable_raw = item.get("incapable") or item.get("incapabilities") or []
    incapable = [str(part) for part in incapable_raw] if isinstance(incapable_raw, list) else []
    raw_id = item.get("id")
    pawn_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
    available = health_text.lower() in {"healthy", "well", ""}
    return PawnCapability(
        name=name.strip(),
        pawn_id=pawn_id,
        skills=skills,
        health=health_text or "healthy",
        available=available,
        incapable=incapable,
    )


def _absorb_skills(skills: dict[str, int], value: object) -> None:
    if isinstance(value, dict):
        for key, level in value.items():
            short = _SKILL_ALIASES.get(str(key).lower())
            if short and isinstance(level, int) and not isinstance(level, bool):
                skills[short] = level
        return
    if isinstance(value, list):
        for part in value:
            _absorb_skills(skills, part)
        return
    if not isinstance(value, str):
        return
    for match in re.finditer(r"([A-Za-z]+)\s+(\d+)", value):
        short = _SKILL_ALIASES.get(match.group(1).lower())
        if short:
            skills[short] = int(match.group(2))


def _alert_labels(observation: PlannerObservation) -> list[str]:
    labels: list[str] = []
    for source in (observation.alerts, observation.active_alerts):
        for item in source:
            if isinstance(item, dict):
                label = str(item.get("label") or item.get("title") or "").strip()
                severity = str(item.get("severity") or item.get("priority") or "").lower()
            else:
                label = str(item).strip()
                severity = ""
            if not label:
                continue
            if severity in {"low", "info"}:
                continue
            if label not in labels:
                labels.append(label)
            if len(labels) >= 5:
                return labels
    return labels


def _hostile(observation: PlannerObservation) -> bool:
    defenses = observation.defenses if isinstance(observation.defenses, dict) else {}
    if defenses.get("hostiles") or defenses.get("under_attack"):
        return True
    return any("hostile" in str(item).lower() for item in observation.threats)


def _hostile_count(observation: PlannerObservation) -> int:
    defenses = observation.defenses if isinstance(observation.defenses, dict) else {}
    raw = defenses.get("enemy_count")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return 1 if _hostile(observation) else 0


def _thermal(observation: PlannerObservation) -> bool:
    if observation.temperature is None:
        return False
    return observation.temperature <= 0 or observation.temperature >= 45


def _mentions(observation: PlannerObservation, token: str) -> bool:
    blob = " ".join(
        [
            observation.commander_brief,
            " ".join(observation.threats),
            " ".join(observation.unresolved_tasks),
            " ".join(observation.mood_risks),
        ]
    ).lower()
    return token in blob


def _power_margin(observation: PlannerObservation) -> float | None:
    power = observation.power if isinstance(observation.power, dict) else {}
    return _as_float(power.get("margin"))


def _wood_count(observation: PlannerObservation) -> int | None:
    resources = observation.resources if isinstance(observation.resources, dict) else {}
    for key, value in resources.items():
        if "wood" in str(key).lower():
            number = _as_float(value)
            if number is not None:
                return int(number)
    return None


def _research_current(observation: PlannerObservation) -> str:
    research = observation.research if isinstance(observation.research, dict) else {}
    current = research.get("current")
    if isinstance(current, dict):
        name = current.get("name")
        return str(name) if name else ""
    if isinstance(current, str):
        return current
    return ""


def _resource_sum(observation: PlannerObservation, keys: tuple[str, ...]) -> int | None:
    resources = observation.resources if isinstance(observation.resources, dict) else {}
    total = 0
    found = False
    for key in keys:
        if key not in resources:
            continue
        number = _as_float(resources.get(key))
        if number is None:
            continue
        found = True
        total += int(number)
    return total if found else None


def _blocked_from_observation(observation: PlannerObservation, domain: OperationalDomain) -> str | None:
    for task in observation.unresolved_tasks:
        if "blocked" in task.lower() and _text_ok(task, domain):
            return task.strip()
    return None


def _review_required(observation: PlannerObservation) -> bool:
    blob = " ".join(observation.unresolved_tasks).lower()
    return "strategic review" in blob or "review required" in blob


def _text_ok(text: str, domain: OperationalDomain) -> bool:
    lowered = text.lower()
    if "{" in text or "schemas:" in lowered:
        return False
    for token in _BANNED.get(domain.value, ()):
        if token in lowered:
            return False
    return True


def _matches_domain(text: str, domain: OperationalDomain) -> bool:
    lowered = text.lower()
    tokens = {
        OperationalDomain.FOOD: ("food", "meal", "cook", "crop", "harvest"),
        OperationalDomain.MEDICAL: ("medic", "bleed", "wound", "injur"),
        OperationalDomain.DEFENSE: ("defen", "raid", "hostile", "combat"),
        OperationalDomain.SHELTER: ("shelter", "temp", "roof", "bed", "warm"),
        OperationalDomain.POWER: ("power",),
        OperationalDomain.RESEARCH: ("research",),
        OperationalDomain.RECRUITMENT: ("recruit",),
        OperationalDomain.PRODUCTION: ("wood", "produc", "steel"),
    }.get(domain, ())
    return any(token in lowered for token in tokens)


def _strip_schema_blobs(text: str) -> str:
    if "Schemas:" in text:
        text = text.split("Schemas:", 1)[0]
    text = re.sub(r"\{.*\}", " ", text, flags=re.DOTALL)
    return " ".join(text.split())


def _clip_words(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    clipped = collapsed[:limit].rsplit(" ", 1)[0]
    return clipped or collapsed[:limit]


def _int_field(payload: dict[str, object], key: str) -> int:
    value = payload.get(key)
    number = _as_float(value)
    if number is None:
        return 0
    return int(number)


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _num(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _selected_tool(payload: dict[str, object]) -> str | None:
    calls = payload.get("function_calls")
    if isinstance(calls, list):
        for call in calls:
            if isinstance(call, dict) and isinstance(call.get("name"), str) and call.get("name"):
                return str(call["name"])
    tools = payload.get("tools")
    if isinstance(tools, list):
        for tool in tools:
            if isinstance(tool, dict) and isinstance(tool.get("tool"), str) and tool.get("tool"):
                return str(tool["tool"])
    return None


def _retrieved(payload: dict[str, object]) -> list[str]:
    found: list[str] = []
    for key in ("retrieved_tools", "tool_candidates", "candidates"):
        raw = payload.get(key)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if isinstance(item, str) and item not in found:
                found.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"] not in found:
                found.append(str(item["name"]))
    return found


def observation_dict_from_compact(prompt: str) -> dict[str, object]:
    """Parse DOMAIN/STATE lines so the heuristic still sees operational scalars."""
    if "Observation: " in prompt:
        blob = prompt.split("Observation: ", 1)[1]
        try:
            payload = json.loads(blob)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            return payload
    flat: dict[str, str] = {}
    for line in prompt.splitlines():
        if line.startswith("STATE ") or line.startswith("SAFE "):
            for token in line.split(" ", 1)[1].split():
                if "=" not in token:
                    continue
                key, value = token.split("=", 1)
                flat[key] = value
    observation: dict[str, object] = {}
    if "day" in flat:
        observation["day"] = _as_float(flat["day"]) or 0
    if "food_days" in flat:
        observation["food_days"] = _as_float(flat["food_days"]) or 0
    if "pop" in flat:
        observation["population"] = _as_float(flat["pop"]) or 0
    if "temp" in flat:
        observation["temperature"] = _as_float(flat["temp"])
    health: dict[str, object] = {}
    if "bleed" in flat:
        health["bleeding"] = _as_float(flat["bleed"]) or 0
    if "downed" in flat:
        health["downed"] = _as_float(flat["downed"]) or 0
    if health:
        observation["health"] = health
    if "power" in flat:
        observation["power"] = {"margin": _as_float(flat["power"]) or 0}
    resources: dict[str, object] = {}
    if "wood" in flat:
        resources["wood"] = _as_float(flat["wood"]) or 0
    if resources:
        observation["resources"] = resources
    if "backlog" in flat:
        observation["construction_backlog"] = _as_float(flat["backlog"]) or 0
    if "combat" in flat:
        observation["combat_capable"] = _as_float(flat["combat"]) or 0
    return observation
