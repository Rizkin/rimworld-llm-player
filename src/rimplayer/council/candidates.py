"""Prune catalog candidates for the Qwen packet. Deterministic."""

from __future__ import annotations

from rimplayer.council.models import (
    GUARDIAN_RANK_INDEX,
    MAX_CANDIDATES_PER_GUARDIAN,
    MAX_CANDIDATES_TO_QWEN,
    SEVERITY_RANK,
    ObjectiveCandidate,
)


def _prune_key(candidate: ObjectiveCandidate) -> tuple[int, int, int, float, str]:
    deadline = candidate.deadline_day if candidate.deadline_day is not None else 1e18
    return (
        0 if candidate.locked else 1,
        SEVERITY_RANK[candidate.severity],
        GUARDIAN_RANK_INDEX[candidate.guardian_id],
        deadline,
        candidate.objective_id,
    )


def cap_guardian_candidates(candidates: list[ObjectiveCandidate]) -> list[ObjectiveCandidate]:
    """At most MAX_CANDIDATES_PER_GUARDIAN, preferring locked then severity/rank."""
    ordered = sorted(candidates, key=_prune_key)
    return ordered[:MAX_CANDIDATES_PER_GUARDIAN]


def prune_candidates_for_packet(candidates: list[ObjectiveCandidate]) -> list[ObjectiveCandidate]:
    """At most MAX_CANDIDATES_TO_QWEN across all guardians."""
    ordered = sorted(candidates, key=_prune_key)
    return ordered[:MAX_CANDIDATES_TO_QWEN]


def collect_report_candidates(
    reports_candidates: list[list[ObjectiveCandidate]],
) -> list[ObjectiveCandidate]:
    collected: list[ObjectiveCandidate] = []
    for group in reports_candidates:
        collected.extend(cap_guardian_candidates(group))
    return prune_candidates_for_packet(collected)
