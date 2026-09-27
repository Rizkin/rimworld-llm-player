"""OPENROUTER-TRANSCRIPT-LIVE-CLOSE-01: one real provider-boundary transcript chain.

Uses MemoryCouncilStore (required — send refused without it) + production
``request_council_directive`` / ``_openrouter_complete``. Never prints API keys.

Run: python -m tools.openrouter_transcript_live_close.run_close
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate
from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.client import COUNCIL_MODEL, assert_council_model, request_council_directive
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.snapshot import build_council_snapshot
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.failures import redact_secrets
from rimplayer.grand_strategy.dossier import build_dossier, personality_version
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.state import ColonyState
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile

PROVIDER_CALL_INDEX = 1
STAMP_ROOT = Path("artifacts") / "openrouter_transcript_live_close_01"

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("authorization_assignment", re.compile(r"(?i)authorization\s*[:=]\s*\S+")),
    ("bearer_token", re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-\.]+")),
    ("openrouter_key_prefix", re.compile(r"sk-or-[A-Za-z0-9_\-]+")),
)


def _synthetic_state() -> ColonyState:
    state = ColonyState(
        game_tick=0,
        day=0,
        map_id=42,
        pawns=[
            {"id": 101, "name": "Ava", "skills": [], "traits": [], "work_types": ["Doctor"]},
            {"id": 102, "name": "Ben", "skills": [], "traits": [], "work_types": ["Shooting"]},
            {"id": 103, "name": "Cora", "skills": [], "traits": [], "work_types": ["Growing", "Cooking"]},
        ],
        resources={"steel": 120, "wood": 90, "ComponentIndustrial": 8, "medicine": 5},
    )
    state.derived.living_colonists = 3
    state.derived.food_days = 4.0
    state.derived.medicine = 5.0
    state.derived.power_margin = 300.0
    state.derived.hostile_count = 0
    state.derived.combat_capable_colonists = 1
    state.derived.bleeding_count = 0
    state.derived.doctor_candidates = 1
    state.derived.bed_capacity = 3
    return state


def _envelope(
    payload: dict[str, Any],
    *,
    transcript_id: str,
    provider_request_id: str | None,
) -> dict[str, Any]:
    out = {
        "transcript_id": transcript_id,
        "provider_call_index": PROVIDER_CALL_INDEX,
        "provider_request_id": provider_request_id,
    }
    out.update(payload)
    return out


def _write_json(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n"
    encoded = text.encode("utf-8")
    path.write_bytes(encoded)
    return {
        "path": path.name,
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "byte_count": len(encoded),
        "created_utc": datetime.now(UTC).isoformat(),
    }


def _request_payload_object(sanitized_request: dict[str, Any] | None) -> Any:
    if not isinstance(sanitized_request, dict):
        return None
    text = sanitized_request.get("text")
    if isinstance(text, str) and text.strip():
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}
    return redact_secrets(sanitized_request)


def _scan_secrets(stamp_dir: Path, api_key: str) -> tuple[bool, list[str]]:
    hits: list[str] = []
    key = (api_key or "").strip()
    for path in sorted(stamp_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            hits.append(f"{path.name}:read_error:{type(exc).__name__}")
            continue
        if key and key in text:
            hits.append(f"{path.name}:live_api_secret_substring")
        for label, pat in _SECRET_PATTERNS:
            if pat.search(text):
                hits.append(f"{path.name}:{label}")
                break
    return (len(hits) > 0), hits


def _manifest_hashes_valid(manifest: dict[str, Any], stamp_dir: Path) -> bool:
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        return False
    for entry in files:
        if not isinstance(entry, dict):
            return False
        name = entry.get("path")
        expected = entry.get("sha256")
        if not isinstance(name, str) or not isinstance(expected, str):
            return False
        path = stamp_dir / name
        if not path.is_file():
            return False
        dig = hashlib.sha256(path.read_bytes()).hexdigest()
        if dig != expected:
            return False
    return True


async def _run_one_call(
    settings: Settings,
    store: MemoryCouncilStore,
    *,
    transcript_id: str,
    run_id: str,
    cycle_id: str,
) -> dict[str, Any]:
    assert_council_model(settings)
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        return {
            "blocked": True,
            "reason": "missing_cloud_credentials",
            "REAL_PROVIDER_CALLS": 0,
        }
    state = _synthetic_state()
    dossier = build_dossier(
        run_id=run_id,
        timeline_id=f"timeline-{transcript_id[:8]}",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    snapshot = build_council_snapshot(
        state=state,
        run_id=run_id,
        cycle_id=cycle_id,
        timeline_id=f"timeline-{transcript_id[:8]}",
        personality_version_value=personality_version(dossier.user_personality),
        dossier=dossier,
    )
    if not snapshot.snapshot_valid:
        return {
            "blocked": True,
            "reason": snapshot.invalid_reason or "COUNCIL_SNAPSHOT_INVALID",
            "REAL_PROVIDER_CALLS": 0,
        }
    reports = run_guardian_analysts(snapshot)
    arbiter = arbitrate(reports, p0_p1_constraints=["P0/P1 reflexes preempt council"])
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None, material_changes=["transcript live close"])
    synthesis = build_synthesis_packet(
        snapshot=snapshot,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id=run_id,
        cycle_id=cycle_id,
    )
    packet_preview = {
        "snapshot_id": snapshot.snapshot_id,
        "logical_call_id": synthesis.logical_call_id,
        "synthesis_packet_hash": synthesis.synthesis_packet_hash,
        "candidate_ids": [c.objective_id for c in pruned],
        "arbiter_locked": list(getattr(arbiter, "locked_objective_ids", []) or []),
    }
    directive, record, proposal, compiled = await request_council_directive(
        settings,
        snapshot=snapshot,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        pruned_candidates=pruned,
        synthesis=synthesis,
        previous=None,
        response_store=store,
        run_id=run_id,
    )
    return {
        "blocked": False,
        "packet_preview": packet_preview,
        "directive": directive,
        "record": record,
        "proposal": proposal,
        "compiled": compiled,
        "logical_call_id": synthesis.logical_call_id,
        "snapshot_id": snapshot.snapshot_id,
    }


def main() -> int:
    settings = get_settings()
    os.environ["COUNCIL_MODEL"] = COUNCIL_MODEL
    settings = settings.model_copy(update={"council_model": COUNCIL_MODEL, "council_enabled": False})
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    stamp_dir = Path(settings.artifacts_dir) / "openrouter_transcript_live_close_01" / stamp
    stamp_dir.mkdir(parents=True, exist_ok=True)

    transcript_id = str(uuid.uuid4())
    run_id = f"or-transcript-{transcript_id[:8]}"
    cycle_id = "close0"
    store = MemoryCouncilStore()
    api_key = (settings.openrouter_api_key or "").strip()

    result = asyncio.run(
        _run_one_call(
            settings,
            store,
            transcript_id=transcript_id,
            run_id=run_id,
            cycle_id=cycle_id,
        )
    )

    record = result.get("record")
    directive = result.get("directive")
    proposal = result.get("proposal")
    compiled = result.get("compiled")
    logical_call_id = result.get("logical_call_id")

    provider_request = (
        store.get_provider_request(str(logical_call_id)) if logical_call_id else None
    )
    persisted = store.responses.get(str(logical_call_id)) if logical_call_id else None
    usage = dict(persisted.usage) if persisted is not None else {}
    http_raw = usage.get("http_response_raw")
    provider_request_id = None
    if isinstance(http_raw, dict):
        provider_request_id = http_raw.get("provider_request_id")
    if provider_request_id is None:
        provider_request_id = usage.get("provider_request_id")

    # Count real network send: commit succeeded and completer ran (provider_success or
    # HTTP error after send). OBSERVABILITY_FAILURE / budget / credentials = no send.
    failure = getattr(record, "failure_class", None) if record is not None else None
    refused_before_send = failure in {
        "OBSERVABILITY_FAILURE",
        "MODEL_GATE",
        "OPENROUTER_BUDGET_BLOCKED",
    } or (record is not None and record.outcome in {"no credentials"})
    real_calls = 0 if result.get("blocked") or refused_before_send else 1
    if record is not None and record.reused_persisted_response:
        real_calls = 0

    http_success = bool(record and record.provider_success)
    request_captured = bool(
        isinstance(provider_request, dict) and provider_request.get("sanitized_request")
    )
    raw_pre_parse = isinstance(http_raw, dict) and (
        http_raw.get("raw") is not None or http_raw.get("http_status") is not None
    )
    parse_success = bool(record and record.schema_valid and record.semantic_valid)
    product_created = bool(
        directive is not None
        and record is not None
        and isinstance(record.product_result, dict)
        and record.product_result.get("directive_id")
    )

    # --- stamp files 00–05 (06 + closeout after secret scan / manifest) ---
    ctx = _envelope(
        {
            "stamp": stamp,
            "run_id": run_id,
            "cycle_id": cycle_id,
            "logical_call_id": logical_call_id,
            "model": COUNCIL_MODEL,
            "response_store": "MemoryCouncilStore",
            "completer": "production:_openrouter_complete",
            "REAL_PROVIDER_CALLS": real_calls,
            "blocked": bool(result.get("blocked")),
            "block_reason": result.get("reason"),
            "failure_class": failure,
            "outcome": getattr(record, "outcome", None) if record else None,
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    model_input = _envelope(
        {
            "semantic_model_input": result.get("packet_preview"),
            "snapshot_id": result.get("snapshot_id"),
            "note": "Semantic council packet fields; exact SDK kwargs live in 02_HTTP_REQUEST",
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    http_request = _envelope(
        {
            "REQUEST_AT_PROVIDER_BOUNDARY_CAPTURED": request_captured,
            "provider_call_id": None if provider_request is None else provider_request.get(
                "provider_call_id"
            ),
            "request_storage": None if provider_request is None else provider_request.get(
                "storage"
            ),
            "sanitized_request_meta": {
                k: v
                for k, v in dict(
                    (provider_request or {}).get("sanitized_request") or {}
                ).items()
                if k != "text"
            }
            if provider_request
            else None,
            "payload": _request_payload_object(
                None if provider_request is None else provider_request.get("sanitized_request")
            ),
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    http_response = _envelope(
        {
            "RAW_RESPONSE_PRE_PARSE_CAPTURED": raw_pre_parse,
            "envelope": http_raw,
            "message_content_persisted_for_idempotency": bool(
                persisted is not None and persisted.raw
            ),
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    parsed = _envelope(
        {
            "PARSE_SUCCESS": parse_success,
            "parsed_result": None if record is None else record.parsed_result,
            "proposal": None
            if proposal is None
            else {
                "snapshot_id": proposal.snapshot_id,
                "objective_plan": [
                    {
                        "objective_id": item.objective_id,
                        "priority_order": item.priority_order,
                        "phase": getattr(item.phase, "value", item.phase),
                    }
                    for item in proposal.objective_plan
                ],
                "strategic_intent": proposal.strategic_intent,
            },
            "compile_audit": store.get_compile_audit(str(logical_call_id))
            if logical_call_id
            else None,
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    product = _envelope(
        {
            "PRODUCT_RESULT_CREATED": product_created,
            "product_result": None if record is None else record.product_result,
            "directive": None
            if directive is None
            else {
                "directive_id": directive.directive_id,
                "snapshot_id": directive.snapshot_id,
                "objective_ids": [o.objective_id for o in directive.objectives],
                "objective_count": len(directive.objectives),
                "install_source": getattr(
                    directive.install_source, "value", directive.install_source
                ),
            },
            "note": "Accepted RimPlayer product after validation/compiler — not a parse duplicate",
            "compiled_model_order_status": None
            if compiled is None
            else compiled.model_order_status.value,
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )

    file_meta: list[dict[str, Any]] = []
    file_meta.append(_write_json(stamp_dir / "00_CONTEXT.json", ctx))
    file_meta.append(_write_json(stamp_dir / "01_MODEL_INPUT.json", model_input))
    file_meta.append(_write_json(stamp_dir / "02_HTTP_REQUEST.json", http_request))
    file_meta.append(_write_json(stamp_dir / "03_HTTP_RESPONSE_RAW.json", http_response))
    file_meta.append(_write_json(stamp_dir / "04_PARSED_RESPONSE.json", parsed))
    file_meta.append(_write_json(stamp_dir / "05_PRODUCT_RESULT.json", product))

    # Manifest over 00–05 first; then re-hash after adding itself is wrong — manifest
    # lists 00–05 only; CLOSEOUT is separate.
    manifest = _envelope(
        {
            "files": file_meta,
            "artifact_set": [
                "00_CONTEXT.json",
                "01_MODEL_INPUT.json",
                "02_HTTP_REQUEST.json",
                "03_HTTP_RESPONSE_RAW.json",
                "04_PARSED_RESPONSE.json",
                "05_PRODUCT_RESULT.json",
                "06_MANIFEST.json",
            ],
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    manifest_meta = _write_json(stamp_dir / "06_MANIFEST.json", manifest)
    # Include manifest self-entry for completeness without circular hash dependency.
    manifest["files"] = list(file_meta) + [
        {
            "path": "06_MANIFEST.json",
            "sha256": manifest_meta["sha256"],
            "byte_count": manifest_meta["byte_count"],
            "created_utc": manifest_meta["created_utc"],
            "note": "self_hash_of_prior_write_including_00_05_only",
        }
    ]
    _write_json(stamp_dir / "06_MANIFEST.json", manifest)

    secret_present, secret_hits = _scan_secrets(stamp_dir, api_key)
    # Re-scan after closeout would include closeout itself — write closeout last,
    # then scan again including it.
    ids = {
        transcript_id,
        *(
            json.loads((stamp_dir / name).read_text(encoding="utf-8")).get("transcript_id")
            for name in (
                "00_CONTEXT.json",
                "01_MODEL_INPUT.json",
                "02_HTTP_REQUEST.json",
                "03_HTTP_RESPONSE_RAW.json",
                "04_PARSED_RESPONSE.json",
                "05_PRODUCT_RESULT.json",
                "06_MANIFEST.json",
            )
        ),
    }
    transcript_continuous = len(ids) == 1 and transcript_id in ids

    # Manifest hash check for 00–05 only (stable entries).
    manifest_ok = _manifest_hashes_valid(
        {"files": file_meta},
        stamp_dir,
    )

    chain_complete = (
        request_captured
        and raw_pre_parse
        and parse_success
        and product_created
        and transcript_continuous
        and manifest_ok
        and not secret_present
        and real_calls == 1
        and http_success
    )

    transport_pass = real_calls == 1 and request_captured and (
        raw_pre_parse or not http_success
    )
    parsed_pass = transport_pass and http_success and parse_success
    full_pass = (
        real_calls == 1
        and http_success
        and request_captured
        and raw_pre_parse
        and parse_success
        and product_created
        and transcript_continuous
        and manifest_ok
        and not secret_present
        and chain_complete
    )

    closeout = _envelope(
        {
            "lane": "OPENROUTER-TRANSCRIPT-LIVE-CLOSE-01",
            "stamp_dir": str(stamp_dir).replace("\\", "/"),
            "REAL_PROVIDER_CALLS": real_calls,
            "HTTP_SUCCESS": http_success,
            "REQUEST_AT_PROVIDER_BOUNDARY_CAPTURED": request_captured,
            "RAW_RESPONSE_PRE_PARSE_CAPTURED": raw_pre_parse,
            "PARSE_SUCCESS": parse_success,
            "PRODUCT_RESULT_CREATED": product_created,
            "TRANSCRIPT_ID_CONTINUOUS": transcript_continuous,
            "MANIFEST_HASHES_VALID": manifest_ok,
            "API_SECRET_PRESENT_IN_ARTIFACTS": secret_present,
            "API_SECRET_SCAN_HITS": secret_hits,
            "MODEL_INPUT_TO_PRODUCT_CHAIN_COMPLETE": chain_complete,
            "TRANSPORT_TRANSCRIPT": "PASS" if transport_pass else "FAIL",
            "PARSED_TRANSCRIPT": "PASS" if parsed_pass else "FAIL",
            "FULL_PRODUCT_TRANSCRIPT": "PASS" if full_pass else "FAIL",
            "code_patched": True,
            "patch_note": "client.py: retain SDK raw_dump + provider_request_id; persist http_response_raw in usage before parse",
        },
        transcript_id=transcript_id,
        provider_request_id=provider_request_id,
    )
    _write_json(stamp_dir / "OPENROUTER_TRANSCRIPT_CLOSEOUT.json", closeout)

    secret_present2, secret_hits2 = _scan_secrets(stamp_dir, api_key)
    if secret_present2 != secret_present or secret_hits2 != secret_hits:
        closeout["API_SECRET_PRESENT_IN_ARTIFACTS"] = secret_present2
        closeout["API_SECRET_SCAN_HITS"] = secret_hits2
        if secret_present2:
            closeout["FULL_PRODUCT_TRANSCRIPT"] = "FAIL"
            closeout["MODEL_INPUT_TO_PRODUCT_CHAIN_COMPLETE"] = False
        _write_json(stamp_dir / "OPENROUTER_TRANSCRIPT_CLOSEOUT.json", closeout)

    print(f"stamp={stamp_dir}")
    print(f"FULL_PRODUCT_TRANSCRIPT={closeout['FULL_PRODUCT_TRANSCRIPT']}")
    print(f"REAL_PROVIDER_CALLS={real_calls}")
    print(f"API_SECRET_PRESENT_IN_ARTIFACTS={closeout['API_SECRET_PRESENT_IN_ARTIFACTS']}")
    return 0 if closeout["FULL_PRODUCT_TRANSCRIPT"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
