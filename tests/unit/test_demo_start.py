import os
from pathlib import Path

from rimplayer.demo_start import newest_seeded_save, should_start_new_colony


def test_living_colony_is_continued() -> None:
    assert should_start_new_colony(playable=True, living_colonists=3) is False


def test_menu_or_wipe_starts_fresh() -> None:
    assert should_start_new_colony(playable=False, living_colonists=0) is True
    assert should_start_new_colony(playable=True, living_colonists=0) is True


def test_newest_seeded_save_reads_seed_string(tmp_path: Path) -> None:
    older = tmp_path / "old.rws"
    newer = tmp_path / "new.rws"
    older.write_text("<seedString>oldseed</seedString>", encoding="utf-8")
    newer.write_text("<seedString>newseed</seedString>", encoding="utf-8")
    os.utime(older, (1, 1))
    os.utime(newer, (2, 2))
    assert newest_seeded_save(tmp_path) == newer


def test_max_days_counts_forward_from_the_attached_day() -> None:
    from rimplayer.demo_start import played_requested_days

    assert played_requested_days(day=10, start_day=10, max_days=2) is False
    assert played_requested_days(day=12, start_day=10, max_days=2) is True
