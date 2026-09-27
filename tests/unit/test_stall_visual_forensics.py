"""STALL-VISUAL-FORENSICS-01 offline matrix."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import Lifecycle
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.stall_incident import (
    FORENSIC_OFFSETS_S,
    VISUAL_CLASS_PENDING,
    CaptureResult,
    WindowMeta,
    capture_forensic_sequence,
    classify_machine_state,
    write_stall_log_tail,
)
from rimplayer.state import ColonyState


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


def _fake_png(path: Path, *, width: int = 200, height: int = 150) -> CaptureResult:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Minimal PNG signature + IHDR-sized stub bytes for sha/size checks.
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    return CaptureResult(
        ok=True,
        path=path,
        meta=WindowMeta(
            pid=1,
            hwnd=2,
            title="RimWorld by Ludeon Studios",
            rect={"left": 0, "top": 0, "right": width, "bottom": height},
            is_rimworld=True,
            is_iconic=False,
            is_foreground=True,
        ),
        capture_method="PrintWindow",
        capture_started_monotonic=0.0,
        capture_finished_monotonic=0.01,
        png_sha256="abc",
        png_width=width,
        png_height=height,
        png_bytes=72,
    )


@pytest.mark.asyncio
async def test_forensic_absolute_offsets_not_cumulative_17s(tmp_path: Path) -> None:
    clock = FakeClock(100.0)
    sleeps: list[float] = []

    async def sleeper(dt: float) -> None:
        sleeps.append(dt)
        clock.advance(dt)

    async def snap() -> dict[str, Any]:
        return {
            "program_state": "Playing",
            "living_colonists": 3,
            "windows": [],
            "pause_owner": None,
        }

    def grab(path: Path) -> CaptureResult:
        return _fake_png(path)

    seq = await capture_forensic_sequence(
        tmp_path,
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=200.0,
        monotonic_clock=clock,
        snapshot_fn=snap,
        capture_fn=grab,
        sleep_fn=sleeper,
    )
    assert seq["FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"] is False
    assert [f["offset_s"] for f in seq["frames"]] == list(FORENSIC_OFFSETS_S)
    # Absolute T+10 from sequence_start — wall advance ~10s, not 0+2+5+10=17.
    assert clock.t - 100.0 == pytest.approx(10.0, abs=0.2)
    assert sum(sleeps) == pytest.approx(10.0, abs=0.2)
    assert seq["frames"][-1]["alias"] == "pre_recovery"
    assert seq["frames"][-1]["filename"] == "seq_t10.png"
    assert not (tmp_path / "05_PRE_RECOVERY.png").exists()
    assert seq["visual_class"] == VISUAL_CLASS_PENDING
    assert seq["IMAGE_ANALYSIS_PERFORMED"] is False
    for frame in seq["frames"]:
        assert frame["visual_class"] == VISUAL_CLASS_PENDING
        assert "VISIBLE_" not in frame["machine_class"]
        assert "capture_snapshot_skew_ms" in frame
        assert frame["png_sha256"]
        assert frame["capture_method"] in {"PrintWindow", "BitBlt", "FAILED"}
        sidecar = tmp_path / f"{frame['filename']}.json"
        assert sidecar.is_file()


@pytest.mark.asyncio
async def test_forensic_truncates_on_tight_deadline(tmp_path: Path) -> None:
    clock = FakeClock(0.0)

    async def sleeper(dt: float) -> None:
        clock.advance(dt)

    async def snap() -> dict[str, Any]:
        return {"program_state": "Playing", "living_colonists": 1, "windows": []}

    seq = await capture_forensic_sequence(
        tmp_path,
        progress_origin_monotonic=-100.0,
        global_deadline_monotonic=3.0,  # only room for T+0 and maybe T+2
        monotonic_clock=clock,
        snapshot_fn=snap,
        capture_fn=_fake_png,
        sleep_fn=sleeper,
    )
    assert seq["FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"] is True
    offsets = [f["offset_s"] for f in seq["frames"]]
    assert 10 not in offsets
    assert offsets  # at least T+0 attempted when budget allows
    assert max(offsets) < 10


def test_machine_class_rules_no_visible_star() -> None:
    cls, conf = classify_machine_state(
        capture_ok=False,
        capture_method="FAILED",
        window_iconic=None,
        window_offscreen=None,
        png_width=None,
        png_height=None,
        png_bytes=None,
        program_state="Playing",
        living_colonists=3,
        windows=[],
    )
    assert cls == "WINDOW_NOT_CAPTURABLE"
    assert conf == "WEAK"

    cls, conf = classify_machine_state(
        capture_ok=True,
        capture_method="PrintWindow",
        window_iconic=True,
        window_offscreen=False,
        png_width=800,
        png_height=600,
        png_bytes=100_000,
        program_state="Playing",
        living_colonists=3,
        windows=[],
    )
    assert cls == "WINDOW_NOT_CAPTURABLE"

    cls, _ = classify_machine_state(
        capture_ok=True,
        capture_method="PrintWindow",
        window_iconic=False,
        window_offscreen=False,
        png_width=800,
        png_height=600,
        png_bytes=100_000,
        program_state="GameOver",
        living_colonists=0,
        windows=[],
    )
    assert cls == "API_GAME_OVER_SIGNAL"

    cls, _ = classify_machine_state(
        capture_ok=True,
        capture_method="PrintWindow",
        window_iconic=False,
        window_offscreen=False,
        png_width=800,
        png_height=600,
        png_bytes=100_000,
        program_state="Playing",
        living_colonists=0,
        windows=[],
    )
    assert cls == "ZERO_LIVING_COLONISTS"

    cls, _ = classify_machine_state(
        capture_ok=True,
        capture_method="PrintWindow",
        window_iconic=False,
        window_offscreen=False,
        png_width=800,
        png_height=600,
        png_bytes=100_000,
        program_state="Playing",
        living_colonists=2,
        windows=[{"force_pause": True, "type": "Dialog_NodeTree"}],
    )
    assert cls == "RIMAPI_FORCE_PAUSE_WINDOW"

    cls, conf = classify_machine_state(
        capture_ok=True,
        capture_method="PrintWindow",
        window_iconic=False,
        window_offscreen=False,
        png_width=800,
        png_height=600,
        png_bytes=100_000,
        program_state="Playing",
        living_colonists=2,
        windows=[],
    )
    assert cls == "API_PLAYING_NO_FORCE_PAUSE"
    assert conf == "OK"
    assert "VISIBLE_" not in cls


def test_log_tail_soft_fail(tmp_path: Path) -> None:
    dest = tmp_path / "LOG_TAIL.txt"
    meta = write_stall_log_tail(dest, controller_log=tmp_path / "missing_controller.log")
    assert dest.is_file()
    text = dest.read_text(encoding="utf-8")
    assert "Player.log" in text
    assert "soft-fail" in text or "missing" in text.lower()
    assert isinstance(meta["player_log_found"], bool)


@pytest.mark.asyncio
async def test_watchdog_only_skips_forensics_unbound() -> None:
    """Forensics requires bound T0+deadline; unbound (watchdog-only) → no-op."""
    life = Lifecycle(
        SimpleNamespace(
            queue_health=RimApiQueueHealth(backoff_seconds=0.0),
            lifecycle_exclusive=False,
        ),  # type: ignore[arg-type]
        SimpleNamespace(
            state=ColonyState(game_tick=10, paused=True, speed=0, windows=[]),
            poll_fast=AsyncMock(
                return_value=ColonyState(game_tick=10, paused=True, speed=0, windows=[])
            ),
        ),  # type: ignore[arg-type]
        SimpleNamespace(context=SimpleNamespace(pause_owner=None, pause_lease=None)),  # type: ignore[arg-type]
        SimpleNamespace(process_running=lambda _s: True),  # type: ignore[arg-type]
        SimpleNamespace(latest_verified=lambda: "save"),  # type: ignore[arg-type]
    )
    life.stall_recorder = None
    assert life._progress_origin_monotonic is None
    out = await life.run_stall_visual_forensics()
    assert out is None


@pytest.mark.asyncio
async def test_diagnose_bound_runs_forensics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock(50.0)
    monkeypatch.setattr(
        "rimplayer.lifecycle.inspect_rimworld_window_state",
        lambda: {
            "pid": 1,
            "hwnd": 2,
            "title": "RimWorld",
            "rect": {"left": 0, "top": 0, "right": 200, "bottom": 150},
            "is_rimworld": True,
            "reject_reason": None,
            "window_iconic": False,
            "window_foreground": True,
            "window_offscreen": False,
            "run_in_background": False,
        },
    )
    transport = SimpleNamespace(
        queue_health=RimApiQueueHealth(backoff_seconds=0.0),
        lifecycle_exclusive=False,
        last_method="GET",
        last_route="/api/v1/version",
    )
    observer = SimpleNamespace(
        state=ColonyState(
            game_tick=99,
            paused=True,
            speed=0,
            raw_fast={"/api/v1/game/state": {"program_state": "Playing"}},
            windows=[],
        ),
        poll_fast=AsyncMock(
            return_value=ColonyState(
                game_tick=99,
                paused=True,
                speed=0,
                raw_fast={"/api/v1/game/state": {"program_state": "Playing"}},
                windows=[],
            )
        ),
    )
    settings = SimpleNamespace(artifacts_dir=tmp_path)
    life = Lifecycle(
        transport,  # type: ignore[arg-type]
        observer,  # type: ignore[arg-type]
        SimpleNamespace(context=SimpleNamespace(pause_owner=None, pause_lease=None)),  # type: ignore[arg-type]
        SimpleNamespace(process_running=lambda _s: True),  # type: ignore[arg-type]
        SimpleNamespace(latest_verified=lambda: "save"),  # type: ignore[arg-type]
        settings=settings,  # type: ignore[arg-type]
        monotonic_clock=clock,
    )
    assert life.stall_recorder is not None
    life.stall_recorder.capture_fn = _fake_png
    life.bind_progress_deadline(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=70.0,  # room for full 0/2/5/10 sequence from t=50
        detector_timing={"test": True},
    )
    bound_origin = life._progress_origin_monotonic
    bound_deadline = life._global_deadline_monotonic

    async def sleeper(dt: float) -> None:
        clock.advance(dt)

    monkeypatch.setattr("rimplayer.stall_incident.asyncio.sleep", sleeper)
    seq = await life.run_stall_visual_forensics()
    assert seq is not None
    assert seq["FORENSIC_SEQUENCE_TRUNCATED_DEADLINE"] is False
    assert len(seq["frames"]) == 4
    # T0 unchanged by forensics.
    assert life._progress_origin_monotonic == bound_origin
    assert life._global_deadline_monotonic == bound_deadline
    assert life.stall_recorder.active is not None
    assert (life.stall_recorder.active.dir / "VISUAL_SEQUENCE.json").is_file()
    assert (life.stall_recorder.active.dir / "LOG_TAIL.txt").is_file()
    assert (life.stall_recorder.active.dir / "seq_t10.png").is_file()
    body = (life.stall_recorder.active.dir / "VISUAL_SEQUENCE.json").read_text(
        encoding="utf-8"
    )
    assert "PENDING_IMAGE_ANALYSIS" in body
    assert "VISIBLE_" not in body or "VISIBLE_" not in json.loads(body).get(
        "machine_class", ""
    )
    assert "MAP_VISIBLE_NO_POPUP" not in body


@pytest.mark.asyncio
async def test_snapshot_error_does_not_hang(tmp_path: Path) -> None:
    clock = FakeClock(0.0)

    async def sleeper(dt: float) -> None:
        clock.advance(dt)

    async def hang_snap() -> dict[str, Any]:
        await asyncio.sleep(60)
        return {}

    seq = await capture_forensic_sequence(
        tmp_path,
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=30.0,
        monotonic_clock=clock,
        snapshot_fn=hang_snap,
        capture_fn=_fake_png,
        sleep_fn=sleeper,
        snapshot_timeout_s=0.05,
        offsets=(0,),
    )
    assert seq["frames"]
    assert seq["frames"][0]["snapshot_error"]
    assert "VISIBLE_" not in json.dumps(seq)
