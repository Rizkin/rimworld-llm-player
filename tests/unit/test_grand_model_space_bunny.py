"""Space Bunny retirement + historical harness helpers (no OpenRouter)."""

from __future__ import annotations

from pathlib import Path

from tools.grand_model_space_bunny import (
    DISCOVERED_BASELINE,
    HISTORICAL_BLOCKED_MODEL,
    RETIRED,
    TARGET_MODEL,
)
from tools.grand_model_space_bunny.harness import (
    request_has_model_fallback_chain,
    space_bunny_family,
    target_model_mismatch,
)
from tools.grand_model_space_bunny.run import main as space_bunny_main

from rimplayer.config import Settings
from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL
from rimplayer.strategy.commander import COMMANDER_MODEL


def test_space_bunny_retired_and_grand_is_sol_pro() -> None:
    assert RETIRED is True
    assert TARGET_MODEL == "openai/gpt-5.6-sol-pro"
    assert DISCOVERED_BASELINE == "openai/gpt-5.6-sol-pro"
    assert GRAND_STRATEGY_MODEL == "openai/gpt-5.6-sol-pro"
    assert Settings.model_fields["grand_strategy_model"].default == "openai/gpt-5.6-sol-pro"
    assert Settings().grand_strategy_model == "openai/gpt-5.6-sol-pro"
    assert HISTORICAL_BLOCKED_MODEL == "stealth/space-bunny-alpha"
    assert Settings.model_fields["commander_model"].default == COMMANDER_MODEL
    assert Settings.model_fields["openrouter_model"].default == "qwen/qwen3.7-flash"


def test_retired_harness_refuses_to_run() -> None:
    assert space_bunny_main() == 2


def test_space_bunny_family_never_accepted_as_target() -> None:
    assert space_bunny_family(HISTORICAL_BLOCKED_MODEL) is True
    assert target_model_mismatch(HISTORICAL_BLOCKED_MODEL, HISTORICAL_BLOCKED_MODEL) is True
    assert target_model_mismatch(TARGET_MODEL, TARGET_MODEL) is False
    assert target_model_mismatch(TARGET_MODEL, "openai/gpt-5.6-sol-pro") is False


def test_no_model_fallback_in_grand_request_body() -> None:
    from rimplayer.grand_strategy.client import grand_request_body
    from rimplayer.grand_strategy.dossier import build_dossier
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.strategy.models import PersonalityPreset
    from rimplayer.strategy.profiles import preset_profile

    state = ColonyState(game_tick=0, day=0, map_id=0, paused=False, pawns=[], resources={})
    state.derived = compute_derived(state)
    dossier = build_dossier(
        run_id="t",
        timeline_id="tl",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2.0),
    )
    body = grand_request_body(model=TARGET_MODEL, dossier=dossier, grand_days=10, epoch_days=2)
    assert body["model"] == TARGET_MODEL
    assert "models" not in body
    assert request_has_model_fallback_chain(body) is False


def test_frozen_space_bunny_evidence_preserved() -> None:
    root = Path("artifacts/grand_model_space_bunny_01/20260924T152718Z")
    assert (root / "FROZEN.json").is_file()
    assert (root / "MODEL_COMPATIBILITY_BLOCKER.json").is_file()
    assert (root / "SPACE_BUNNY_01_REPORT.md").is_file()
