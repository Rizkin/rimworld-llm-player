"""Stall black-box capture: fake window grab, zero input events."""

from __future__ import annotations

from pathlib import Path

from rimplayer.stall_incident import (
    STAGE_FILES,
    CaptureResult,
    StallIncidentRecorder,
    WindowMeta,
)


def test_stall_blackbox_fake_capture_writes_bundle(tmp_path: Path) -> None:
    events: list[str] = []

    def fake_capture(path: Path) -> CaptureResult:
        events.append(f"capture:{path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return CaptureResult(
            ok=True,
            path=path,
            meta=WindowMeta(
                pid=42,
                hwnd=99,
                title="RimWorld by Ludeon Studios",
                rect={"left": 0, "top": 0, "right": 100, "bottom": 80},
                is_rimworld=True,
            ),
        )

    recorder = StallIncidentRecorder(tmp_path / "stall_incidents", capture_fn=fake_capture)
    bundle = recorder.begin(
        run_id="run-diag",
        tick_before=187925,
        pause=True,
        speed=0,
        lifecycle_state="Playing",
        transport_health={"last_route": "/api/v1/version"},
        last_action_id="a1",
        last_verified_action_id="a0",
        latest_council_cycle=None,
        latest_needle_decision=None,
        latest_reflex_id=None,
        windows=[{"force_pause": True, "type": "Dialog_NodeTree"}],
        program_state="Playing",
    )
    assert (bundle.dir / "INCIDENT.json").is_file()
    assert (bundle.dir / STAGE_FILES["detected"]).is_file()
    incident = (bundle.dir / "INCIDENT.json").read_text(encoding="utf-8")
    assert "187925" in incident
    assert "POPUP_VISIBLE" in incident
    assert "RIMAPI" in incident

    recorder.capture_soft(1)
    recorder.capture_soft(2)
    recorder.capture_soft(3)
    recorder.capture_stage("after_strong")
    out = recorder.finish(tick_after=187925, recovered=False, reason="ENGINEERING_SIMULATION_STALLED")
    assert out is not None
    result = (out / "RESULT.json").read_text(encoding="utf-8")
    assert "STALL_VISUAL_EVIDENCE" in result
    assert '"OK"' in result
    # Fake grab only — never mouse/keyboard automation events.
    assert all(e.startswith("capture:") for e in events)
    assert not any("click" in e or "key" in e or "SendInput" in e for e in events)
    for name in STAGE_FILES.values():
        assert (out / name).is_file()


def test_non_rimworld_capture_marks_visual_failed(tmp_path: Path) -> None:
    def bad_capture(path: Path) -> CaptureResult:
        return CaptureResult(
            ok=False,
            path=None,
            meta=WindowMeta(reject_reason="rimworld_window_not_found"),
            error="rimworld_window_not_found",
        )

    recorder = StallIncidentRecorder(tmp_path / "stall_incidents", capture_fn=bad_capture)
    recorder.begin(
        run_id="run-x",
        tick_before=1,
        pause=True,
        speed=0,
        lifecycle_state="Playing",
        transport_health={},
        last_action_id=None,
        last_verified_action_id=None,
        latest_council_cycle=None,
        latest_needle_decision=None,
        latest_reflex_id=None,
        windows=[],
        program_state="Playing",
    )
    recorder.finish(tick_after=1, recovered=False, reason="ENGINEERING_SIMULATION_STALLED")
    assert recorder.last_visual_failed is True
    result = (recorder.last_incident_dir / "RESULT.json").read_text(encoding="utf-8")  # type: ignore[operator]
    assert "FAILED" in result
