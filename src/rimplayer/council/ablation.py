"""Phase 5D/5E offline Council ablation harness (ADR-V2_1-HIERARCHY-THAW-07 §8).

Never imported by the live loop. Replays frozen recorded Council packets through the product typed
request builders (``build_typed_packet`` / ``typed_system_prompt`` / ``typed_request_body``) and the
product parser, varying exactly one factor per comparison:

- 5D analysts: guardian summaries shown to the single synthesis call (C10 all, C3 most severe, C1 none).
  The candidate catalog and arbiter stay: the typed contract needs them to name objectives.
- 5E model: the identical typed body with only ``model`` changed.

Paid calls go through ``CallLedger``, which enforces a hard cap before every send.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from rimplayer.council.client import COUNCIL_MODEL
from rimplayer.council.compiler import compile_directive
from rimplayer.council.domain_views import build_domain_views, parse_detail_request
from rimplayer.council.models import (
    GUARDIAN_RANK_INDEX,
    SEVERITY_RANK,
    ArbiterDecision,
    CouncilPacket,
    CouncilSnapshot,
    GuardianId,
    GuardianReport,
    ObjectiveCandidate,
    ResourceBudgets,
    Severity,
)
from rimplayer.council.strategic_digest_adapter import guardian_domain
from rimplayer.council.typed_client import (
    build_typed_packet,
    typed_request_body,
    typed_system_prompt,
    views_message,
)
from rimplayer.council.typed_output import (
    STRATEGIC_DOMAINS,
    DomainAssessment,
    deterministic_assessment,
    group_candidate_rows,
    parse_typed_proposal,
    strategic_domain_of_row,
)
from rimplayer.council.validate import validate_directive_semantics

# USD per 1M tokens (input, output), OpenRouter GET /api/v1/models snapshot 2026-09-29
# (artifacts/phase5_council/or_prices.json). Harness allowlist only; the product gate is unchanged.
ABLATION_PRICES: dict[str, tuple[float, float]] = {
    COUNCIL_MODEL: (0.03, 0.13),
    "openai/gpt-oss-20b": (0.018, 0.09),
}
CHEAP_MODEL = "openai/gpt-oss-20b"
HARNESS_MODELS = frozenset(ABLATION_PRICES)
DEFAULT_CALL_CAP = 40

_ASSESSMENT_RANK = {
    DomainAssessment.CRITICAL: 0,
    DomainAssessment.AT_RISK: 1,
    DomainAssessment.WATCH: 2,
    DomainAssessment.STABLE: 3,
}


class AnalystSet(StrEnum):
    C10 = "C10"
    C3 = "C3"
    C1 = "C1"


@dataclass(frozen=True)
class ArmConfig:
    name: str
    analysts: AnalystSet = AnalystSet.C10
    model: str = COUNCIL_MODEL
    pull: bool = False

    def __post_init__(self) -> None:
        if self.model not in HARNESS_MODELS:
            raise ValueError(f"model {self.model!r} not in harness allowlist {sorted(HARNESS_MODELS)}")


ARMS: dict[str, ArmConfig] = {
    "A_C10_flash": ArmConfig("A_C10_flash"),
    "B_C1_flash": ArmConfig("B_C1_flash", analysts=AnalystSet.C1),
    "B3_C3_flash": ArmConfig("B3_C3_flash", analysts=AnalystSet.C3),
    "C_C10_cheap": ArmConfig("C_C10_cheap", model=CHEAP_MODEL),
    "D_C10_flash_pull": ArmConfig("D_C10_flash_pull", pull=True),
}


@dataclass
class FrozenCase:
    case_id: str
    source: dict[str, Any]
    packet: CouncilPacket
    reports: list[GuardianReport]
    arbiter: ArbiterDecision
    candidates: list[ObjectiveCandidate]

    def snapshot(self) -> CouncilSnapshot:
        """Identity-only snapshot: the compiler reads snapshot_id / current_tick; budgets stay unknown."""
        return CouncilSnapshot(
            snapshot_id=self.packet.snapshot_id,
            run_id=str(self.source.get("run_id") or "frozen"),
            cycle_id=str(self.source.get("cycle_id") or "frozen"),
            material_hash=self.packet.material_hash,
            observation_hash=self.packet.material_hash,
            timeline_id=self.packet.timeline_id,
            map_id=self.packet.map_id,
            current_tick=self.packet.current_tick,
            colony_day=self.packet.colony_day,
            personality_version="frozen",
            population_count=0,
            global_summary=self.packet.global_summary,
            budgets=ResourceBudgets(),
        )

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = scrub_secrets(
            {
                "case_id": self.case_id,
                "source": self.source,
                "packet": self.packet.model_dump(mode="json"),
                "reports": [r.model_dump(mode="json") for r in self.reports],
                "arbiter": self.arbiter.model_dump(mode="json"),
                "candidates": [c.model_dump(mode="json") for c in self.candidates],
            }
        )
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> FrozenCase:
        return cls(
            case_id=str(data["case_id"]),
            source=dict(data.get("source") or {}),
            packet=CouncilPacket.model_validate(data["packet"]),
            reports=[GuardianReport.model_validate(r) for r in data["reports"]],
            arbiter=ArbiterDecision.model_validate(data["arbiter"]),
            candidates=[ObjectiveCandidate.model_validate(c) for c in data["candidates"]],
        )


def frozen_case_from_row(row: Mapping[str, Any], *, source: Mapping[str, Any]) -> FrozenCase | None:
    """A recorded ``council_cycles`` row whose sanitized request carried Phase 2 commitment candidates."""
    try:
        meta = json.loads(row.get("provider_metadata_json") or "{}")
        body = json.loads(((meta.get("sanitized_request") or {}).get("text")) or "{}")
        user = json.loads(body["messages"][1]["content"])
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    if not user.get("commitment_candidates"):
        return None
    packet = CouncilPacket.model_validate(user)
    case_id = f"{source.get('label', 'run')}__{row.get('cycle_id')}"
    return FrozenCase(
        case_id=case_id,
        source={**dict(source), "run_id": row.get("run_id"), "cycle_id": row.get("cycle_id")},
        packet=packet,
        reports=[GuardianReport.model_validate(r) for r in json.loads(row["reports_json"])],
        arbiter=ArbiterDecision.model_validate(json.loads(row["arbiter_json"])),
        candidates=[ObjectiveCandidate.model_validate(c) for c in json.loads(row.get("candidates_json") or "[]")]
        or [ObjectiveCandidate.model_validate(c) for c in packet.candidates],
    )


def select_guardians(summaries: Sequence[Mapping[str, Any]], analysts: AnalystSet) -> list[dict[str, Any]]:
    rows = [dict(s) for s in summaries]
    if analysts == AnalystSet.C10:
        return rows
    if analysts == AnalystSet.C1:
        return []

    def key(summary: Mapping[str, Any]) -> tuple[int, int]:
        try:
            severity = SEVERITY_RANK[Severity(str(summary.get("severity")))]
        except ValueError:
            severity = len(SEVERITY_RANK)
        try:
            rank = GUARDIAN_RANK_INDEX[GuardianId(str(summary.get("guardian_id")))]
        except ValueError:
            rank = len(GUARDIAN_RANK_INDEX)
        return severity, rank

    chosen = {id(s) for s in sorted(rows, key=key)[:3]}
    return [s for s in rows if id(s) in chosen]


def arm_packet(case: FrozenCase, arm: ArmConfig) -> CouncilPacket:
    return case.packet.model_copy(
        update={"guardian_summaries": select_guardians(case.packet.guardian_summaries, arm.analysts)}
    )


def _compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def arm_request(case: FrozenCase, arm: ArmConfig, history: Sequence[Mapping[str, str]] = ()) -> dict[str, Any]:
    packet = arm_packet(case, arm)
    return typed_request_body(
        model=arm.model,
        system=typed_system_prompt(pull_detail=arm.pull),
        user_json=_compact(build_typed_packet(packet, pull_detail=arm.pull)),
        history=history,
    )


def pull_history(case: FrozenCase, arm: ArmConfig, probe_content: str) -> tuple[list[dict[str, str]], list[str]]:
    """Views answer for a detail request; raises ``TypedProposalError`` when the request is invalid."""
    domains = parse_detail_request(json.loads(probe_content), snapshot_id=case.packet.snapshot_id)
    views = build_domain_views(arm_packet(case, arm), domains)
    return (
        [{"role": "assistant", "content": probe_content}, {"role": "user", "content": views_message(views)}],
        [d.value for d in domains],
    )


def _flatten(value: object, prefix: str) -> dict[str, object]:
    if isinstance(value, dict):
        out: dict[str, object] = {}
        for key, item in value.items():
            out.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out
    return {prefix: _compact(value)}


def request_diff(a: Mapping[str, Any], b: Mapping[str, Any]) -> set[str]:
    """Differing paths; the user message is compared field by field (top-level packet keys)."""

    def view(body: Mapping[str, Any]) -> dict[str, object]:
        data = json.loads(_compact(body))
        messages = data.pop("messages", [])
        flat = _flatten(data, "")
        for index, message in enumerate(messages):
            content = message.get("content", "")
            try:
                parsed = json.loads(content) if index == 1 else None
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                for key, item in parsed.items():
                    flat[f"user.{key}"] = _compact(item)
            else:
                flat[f"messages[{index}]"] = _compact(message)
        return flat

    left, right = view(a), view(b)
    return {key for key in left.keys() | right.keys() if left.get(key) != right.get(key)}


def assert_single_variable(a: Mapping[str, Any], b: Mapping[str, Any], allowed: Iterable[str]) -> set[str]:
    diff = request_diff(a, b)
    extra = diff - set(allowed)
    if extra:
        raise AssertionError(f"confounded comparison: bodies also differ in {sorted(extra)}")
    return diff


def expected_top_domains(case: FrozenCase) -> set[str]:
    """Offered domains with the most severe deterministic assessment (from all ten guardians)."""
    offered = {d for d, rows in group_candidate_rows(case.packet.commitment_candidates).items() if rows}
    if not offered:
        return set()
    assessed: dict[str, DomainAssessment] = {}
    for domain in STRATEGIC_DOMAINS:
        severities = [
            str(s.get("severity")) for s in case.packet.guardian_summaries if guardian_domain(s) == domain.value
        ]
        assessed[domain.value] = deterministic_assessment(severities)
    best = min(_ASSESSMENT_RANK[assessed[d]] for d in offered)
    return {d for d in offered if _ASSESSMENT_RANK[assessed[d]] == best}


def deterministic_assessments(case: FrozenCase) -> dict[str, str]:
    return {
        domain.value: deterministic_assessment(
            [str(s.get("severity")) for s in case.packet.guardian_summaries if guardian_domain(s) == domain.value]
        ).value
        for domain in STRATEGIC_DOMAINS
    }


def score_reply(case: FrozenCase, content: str | None) -> dict[str, Any]:
    """Deterministic offline score of one final reply against the frozen case."""
    out: dict[str, Any] = {
        "parse_ok": False,
        "compile_ok": False,
        "valid_commitments": 0,
        "accepted": [],
        "rejection_codes": [],
        "commitments_required_missing": False,
        "sections_ok": 0,
        "assessment_agreement": None,
        "top_domain": None,
        "top_aligned": False,
        "valid_selection": False,
        "error": None,
    }
    if content is None:
        out["error"] = "NO_CONTENT"
        return out
    rows = list(case.packet.commitment_candidates or [])
    try:
        proposal, decision = parse_typed_proposal(
            content, candidate_rows=rows, active_rows=case.packet.active_commitments or []
        )
    except (ValueError, TypeError) as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return out
    out["parse_ok"] = True
    snapshot = case.snapshot()
    try:
        compiled = compile_directive(proposal, snapshot=snapshot, arbiter=case.arbiter, candidates=case.candidates)
        validate_directive_semantics(compiled.directive, snapshot=snapshot, arbiter=case.arbiter, reports=case.reports)
        out["compile_ok"] = True
    except (ValueError, TypeError) as exc:
        out["error"] = f"compile {type(exc).__name__}: {exc}"[:300]
    summary = decision.summary()
    expected = deterministic_assessments(case)
    matches = sum(1 for d, a in summary["assessments"].items() if a is not None and a == expected.get(d))
    out["assessment_agreement"] = matches / len(STRATEGIC_DOMAINS)
    out["sections_ok"] = sum(1 for status in summary["section_status"].values() if status == "OK")
    out["accepted"] = [c.objective_id for c in proposal.commitments]
    out["valid_commitments"] = len(proposal.commitments)
    out["rejection_codes"] = summary["rejection_codes"]
    out["commitments_required_missing"] = "COMMITMENTS_REQUIRED" in summary["rejection_codes"]
    if proposal.commitments:
        top = min(proposal.commitments, key=lambda c: c.priority_order)
        row = next(r for r in rows if r.get("objective_id") == top.objective_id)
        domain = strategic_domain_of_row(row)
        out["top_domain"] = None if domain is None else domain.value
        out["top_aligned"] = out["top_domain"] in expected_top_domains(case)
    out["valid_selection"] = bool(
        out["parse_ok"] and out["compile_ok"] and out["valid_commitments"] >= 1 and out["top_aligned"]
    )
    return out


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    left, right = set(a), set(b)
    if not left and not right:
        return 1.0
    return len(left & right) / len(left | right)


def estimate_cost_usd(model: str, input_tokens: int | None, output_tokens: int | None) -> float | None:
    prices = ABLATION_PRICES.get(model)
    if prices is None or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens * prices[0] + output_tokens * prices[1]) / 1_000_000


_SECRET_KEYS = frozenset({"api_key", "openrouter_api_key", "openai_api_key", "authorization", "password", "secret"})
_SECRET_VALUE = re.compile(r"(?i)\b(sk-or-v1-[A-Za-z0-9]+|sk-[A-Za-z0-9_-]{20,}|bearer\s+[^\s,;\"']+)")


def scrub_secrets(value: Any) -> Any:
    """Key-shaped values and secret-named fields removed; token *counts* are kept (unlike
    ``redact_secrets``, which blanks any key containing "token")."""
    if isinstance(value, dict):
        return {
            k: "[redacted]" if str(k).lower() in _SECRET_KEYS else scrub_secrets(v) for k, v in value.items()
        }
    if isinstance(value, list):
        return [scrub_secrets(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub("[redacted]", value)
    return value


class CallCapReached(RuntimeError):
    pass


@dataclass
class CallLedger:
    """Append-only paid-call ledger. A ``SENT`` row is written before the network send, so a crash
    mid-call still counts against the cap. Rows never carry keys or request bodies."""

    path: Path
    cap: int = DEFAULT_CALL_CAP
    _rows: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self._rows = [json.loads(line) for line in self.path.read_text("utf-8").splitlines() if line.strip()]

    def sent(self) -> int:
        return sum(1 for row in self._rows if row.get("state") == "SENT")

    def remaining(self) -> int:
        return max(0, self.cap - self.sent())

    def _append(self, row: dict[str, Any]) -> None:
        clean = scrub_secrets(row)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(clean, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._rows.append(clean)

    def reserve(self, **meta: Any) -> int:
        if self.sent() >= self.cap:
            raise CallCapReached(f"paid call cap {self.cap} reached")
        seq = self.sent() + 1
        self._append({"seq": seq, "state": "SENT", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **meta})
        return seq

    def complete(self, seq: int, **meta: Any) -> None:
        self._append({"seq": seq, "state": "DONE", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **meta})

    def record_completed(self, *, sent: dict[str, Any], done: dict[str, Any]) -> int:
        """Record a paid call made outside the harness (live controller). It already happened, so this
        never refuses; ``sent() > cap`` afterwards is a reportable breach."""
        seq = self.sent() + 1
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        self._append({"seq": seq, "state": "SENT", "ts": now, **sent})
        self._append({"seq": seq, "state": "DONE", "ts": now, **done})
        return seq


def request_sha(body: Mapping[str, Any]) -> str:
    return hashlib.sha256(_compact(body).encode("utf-8")).hexdigest()
