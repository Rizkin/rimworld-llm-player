"""Bounded StrategicDigest (V2.1 Phase 4). Public interface: DigestInputs -> build_strategic_digest -> StrategicDigest.

Live adapters live in ``rimplayer.digest.live`` (import explicitly; kept out of this package init to avoid
import cycles with council/monitoring).
"""

from rimplayer.digest.builder import build_strategic_digest
from rimplayer.digest.models import (
    DIGEST_BYTE_BUDGET,
    DIGEST_SCHEMA,
    DIGEST_TOKEN_BUDGET,
    ActionFact,
    AlertFact,
    CommitmentFact,
    DialogFact,
    DigestDomain,
    DigestInputs,
    DigestScalars,
    Level,
    MetricSample,
    MonitoringFact,
    SafetyFlags,
    StrategicDigest,
)

__all__ = [
    "DIGEST_BYTE_BUDGET",
    "DIGEST_SCHEMA",
    "DIGEST_TOKEN_BUDGET",
    "ActionFact",
    "AlertFact",
    "CommitmentFact",
    "DialogFact",
    "DigestDomain",
    "DigestInputs",
    "DigestScalars",
    "Level",
    "MetricSample",
    "MonitoringFact",
    "SafetyFlags",
    "StrategicDigest",
    "build_strategic_digest",
]
