import json

import pytest
from pydantic import ValidationError

from rimplayer.planner.commander_client import _parse_plan
from rimplayer.strategy.commander import conservative_continuity
from rimplayer.strategy.models import ConstraintCode


def test_invalid_commander_shape_is_rejected_without_inventing_fields() -> None:
    sample = conservative_continuity(start_day=10, epoch_length_days=1, epoch_id="epoch-live")
    payload = sample.model_dump(mode="json")
    payload["fallback"] = None
    payload["hard_constraints"] = [
        {"code": "NO_RECRUIT_UNTIL_FOOD", "statement": "No recruits until food recovers."},
        {"code": "CRITICAL_FOOD_WATCH", "statement": "Watch the food buffer."},
        {"code": "INVENT_A_GOD_MODE", "statement": "This code is not a constraint."},
    ]
    payload["previous_epoch_review"] = "Tick ended with two colonists."
    payload["lessons"] = ["Hold food before expansion."]
    payload["risk_register"] = [
        {
            "risk_id": "food-collapse",
            "description": "Food days are thin.",
            "mitigation": "Cook before other work.",
        }
    ]
    with pytest.raises(ValidationError):
        _parse_plan(json.dumps(payload), model="~deepseek/deepseek-flash-latest")


def test_enum_capitalization_is_safe_normalization() -> None:
    sample = conservative_continuity(start_day=10, epoch_length_days=1, epoch_id="epoch-live")
    payload = sample.model_dump(mode="json")
    payload["hard_constraints"][0]["code"] = ConstraintCode.NO_RECRUIT.value.lower()
    plan = _parse_plan(json.dumps(payload), model="~deepseek/deepseek-flash-latest")
    assert plan.hard_constraints[0].code == ConstraintCode.NO_RECRUIT
