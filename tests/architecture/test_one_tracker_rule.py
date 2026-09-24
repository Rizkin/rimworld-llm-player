"""One-tracker rule: only README.md + PROJECT_STATE.md are root dynamic trackers."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

ALLOWED_ROOT_DYNAMIC = frozenset({"README.md", "PROJECT_STATE.md"})

# Static technical docs may remain at root; these are not living campaign trackers.
ALLOWED_ROOT_STATIC = frozenset(
    {
        "DASHBOARD_SPEC.md",
        "UI_REDESIGN_NOTES.md",
    }
)

FORBIDDEN_EXACT = frozenset(
    {
        "STATUS.md",
        "CHECKLIST.md",
        "ERROR_LOG.md",
        "ROADMAP_CURRENT.md",
        "STATE_OF_PLAY.md",
        "IMPLEMENTATION_STATUS.md",
        "QUALIFICATION_MATRIX.md",
        "PLAN.md",
        "CAPABILITY_MATRIX.md",
        "NEEDLE_TOOL_MATRIX.md",
        "RimWorld_AFk_LLM_Player_PLAN.md",
    }
)

FORBIDDEN_PREFIX = (
    re.compile(r"^STATUS", re.I),
    re.compile(r"^CHECKLIST", re.I),
    re.compile(r"^ERROR_LOG", re.I),
    re.compile(r"^ROADMAP_CURRENT", re.I),
    re.compile(r"^STATE_OF_PLAY", re.I),
    re.compile(r"^IMPLEMENTATION_STATUS", re.I),
)


def test_project_state_exists() -> None:
    assert (ROOT / "PROJECT_STATE.md").is_file()
    assert (ROOT / "README.md").is_file()


def test_no_forbidden_root_living_trackers() -> None:
    offenders: list[str] = []
    for path in sorted(ROOT.glob("*.md")):
        name = path.name
        if name in FORBIDDEN_EXACT:
            offenders.append(name)
            continue
        if name in ALLOWED_ROOT_DYNAMIC or name in ALLOWED_ROOT_STATIC:
            continue
        for pat in FORBIDDEN_PREFIX:
            if pat.search(name):
                offenders.append(name)
                break
    assert offenders == [], f"forbidden root trackers: {offenders}"


def test_archived_trackers_have_banner() -> None:
    tracking = ROOT / "archive" / "pre_pod" / "2026-09-24" / "docs" / "tracking"
    assert tracking.is_dir()
    banners_ok: list[str] = []
    for path in sorted(tracking.glob("*.md")):
        first = path.read_text(encoding="utf-8").splitlines()[0]
        if "ARCHIVED TRACKER" not in first or "PROJECT_STATE.md" not in first:
            banners_ok.append(path.name)
    assert banners_ok == [], f"missing archive banner: {banners_ok}"


def test_readme_points_at_project_state() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "PROJECT_STATE.md" in text
    # Must not re-introduce living tracker links as primary status.
    assert "IMPLEMENTATION_STATUS.md" not in text
    assert "ERROR_LOG.md" not in text
    assert "CHECKLIST.md" not in text
