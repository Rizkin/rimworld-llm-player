from __future__ import annotations

from enum import StrEnum

GAME_TICKS_PER_HOUR = 2500
GAME_TICKS_PER_DAY = 60000


class Domain(StrEnum):
    FOOD = "FOOD"
    MEDICAL = "MEDICAL"
    POPULATION = "POPULATION"
    WORKFORCE = "WORKFORCE"
    LOGISTICS = "LOGISTICS"
    RESEARCH = "RESEARCH"
    TEMPERATURE = "TEMPERATURE"
    HOSTILES = "HOSTILES"
    FIRE = "FIRE"
    POWER = "POWER"
    ALERTS = "ALERTS"
    COMMITMENTS = "COMMITMENTS"


COMMITMENT_DOMAINS: frozenset[Domain] = frozenset(
    {
        Domain.FOOD,
        Domain.MEDICAL,
        Domain.POPULATION,
        Domain.WORKFORCE,
        Domain.LOGISTICS,
        Domain.RESEARCH,
    }
)


def hours_to_ticks(hours: float) -> int:
    return int(round(hours * GAME_TICKS_PER_HOUR))
