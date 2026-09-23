from rimplayer.planner.needle import HeuristicNeedleRuntime, needle_turn_to_payload
from rimplayer.strategy.needle_runtime import (
    HEURISTIC_FALLBACK,
    REAL_LOCAL_AI_16L,
    REAL_LOCAL_AI_20L_FALLBACK,
    active_runtime_label,
    classify_needle_runtime,
    runtime_status_label,
)


def test_complete_payload_keeps_function_calls_only() -> None:
    payload = needle_turn_to_payload(
        {
            "function_calls": [{"name": "increase_meal_production", "arguments": {}}],
            "reasoning": "long hidden text " * 20,
            "confidence": 0.9,
        }
    )
    assert payload["tools"][0]["tool"] == "increase_meal_production"
    assert len(payload["tools"][0]["rationale"]) <= 240
    assert payload["escalate"] is False


def test_empty_needle_call_escalates() -> None:
    payload = needle_turn_to_payload({"function_calls": [], "confidence": 0.2})
    assert payload["tools"] == []
    assert payload["escalation_reason"] == "needle_empty_call"


def test_failed_needle_import_uses_the_heuristic(monkeypatch: object) -> None:
    import rimplayer.planner.needle as needle_mod
    from rimplayer.config import Settings

    def _missing(name: str) -> object:
        raise ImportError(name)

    monkeypatch.setattr(needle_mod.importlib, "import_module", _missing)  # type: ignore[attr-defined]
    runtime = needle_mod.load_needle_runtime(Settings(needle_enabled=True))
    assert isinstance(runtime, HeuristicNeedleRuntime)
    assert runtime_status_label(runtime) == HEURISTIC_FALLBACK


def test_runtime_kinds_stay_distinct() -> None:
    assert classify_needle_runtime(HeuristicNeedleRuntime()) == "HEURISTIC"
    assert classify_needle_runtime(None) == "UNAVAILABLE"
    assert active_runtime_label(runtime_kind="REAL_LOCAL_AI", loaded_layers=16) == REAL_LOCAL_AI_16L
    assert active_runtime_label(runtime_kind="REAL_LOCAL_AI", loaded_layers=20) == REAL_LOCAL_AI_20L_FALLBACK

    class _Real:
        runtime_kind = "REAL_LOCAL_AI"
        loaded_layers = 16

    assert classify_needle_runtime(_Real()) == "REAL_LOCAL_AI"
    assert runtime_status_label(_Real()) == REAL_LOCAL_AI_16L
