import json
from pathlib import Path

from rimplayer.capability_catalog import build_catalogue, evidence_certification, load_endpoint_dump


def test_evidence_marks_observed_routes_and_never_pass(tmp_path: Path) -> None:
    dump = Path("artifacts/rimapi_live/endpoints.json")
    catalogue = build_catalogue(load_endpoint_dump(dump), source=str(dump))
    live = tmp_path / "rimapi_live"
    live.mkdir()
    (live / "sample.json").write_text(
        json.dumps({"route_counts": {"/api/v1/things/set-forbidden": 2, "/api/v1/game/speed": 0}}),
        encoding="utf-8",
    )
    (live / "endpoints.json").write_text(
        json.dumps([{"method": "POST", "path": "/api/v1/game/quit"}]),
        encoding="utf-8",
    )
    cert = evidence_certification(catalogue, tmp_path)
    by_semantic = {row["semantic"]: row["status"] for row in cert["actions"]}
    assert by_semantic["set_forbidden"] == "OBSERVED"
    assert by_semantic["quit_game"] == "NOT_TESTABLE"
    assert "PASS" not in by_semantic.values()
