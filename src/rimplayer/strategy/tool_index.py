"""Catalogue hash beside the Needle tool index. Does not load Needle or call RIMAPI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

# cactus-needle 3.0.4 Needle.__init__ accepts this keyword. Embeddings are not built here.
TOOL_INDEX_API_PARAMETER = "tool_index_path"


class ToolIndexStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index_path: str
    catalogue_sha256: str
    sidecar_path: str
    discarded_stale: bool
    api_parameter: str
    native_configured: bool


def catalogue_sha256(schemas: list[dict[str, object]]) -> str:
    blob = json.dumps(schemas, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def ensure_tool_index(index_path: Path, schemas: list[dict[str, object]]) -> ToolIndexStatus:
    """Persist the catalogue hash. Delete a stale index file. Do not build embeddings."""
    digest = catalogue_sha256(schemas)
    sidecar = Path(str(index_path) + ".sha256")
    previous = sidecar.read_text(encoding="utf-8").strip() if sidecar.is_file() else ""
    mismatch = previous != digest
    discarded = False
    if mismatch and index_path.is_file():
        index_path.unlink()
        discarded = True
    if mismatch or not sidecar.is_file():
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(digest + "\n", encoding="utf-8")
    ready = index_path.is_file() and not mismatch
    return ToolIndexStatus(
        index_path=str(index_path),
        catalogue_sha256=digest,
        sidecar_path=str(sidecar),
        discarded_stale=discarded,
        api_parameter=TOOL_INDEX_API_PARAMETER,
        native_configured=ready,
    )
