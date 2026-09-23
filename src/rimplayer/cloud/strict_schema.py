"""Azure / OpenAI structured-output schema preparation.

Every object property must appear in that object's required array.
Optional Python fields become required-but-nullable (anyOf with null).
additionalProperties is always false on objects.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

MAX_NESTING_DEPTH = 5
MAX_TOTAL_PROPERTIES = 100
UNSUPPORTED_KEYWORDS = frozenset(
    {
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minimum",
        "maximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
    }
)


class ProviderSchemaError(ValueError):
    """Raised when a schema cannot be made compatible with Azure structured outputs."""


def make_provider_strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-copied schema that satisfies Azure's required-all-properties rule."""
    root = copy.deepcopy(schema)
    defs = root.get("$defs")
    if isinstance(defs, dict):
        root["$defs"] = {key: _strict_node(value, depth=1) for key, value in defs.items()}
    result = _strict_node(root, depth=1)
    if not isinstance(result, dict):
        raise ProviderSchemaError("schema root must be an object")
    return result


def validate_provider_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Validate provider compatibility. Raises ProviderSchemaError on failure."""
    issues: list[str] = []
    property_count = 0
    max_depth = 0
    unsupported: list[str] = []

    def walk(node: Any, depth: int) -> None:
        nonlocal property_count, max_depth
        if not isinstance(node, dict):
            return
        max_depth = max(max_depth, depth)
        for key in UNSUPPORTED_KEYWORDS:
            if key in node:
                unsupported.append(key)
        props = node.get("properties")
        if isinstance(props, dict):
            property_count += len(props)
            required = node.get("required")
            if not isinstance(required, list) or set(required) != set(props.keys()):
                issues.append(f"object at depth {depth} missing complete required array")
            if node.get("additionalProperties") is not False:
                issues.append(f"object at depth {depth} must set additionalProperties false")
            for child in props.values():
                walk(child, depth + 1)
        items = node.get("items")
        if isinstance(items, dict):
            walk(items, depth + 1)
        for key in ("anyOf", "oneOf", "allOf"):
            branch = node.get(key)
            if isinstance(branch, list):
                for child in branch:
                    walk(child, depth + 1)
        defs = node.get("$defs")
        if isinstance(defs, dict):
            for child in defs.values():
                walk(child, depth + 1)

    walk(schema, 1)
    if max_depth > MAX_NESTING_DEPTH:
        issues.append(f"nesting depth {max_depth} exceeds {MAX_NESTING_DEPTH}")
    if property_count > MAX_TOTAL_PROPERTIES:
        issues.append(f"property count {property_count} exceeds {MAX_TOTAL_PROPERTIES}")
    if unsupported:
        issues.append(f"unsupported keywords: {sorted(set(unsupported))}")
    report = {
        "all_objects_complete_required": not any("required" in item for item in issues),
        "additional_properties_false": not any("additionalProperties" in item for item in issues),
        "nesting_within_limit": max_depth <= MAX_NESTING_DEPTH,
        "property_count_within_limit": property_count <= MAX_TOTAL_PROPERTIES,
        "unsupported_keywords": sorted(set(unsupported)),
        "max_depth": max_depth,
        "property_count": property_count,
        "issues": issues,
    }
    if issues:
        raise ProviderSchemaError("; ".join(issues))
    return report


def dump_provider_schema_report(
    *,
    internal_schema: dict[str, Any],
    provider_schema: dict[str, Any],
    out_dir: Path,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "internal_schema.json").write_text(json.dumps(internal_schema, indent=2), encoding="utf-8")
    (out_dir / "provider_schema.json").write_text(json.dumps(provider_schema, indent=2), encoding="utf-8")
    try:
        report = validate_provider_schema(provider_schema)
        report["ok"] = True
    except ProviderSchemaError as exc:
        report = {
            "ok": False,
            "error": str(exc),
            "all_objects_complete_required": False,
            "additional_properties_false": False,
            "nesting_within_limit": False,
            "property_count_within_limit": False,
            "unsupported_keywords": [],
        }
    (out_dir / "schema_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _strict_node(node: Any, *, depth: int) -> Any:
    if not isinstance(node, dict):
        return node
    out = {key: value for key, value in node.items() if key not in UNSUPPORTED_KEYWORDS}
    if "$ref" in out and len(out) == 1:
        return out
    props = out.get("properties")
    if isinstance(props, dict):
        out["properties"] = {key: _strict_node(value, depth=depth + 1) for key, value in props.items()}
        out["required"] = list(out["properties"].keys())
        out["additionalProperties"] = False
        if "type" not in out:
            out["type"] = "object"
    items = out.get("items")
    if isinstance(items, dict):
        out["items"] = _strict_node(items, depth=depth + 1)
    for key in ("anyOf", "oneOf", "allOf"):
        branch = out.get(key)
        if isinstance(branch, list):
            out[key] = [_strict_node(item, depth=depth + 1) for item in branch]
    defs = out.get("$defs")
    if isinstance(defs, dict):
        out["$defs"] = {key: _strict_node(value, depth=depth + 1) for key, value in defs.items()}
    return out
