"""Backward-compatible Needle tool catalogue facade over the semantic registry."""

from __future__ import annotations

from rimplayer.planner.semantic_registry import (
    all_tool_names,
    needle_catalogue_definitions,
    presented_eligible_count,
    presented_eligible_names,
    registry_size,
    tool_definitions,
)
from rimplayer.planner.state import ToolDefinition

# Full registered vocabulary (includes unrouted stubs). Not the live Needle catalogue.
SEMANTIC_TOOLS: list[ToolDefinition] = tool_definitions()

# Native Needle tools= / presented catalogue: routed + complete path only.
NEEDLE_CATALOGUE_TOOLS: list[ToolDefinition] = needle_catalogue_definitions()

FORBIDDEN_MODEL_TOOLS = frozenset(
    {
        "draft pawn",
        "Goto",
        "equip",
        "tend",
        "create blueprint",
        "create zone",
        "raw work priority mutations",
        "save/load",
        "close windows",
        "raw RIMAPI",
        "build_wall_at",
        "draft_pawn",
        "set_pawn_work_priority",
        "move_pawn",
        "create_zone",
    }
)


def tool_names() -> list[str]:
    return all_tool_names()


def registry_tool_count() -> int:
    return registry_size()


def needle_catalogue_tool_count() -> int:
    return presented_eligible_count()


def needle_catalogue_tool_names() -> list[str]:
    return presented_eligible_names()
