from __future__ import annotations

from pathlib import Path

from rimplayer.ledger import Ledger


def test_timeline_invalidation(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "db.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    timeline = ledger.start_timeline(run_id)
    ledger.add_pending(
        intent_id="a1",
        run_id=run_id,
        timeline_id=timeline,
        kind="goto",
        semantic="goto",
        args={},
        created_game_tick=10,
        deadline_game_tick=100,
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=10,
        route="needle",
        proposal={"tool": "delay_expansion"},
        confidence=0.2,
        result="pending",
    )
    ledger.invalidate_future_state(timeline)
    pending = ledger.list_pending(timeline)
    assert pending == []
    new_timeline = ledger.start_timeline(run_id, parent_timeline_id=timeline, save_name="rimplayer_A")
    assert new_timeline != timeline
    ledger.close()
