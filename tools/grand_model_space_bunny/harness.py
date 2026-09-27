"""Paid Grand calls + validation KPI split for Space Bunny (NOT_PRODUCT)."""

from __future__ import annotations

from typing import Any

from tools.grand_model_space_bunny import TARGET_MODEL

# Families that indicate a *different* model was served (not mere resolved id drift).
_OTHER_FAMILIES = (
    "gpt-5.6-sol",
    "gpt-5.6-luna",
    "gpt-5.4",
    "gpt-4",
    "claude",
    "deepseek",
    "gemini",
    "llama",
    "o1",
    "o3",
    "o4",
)


def space_bunny_family(model: str | None) -> bool:
    """Historical helper for blocked-experiment evidence. Not an activation path."""
    if not model:
        return False
    m = model.lower()
    return "space-bunny" in m or m.startswith("stealth/space-bunny")


def target_model_mismatch(
    requested: str, response_model: str | None, *, fallback_served: bool = False
) -> bool:
    """Mismatch only when evidence shows a different model family was served."""
    if fallback_served:
        return True
    if not response_model:
        return False
    # Retired: Space Bunny family is never an accepted Grand target.
    if space_bunny_family(requested) or space_bunny_family(response_model):
        return True
    if response_model == requested:
        return False
    # OpenRouter may return a concrete serving id for the same slug — not mismatch.
    # Flag only when another known family appears in the resolved id.
    lower = response_model.lower()
    return any(fam in lower for fam in _OTHER_FAMILIES)


def request_has_model_fallback_chain(body: dict[str, Any]) -> bool:
    """True if request asks OpenRouter for alternate models."""
    if "models" in body and isinstance(body["models"], list) and len(body["models"]) > 1:
        return True
    extra = body.get("extra_body") or {}
    if isinstance(extra, dict):
        models = extra.get("models")
        if isinstance(models, list) and len(models) > 1:
            return True
        # Explicit model-level route list
        route = extra.get("route")
        if isinstance(route, dict) and isinstance(route.get("models"), list):
            if len(route["models"]) > 1:
                return True
    return False


def classify_output(
    *,
    plan: Any | None,
    record: Any,
    request_stamp: dict[str, Any],
    dossier: Any,
    map_id: int | None,
) -> dict[str, Any]:
    from rimplayer.grand_strategy.dossier import stamp_from_dossier
    from rimplayer.grand_strategy.models import DossierStamp, same_material

    schema_valid = bool(getattr(record, "schema_valid", False))
    conversion_ok = plan is not None
    output_contract_valid = schema_valid and conversion_ok and getattr(record, "outcome", "") == "ok"

    install_stamp = stamp_from_dossier(dossier, map_id=map_id)
    left = DossierStamp.model_validate(request_stamp)
    same_mat = same_material(left, install_stamp)
    offline_installable = bool(output_contract_valid and same_mat)

    production_fallback_available = not output_contract_valid  # baseline path exists
    model_result_valid = output_contract_valid and not target_model_mismatch(
        TARGET_MODEL,
        getattr(record, "resolved_model", None),
    )

    return {
        "OUTPUT_CONTRACT_VALID": output_contract_valid,
        "SAME_MATERIAL_OFFLINE_VALID": same_mat,
        "OFFLINE_INSTALLABLE": offline_installable,
        "PRODUCTION_FALLBACK_AVAILABLE": production_fallback_available,
        "MODEL_RESULT_VALID": model_result_valid,
        "schema_valid": schema_valid,
        "conversion_ok": conversion_ok,
    }


async def call_grand_case(
    *,
    settings: Any,
    dossier: Any,
    case: dict[str, Any],
    input_hash: str,
    stamp: dict[str, Any],
    map_id: int | None,
    phase: str,
    completer: Any | None = None,
) -> dict[str, Any]:
    from rimplayer.grand_strategy.cadence import (
        DEFAULT_COMMANDER_EPOCH_DAYS,
        DEFAULT_GRAND_STRATEGY_DAYS,
    )
    from rimplayer.grand_strategy.client import grand_request_body, request_grand_plan
    from rimplayer.grand_strategy.compact import compact_dossier

    requested = TARGET_MODEL
    # Sanity: production body must not carry a model-level fallback chain.
    probe = grand_request_body(
        model=requested,
        dossier=compact_dossier(dossier),
        grand_days=DEFAULT_GRAND_STRATEGY_DAYS,
        epoch_days=DEFAULT_COMMANDER_EPOCH_DAYS,
    )
    if request_has_model_fallback_chain(probe):
        raise RuntimeError("benchmark request must not include model-level fallback chain")
    if probe.get("model") != requested:
        raise RuntimeError(f"request model drift: {probe.get('model')}")

    plan, record = await request_grand_plan(
        settings,
        dossier,
        grand_days=DEFAULT_GRAND_STRATEGY_DAYS,
        epoch_days=DEFAULT_COMMANDER_EPOCH_DAYS,
        completer=completer,
    )
    response_model = getattr(record, "resolved_model", None)
    provider = getattr(record, "provider", None)
    mismatch = target_model_mismatch(requested, response_model)
    flags = classify_output(
        plan=plan,
        record=record,
        request_stamp=stamp,
        dossier=dossier,
        map_id=map_id,
    )
    paid = True  # real path; fake completer tests pass paid=False via caller override
    thesis = None
    if plan is not None:
        thesis = getattr(plan, "thesis", None) or getattr(plan, "strategic_thesis", None)
        if thesis is None and hasattr(plan, "model_dump"):
            dumped = plan.model_dump()
            thesis = dumped.get("thesis") or dumped.get("strategic_thesis")

    return {
        "case_id": case["case_id"],
        "logical_id": case["logical_id"],
        "phase": phase,
        "input_hash": input_hash,
        "requested_model": requested,
        "response_model": response_model,
        "response_provider": provider,
        "TARGET_MODEL_MISMATCH": mismatch,
        "fallback_served": False,
        "provider_success": bool(getattr(record, "provider_success", False)),
        "failure_class": getattr(record, "failure_class", None),
        "outcome": getattr(record, "outcome", None),
        "latency_ms": getattr(record, "latency_ms", None),
        "ttft_ms": getattr(record, "ttft_ms", None),
        "input_tokens": getattr(record, "input_tokens", None),
        "cached_tokens": getattr(record, "cached_tokens", None),
        "output_tokens": getattr(record, "output_tokens", None),
        "cost_usd": getattr(record, "cost_usd", None),
        "thesis_preview": (str(thesis)[:200] if thesis else None),
        "paid": paid,
        "status": "success" if flags["OUTPUT_CONTRACT_VALID"] else "failed",
        **flags,
    }


def model_compatibility(results: list[dict[str, Any]]) -> str:
    if not results:
        return "BLOCKED"
    mismatches = sum(1 for r in results if r.get("TARGET_MODEL_MISMATCH"))
    contract_ok = sum(1 for r in results if r.get("OUTPUT_CONTRACT_VALID"))
    if mismatches == len(results) or contract_ok == 0:
        return "BLOCKED"
    if mismatches > 0 or contract_ok < len(results):
        return "PARTIAL"
    return "FULL"
