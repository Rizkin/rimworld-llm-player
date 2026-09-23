from rimplayer.knowledge import Situation, load_library, select_cards, situation_from_state
from rimplayer.models import EnvironmentClass
from rimplayer.state import ColonyState, DerivedMetrics


def test_library_loads_and_selects_early_cards() -> None:
    cards = load_library()
    ids = {card.card_id for card in cards}
    assert "early_work_assignment" in ids
    assert "medical_triage" in ids
    chosen = select_cards(
        cards,
        Situation(
            day=1,
            population=3,
            food_days=2.0,
            temperature=18.0,
            hostile=False,
            bleeding=False,
            environments=frozenset({EnvironmentClass.TEMPERATE.value}),
        ),
    )
    chosen_ids = {card.card_id for card in chosen}
    assert "early_work_assignment" in chosen_ids
    assert "medical_triage" not in chosen_ids
    assert "combat_standdown" not in chosen_ids
    assert "scenario_crashlanded" in chosen_ids
    assert all("POST /" not in principle for card in chosen for principle in card.principles)


def test_bleeding_and_cold_select_matching_cards() -> None:
    cards = load_library()
    chosen = select_cards(
        cards,
        Situation(
            day=1,
            population=3,
            food_days=1.0,
            temperature=-20.0,
            hostile=True,
            bleeding=True,
            environments=frozenset({EnvironmentClass.COLD.value}),
        ),
        limit=20,
    )
    ids = {card.card_id for card in chosen}
    assert "medical_triage" in ids
    assert "combat_standdown" in ids
    assert "scenario_cold" in ids


def test_situation_from_state_uses_derived_flags() -> None:
    state = ColonyState(
        day=2,
        weather={"temperature": 4},
        environment=[EnvironmentClass.ARID],
        derived=DerivedMetrics(living_colonists=3, food_days=1.2, hostile_presence=False, bleeding_count=0),
    )
    situation = situation_from_state(state)
    assert situation.temperature == 4
    assert "ARID" in situation.environments
    cards = select_cards(load_library(), situation, limit=20)
    assert "scenario_arid" in {card.card_id for card in cards}
