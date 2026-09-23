#!/usr/bin/env python3
"""Validate the RimWorld KB corpus under research/rimworld_kb/.

Checks:
- JSON and JSONL parse
- unique record IDs
- source_ids resolve against sources/source_index.json
- confidence in [0, 1]
- required fields by record kind
- URLs present on source records
- locked enums when present
- cross-references among strategies, mechanics, and entities when present
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_ROOT = Path(__file__).resolve().parents[1]

RELIABILITY = {
    "A_REFERENCE",
    "B_HIGH_QUALITY_GUIDE",
    "C_EXPERIENCED_COMMUNITY",
    "D_ANECDOTAL",
    "E_UNVERIFIED",
}
EVIDENCE = {
    "MECHANIC_FACT",
    "GAME_DATA",
    "OFFICIAL_STATEMENT",
    "COMMON_CONSENSUS",
    "COMMON_STRATEGY",
    "NICHE_STRATEGY",
    "CONTESTED",
    "VERSION_SENSITIVE",
    "ANECDOTAL",
    "INFERENCE",
}
AI_IMPORTANCE = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
LAYERS = {"GRAND", "COMMANDER", "NEEDLE", "REFLEX"}
LINK_STATUS = {"ACTIVE", "DEAD", "REDIRECT", "UNKNOWN"}

ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "mechanic": re.compile(r"^MECH-[A-Z0-9]+-\d{4}$"),
    "entity": re.compile(r"^ENTITY-[A-Z0-9]+-\d{4}$"),
    "strategy": re.compile(r"^STRAT-[A-Z0-9]+-\d{4}$"),
    "playbook": re.compile(r"^PLAYBOOK-[A-Z0-9_]+-\d{4}$"),
    "failure_mode": re.compile(r"^FAILURE-[A-Z0-9]+-\d{4}$"),
    "doctrine": re.compile(r"^DOCTRINE-\d{4}$"),
    "retrieval_card": re.compile(r"^CARD-\d{4}$"),
    "source": re.compile(r"^SRC-\d{6}$"),
}

REQUIRED: dict[str, tuple[str, ...]] = {
    "mechanic": (
        "id",
        "name",
        "category",
        "description",
        "versions",
        "evidence_type",
        "confidence",
        "source_ids",
    ),
    "entity": (
        "id",
        "name",
        "entity_type",
        "category",
        "versions",
        "confidence",
        "source_ids",
    ),
    "strategy": (
        "id",
        "name",
        "category",
        "layer",
        "versions",
        "confidence",
        "evidence_type",
        "source_ids",
    ),
    "playbook": ("id", "name", "versions", "confidence", "source_ids"),
    "failure_mode": (
        "id",
        "name",
        "category",
        "severity",
        "versions",
        "confidence",
        "source_ids",
    ),
    "doctrine": ("id", "name", "layer", "versions", "confidence", "source_ids"),
    "retrieval_card": (
        "id",
        "title",
        "layer",
        "summary",
        "confidence",
        "source_ids",
    ),
    "source": (
        "source_id",
        "title",
        "url",
        "domain",
        "source_type",
        "accessed_at",
        "reliability_class",
        "link_status",
    ),
}

PLACEHOLDER_KEYS = {"status", "note"}


class ValidationReport:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    @property
    def ok(self) -> bool:
        return not self.errors


def relpath(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def load_json(path: Path, report: ValidationReport, root: Path) -> Any | None:
    try:
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            report.error(f"empty JSON file: {relpath(path, root)}")
            return None
        return json.loads(text)
    except json.JSONDecodeError as exc:
        report.error(f"JSON parse failed: {relpath(path, root)}: {exc}")
        return None
    except OSError as exc:
        report.error(f"cannot read {relpath(path, root)}: {exc}")
        return None


def load_jsonl(
    path: Path, report: ValidationReport, root: Path
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        report.error(f"cannot read {relpath(path, root)}: {exc}")
        return records
    if not text.strip():
        return records
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            report.error(
                f"JSONL parse failed: {relpath(path, root)}:{line_no}: {exc}"
            )
            continue
        if not isinstance(obj, dict):
            report.error(f"JSONL non-object: {relpath(path, root)}:{line_no}")
            continue
        records.append(obj)
    return records


def is_placeholder(obj: dict[str, Any]) -> bool:
    if "id" in obj or "source_id" in obj:
        return False
    return set(obj.keys()).issubset(PLACEHOLDER_KEYS) or obj.get("status") == "NOT_STARTED"


def classify_path(path: Path) -> str | None:
    rel = path.as_posix().lower()
    name = path.name.lower()
    if "retrieval_cards" in name or name == "retrieval_cards.jsonl":
        return "retrieval_card"
    if "failure" in rel or "colony_killers" in name or "warning_signs" in name:
        if name.endswith(".jsonl"):
            return "failure_mode"
    # Classify mixed doctrine/playbook files before the /doctrines/ directory rule.
    if name in {
        "grand_strategy_doctrines.jsonl",
        "commander_playbooks.jsonl",
        "reflex_rules.jsonl",
        "needle_decision_cards.jsonl",
    }:
        return "mixed_doctrine"
    if name == "grand_strategy_doctrines.jsonl" or (
        "/doctrines/" in rel and "doctrine" in name
    ):
        return "doctrine"
    if "/doctrines/" in rel or "doctrine" in name:
        return "doctrine"
    if "/playbooks/" in rel or "playbook" in name:
        return "playbook"
    if "/strategy/" in rel or name.startswith("strateg"):
        return "strategy"
    if "/mechanics/" in rel or name.endswith("_mechanics.jsonl") or (
        "/dlc/" in rel and name == "mechanics.jsonl"
    ):
        return "mechanic"
    if "/entities/" in rel or (
        "/dlc/" in rel and name == "entities.jsonl"
    ):
        return "entity"
    if "/dlc/" in rel and name == "strategies.jsonl":
        return "strategy"
    if "/dlc/" in rel and name == "playbooks.jsonl":
        return "playbook"
    return None


def kind_from_id(record_id: str) -> str | None:
    if record_id.startswith("MECH-"):
        return "mechanic"
    if record_id.startswith("ENTITY-"):
        return "entity"
    if record_id.startswith("STRAT-"):
        return "strategy"
    if record_id.startswith("PLAYBOOK-"):
        return "playbook"
    if record_id.startswith("FAILURE-"):
        return "failure_mode"
    if record_id.startswith("DOCTRINE-"):
        return "doctrine"
    if record_id.startswith("CARD-"):
        return "retrieval_card"
    if record_id.startswith("SRC-"):
        return "source"
    return None


def valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def check_enums(obj: dict[str, Any], loc: str, report: ValidationReport) -> None:
    if "reliability_class" in obj and obj["reliability_class"] not in RELIABILITY:
        report.error(f"{loc}: invalid reliability_class {obj['reliability_class']!r}")
    if "link_status" in obj and obj["link_status"] not in LINK_STATUS:
        report.error(f"{loc}: invalid link_status {obj['link_status']!r}")
    if "evidence_type" in obj and obj["evidence_type"] not in EVIDENCE:
        report.error(f"{loc}: invalid evidence_type {obj['evidence_type']!r}")
    if "commonality" in obj and obj["commonality"] not in EVIDENCE:
        report.error(f"{loc}: invalid commonality {obj['commonality']!r}")
    if "ai_importance" in obj and obj["ai_importance"] not in AI_IMPORTANCE:
        report.error(f"{loc}: invalid ai_importance {obj['ai_importance']!r}")
    if "layer" in obj:
        layers = obj["layer"]
        if not isinstance(layers, list):
            report.error(f"{loc}: layer must be a list")
        else:
            for layer in layers:
                if layer not in LAYERS:
                    report.error(f"{loc}: invalid layer {layer!r}")


def check_confidence(obj: dict[str, Any], loc: str, report: ValidationReport) -> None:
    if "confidence" not in obj:
        return
    conf = obj["confidence"]
    if not isinstance(conf, (int, float)) or isinstance(conf, bool):
        report.error(f"{loc}: confidence must be a number")
        return
    if conf < 0 or conf > 1:
        report.error(f"{loc}: confidence {conf} out of range 0-1")


def check_required(
    obj: dict[str, Any], kind: str, loc: str, report: ValidationReport
) -> None:
    for field in REQUIRED.get(kind, ()):
        if field not in obj:
            report.error(f"{loc}: missing required field '{field}' for {kind}")


def collect_sources(
    report: ValidationReport, root: Path
) -> dict[str, dict[str, Any]]:
    path = root / "sources" / "source_index.json"
    data = load_json(path, report, root)
    sources: dict[str, dict[str, Any]] = {}
    if data is None:
        return sources
    if not isinstance(data, dict) or "sources" not in data:
        report.error("sources/source_index.json must be an object with 'sources' array")
        return sources
    if not isinstance(data["sources"], list):
        report.error("sources/source_index.json 'sources' must be an array")
        return sources
    for idx, src in enumerate(data["sources"]):
        loc = f"sources/source_index.json[{idx}]"
        if not isinstance(src, dict):
            report.error(f"{loc}: source must be an object")
            continue
        check_required(src, "source", loc, report)
        check_enums(src, loc, report)
        sid = src.get("source_id")
        if not isinstance(sid, str):
            report.error(f"{loc}: source_id must be a string")
            continue
        if not ID_PATTERNS["source"].match(sid):
            report.error(f"{loc}: source_id {sid!r} does not match SRC-######")
        if sid in sources:
            report.error(f"{loc}: duplicate source_id {sid}")
        url = src.get("url")
        if not isinstance(url, str) or not url.strip():
            report.error(f"{loc}: missing url")
        elif not valid_url(url):
            report.error(f"{loc}: invalid url {url!r}")
        sources[sid] = src
    return sources


def iter_corpus_files(root: Path) -> list[Path]:
    files: list[Path] = []
    skip_dirs = {"_staging", "schemas", "scripts", "sources", "reports"}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if rel_parts and rel_parts[0] in skip_dirs:
            continue
        if path.suffix.lower() in {".json", ".jsonl"}:
            files.append(path)
    return sorted(files)


def validate_record(
    obj: dict[str, Any],
    kind: str | None,
    loc: str,
    report: ValidationReport,
    known_ids: dict[str, str],
    source_ids: set[str],
    id_sets: dict[str, set[str]],
) -> None:
    if is_placeholder(obj):
        return

    record_id = obj.get("id") or obj.get("source_id")
    if not isinstance(record_id, str):
        report.error(f"{loc}: record missing string id")
        return

    inferred = kind_from_id(record_id)
    if kind in {None, "mixed_doctrine"}:
        kind = inferred
    if kind is None:
        report.error(f"{loc}: unrecognized id pattern {record_id!r}")
        return
    if inferred is not None and inferred != kind:
        report.warn(
            f"{loc}: path suggests {kind} but id suggests {inferred}; using id"
        )
        kind = inferred

    pattern = ID_PATTERNS.get(kind)
    if pattern and not pattern.match(record_id):
        report.error(f"{loc}: id {record_id!r} does not match {kind} pattern")

    if record_id in known_ids:
        report.error(
            f"{loc}: duplicate id {record_id} (also at {known_ids[record_id]})"
        )
    else:
        known_ids[record_id] = loc
        id_sets.setdefault(kind, set()).add(record_id)

    check_required(obj, kind, loc, report)
    check_confidence(obj, loc, report)
    check_enums(obj, loc, report)

    for field in ("source_ids", "contradicting_source_ids"):
        refs = obj.get(field)
        if refs is None:
            continue
        if not isinstance(refs, list):
            report.error(f"{loc}: {field} must be a list")
            continue
        for sid in refs:
            if not isinstance(sid, str) or not ID_PATTERNS["source"].match(sid):
                report.error(f"{loc}: bad source id {sid!r} in {field}")
            elif sid not in source_ids:
                report.error(f"{loc}: unresolved source id {sid} in {field}")


def check_cross_refs(
    records: list[tuple[str, dict[str, Any]]],
    id_sets: dict[str, set[str]],
    report: ValidationReport,
) -> None:
    mech = id_sets.get("mechanic", set())
    ent = id_sets.get("entity", set())
    strat = id_sets.get("strategy", set())
    all_ids = (
        mech
        | ent
        | strat
        | id_sets.get("playbook", set())
        | id_sets.get("failure_mode", set())
        | id_sets.get("doctrine", set())
        | id_sets.get("retrieval_card", set())
    )
    for loc, obj in records:
        for field, pool, label in (
            ("related_mechanic_ids", mech, "mechanic"),
            ("related_mechanics", mech, "mechanic"),
            ("related_entity_ids", ent, "entity"),
            ("related_strategies", strat, "strategy"),
        ):
            vals = obj.get(field)
            if not isinstance(vals, list):
                continue
            for ref in vals:
                if isinstance(ref, str) and ref.startswith(
                    (
                        "MECH-",
                        "ENTITY-",
                        "STRAT-",
                        "PLAYBOOK-",
                        "FAILURE-",
                        "DOCTRINE-",
                        "CARD-",
                    )
                ):
                    if ref not in pool and ref not in all_ids:
                        report.error(
                            f"{loc}: unresolved {label} ref {ref} in {field}"
                        )


def validate_rejected(report: ValidationReport, root: Path) -> None:
    path = root / "sources" / "rejected_sources.json"
    data = load_json(path, report, root)
    if data is None:
        return
    if not isinstance(data, list):
        report.error("sources/rejected_sources.json must be an array")
        return
    for idx, item in enumerate(data):
        loc = f"sources/rejected_sources.json[{idx}]"
        if not isinstance(item, dict):
            report.error(f"{loc}: must be an object")
            continue
        if "url" not in item or "reason" not in item:
            report.error(f"{loc}: requires 'url' and 'reason'")
        elif item["url"] and not valid_url(str(item["url"])):
            report.error(f"{loc}: invalid url {item['url']!r}")


def validate_schemas_parse(report: ValidationReport, root: Path) -> None:
    schema_dir = root / "schemas"
    expected = [
        "source.schema.json",
        "mechanic.schema.json",
        "entity.schema.json",
        "strategy.schema.json",
        "playbook.schema.json",
        "doctrine.schema.json",
        "failure_mode.schema.json",
        "retrieval_card.schema.json",
    ]
    for name in expected:
        path = schema_dir / name
        if not path.exists():
            report.error(f"missing schema: schemas/{name}")
            continue
        load_json(path, report, root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_ROOT,
        help="KB root (default: research/rimworld_kb)",
    )
    args = parser.parse_args()
    root = args.root.resolve()

    report = ValidationReport()
    if not root.is_dir():
        print(f"ERROR: KB root not found: {root}", file=sys.stderr)
        return 2

    validate_schemas_parse(report, root)
    sources = collect_sources(report, root)
    source_id_set = set(sources)
    validate_rejected(report, root)

    master = root / "master_index.json"
    if master.exists():
        load_json(master, report, root)

    known_ids: dict[str, str] = {}
    id_sets: dict[str, set[str]] = {}
    all_records: list[tuple[str, dict[str, Any]]] = []

    for path in iter_corpus_files(root):
        rel = relpath(path, root)
        if path.suffix.lower() == ".jsonl":
            kind = classify_path(path)
            for i, obj in enumerate(load_jsonl(path, report, root), start=1):
                loc = f"{rel}:{i}"
                validate_record(
                    obj, kind, loc, report, known_ids, source_id_set, id_sets
                )
                if not is_placeholder(obj):
                    all_records.append((loc, obj))
        else:
            data = load_json(path, report, root)
            if not isinstance(data, dict):
                continue
            if is_placeholder(data):
                continue
            if "id" not in data and "source_id" not in data:
                continue
            kind = classify_path(path)
            validate_record(
                data, kind, rel, report, known_ids, source_id_set, id_sets
            )
            all_records.append((rel, data))

    check_cross_refs(all_records, id_sets, report)

    print(f"KB root: {root}")
    print(f"Sources indexed: {len(sources)}")
    print(f"Records with IDs: {len(known_ids)}")
    for kind, ids in sorted(id_sets.items()):
        print(f"  {kind}: {len(ids)}")
    print(f"Warnings: {len(report.warnings)}")
    for w in report.warnings:
        print(f"  WARN: {w}")
    print(f"Errors: {len(report.errors)}")
    for e in report.errors:
        print(f"  ERROR: {e}")

    if report.ok:
        print("RESULT: PASS")
        return 0
    print("RESULT: FAIL")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
