"""Shared intelligence field provenance, bands, and typed observed values.

Merged WAVE 1 shared surface for Agents B/C/D/E/G/I. Unknown stays UNKNOWN —
never invent healthy defaults. Extra fields forbidden on DTOs.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class FieldProvenance(StrEnum):
    """How a dossier field was obtained. Never invent OBSERVED values."""

    OBSERVED = "OBSERVED"
    DERIVED = "DERIVED"
    KB = "KB"
    UNKNOWN = "UNKNOWN"
    NEEDS_PROBE = "NEEDS_PROBE"
    NOT_EXPOSED = "NOT_EXPOSED"
    DEFERRED = "DEFERRED"
    PARTIAL = "PARTIAL"


# Agent E historical alias for the same provenance enum.
ProvenanceKind = FieldProvenance


class AvailabilityStatus(StrEnum):
    """Capability-matrix style availability for a subsystem slice."""

    AVAILABLE = "AVAILABLE"
    PARTIAL = "PARTIAL"
    NEEDS_PROBE = "NEEDS_PROBE"
    NOT_EXPOSED = "NOT_EXPOSED"
    DEFERRED = "DEFERRED"
    UNKNOWN = "UNKNOWN"


class PressureBand(StrEnum):
    """Qualitative pressure (quest/trade). Never a single accept score."""

    NONE = "NONE"
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    UNKNOWN = "UNKNOWN"


class ReserveBand(StrEnum):
    CRITICAL = "CRITICAL"
    SCARCE = "SCARCE"
    ADEQUATE = "ADEQUATE"
    ABUNDANT = "ABUNDANT"
    UNKNOWN = "UNKNOWN"


class SeverityBand(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class BottleneckKind(StrEnum):
    """G017–G018 bottleneck categories."""

    RESOURCE = "RESOURCE"
    LABOR = "LABOR"
    RESEARCH = "RESEARCH"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    POWER = "POWER"
    LOGISTICS = "LOGISTICS"
    POLICY = "POLICY"
    UNKNOWN = "UNKNOWN"
    OTHER = "OTHER"  # legacy alias for uncategorized


class WealthDefensePosture(StrEnum):
    WEALTH_AHEAD = "WEALTH_AHEAD"
    DEFENSE_THIN = "DEFENSE_THIN"
    BALANCED = "BALANCED"
    UNKNOWN = "UNKNOWN"


class ResourceAccessClass(StrEnum):
    TOTAL = "TOTAL"
    ACCESSIBLE = "ACCESSIBLE"
    FORBIDDEN = "FORBIDDEN"
    DANGEROUS = "DANGEROUS"
    DISTANT = "DISTANT"


class ResourceBand(StrEnum):
    ABUNDANT = "ABUNDANT"
    ADEQUATE = "ADEQUATE"
    SCARCE = "SCARCE"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class IntelligenceModel(BaseModel):
    """Base for intelligence DTOs: forbid unknown fields; IDs stay typed."""

    model_config = ConfigDict(extra="forbid")


# Alias used by map/resources/pawn-adjacent modules.
IntelModel = IntelligenceModel


class ProvenanceMap(IntelligenceModel):
    """Per-field provenance map. Missing keys mean UNKNOWN for that field."""

    fields: dict[str, FieldProvenance] = Field(default_factory=dict)

    def get(self, name: str) -> FieldProvenance:
        return self.fields.get(name, FieldProvenance.UNKNOWN)

    def set(self, name: str, value: FieldProvenance) -> None:
        self.fields[name] = value


class ProvenancedValue(IntelligenceModel, Generic[T]):
    """Typed observed/derived value with explicit provenance (Agent G)."""

    value: T | None = None
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    source_path: str | None = None


class ProvenancedFloat(ProvenancedValue[float]):
    value: float | None = None


class ProvenancedInt(ProvenancedValue[int]):
    value: int | None = None


class ProvenancedStr(ProvenancedValue[str]):
    value: str | None = None
