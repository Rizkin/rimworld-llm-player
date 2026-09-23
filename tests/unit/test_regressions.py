from __future__ import annotations

from rimplayer.models import EngineeringFailure
from rimplayer.regressions import SCENARIOS, evaluate_catalog, evaluate_scenario


def test_regression_catalog_matches_expected_classifications() -> None:
    summary = evaluate_catalog()
    assert summary["missing_failure_classes"] == []
    assert summary["failed"] == []
    assert summary["ok"] is True
    assert summary["count"] == len(SCENARIOS)
    assert summary["passed"] == len(SCENARIOS)


def test_every_engineering_failure_has_a_scenario() -> None:
    covered = {item.expected_failure for item in SCENARIOS if item.expected_failure}
    assert covered == {item.value for item in EngineeringFailure}


def test_continue_play_scenarios_are_not_unclassified() -> None:
    for scenario in SCENARIOS:
        row = evaluate_scenario(scenario)
        assert row["unclassified"] is False
        if scenario.continue_play and not scenario.ended:
            assert row["actual_ended"] is False
