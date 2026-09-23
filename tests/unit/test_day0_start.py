from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.day0_start import Day0StartRunner
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, LifecyclePhase
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.state import ColonyState, DerivedMetrics, ObservationProvenance, SpatialCandidate


def test_day0_does_not_reemit_work_policy() -> None:
    playbook = CrashlandedDay0(MapAnalyst())
    state = ColonyState(
        game_tick=10,
        map_id=0,
        pawns=[{
            "id": 1,
            "position": {"x": 10, "z": 10},
            "work_priorities": [
                {"work_type": "Firefighter", "is_totally_disabled": False},
                {"work_type": "Hauling", "is_totally_disabled": False},
                {"work_type": "Research", "is_totally_disabled": True},
            ],
        }],
        candidates=[
            SpatialCandidate(name="stockpile_A", cells=[{"x": 1, "y": 0, "z": 1}], valid=True, score=0.8),
            SpatialCandidate(name="farm_A", cells=[{"x": 2, "y": 0, "z": 2}], valid=False, score=0.1),
            SpatialCandidate(
                name="starter_shelter_A", cells=[{"x": 3, "y": 0, "z": 3}], valid=True, score=0.9
            ),
        ],
    )
    first = playbook.plan(state)
    second = playbook.plan(state)
    work = [item.args["body"]["work"] for item in first if item.kind == "set_work_priority"]
    assert "Firefighter" in work
    assert "Hauling" in work
    assert "Research" not in work
    assert "BedRest" not in work
    assert any(item.kind == "set_work_priority" for item in first)
    assert not any(item.kind == "set_work_priority" for item in second)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("days", "autopilot", "suite", "save_prefix"),
    [
        (1, False, "day0", "rimplayer_gate4_temperate"),
        (3, True, "autopilot", "rimplayer_gate5_temperate"),
    ],
)
async def test_day0_runner_climates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    days: int,
    autopilot: bool,
    suite: str,
    save_prefix: str,
) -> None:
    state = ColonyState(
        game_tick=100,
        map_id=0,
        paused=False,
        world_seed="backgammon",
        starting_tile="10",
        pawns=[{
            "id": 1,
            "position": {"x": 40, "z": 40},
            "work_priorities": [
                {"work_type": "Firefighter", "is_totally_disabled": False},
                {"work_type": "Hauling", "is_totally_disabled": False},
            ],
        }],
        derived=DerivedMetrics(living_colonists=3),
        things=[
            {"thing_id": 700, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": True},
            {"thing_id": 705, "def_name": "Corpse_Deer", "categories": ["CorpsesAnimal"], "is_forbidden": True},
        ],
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=100, fresh=True
        ),
        candidates=[
            SpatialCandidate(name="starter_shelter_A", cells=[{"x": 1, "y": 0, "z": 1}], valid=True, score=0.9),
            SpatialCandidate(name="stockpile_A", cells=[{"x": 2, "y": 0, "z": 2}], valid=True, score=0.8),
            SpatialCandidate(name="farm_A", cells=[{"x": 3, "y": 0, "z": 3}], valid=True, score=0.7),
        ],
    )

    class FakeTransport:
        route_counts: dict[str, int] = {}
        mutation_requests = 0
        parser_errors = 0
        max_concurrent_reads = 1

        def reset_request_stats(self) -> None:
            self.route_counts = {}
            self.mutation_requests = 0
            self.parser_errors = 0

        async def request(self, method: str, route: str, **_kwargs: object) -> object:
            from rimplayer.models import ApiEnvelope, TransportCategory, TransportResult

            data: object = []
            if route == "/api/v1/world/grid":
                data = [
                    {
                        "id": 10,
                        "biome": "TemperateForest",
                        "temperature": 16.0,
                        "rainfall": 1200.0,
                        "hilliness": "Flat",
                    },
                    {
                        "id": 20,
                        "biome": "AridShrubland",
                        "temperature": 24.0,
                        "rainfall": 200.0,
                        "hilliness": "Flat",
                    },
                    {
                        "id": 30,
                        "biome": "Tundra",
                        "temperature": -8.0,
                        "rainfall": 400.0,
                        "hilliness": "SmallHills",
                    },
                    {
                        "id": 40,
                        "biome": "Desert",
                        "temperature": 41.0,
                        "rainfall": 50.0,
                        "hilliness": "Mountainous",
                    },
                ]
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data, errors=[], warnings=[]),
            )

    class FakeCache:
        dimensions = {"width": 250, "height": 250}
        tile: dict[str, object] | None = None
        fertility: object = None
        terrain: object = None
        defs: object = None

        async def ensure(self, *_args: object, **_kwargs: object) -> None:
            return None

        def invalidate(self) -> None:
            return None

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self.world_cache = FakeCache()
            self._sse_connected = False
            self.paused = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            self.state.game_tick += 80
            self.state.observation = ObservationProvenance(
                process_pid=11,
                observed_wall_time=1.0,
                observed_game_tick=self.state.game_tick,
                fresh=True,
            )
            self.state.derived = DerivedMetrics(living_colonists=3)
            return self.state

        async def poll_config(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_construction(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_strategic(self, force: bool = False, **_kwargs: object) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

        async def start_new_colony(self, **_kwargs: object) -> ActionResult:
            return ActionResult.SUCCESS

        async def _wait_map_loaded(self, timeout: float = 180.0) -> None:
            return None

    class FakeExecutor:
        mutation_attempts = 0
        last_api_error = None
        last_response_data = None

        def __init__(self) -> None:
            from rimplayer.arbiter import IntentArbiter

            self.arbiter = IntentArbiter()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            self.mutation_attempts += 1
            if getattr(item, "kind", None) == "set_forbidden":
                body = getattr(item, "args", {}).get("body", {})
                assert body["forbidden"] is False and body["map_id"] == 0
                for row in state.things or []:
                    if row["thing_id"] in body["thing_ids"]:
                        row["is_forbidden"] = False
                return ActionResult.SUCCESS
            return ActionResult.ALREADY_SATISFIED

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

        async def save(self, executor: object, tick: int, name: str | None = None) -> str:
            return name or "saved"

        async def load(self, name: str, executor: object) -> ActionResult:
            return ActionResult.ACCEPTED_PENDING

    monkeypatch.setattr("rimplayer.day0_start.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "day0.sqlite3")
    runner = Day0StartRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        Settings(),
    )
    report = await runner.run(
        days=days,
        climates=("temperate",),
        poll_seconds=0.0,
        ticks_per_day=200,
        play_speed=3,
        autopilot=autopilot,
    )
    assert report["ok"] is True
    assert report["suite"] == suite
    assert report["ai_mode"] == "none"
    assert report["planner_invoked"] is False
    assert report["climates"]["temperate"]["ok"] is True
    assert report["climates"]["temperate"]["start_population"] == 3
    assert report["climates"]["temperate"]["save_name"] == save_prefix
    assert report["climates"]["temperate"]["forbidden_supplies_remaining"] == 0
    assert "supplies_accessible" in report["climates"]["temperate"]["completed_steps"]
    assert (state.things or [])[1]["is_forbidden"] is True
    assert report["sse_required"] is False
    ledger.close()
