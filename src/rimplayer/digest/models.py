"""StrategicDigest contracts (ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01).

Read-only context: never an ActionIntent, never a RIMAPI call. Inputs may be unbounded; the digest is
bounded by fixed per-section caps plus a frozen serialized byte budget. Text fields are semantic only:
no raw ids, coordinates, routes or DefNames.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DIGEST_SCHEMA = "rimplayer.strategic_digest.v1"

# Frozen budget (ADR §5): compact sorted-key JSON of StrategicDigest.packet_dict(). On the 225-case live
# corpus the untrimmed maximum is 2524 bytes, so nothing is trimmed on recorded snapshots.
DIGEST_BYTE_BUDGET = 2560
# Recorded Council prompts measured 3.58-3.73 bytes per provider input token; rounded down so the
# estimate over-counts tokens.
DIGEST_BYTES_PER_TOKEN = 3.5
DIGEST_TOKEN_BUDGET = math.ceil(DIGEST_BYTE_BUDGET / DIGEST_BYTES_PER_TOKEN)

# One row per safety threat kind (fire, hostiles, food, medical, temperature, dialog, terminal).
MAX_THREATS = 7
MAX_ALERTS = 6
MIN_CRITICAL_ALERTS = 2
MAX_COMMITMENTS = 4
MAX_TRENDS = 5
MAX_REPEATS = 3
MAX_SOURCES = 3
MAX_TEXT = 56
MAX_SUMMARY = 72
MAX_NEEDLE_DIGEST_LINES = 2
MAX_NEEDLE_DIGEST_LINE_CHARS = 160

# Recent-execution and trend windows (game ticks; 60000 = 1 game day).
EXECUTION_WINDOW_TICKS = 60_000
TREND_WINDOW_TICKS = 60_000
TREND_MIN_SPAN_TICKS = 2_500

OUTCOME_KEYS: tuple[str, ...] = (
    "VERIFIED_EFFECT",
    "SUBMITTED_UNVERIFIED",
    "UNCHANGED",
    "NO_EFFECT",
    "REJECTED",
    "FAILED",
    "OTHER",
)


class DigestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Level(StrEnum):
    OK = "OK"
    WATCH = "WATCH"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class DigestDomain(StrEnum):
    """Phase 5B domain set (spec §18), fixed order."""

    SURVIVAL = "survival"
    SECURITY = "security"
    MEDICAL = "medical"
    ECONOMY = "economy"
    INFRASTRUCTURE = "infrastructure"
    RESEARCH = "research"
    POPULATION = "population"
    WORLD = "world"


DOMAIN_ORDER: tuple[DigestDomain, ...] = tuple(DigestDomain)


# --------------------------------------------------------------------------- inputs (unbounded)


class DigestScalars(DigestModel):
    """Current colony scalars. None = not observed (never guessed)."""

    population: int | None = None
    food_days: float | None = None
    medicine: float | None = None
    meals: int | None = None
    raw_food: int | None = None
    power_margin: float | None = None
    # power_margin read 0.0 in every outcome_fixes sample; only trusted when a producer is observed.
    power_reliable: bool = False
    critical_unpowered: int | None = None
    hostile_count: int | None = None
    under_attack: bool | None = None
    downed: int | None = None
    bleeding: int | None = None
    starving: int | None = None
    fire_emergency: bool | None = None
    temperature_emergency: bool | None = None
    outdoor_temp: float | None = None
    research_project: str | None = None
    wealth: float | None = None
    beds: int | None = None
    combat_capable: int | None = None


class AlertFact(DigestModel):
    kind: str
    severity: int = 0  # AlertSeverity value (10..60)
    label: str = ""


class MonitoringFact(DigestModel):
    obligation_id: str
    domain: str = ""
    status: str = "FRESH"  # FRESH | STALE | UNAVAILABLE
    severity: str | None = None  # council Severity value
    signal: str | None = None


class CommitmentFact(DigestModel):
    objective_id: str
    domain: str = ""
    status: str
    due_tick: int | None = None
    closed_tick: int | None = None


class MetricSample(DigestModel):
    tick: int
    food_days: float | None = None
    population: int | None = None
    medicine: float | None = None
    meals: int | None = None
    hostile_count: int | None = None
    downed: int | None = None
    wealth: float | None = None


class ActionFact(DigestModel):
    tick: int
    source: str = ""
    kind: str = ""
    result: str = ""
    outcome_class: str | None = None


class DialogFact(DigestModel):
    tick: int
    kind: str = ""
    status: str = ""


class DigestInputs(DigestModel):
    tick: int = Field(ge=0)
    day: float = 0.0
    scalars: DigestScalars = Field(default_factory=DigestScalars)
    alerts: list[AlertFact] = Field(default_factory=list)
    monitoring: list[MonitoringFact] = Field(default_factory=list)
    commitments: list[CommitmentFact] = Field(default_factory=list)
    history: list[MetricSample] = Field(default_factory=list)
    actions: list[ActionFact] = Field(default_factory=list)
    dialogs: list[DialogFact] = Field(default_factory=list)
    blocking_windows: int = 0
    engineering_terminal: str | None = None
    missing_sources: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- output (bounded)


class SafetyFlags(DigestModel):
    """Always present, never trimmed. ``unknown`` lists flags whose source was not observed."""

    fire: bool = False
    hostiles: int = 0
    under_attack: bool = False
    starvation: bool = False
    food_critical: bool = False
    medical_emergency: bool = False
    downed: int = 0
    bleeding: int = 0
    temperature_emergency: bool = False
    blocking_dialog: bool = False
    engineering_terminal: str | None = None
    unknown: list[str] = Field(default_factory=list)


class DomainSummary(DigestModel):
    domain: DigestDomain
    level: Level
    summary: str = Field(max_length=MAX_SUMMARY)


class ThreatLine(DigestModel):
    kind: str
    level: Level
    summary: str = Field(max_length=MAX_SUMMARY)


class AlertLine(DigestModel):
    source: Literal["monitoring", "game"]
    key: str
    severity: str
    text: str = Field(max_length=MAX_TEXT)


class CommitmentLine(DigestModel):
    objective_id: str
    domain: str
    status: str
    due_in_h: float | None = None


class CommitmentCounts(DigestModel):
    open: int = 0
    blocked: int = 0
    done: int = 0
    expired: int = 0
    superseded: int = 0
    other: int = 0


class TrendLine(DigestModel):
    metric: str
    window_h: float
    start: float
    end: float
    delta: float
    direction: Literal["UP", "DOWN", "FLAT"]


class ExecutionSummary(DigestModel):
    window_h: float
    total: int = 0
    by_outcome: dict[str, int] = Field(default_factory=dict)
    by_source: dict[str, int] = Field(default_factory=dict)
    repeats: list[str] = Field(default_factory=list)
    last_verified: str | None = None


class StrategicDigest(DigestModel):
    schema_id: str = DIGEST_SCHEMA
    tick: int
    day: float
    safety: SafetyFlags
    domains: list[DomainSummary]
    threats: list[ThreatLine] = Field(default_factory=list, max_length=MAX_THREATS)
    alerts: list[AlertLine] = Field(default_factory=list, max_length=MAX_ALERTS)
    commitments: list[CommitmentLine] = Field(default_factory=list, max_length=MAX_COMMITMENTS)
    commitment_counts: CommitmentCounts = Field(default_factory=CommitmentCounts)
    trends: list[TrendLine] = Field(default_factory=list, max_length=MAX_TRENDS)
    execution: ExecutionSummary
    truncated: list[str] = Field(default_factory=list)

    def packet_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def packet_json(self) -> str:
        return json.dumps(self.packet_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def packet_bytes(self) -> int:
        return len(self.packet_json().encode("utf-8"))

    def token_estimate(self) -> int:
        return estimate_tokens(self.packet_json())

    def digest_hash(self) -> str:
        return hashlib.sha256(self.packet_json().encode("utf-8")).hexdigest()

    def domain(self, name: DigestDomain) -> DomainSummary:
        for row in self.domains:
            if row.domain == name:
                return row
        raise KeyError(name)

    def needle_lines(self) -> list[str]:
        """At most two bounded semantic lines for the Needle context (optional section)."""
        return needle_digest_lines(self)


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8")) / DIGEST_BYTES_PER_TOKEN)


_ID_RUN = re.compile(r"\d{3,}")
_COORD = re.compile(r"\(\s*-?\d+\s*,\s*-?\d+(\s*,\s*-?\d+)?\s*\)")
_ROUTE = re.compile(r"/api/\S*", re.IGNORECASE)


def semantic_text(value: object, limit: int = MAX_TEXT) -> str:
    """Collapse whitespace and strip ids (3+ digit runs), coordinate tuples and routes; clip to ``limit``."""
    text = " ".join(str(value or "").split())
    text = _ROUTE.sub("", text)
    text = _COORD.sub("", text)
    text = _ID_RUN.sub("#", text)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "~"
    return text


def needle_digest_lines(digest: StrategicDigest) -> list[str]:
    risky = [
        f"{row.domain.value}={row.level.value}" for row in digest.domains if row.level in (Level.CRITICAL, Level.WATCH)
    ]
    first = "DIGEST risk " + (" ".join(risky) if risky else "none")
    if digest.threats:
        first += "; threats " + ", ".join(t.summary for t in digest.threats[:2])
    parts: list[str] = []
    for trend in digest.trends[:2]:
        if trend.direction != "FLAT":
            parts.append(f"{trend.metric} {trend.delta:+g}/{trend.window_h:g}h")
    counts = digest.commitment_counts
    parts.append(f"commit open={counts.open} blocked={counts.blocked} done={counts.done}")
    exec_ = digest.execution
    if exec_.total:
        verified = exec_.by_outcome.get("VERIFIED_EFFECT", 0)
        idle = exec_.by_outcome.get("UNCHANGED", 0) + exec_.by_outcome.get("NO_EFFECT", 0)
        parts.append(f"exec {exec_.total} verified={verified} no_change={idle}")
    second = "DIGEST " + "; ".join(parts)
    lines = [first, second][:MAX_NEEDLE_DIGEST_LINES]
    cap = MAX_NEEDLE_DIGEST_LINE_CHARS
    return [line if len(line) <= cap else line[: cap - 3] + "..." for line in lines]
