"""Qualification-only scenario harness (raid / medical / fire / survival-pack).

Production ActionExecutor / FORBIDDEN_ROUTES still reject /incident/trigger,
pawn/edit/health, and the test-only clear-raid / injure / fire / food-deplete /
clear-manhunters / set-temperature / clear-temperature extension routes.
"""

from rimplayer.qualification.scenarios.combat_waves import run_combat_waves_scenario
from rimplayer.qualification.scenarios.driver import ScenarioDriver, ScenarioVerdict
from rimplayer.qualification.scenarios.fire import run_fire_scenario
from rimplayer.qualification.scenarios.food import run_food_scenario
from rimplayer.qualification.scenarios.medical import run_medical_scenario
from rimplayer.qualification.scenarios.power import run_power_scenario
from rimplayer.qualification.scenarios.raid import run_raid_scenario
from rimplayer.qualification.scenarios.survival_pack import run_survival_pack
from rimplayer.qualification.scenarios.temperature import run_temperature_scenario

__all__ = [
    "ScenarioDriver",
    "ScenarioVerdict",
    "run_combat_waves_scenario",
    "run_fire_scenario",
    "run_food_scenario",
    "run_medical_scenario",
    "run_power_scenario",
    "run_raid_scenario",
    "run_survival_pack",
    "run_temperature_scenario",
]
