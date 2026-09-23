"""Report whether Needle is a real local model, the heuristic stand-in, or missing."""

from __future__ import annotations

from typing import Any

from rimplayer.strategy.models import NeedleRuntimeKind

REAL_LOCAL_AI_16L = "REAL_LOCAL_AI_16L"
REAL_LOCAL_AI_20L_FALLBACK = "REAL_LOCAL_AI_20L_FALLBACK"
HEURISTIC_FALLBACK = "HEURISTIC_FALLBACK"


def active_runtime_label(*, runtime_kind: str, loaded_layers: int | None) -> str:
    """Report the archive that loaded. A 20-layer file is never labeled 16L."""
    if loaded_layers == 16:
        return REAL_LOCAL_AI_16L
    if loaded_layers == 20:
        return REAL_LOCAL_AI_20L_FALLBACK
    if runtime_kind in {
        NeedleRuntimeKind.HEURISTIC.value,
        HEURISTIC_FALLBACK,
        "HEURISTIC",
    }:
        return HEURISTIC_FALLBACK
    return runtime_kind


def classify_needle_runtime(runtime: Any) -> NeedleRuntimeKind:
    if runtime is None:
        return NeedleRuntimeKind.UNAVAILABLE
    kind = getattr(runtime, "runtime_kind", None)
    if kind == NeedleRuntimeKind.REAL_LOCAL_AI or kind == NeedleRuntimeKind.REAL_LOCAL_AI.value:
        return NeedleRuntimeKind.REAL_LOCAL_AI
    if type(runtime).__name__ == "HeuristicNeedleRuntime":
        return NeedleRuntimeKind.HEURISTIC
    if kind == NeedleRuntimeKind.HEURISTIC or kind == NeedleRuntimeKind.HEURISTIC.value:
        return NeedleRuntimeKind.HEURISTIC
    return NeedleRuntimeKind.UNAVAILABLE


def runtime_status_label(runtime: Any) -> str:
    """Distinct production label for the archive bound at process init."""
    if runtime is None:
        return NeedleRuntimeKind.UNAVAILABLE.value
    layers = getattr(runtime, "loaded_layers", None)
    kind = getattr(runtime, "runtime_kind", None)
    if kind == NeedleRuntimeKind.HEURISTIC or kind == NeedleRuntimeKind.HEURISTIC.value:
        return HEURISTIC_FALLBACK
    if type(runtime).__name__ == "HeuristicNeedleRuntime":
        return HEURISTIC_FALLBACK
    return active_runtime_label(
        runtime_kind=str(kind.value if isinstance(kind, NeedleRuntimeKind) else kind or ""),
        loaded_layers=layers if isinstance(layers, int) else None,
    )


def counts_as_real_local(label: str) -> bool:
    return label in {
        NeedleRuntimeKind.REAL_LOCAL_AI.value,
        REAL_LOCAL_AI_16L,
        REAL_LOCAL_AI_20L_FALLBACK,
    }
