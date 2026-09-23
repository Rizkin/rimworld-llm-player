from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.launcher import (
    ISOLATED_ACTIVE_MODS,
    USER_LUDEON_CONFIG,
    Launcher,
    _active_mods_from_xml,
    prepare_isolated_data,
)
from rimplayer.ledger import Ledger
from rimplayer.saves import SLOTS, SaveManager


def test_isolated_data_folder(tmp_path: Path) -> None:
    savedata = tmp_path / "rimworld_data"
    prepare_isolated_data(savedata)
    assert (savedata / "Saves").is_dir()
    assert (savedata / "Config").is_dir()
    assert "BOT_DISPOSABLE_TEST" in (savedata / "rimplayer_session.txt").read_text(encoding="utf-8")
    settings = Settings(rimworld_savedata_dir=savedata)
    launcher = Launcher(settings)
    launcher.assert_not_user_profile(savedata)
    mods = _active_mods_from_xml((savedata / "Config" / "ModsConfig.xml").read_text(encoding="utf-8"))
    assert tuple(mods) == ISOLATED_ACTIVE_MODS
    assert mods == [
        "brrainz.harmony",
        "ludeon.rimworld",
        "ludeon.rimworld.royalty",
        "ludeon.rimworld.ideology",
        "ludeon.rimworld.biotech",
        "ludeon.rimworld.anomaly",
        "redeyedev.rimapi",
        "rimplayer.bridge",
    ]


def test_prepare_isolated_data_refuses_user_profile() -> None:
    with pytest.raises(RuntimeError, match="user's normal RimWorld profile"):
        prepare_isolated_data(USER_LUDEON_CONFIG)


def test_isolated_modsconfig_rewrites_mixed_case_rimapi(tmp_path: Path) -> None:
    savedata = tmp_path / "rimworld_data"
    config = savedata / "Config"
    config.mkdir(parents=True)
    (config / "ModsConfig.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<ModsConfigData>
  <activeMods>
    <li>brrainz.harmony</li>
    <li>ludeon.rimworld</li>
    <li>ludeon.rimworld.royalty</li>
    <li>ludeon.rimworld.ideology</li>
    <li>ludeon.rimworld.biotech</li>
    <li>ludeon.rimworld.anomaly</li>
    <li>RedEyeDev.RIMAPI</li>
  </activeMods>
</ModsConfigData>
""",
        encoding="utf-8",
    )
    prepare_isolated_data(savedata)
    mods = _active_mods_from_xml((config / "ModsConfig.xml").read_text(encoding="utf-8"))
    assert mods[-2] == "redeyedev.rimapi"
    assert mods[-1] == "rimplayer.bridge"
    assert tuple(mods) == ISOLATED_ACTIVE_MODS


def test_isolated_modsconfig_rewrites_wrong_order(tmp_path: Path) -> None:
    savedata = tmp_path / "rimworld_data"
    config = savedata / "Config"
    config.mkdir(parents=True)
    (config / "ModsConfig.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<ModsConfigData>
  <activeMods>
    <li>RedEyeDev.RIMAPI</li>
    <li>brrainz.harmony</li>
    <li>ludeon.rimworld</li>
  </activeMods>
</ModsConfigData>
""",
        encoding="utf-8",
    )
    prepare_isolated_data(savedata)
    mods = _active_mods_from_xml((config / "ModsConfig.xml").read_text(encoding="utf-8"))
    assert tuple(mods) == ISOLATED_ACTIVE_MODS


def test_save_rotation_names(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "db.sqlite3")
    saves = SaveManager(ledger, savedata=tmp_path)
    names = [saves.next_name() for _ in range(4)]
    assert names == [f"rimplayer_{slot}" for slot in SLOTS]
    ledger.close()


def test_restart_limits() -> None:
    settings = Settings(max_rimworld_relaunch_attempts=3, max_load_attempts_per_save=2)
    assert settings.max_rimworld_relaunch_attempts == 3
    assert settings.max_load_attempts_per_save == 2


@pytest.mark.asyncio
async def test_save_verified_from_file_when_api_rejects(tmp_path: Path) -> None:
    from rimplayer.models import ActionResult

    class FakeExecutor:
        async def execute(self, item: object) -> ActionResult:
            path = tmp_path / "Saves" / "rimplayer_A.rws"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"rimworld-save")
            return ActionResult.REJECTED

    ledger = Ledger(tmp_path / "db.sqlite3")
    saves = SaveManager(ledger, savedata=tmp_path)
    name = await saves.save(
        FakeExecutor(), game_tick=100, name="rimplayer_A", timeout=2.0
    )  # type: ignore[arg-type]
    assert name == "rimplayer_A"
    assert saves.latest_verified() == "rimplayer_A"
    ledger.close()


