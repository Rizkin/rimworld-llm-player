"""Strict DTOs for combat-waves setup/cleanup (qualification-only).

Coordinator may promote ClearManhuntersRequest into scenarios/dto.py.
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, StrictInt, StrictStr

from rimplayer.models import StrictDto


class ClearManhuntersRequest(StrictDto):
    """Test-only body for POST /api/extensions/rimplayer-test/clear-manhunters.

    Empty id lists mean clear all manhunter mental-state pawns on the map.
    Not an ActionExecutor / production allowlist mutation.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    pawn_thing_ids: list[StrictStr] = Field(default_factory=list)
    pawn_ids: list[StrictInt] = Field(default_factory=list)

    def to_rimapi_body(self) -> dict[str, Any]:
        return {
            "map_id": int(self.map_id),
            "pawn_thing_ids": list(self.pawn_thing_ids),
            "pawn_ids": list(self.pawn_ids),
        }