@pytest.mark.asyncio
async def test_save_unverified_when_file_missing(tmp_path: Path) -> None:
    from rimplayer.models import ActionResult

    class FakeExecutor:
        async def execute(self, item: object) -> ActionResult:
            return ActionResult.REJECTED

    ledger = Ledger(tmp_path / "db.sqlite3")
    saves = SaveManager(ledger, savedata=tmp_path)
    name = await saves.save(
        FakeExecutor(), game_tick=100, name="rimplayer_A", timeout=1.5
    )  # type: ignore[arg-type]
    assert name is None
    assert saves.latest_verified() is None
    ledger.close()


def test_latest_verified_reads_existing_save_file(tmp_path: Path) -> None:
    saves_dir = tmp_path / "Saves"
    saves_dir.mkdir()
    path = saves_dir / "rimplayer_A.rws"
    path.write_bytes(b"rimworld-save")
    ledger = Ledger(tmp_path / "db.sqlite3")
    saves = SaveManager(ledger, savedata=tmp_path)
    assert saves.latest_verified() == "rimplayer_A"
    ledger.close()


@pytest.mark.asyncio
async def test_attach_or_cold_start_skips_launch_when_running(tmp_path: Path) -> None:
    from rimplayer.launcher import IsolatedSession
    from rimplayer.lifecycle import Lifecycle
    from rimplayer.models import SessionProvenance
    from rimplayer.state import ColonyState

    settings = Settings(rimworld_savedata_dir=tmp_path)
    launcher = Launcher(settings)
    session = IsolatedSession(tmp_path, SessionProvenance.BOT_DISPOSABLE_TEST)
    launched = {"n": 0}

    def create_session(
        provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST,
    ) -> IsolatedSession:
        launcher.session = session
        return session

    launcher.create_session = create_session  # type: ignore[method-assign]
    launcher.process_running = lambda _session: True  # type: ignore[method-assign]

    def fake_launch(_session: IsolatedSession, extra_args: list[str] | None = None) -> None:
        launched["n"] += 1

    launcher.launch = fake_launch  # type: ignore[method-assign]

    class FakeObserver:
        state = ColonyState()
        paused = False

        async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
            return self.state

        async def wait_until_playable(
            self,
            *,
            timeout: float = 180.0,
            lifecycle: bool = False,
            raise_on_timeout: bool = True,
        ) -> bool:
            return True

        def pause(self) -> None:
            self.paused = True

        def resume(self) -> None:
            self.paused = False

        def invalidate(self) -> None:
            self.state = ColonyState()

    class TestLife(Lifecycle):
        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    life = TestLife(None, FakeObserver(), None, launcher, None, settings)  # type: ignore[arg-type]
    got = await life.attach_or_cold_start()
    assert got is session
    assert launched["n"] == 0


@pytest.mark.asyncio
async def test_gate1_cycle_stops_without_verified_save() -> None:
    from rimplayer.launcher import IsolatedSession
    from rimplayer.lifecycle import Lifecycle
    from rimplayer.models import LifecyclePhase, SessionProvenance
    from rimplayer.state import ColonyState, DerivedMetrics

    state = ColonyState(
        derived=DerivedMetrics(living_colonists=3),
        raw_fast={"/api/v1/game/state": {"ok": True}},
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
    )

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.paused = False

        async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
            return self.state

        async def poll_strategic(self, force: bool = False, *, lifecycle: bool = False) -> ColonyState:
            return self.state

        async def poll_config(self, *, lifecycle: bool = False) -> ColonyState:
            return self.state

        def pause(self) -> None:
            self.paused = True

        def resume(self) -> None:
            self.paused = False

        def invalidate(self) -> None:
            self.state = ColonyState()

    class FakeSaves:
        async def save(self, executor: object, game_tick: int) -> None:
            return None

        def latest_verified(self) -> None:
            return None

    class FakeLauncher:
        def process_running(self, session: object) -> bool:
            return True

    class TestLife(Lifecycle):
        async def attach_or_cold_start(self, provenance: object | None = None) -> object:
            self.session = IsolatedSession(Path("."), SessionProvenance.BOT_DISPOSABLE_TEST)
            return self.session

        def classify_phase(self) -> LifecyclePhase:
            return LifecyclePhase.MAP_LOADED

    life = TestLife(None, FakeObserver(), None, FakeLauncher(), FakeSaves(), Settings())  # type: ignore[arg-type]
    report = await life.run_gate1_cycle(cycle=1)
    assert report["ok"] is False
    assert report["reason"] == "save_not_verified"
    assert report["mechanism_ok"] is False
    assert report["observers_resumed"] is True


def test_observation_provenance_rejects_other_pid() -> None:
    from rimplayer.state import ObservationProvenance

    fresh = ObservationProvenance(
        process_pid=11,
        observed_wall_time=1.0,
        observed_game_tick=100,
        fresh=True,
    )
    assert fresh.bound_to(11, min_tick=50) is True
    assert fresh.bound_to(22, min_tick=50) is False
    assert fresh.bound_to(11, min_tick=200) is False
    stale = ObservationProvenance(
        process_pid=11,
        observed_wall_time=1.0,
        observed_game_tick=100,
        fresh=False,
    )
    assert stale.bound_to(11, min_tick=0) is False


def test_configuration_accepted_requires_continuity() -> None:
    from rimplayer.lifecycle import Lifecycle

    life = Lifecycle(None, None, None, None, None, Settings())  # type: ignore[arg-type]
    before = {
        "storyteller": "Randy Random",
        "difficulty": "adventure story",
        "world_seed": "backgammon",
        "tile": "99924",
    }
    after = dict(before)
    assert life._configuration_accepted(before, after) is True
    phoebe = {**after, "storyteller": "Phoebe"}
    assert life._configuration_accepted(before, phoebe) is False
    missing_seed = {**after, "world_seed": None}
    assert life._configuration_accepted(before, missing_seed) is False
    other_seed = {**after, "world_seed": "lubricants"}
    assert life._configuration_accepted(before, other_seed) is False
    other_tile = {**after, "tile": "116177"}
    assert life._configuration_accepted(before, other_tile) is False
    medium = {**before, "difficulty": "Medium"}
    after_label = {**after, "difficulty": "Adventure Story"}
    assert life._configuration_accepted(medium, after_label) is True


def test_read_save_config_extracts_storyteller_seed_tile(tmp_path: Path) -> None:
    from rimplayer.saves import read_save_config

    path = tmp_path / "rimplayer_A.rws"
    path.write_text(
        """<?xml version="1.0"?>
<savegame>
  <meta>
    <gameVersion>1.5.4063</gameVersion>
  </meta>
  <game>
    <info>
      <startingTile>116177</startingTile>
    </info>
    <world>
      <info>
        <seedString>lubricants</seedString>
      </info>
    </world>
    <storyteller>
      <def>Phoebe</def>
      <difficulty>Medium</difficulty>
    </storyteller>
  </game>
</savegame>
""",
        encoding="utf-8",
    )
    config = read_save_config(path)
    assert config["storyteller"] == "Phoebe"
    assert config["difficulty"] == "Medium"
    assert config["difficulty_label"] == "adventure story"
    assert config["world_seed"] == "lubricants"
    assert config["starting_tile"] == "116177"
    assert config["source"] == str(path)


def test_observer_save_config_is_checkpoint_bound(tmp_path: Path) -> None:
    from rimplayer.observer import Observer
    from rimplayer.saves import save_file_fingerprint

    saves = tmp_path / "Saves"
    saves.mkdir()
    wrong = saves / "rimplayer_B.rws"
    wrong.write_text(
        "<seedString>lubricants</seedString><difficulty>Medium</difficulty>",
        encoding="utf-8",
    )
    bound = saves / "rimplayer_A.rws"
    bound.write_text(
        """<savegame><world><info><seedString>backgammon</seedString></info></world>
        <storyteller><def>Randy_Random</def><difficulty>Medium</difficulty></storyteller></savegame>""",
        encoding="utf-8",
    )
    observer = Observer(None, None, Settings(rimworld_savedata_dir=tmp_path))  # type: ignore[arg-type]
    observer._apply_save_config()
    assert observer.state.world_seed is None
    observer.bind_save_config(bound)
    observer._apply_save_config()
    assert observer.state.world_seed == "backgammon"
    assert observer.state.world_seed_source == str(bound.resolve())
    assert observer.state.difficulty == "adventure story"
    assert observer.state.difficulty_source == str(bound.resolve())
    fingerprint = save_file_fingerprint(bound)
    assert fingerprint["save_file"] == str(bound.resolve())
    assert fingerprint["save_file_size"] == bound.stat().st_size
    assert isinstance(fingerprint["save_file_hash"], str)
    assert len(fingerprint["save_file_hash"]) == 64
