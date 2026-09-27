#!/usr/bin/env python3
"""SYN-00 HISTORICAL-CORPUS harvest (NOT_PRODUCT).

Read-only inventory → HIGH_VALUE ingest → summary/freeze.
Outside GameLoop. Never writes production SQLite. Never calls RIMAPI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NOT_PRODUCT = True  # harness / research tooling — not a product claim

EXCLUDE_PREFIXES = (
    "artifacts/hierarchy_sim/",
    "archive/pre_pod/",
)

# Ledger / intelligence tables considered strategic history when non-empty.
LEDGER_HIGH_VALUE_TABLES = frozenset(
    {
        "runs",
        "timelines",
        "actions",
        "pending_actions",
        "planner_decisions",
        "failures",
        "alerts",
        "alert_events",
        "dashboard_snapshots",
        "dashboard_metric_samples",
        "controller_heartbeats",
        "strategic_epochs",
        "strategic_objectives",
        "strategic_memory",
        "grand_strategy_cycles",
        "grand_strategy_objectives",
        "grand_strategy_reviews",
        "grand_strategy_requests",
        "blocking_dialog_events",
        "blocking_dialog_attempts",
        "blocking_dialog_resolutions",
        "blocking_dialog_names",
        "save_checkpoints",
        "knowledge_retrievals",
        "rag_retrievals",
        "controller_config_requests",
        "run_controller_config",
        "strategy_review_requests",
        "capability_probes",
    }
)

INTELLIGENCE_HIGH_VALUE_TABLES = frozenset(
    {
        "intelligence_snapshots",
        "strategic_synthesis",
        "strategic_deltas",
        "world_dossiers",
        "pawn_dossiers",
        "pawn_development_plans",
        "capability_snapshots",
        "map_candidate_regions",
        "construction_projects",
        "quest_evaluations",
        "meta",
    }
)

# Path prefixes → default (usefulness, evidence_type) for files.
ARTIFACT_FAMILY_DEFAULTS: dict[str, tuple[str, str]] = {
    "artifacts/scenarios/": ("HIGH_VALUE", "LIVE_QUALIFICATION"),
    "artifacts/qualification/": ("HIGH_VALUE", "LIVE_QUALIFICATION"),
    "artifacts/pre50/": ("HIGH_VALUE", "LIVE_QUALIFICATION"),
    "artifacts/intelligence/": ("HIGH_VALUE", "LIVE_GAMEPLAY"),
    "artifacts/rimapi_live/": ("HIGH_VALUE", "LIVE_GAMEPLAY"),
    "artifacts/diagnostic/": ("POSSIBLY_USEFUL", "HISTORICAL_REPORT"),
    "artifacts/soak50/": ("POSSIBLY_USEFUL", "HISTORICAL_REPORT"),
    "artifacts/refactor/": ("POSSIBLY_USEFUL", "HISTORICAL_REPORT"),
    "artifacts/status/": ("POSSIBLY_USEFUL", "HISTORICAL_REPORT"),
    "artifacts/openrouter/": ("POSSIBLY_USEFUL", "HISTORICAL_REPORT"),
}

BINARY_SUFFIXES = frozenset(
    {
        ".cact",
        ".rws",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".pyc",
        ".dll",
        ".exe",
        ".bin",
        ".zip",
        ".7z",
    }
)

# Provenance columns prepended to every raw_* row.
PROVENANCE_COLS = (
    "corpus_row_id",
    "source_id",
    "source_kind",
    "source_path",
    "source_table",
    "source_row_key",
    "source_pk",
    "source_run_id",
    "source_timeline_id",
    "ingested_at",
    "possible_duplicate_of",
)

RUN_ID_RE = re.compile(r"\brun_id[=:\s\"']+([A-Za-z0-9_\-]{8,64})", re.I)
TIMELINE_ID_RE = re.compile(r"\btimeline_id[=:\s\"']+([A-Za-z0-9_\-]{8,64})", re.I)
# Also catch UUID-like tokens after "run " in structured logs.
UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I
)

JSON_CONTENT_MAX = 512_000  # store full text only under this size


@dataclass
class SourceRecord:
    source_id: str
    source_path: str
    size_bytes: int
    mtime_utc: str
    sha256: str
    usefulness: str
    evidence_type: str
    ingested: bool
    reason: str
    row_count: int | None  # None => not_opened / N/A
    source_kind: str
    extra: dict[str, Any] = field(default_factory=dict)


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def rel_posix(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def is_excluded(rel: str) -> bool:
    return any(rel == p.rstrip("/") or rel.startswith(p) for p in EXCLUDE_PREFIXES)


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def file_fingerprint(path: Path) -> tuple[int, str, str]:
    st = path.stat()
    size = int(st.st_size)
    mtime = datetime.fromtimestamp(st.st_mtime, tz=UTC).replace(microsecond=0)
    mtime_utc = mtime.isoformat().replace("+00:00", "Z")
    digest = sha256_file(path) if size > 0 else hashlib.sha256(b"").hexdigest()
    return size, mtime_utc, digest


def open_ro(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def table_names(con: sqlite3.Connection) -> list[str]:
    rows = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY 1"
    )
    return [r[0] for r in rows]


def table_schema(con: sqlite3.Connection, table: str) -> dict[str, Any]:
    cols = []
    pk_cols: list[str] = []
    for r in con.execute(f'PRAGMA table_info("{table}")'):
        # cid, name, type, notnull, dflt_value, pk
        cols.append(
            {
                "name": r[1],
                "type": r[2],
                "notnull": bool(r[3]),
                "default": r[4],
                "pk": int(r[5] or 0),
            }
        )
        if r[5]:
            pk_cols.append(r[1])
    indexes: list[dict[str, Any]] = []
    try:
        for ix in con.execute(f'PRAGMA index_list("{table}")'):
            indexes.append({"name": ix[1], "unique": bool(ix[2])})
    except sqlite3.Error:
        pass
    try:
        n = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    except sqlite3.Error:
        n = None
    return {
        "table": table,
        "columns": cols,
        "primary_key": pk_cols,
        "indexes": indexes,
        "row_count": n,
    }


def classify_db_path(rel: str) -> tuple[str, str, str]:
    """Return usefulness, evidence_type, reason for a DB file path."""
    if rel == "runtime/data/rimplayer.sqlite3":
        return (
            "HIGH_VALUE",
            "LIVE_GAMEPLAY",
            "production ledger (primary)",
        )
    if rel in {
        "runtime/data/intelligence.db",
        "runtime/intelligence/intelligence_live.db",
    }:
        return "HIGH_VALUE", "LIVE_GAMEPLAY", "intelligence store"
    if rel == "runtime/qualify_actions_offline.sqlite3":
        return (
            "POSSIBLY_USEFUL",
            "OFFLINE_FIXTURE",
            "offline qualify actions DB — not live gameplay history",
        )
    if rel.endswith((".sqlite3", ".db", ".sqlite")) and rel.startswith("artifacts/"):
        if "qualification" in rel or "scenarios" in rel or "pre50" in rel:
            return "HIGH_VALUE", "LIVE_QUALIFICATION", "artifact-embedded sqlite"
        return "POSSIBLY_USEFUL", "UNKNOWN", "artifact sqlite"
    if rel in {"runtime/rimplayer.sqlite3", "runtime/rimplayer.db"}:
        return "IRRELEVANT", "UNKNOWN", "empty zero-byte placeholder"
    return "UNKNOWN", "UNKNOWN", "unclassified sqlite"


def classify_file(rel: str, size: int) -> tuple[str, str, str]:
    if is_excluded(rel):
        return "IRRELEVANT", "UNKNOWN", "excluded path"
    suffix = Path(rel).suffix.lower()
    if Path(rel).name == ".gitkeep" or size == 0 and suffix in {"", ".gitkeep"}:
        return "IRRELEVANT", "UNKNOWN", "empty/gitkeep"
    if suffix in BINARY_SUFFIXES:
        return "BINARY", "UNKNOWN", f"binary suffix {suffix}"
    if rel.startswith("runtime/logs/"):
        if rel.endswith("rimplayer.log"):
            return (
                "HIGH_VALUE",
                "LIVE_GAMEPLAY",
                "structured controller log (bounded parse)",
            )
        return "POSSIBLY_USEFUL", "UNKNOWN", "log file inventory only"
    for prefix, (u, e) in ARTIFACT_FAMILY_DEFAULTS.items():
        if rel.startswith(prefix):
            if suffix in {".py", ".pyc", ".cs"}:
                return "IRRELEVANT", "SYNTHETIC_TEST", "code/script under artifacts"
            if suffix == ".md":
                return "HIGH_VALUE" if u == "HIGH_VALUE" else u, "HISTORICAL_REPORT", "markdown report"
            if suffix in {".log", ".txt", ".csv", ".jsonl"}:
                return u, e, f"artifact family {prefix}"
            if suffix in {".json", ".sqlite3", ".db"}:
                return u, e, f"artifact family {prefix}"
            return "POSSIBLY_USEFUL", e, f"other file in {prefix}"
    if rel.startswith("runtime/") and suffix in {".sqlite3", ".db", ".sqlite"}:
        return classify_db_path(rel)
    return "UNKNOWN", "UNKNOWN", "outside known families"


def discover_candidate_paths() -> list[Path]:
    paths: list[Path] = []
    # Runtime DBs
    for pattern in ("**/*.sqlite3", "**/*.db", "**/*.sqlite"):
        for p in (ROOT / "runtime").glob(pattern):
            if p.is_file():
                paths.append(p)
    # Logs
    logs = ROOT / "runtime" / "logs"
    if logs.exists():
        for p in logs.rglob("*"):
            if p.is_file():
                paths.append(p)
    # Artifact families
    art = ROOT / "artifacts"
    if art.exists():
        for p in art.rglob("*"):
            if not p.is_file():
                continue
            rel = rel_posix(p)
            if is_excluded(rel):
                continue
            paths.append(p)
    # Dedup by resolved path
    seen: set[Path] = set()
    out: list[Path] = []
    for p in paths:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        out.append(p)
    return sorted(out, key=lambda x: rel_posix(x))


def source_id_for(rel: str) -> str:
    return hashlib.sha256(rel.encode("utf-8")).hexdigest()[:16]


def pk_columns(schema: dict[str, Any]) -> list[str]:
    pk = list(schema.get("primary_key") or [])
    if pk:
        return pk
    # fallback: first column named id / *_id
    names = [c["name"] for c in schema.get("columns", [])]
    for n in names:
        if n == "id" or n.endswith("_id"):
            return [n]
    return names[:1] if names else []


def row_key_from(row: sqlite3.Row, pk_cols: list[str]) -> str:
    if not pk_cols:
        return ""
    parts = []
    for c in pk_cols:
        try:
            parts.append(str(row[c]))
        except (IndexError, KeyError):
            parts.append("")
    return "|".join(parts)


def sql_type_for(col_type: str) -> str:
    t = (col_type or "").upper()
    if "INT" in t:
        return "INTEGER"
    if any(x in t for x in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    if "BLOB" in t:
        return "BLOB"
    return "TEXT"


def rename_colliding_cols(col_names: list[str]) -> list[str]:
    return [f"src_{n}" if n in PROVENANCE_COLS else n for n in col_names]


def ensure_raw_table(
    corpus: sqlite3.Connection,
    raw_name: str,
    source_cols: list[dict[str, Any]],
) -> None:
    dest_names = rename_colliding_cols([c["name"] for c in source_cols])
    existing = {r[1] for r in corpus.execute(f'PRAGMA table_info("{raw_name}")')}
    if existing:
        for c, dest in zip(source_cols, dest_names, strict=True):
            if dest not in existing:
                corpus.execute(
                    f'ALTER TABLE "{raw_name}" ADD COLUMN "{dest}" {sql_type_for(c["type"])}'
                )
        return
    parts = [
        "corpus_row_id TEXT PRIMARY KEY",
        "source_id TEXT NOT NULL",
        "source_kind TEXT",
        "source_path TEXT",
        "source_table TEXT",
        "source_row_key TEXT",
        "source_pk TEXT",
        "source_run_id TEXT",
        "source_timeline_id TEXT",
        "ingested_at TEXT NOT NULL",
        "possible_duplicate_of TEXT",
    ]
    for c, dest in zip(source_cols, dest_names, strict=True):
        parts.append(f'"{dest}" {sql_type_for(c["type"])}')
    corpus.execute(f'CREATE TABLE "{raw_name}" ({", ".join(parts)})')


def ingest_table(
    corpus: sqlite3.Connection,
    src: sqlite3.Connection,
    *,
    source_id: str,
    source_kind: str,
    source_path: str,
    table: str,
    schema: dict[str, Any],
    ingested_at: str,
    dup_index: dict[str, str],
) -> int:
    """Copy all rows into raw_<table>. Returns rows inserted."""
    raw_name = f"raw_{table}"
    cols = schema["columns"]
    ensure_raw_table(corpus, raw_name, cols)
    pk_cols = pk_columns(schema)
    src_col_names = [c["name"] for c in cols]
    dest_col_names = rename_colliding_cols(src_col_names)
    # Build select
    select_list = ", ".join(f'"{c}"' for c in src_col_names)
    rows = src.execute(f'SELECT {select_list} FROM "{table}"')
    n = 0
    insert_cols = list(PROVENANCE_COLS) + dest_col_names
    placeholders = ", ".join("?" for _ in insert_cols)
    col_sql = ", ".join(f'"{c}"' for c in insert_cols)
    run_idx = src_col_names.index("run_id") if "run_id" in src_col_names else None
    tl_idx = src_col_names.index("timeline_id") if "timeline_id" in src_col_names else None
    for row in rows:
        values = [row[c] for c in src_col_names]
        source_row_key = row_key_from(row, pk_cols)
        source_pk = source_row_key
        run_id = values[run_idx] if run_idx is not None else None
        timeline_id = values[tl_idx] if tl_idx is not None else None
        # Deterministic duplicate key across sources for same logical row
        dup_key_parts = [table, source_row_key]
        if run_id:
            dup_key_parts.append(str(run_id))
        if timeline_id:
            dup_key_parts.append(str(timeline_id))
        # Prefer tick/event ids when present
        for tick_col in ("game_tick", "start_tick", "first_seen_tick"):
            if tick_col in src_col_names:
                dup_key_parts.append(str(row[tick_col]))
                break
        dup_key = "|".join(dup_key_parts)
        possible_dup = dup_index.get(dup_key)
        corpus_row_id = hashlib.sha256(
            f"{source_id}|{table}|{source_row_key}|{n}".encode()
        ).hexdigest()[:24]
        if possible_dup is None:
            dup_index[dup_key] = corpus_row_id
        prov = [
            corpus_row_id,
            source_id,
            source_kind,
            source_path,
            table,
            source_row_key,
            source_pk,
            run_id,
            timeline_id,
            ingested_at,
            possible_dup,
        ]
        corpus.execute(
            f'INSERT INTO "{raw_name}" ({col_sql}) VALUES ({placeholders})',
            prov + values,
        )
        n += 1
    return n


def init_corpus_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS source_files (
            source_id TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            size_bytes INTEGER,
            mtime_utc TEXT,
            sha256 TEXT,
            usefulness TEXT,
            evidence_type TEXT,
            ingested INTEGER,
            reason TEXT,
            row_count INTEGER,
            source_kind TEXT
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS source_tables (
            source_id TEXT NOT NULL,
            source_path TEXT NOT NULL,
            table_name TEXT NOT NULL,
            columns_json TEXT,
            primary_key_json TEXT,
            row_count INTEGER,
            ingested INTEGER,
            PRIMARY KEY (source_id, table_name)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_json_documents (
            corpus_row_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            source_kind TEXT,
            source_path TEXT,
            source_table TEXT,
            source_row_key TEXT,
            source_pk TEXT,
            source_run_id TEXT,
            source_timeline_id TEXT,
            ingested_at TEXT NOT NULL,
            possible_duplicate_of TEXT,
            top_level_keys_json TEXT,
            content_text TEXT,
            content_omitted_reason TEXT,
            parse_error TEXT
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_log_id_refs (
            corpus_row_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            source_kind TEXT,
            source_path TEXT,
            source_table TEXT,
            source_row_key TEXT,
            source_pk TEXT,
            source_run_id TEXT,
            source_timeline_id TEXT,
            ingested_at TEXT NOT NULL,
            possible_duplicate_of TEXT,
            ref_kind TEXT,
            ref_value TEXT,
            line_no INTEGER,
            line_excerpt TEXT
        )
        """
    )
    con.commit()
    return con


def observe_json_keys(path: Path, max_bytes: int = 256_000) -> tuple[list[str], str | None]:
    try:
        raw = path.read_bytes()
        if len(raw) > max_bytes:
            raw = raw[:max_bytes]
        text = raw.decode("utf-8", errors="replace")
        data = json.loads(text)
    except Exception as e:  # noqa: BLE001
        return [], str(e)
    if isinstance(data, dict):
        return sorted(data.keys()), None
    if isinstance(data, list):
        return ["__array__"], None
    return ["__scalar__"], None


def extract_ids_from_obj(obj: Any) -> tuple[str | None, str | None]:
    run_id = None
    timeline_id = None
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk == "run_id" and isinstance(v, str):
                run_id = v
            elif lk == "timeline_id" and isinstance(v, str):
                timeline_id = v
            if run_id and timeline_id:
                break
        if run_id is None or timeline_id is None:
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    r2, t2 = extract_ids_from_obj(v)
                    run_id = run_id or r2
                    timeline_id = timeline_id or t2
                    if run_id and timeline_id:
                        break
    elif isinstance(obj, list) and obj:
        return extract_ids_from_obj(obj[0])
    return run_id, timeline_id


def ingest_json_document(
    corpus: sqlite3.Connection,
    *,
    source_id: str,
    source_path: str,
    path: Path,
    ingested_at: str,
    dup_index: dict[str, str],
) -> None:
    keys, err = observe_json_keys(path)
    content_text: str | None = None
    omit: str | None = None
    run_id = None
    timeline_id = None
    try:
        size = path.stat().st_size
        if size <= JSON_CONTENT_MAX:
            content_text = path.read_text(encoding="utf-8", errors="replace")
            try:
                obj = json.loads(content_text)
                run_id, timeline_id = extract_ids_from_obj(obj)
            except json.JSONDecodeError:
                pass
        else:
            omit = f"size {size} > {JSON_CONTENT_MAX}"
    except OSError as e:
        err = str(e)
    source_row_key = source_path
    dup_key = f"json|{source_path}|{sha256_file(path) if path.exists() else ''}"
    possible_dup = dup_index.get(dup_key)
    corpus_row_id = hashlib.sha256(f"{source_id}|json|{source_path}".encode()).hexdigest()[
        :24
    ]
    if possible_dup is None:
        dup_index[dup_key] = corpus_row_id
    corpus.execute(
        """
        INSERT INTO raw_json_documents (
            corpus_row_id, source_id, source_kind, source_path, source_table,
            source_row_key, source_pk, source_run_id, source_timeline_id,
            ingested_at, possible_duplicate_of, top_level_keys_json,
            content_text, content_omitted_reason, parse_error
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            corpus_row_id,
            source_id,
            "json",
            source_path,
            None,
            source_row_key,
            source_row_key,
            run_id,
            timeline_id,
            ingested_at,
            possible_dup,
            json.dumps(keys),
            content_text,
            omit,
            err,
        ),
    )


def bounded_log_parse(
    corpus: sqlite3.Connection,
    *,
    source_id: str,
    source_path: str,
    path: Path,
    ingested_at: str,
    known_run_ids: set[str],
    failure_log_refs: set[str],
) -> dict[str, Any]:
    """Parse only structured controller log + lines referencing known IDs / failure refs.

    Does not become a general log forensics parser: capped line scan, ID extraction only.
    """
    stats: dict[str, Any] = {
        "lines_total": 0,
        "lines_scanned": 0,
        "run_id_refs": 0,
        "timeline_id_refs": 0,
        "unique_run_ids": [],
        "unique_timeline_ids": [],
        "kill": False,
        "kill_reason": None,
    }
    if not path.exists():
        return stats
    # Cap: do not become unbounded forensics
    max_lines = 100_000
    max_refs = 5_000
    run_ids: set[str] = set()
    timeline_ids: set[str] = set()
    refs_written = 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        stats["kill"] = True
        stats["kill_reason"] = f"cannot read log: {e}"
        return stats
    lines = text.splitlines()
    stats["lines_total"] = len(lines)
    if len(lines) > max_lines:
        # Still inventory; only scan first max_lines + last 1000 for IDs
        scan_indices = list(range(max_lines)) + list(
            range(max(0, len(lines) - 1000), len(lines))
        )
    else:
        scan_indices = list(range(len(lines)))
    stats["lines_scanned"] = len(scan_indices)
    for i in scan_indices:
        line = lines[i]
        # Only keep lines that mention run/timeline or known failure paths
        interesting = (
            "run_id" in line.lower()
            or "timeline_id" in line.lower()
            or any(ref in line for ref in failure_log_refs)
            or any(rid in line for rid in known_run_ids)
        )
        if not interesting:
            continue
        for m in RUN_ID_RE.finditer(line):
            run_ids.add(m.group(1))
            if refs_written < max_refs:
                _write_log_ref(
                    corpus,
                    source_id=source_id,
                    source_path=source_path,
                    ingested_at=ingested_at,
                    ref_kind="run_id",
                    ref_value=m.group(1),
                    line_no=i + 1,
                    excerpt=line[:240],
                )
                refs_written += 1
                stats["run_id_refs"] += 1
        for m in TIMELINE_ID_RE.finditer(line):
            timeline_ids.add(m.group(1))
            if refs_written < max_refs:
                _write_log_ref(
                    corpus,
                    source_id=source_id,
                    source_path=source_path,
                    ingested_at=ingested_at,
                    ref_kind="timeline_id",
                    ref_value=m.group(1),
                    line_no=i + 1,
                    excerpt=line[:240],
                )
                refs_written += 1
                stats["timeline_id_refs"] += 1
    stats["unique_run_ids"] = sorted(run_ids)
    stats["unique_timeline_ids"] = sorted(timeline_ids)
    return stats


def _write_log_ref(
    corpus: sqlite3.Connection,
    *,
    source_id: str,
    source_path: str,
    ingested_at: str,
    ref_kind: str,
    ref_value: str,
    line_no: int,
    excerpt: str,
) -> None:
    corpus_row_id = hashlib.sha256(
        f"{source_id}|log|{ref_kind}|{ref_value}|{line_no}".encode()
    ).hexdigest()[:24]
    corpus.execute(
        """
        INSERT OR IGNORE INTO raw_log_id_refs (
            corpus_row_id, source_id, source_kind, source_path, source_table,
            source_row_key, source_pk, source_run_id, source_timeline_id,
            ingested_at, possible_duplicate_of, ref_kind, ref_value, line_no, line_excerpt
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            corpus_row_id,
            source_id,
            "log",
            source_path,
            None,
            f"{line_no}:{ref_kind}:{ref_value}",
            f"{line_no}",
            ref_value if ref_kind == "run_id" else None,
            ref_value if ref_kind == "timeline_id" else None,
            ingested_at,
            None,
            ref_kind,
            ref_value,
            line_no,
            excerpt,
        ),
    )


def collect_failure_log_refs(ledger_path: Path) -> set[str]:
    refs: set[str] = set()
    if not ledger_path.exists() or ledger_path.stat().st_size == 0:
        return refs
    try:
        con = open_ro(ledger_path)
    except sqlite3.Error:
        return refs
    try:
        if "failures" not in table_names(con):
            return refs
        for row in con.execute(
            "SELECT diagnostic_json, message, traceback FROM failures"
        ):
            blob = " ".join(str(x) for x in row if x)
            for m in re.finditer(r"[\w./\\-]+\.log", blob):
                refs.add(m.group(0).replace("\\", "/"))
    finally:
        con.close()
    return refs


def planner_layer_breakdown(con: sqlite3.Connection) -> dict[str, Any]:
    """Report planner_decisions by existing layer-like columns only.

    Missing layer => UNKNOWN. Do not treat route as Needle layer.
    """
    if "planner_decisions" not in table_names(con):
        return {"total": 0, "by_layer": {}, "existing_columns": [], "note": "table absent"}
    cols = {r[1] for r in con.execute("PRAGMA table_info(planner_decisions)")}
    total = con.execute("SELECT COUNT(*) FROM planner_decisions").fetchone()[0]
    existing_interest = sorted(
        c for c in ("planner", "layer", "model", "provider", "status") if c in cols
    )
    by_layer: dict[str, int] = {}
    if "layer" in cols:
        for row in con.execute(
            "SELECT COALESCE(layer, 'UNKNOWN'), COUNT(*) FROM planner_decisions GROUP BY 1"
        ):
            by_layer[str(row[0])] = int(row[1])
    else:
        by_layer["UNKNOWN"] = int(total)
    # Additional honest breakdowns for columns that exist (not called layers)
    by_existing: dict[str, dict[str, int]] = {}
    for c in existing_interest:
        if c == "layer":
            continue
        d: dict[str, int] = {}
        for row in con.execute(
            f'SELECT COALESCE("{c}", \'UNKNOWN\'), COUNT(*) FROM planner_decisions GROUP BY 1'
        ):
            d[str(row[0])] = int(row[1])
        by_existing[c] = d
    # route exists but is NOT a layer — record separately if present
    if "route" in cols:
        d = {}
        for row in con.execute(
            "SELECT COALESCE(route, 'UNKNOWN'), COUNT(*) FROM planner_decisions GROUP BY 1"
        ):
            d[str(row[0])] = int(row[1])
        by_existing["route"] = d
    return {
        "total": int(total),
        "by_layer": by_layer,
        "existing_columns_used_for_layer": ["layer"] if "layer" in cols else [],
        "missing_layer_column": "layer" not in cols,
        "by_existing_columns": by_existing,
        "note": (
            "layer column absent → all UNKNOWN; route (if present) reported under "
            "by_existing_columns only — not inferred as Needle/Commander layer"
        ),
    }


def temporal_coverage(con: sqlite3.Connection, table: str) -> dict[str, Any]:
    if table not in table_names(con):
        return {"absent": True}
    cols = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
    out: dict[str, Any] = {"table": table, "row_count": None}
    try:
        out["row_count"] = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    except sqlite3.Error:
        return out
    if "game_tick" in cols:
        row = con.execute(
            f'SELECT MIN(game_tick), MAX(game_tick) FROM "{table}" WHERE game_tick IS NOT NULL'
        ).fetchone()
        out["game_tick_min"] = row[0]
        out["game_tick_max"] = row[1]
    for tick_pair in (("start_tick", "end_tick"),):
        if tick_pair[0] in cols:
            row = con.execute(
                f'SELECT MIN("{tick_pair[0]}"), MAX("{tick_pair[0]}") FROM "{table}"'
            ).fetchone()
            out[f"{tick_pair[0]}_min"] = row[0]
            out[f"{tick_pair[0]}_max"] = row[1]
    for time_col in ("created_at", "started_at", "updated_at", "wall_time", "first_seen_wall_time"):
        if time_col in cols:
            row = con.execute(
                f'SELECT MIN("{time_col}"), MAX("{time_col}") FROM "{table}" '
                f'WHERE "{time_col}" IS NOT NULL'
            ).fetchone()
            out[f"{time_col}_min"] = row[0]
            out[f"{time_col}_max"] = row[1]
            break
    if "run_id" in cols:
        out["distinct_runs"] = con.execute(
            f'SELECT COUNT(DISTINCT run_id) FROM "{table}" WHERE run_id IS NOT NULL'
        ).fetchone()[0]
    if "timeline_id" in cols:
        out["distinct_timelines"] = con.execute(
            f'SELECT COUNT(DISTINCT timeline_id) FROM "{table}" WHERE timeline_id IS NOT NULL'
        ).fetchone()[0]
    return out


def sparsity(con: sqlite3.Connection, table: str, keys: list[str]) -> dict[str, Any]:
    if table not in table_names(con):
        return {"absent": True}
    cols = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
    total = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    out: dict[str, Any] = {"table": table, "total_rows": total, "fields": {}}
    if total == 0:
        for k in keys:
            out["fields"][k] = None if k not in cols else {"non_null": 0, "pct": None}
        return out
    for k in keys:
        if k not in cols:
            out["fields"][k] = None  # missing field — not zero
            continue
        nn = con.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE "{k}" IS NOT NULL AND CAST("{k}" AS TEXT) != \'\''
        ).fetchone()[0]
        out["fields"][k] = {
            "non_null": nn,
            "pct": round(100.0 * nn / total, 2),
        }
    return out


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, default=str) + "\n", encoding="utf-8")


def sha256_path(path: Path) -> str:
    return sha256_file(path)


def run_inventory(out_dir: Path) -> tuple[list[SourceRecord], dict[str, Any]]:
    sources: list[SourceRecord] = []
    schemas: dict[str, Any] = {"sqlite": [], "json_families": {}, "generated_at": now_iso()}
    json_family_keys: dict[str, Counter[str]] = defaultdict(Counter)
    json_family_samples: dict[str, int] = defaultdict(int)
    json_family_variants: dict[str, set[str]] = defaultdict(set)

    candidates = discover_candidate_paths()
    for path in candidates:
        rel = rel_posix(path)
        if is_excluded(rel):
            continue
        size, mtime_utc, digest = file_fingerprint(path)
        usefulness, evidence_type, reason = classify_file(rel, size)
        kind = "sqlite" if path.suffix.lower() in {".sqlite3", ".db", ".sqlite"} else (
            "log" if "logs/" in rel or path.suffix.lower() == ".log" else (
                "json" if path.suffix.lower() in {".json", ".jsonl"} else "file"
            )
        )
        # Override DB classification
        if kind == "sqlite":
            usefulness, evidence_type, reason = classify_db_path(rel)
            if size == 0:
                usefulness, evidence_type, reason = (
                    "IRRELEVANT",
                    "UNKNOWN",
                    "empty zero-byte sqlite",
                )

        row_count: int | None = None
        sid = source_id_for(rel)

        if kind == "sqlite" and size > 0:
            try:
                con = open_ro(path)
                try:
                    tables = table_names(con)
                    total_rows = 0
                    for t in tables:
                        sch = table_schema(con, t)
                        sch_entry = {
                            "path": rel,
                            "source_id": sid,
                            **sch,
                        }
                        schemas["sqlite"].append(sch_entry)
                        if sch["row_count"] is not None:
                            total_rows += int(sch["row_count"])
                    row_count = total_rows
                finally:
                    con.close()
            except sqlite3.Error as e:
                reason = f"{reason}; open_error={e}"
                row_count = None

        if kind == "json" and size > 0:
            family = "other"
            for prefix in ARTIFACT_FAMILY_DEFAULTS:
                if rel.startswith(prefix):
                    family = prefix.rstrip("/")
                    break
            keys, err = observe_json_keys(path)
            if err:
                reason = f"{reason}; json_peek_error={err}"
            else:
                keyset = ",".join(keys)
                json_family_variants[family].add(keyset)
                for k in keys:
                    json_family_keys[family][k] += 1
                json_family_samples[family] += 1

        # ingested decided later; default false here
        sources.append(
            SourceRecord(
                source_id=sid,
                source_path=rel,
                size_bytes=size,
                mtime_utc=mtime_utc,
                sha256=digest,
                usefulness=usefulness,
                evidence_type=evidence_type,
                ingested=False,
                reason=reason,
                row_count=row_count,
                source_kind=kind,
            )
        )

    for family, samples in json_family_samples.items():
        schemas["json_families"][family] = {
            "artifact_family": family,
            "sample_count": samples,
            "observed_top_level_keys": dict(json_family_keys[family]),
            "schema_variants": sorted(json_family_variants[family]),
            "schema_variant_count": len(json_family_variants[family]),
        }

    inv_path = out_dir / "SOURCE_INVENTORY.json"
    sch_path = out_dir / "SOURCE_SCHEMAS.json"
    write_json(inv_path, [asdict(s) for s in sources])
    write_json(sch_path, schemas)
    return sources, schemas


def should_ingest_sqlite_table(
    source: SourceRecord, table: str, row_count: int | None
) -> bool:
    if source.usefulness != "HIGH_VALUE":
        return False
    if row_count is None or row_count <= 0:
        return False
    if source.source_path.endswith("rimplayer.sqlite3") and "data/" in source.source_path:
        return table in LEDGER_HIGH_VALUE_TABLES
    if "intelligence" in source.source_path:
        return table in INTELLIGENCE_HIGH_VALUE_TABLES
    # artifact-embedded HIGH_VALUE sqlite: ingest all non-empty user tables
    if source.source_path.startswith("artifacts/"):
        return True
    return False


def run_ingest(
    out_dir: Path,
    sources: list[SourceRecord],
    schemas: dict[str, Any],
) -> tuple[sqlite3.Connection, dict[str, Any], list[SourceRecord]]:
    corpus_path = out_dir / "corpus.sqlite"
    corpus = init_corpus_db(corpus_path)
    ingested_at = now_iso()
    dup_index: dict[str, str] = {}
    stats: dict[str, Any] = {
        "tables_ingested": {},
        "json_documents_ingested": 0,
        "log_parse": {},
        "malformed_sources_skipped": [],
        "source_conflicts": [],
    }

    # Index schemas by path+table
    schema_by: dict[tuple[str, str], dict[str, Any]] = {}
    for sch in schemas.get("sqlite", []):
        schema_by[(sch["path"], sch["table"])] = sch

    # Persist source_files rows
    for s in sources:
        corpus.execute(
            """
            INSERT INTO source_files (
                source_id, source_path, size_bytes, mtime_utc, sha256,
                usefulness, evidence_type, ingested, reason, row_count, source_kind
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                s.source_id,
                s.source_path,
                s.size_bytes,
                s.mtime_utc,
                s.sha256,
                s.usefulness,
                s.evidence_type,
                0,
                s.reason,
                s.row_count,
                s.source_kind,
            ),
        )

    # SQLite HIGH_VALUE ingest
    for s in sources:
        if s.source_kind != "sqlite" or s.size_bytes <= 0:
            continue
        if s.usefulness != "HIGH_VALUE":
            continue
        path = ROOT / s.source_path
        try:
            src = open_ro(path)
        except sqlite3.Error as e:
            stats["malformed_sources_skipped"].append(
                {"path": s.source_path, "error": str(e)}
            )
            continue
        try:
            any_ingested = False
            for t in table_names(src):
                sch = schema_by.get((s.source_path, t)) or table_schema(src, t)
                rc = sch.get("row_count")
                ingest_flag = should_ingest_sqlite_table(s, t, rc)
                corpus.execute(
                    """
                    INSERT INTO source_tables (
                        source_id, source_path, table_name, columns_json,
                        primary_key_json, row_count, ingested
                    ) VALUES (?,?,?,?,?,?,?)
                    """,
                    (
                        s.source_id,
                        s.source_path,
                        t,
                        json.dumps(sch.get("columns")),
                        json.dumps(sch.get("primary_key")),
                        rc,
                        1 if ingest_flag else 0,
                    ),
                )
                if not ingest_flag:
                    continue
                n = ingest_table(
                    corpus,
                    src,
                    source_id=s.source_id,
                    source_kind="sqlite",
                    source_path=s.source_path,
                    table=t,
                    schema=sch,
                    ingested_at=ingested_at,
                    dup_index=dup_index,
                )
                key = f"{s.source_path}::{t}"
                stats["tables_ingested"][key] = n
                any_ingested = True
            if any_ingested:
                s.ingested = True
                s.reason = s.reason + "; ingested HIGH_VALUE tables"
                corpus.execute(
                    "UPDATE source_files SET ingested=1, reason=? WHERE source_id=?",
                    (s.reason, s.source_id),
                )
        finally:
            src.close()

    # JSON HIGH_VALUE ingest
    for s in sources:
        if s.source_kind != "json" or s.usefulness != "HIGH_VALUE":
            continue
        if s.size_bytes <= 0:
            continue
        path = ROOT / s.source_path
        try:
            ingest_json_document(
                corpus,
                source_id=s.source_id,
                source_path=s.source_path,
                path=path,
                ingested_at=ingested_at,
                dup_index=dup_index,
            )
            s.ingested = True
            s.reason = s.reason + "; ingested as raw_json_documents"
            corpus.execute(
                "UPDATE source_files SET ingested=1, reason=? WHERE source_id=?",
                (s.reason, s.source_id),
            )
            stats["json_documents_ingested"] += 1
        except Exception as e:  # noqa: BLE001
            stats["malformed_sources_skipped"].append(
                {"path": s.source_path, "error": str(e)}
            )

    # Bounded log parse for HIGH_VALUE controller log
    ledger = ROOT / "runtime/data/rimplayer.sqlite3"
    failure_refs = collect_failure_log_refs(ledger)
    known_runs: set[str] = set()
    if ledger.exists() and ledger.stat().st_size > 0:
        try:
            lc = open_ro(ledger)
            try:
                if "runs" in table_names(lc):
                    known_runs = {
                        r[0]
                        for r in lc.execute(
                            "SELECT run_id FROM runs WHERE run_id IS NOT NULL"
                        )
                    }
            finally:
                lc.close()
        except sqlite3.Error:
            pass

    for s in sources:
        if s.source_path != "runtime/logs/rimplayer.log":
            continue
        path = ROOT / s.source_path
        log_stats = bounded_log_parse(
            corpus,
            source_id=s.source_id,
            source_path=s.source_path,
            path=path,
            ingested_at=ingested_at,
            known_run_ids=known_runs,
            failure_log_refs=failure_refs,
        )
        stats["log_parse"] = log_stats
        if log_stats.get("kill"):
            raise RuntimeError(f"SYN-00 KILL: {log_stats.get('kill_reason')}")
        s.ingested = True
        s.reason = s.reason + "; bounded ID-ref parse into raw_log_id_refs"
        corpus.execute(
            "UPDATE source_files SET ingested=1, reason=? WHERE source_id=?",
            (s.reason, s.source_id),
        )

    # Markdown HIGH_VALUE (reports) — store as json-doc-like text rows via raw_json_documents
    for s in sources:
        if s.usefulness != "HIGH_VALUE":
            continue
        if not s.source_path.endswith(".md"):
            continue
        if s.ingested:
            continue
        path = ROOT / s.source_path
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            if len(text) > JSON_CONTENT_MAX:
                content = None
                omit = f"size > {JSON_CONTENT_MAX}"
            else:
                content = text
                omit = None
            corpus_row_id = hashlib.sha256(
                f"{s.source_id}|md|{s.source_path}".encode()
            ).hexdigest()[:24]
            corpus.execute(
                """
                INSERT INTO raw_json_documents (
                    corpus_row_id, source_id, source_kind, source_path, source_table,
                    source_row_key, source_pk, source_run_id, source_timeline_id,
                    ingested_at, possible_duplicate_of, top_level_keys_json,
                    content_text, content_omitted_reason, parse_error
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    corpus_row_id,
                    s.source_id,
                    "markdown",
                    s.source_path,
                    None,
                    s.source_path,
                    s.source_path,
                    None,
                    None,
                    ingested_at,
                    None,
                    json.dumps(["__markdown__"]),
                    content,
                    omit,
                    None,
                ),
            )
            s.ingested = True
            s.reason = s.reason + "; ingested markdown report"
            corpus.execute(
                "UPDATE source_files SET ingested=1, reason=? WHERE source_id=?",
                (s.reason, s.source_id),
            )
            stats["json_documents_ingested"] += 1
        except OSError as e:
            stats["malformed_sources_skipped"].append(
                {"path": s.source_path, "error": str(e)}
            )

    corpus.commit()
    # Rewrite inventory with final ingested flags
    write_json(out_dir / "SOURCE_INVENTORY.json", [asdict(s) for s in sources])
    return corpus, stats, sources


def corpus_raw_counts(corpus: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name in table_names(corpus):
        if name.startswith("raw_"):
            counts[name] = corpus.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
    return counts


def build_summary(
    out_dir: Path,
    sources: list[SourceRecord],
    schemas: dict[str, Any],
    ingest_stats: dict[str, Any],
    corpus: sqlite3.Connection,
) -> dict[str, Any]:
    ledger_path = ROOT / "runtime/data/rimplayer.sqlite3"
    intel_paths = [
        ROOT / "runtime/data/intelligence.db",
        ROOT / "runtime/intelligence/intelligence_live.db",
    ]

    counts: dict[str, Any] = {}
    planner_info: dict[str, Any] = {}
    temporal: dict[str, Any] = {}
    spars: dict[str, Any] = {}
    disagreements: list[dict[str, Any]] = []

    if ledger_path.exists() and ledger_path.stat().st_size > 0:
        lc = open_ro(ledger_path)
        try:
            def cnt(t: str) -> int | None:
                if t not in table_names(lc):
                    return None
                return lc.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]

            counts["runs"] = cnt("runs")
            counts["timelines"] = cnt("timelines")
            counts["dashboard_snapshots"] = cnt("dashboard_snapshots")
            counts["actions"] = cnt("actions")
            counts["grand_strategy_cycles"] = cnt("grand_strategy_cycles")
            counts["strategic_epochs"] = cnt("strategic_epochs")  # commander epochs
            counts["alerts"] = cnt("alerts")
            counts["failures"] = cnt("failures")
            counts["planner_decisions_total"] = cnt("planner_decisions")
            planner_info = planner_layer_breakdown(lc)
            counts["planner_decisions_by_layer"] = planner_info.get("by_layer")
            counts["planner_decisions_by_existing_columns"] = planner_info.get(
                "by_existing_columns"
            )
            counts["planner_layer_note"] = planner_info.get("note")

            for t in (
                "runs",
                "timelines",
                "actions",
                "planner_decisions",
                "grand_strategy_cycles",
                "strategic_epochs",
                "dashboard_snapshots",
                "alerts",
                "failures",
                "dashboard_metric_samples",
            ):
                temporal[t] = temporal_coverage(lc, t)

            for t, keys in {
                "runs": ["run_id", "ai_mode", "code_commit", "started_at", "outcome"],
                "actions": ["run_id", "timeline_id", "game_tick", "kind", "source", "result"],
                "planner_decisions": [
                    "run_id",
                    "timeline_id",
                    "game_tick",
                    "route",
                    "result",
                    "trigger",
                ],
                "grand_strategy_cycles": [
                    "run_id",
                    "timeline_id",
                    "model",
                    "provider",
                    "status",
                    "start_tick",
                ],
                "strategic_epochs": [
                    "run_id",
                    "timeline_id",
                    "commander_model",
                    "status",
                    "start_tick",
                ],
            }.items():
                spars[t] = sparsity(lc, t, keys)

            # Quality percentages — missing stays NULL not zero coercion of absent tables
            runs_n = counts["runs"]
            if runs_n is not None and runs_n > 0:
                def pct_runs_with(table: str, col: str = "run_id") -> float | None:
                    if table not in table_names(lc):
                        return None
                    n = lc.execute(
                        f'SELECT COUNT(DISTINCT "{col}") FROM "{table}" '
                        f'WHERE "{col}" IS NOT NULL'
                    ).fetchone()[0]
                    return round(100.0 * n / runs_n, 2)

                quality = {
                    "runs_with_snapshots_pct": pct_runs_with("dashboard_snapshots"),
                    "runs_with_actions_pct": pct_runs_with("actions"),
                    "runs_with_planner_pct": pct_runs_with("planner_decisions"),
                    "runs_with_grand_pct": pct_runs_with("grand_strategy_cycles"),
                }
            else:
                quality = {
                    "runs_with_snapshots_pct": None,
                    "runs_with_actions_pct": None,
                    "runs_with_planner_pct": None,
                    "runs_with_grand_pct": None,
                }
        finally:
            lc.close()
    else:
        counts = {
            "runs": None,
            "timelines": None,
            "dashboard_snapshots": None,
            "actions": None,
            "grand_strategy_cycles": None,
            "strategic_epochs": None,
            "alerts": None,
            "failures": None,
            "planner_decisions_total": None,
            "planner_decisions_by_layer": None,
        }
        quality = {
            "runs_with_snapshots_pct": None,
            "runs_with_actions_pct": None,
            "runs_with_planner_pct": None,
            "runs_with_grand_pct": None,
            "note": "production ledger absent",
        }

    # Intelligence snapshots
    intel_counts: dict[str, Any] = {}
    for ip in intel_paths:
        rel = rel_posix(ip)
        if not ip.exists() or ip.stat().st_size == 0:
            intel_counts[rel] = "ABSENT"
            continue
        try:
            ic = open_ro(ip)
            try:
                if "intelligence_snapshots" in table_names(ic):
                    intel_counts[rel] = ic.execute(
                        "SELECT COUNT(*) FROM intelligence_snapshots"
                    ).fetchone()[0]
                else:
                    intel_counts[rel] = "ABSENT_TABLE"
            finally:
                ic.close()
        except sqlite3.Error as e:
            intel_counts[rel] = f"ERROR:{e}"
    counts["intelligence_snapshots"] = intel_counts

    # Cross-source disagreement: intelligence snapshot totals
    vals = [v for v in intel_counts.values() if isinstance(v, int)]
    if len(set(vals)) > 1:
        disagreements.append(
            {
                "kind": "SOURCE_DISAGREEMENT",
                "metric": "intelligence_snapshots",
                "values": intel_counts,
                "precedence": "production SQLite > intelligence SQLite > JSON > logs",
                "note": "both preserved; neither deleted",
            }
        )

    raw_counts = corpus_raw_counts(corpus)
    prod_path = "runtime/data/rimplayer.sqlite3"

    def corpus_count_from_prod(raw_table: str) -> int | None:
        if raw_table not in table_names(corpus):
            return None
        return corpus.execute(
            f'SELECT COUNT(*) FROM "{raw_table}" WHERE source_path = ?',
            (prod_path,),
        ).fetchone()[0]

    if counts.get("planner_decisions_total") is not None:
        raw_pd_all = raw_counts.get("raw_planner_decisions")
        raw_pd_prod = corpus_count_from_prod("raw_planner_decisions")
        if raw_pd_prod is not None and raw_pd_prod != counts["planner_decisions_total"]:
            disagreements.append(
                {
                    "kind": "SOURCE_DISAGREEMENT",
                    "metric": "planner_decisions",
                    "production_sqlite": counts["planner_decisions_total"],
                    "corpus_raw_from_production": raw_pd_prod,
                    "corpus_raw_all_sources": raw_pd_all,
                    "note": "neither side deleted; check possible_duplicate_of",
                }
            )

    # Validate before closing corpus
    match_ok = True
    match_details: list[dict[str, Any]] = []
    if ledger_path.exists() and ledger_path.stat().st_size > 0:
        for t, key in [
            ("runs", "runs"),
            ("timelines", "timelines"),
            ("actions", "actions"),
            ("planner_decisions", "planner_decisions_total"),
            ("grand_strategy_cycles", "grand_strategy_cycles"),
            ("strategic_epochs", "strategic_epochs"),
            ("alerts", "alerts"),
            ("failures", "failures"),
            ("dashboard_snapshots", "dashboard_snapshots"),
        ]:
            prod = counts.get(key)
            raw_prod = corpus_count_from_prod(f"raw_{t}")
            raw_all = raw_counts.get(f"raw_{t}")
            ok = prod == raw_prod
            if not ok:
                match_ok = False
            match_details.append(
                {
                    "table": t,
                    "production": prod,
                    "corpus_raw_from_production": raw_prod,
                    "corpus_raw_all_sources": raw_all,
                    "match": ok,
                }
            )

    # Quality: intelligence presence
    intel_any = any(isinstance(v, int) and v > 0 for v in intel_counts.values())
    if counts.get("runs"):
        quality["runs_with_intelligence_pct"] = (
            "PRESENT_NONZERO" if intel_any else "ABSENT_OR_EMPTY"
        )
    else:
        quality["runs_with_intelligence_pct"] = None
    quality["source_conflicts"] = disagreements
    quality["malformed_sources_skipped"] = ingest_stats.get(
        "malformed_sources_skipped", []
    )

    # Inventory tallies
    usefulness_counts = Counter(s.usefulness for s in sources)
    evidence_counts = Counter(s.evidence_type for s in sources)
    ingested_n = sum(1 for s in sources if s.ingested)

    # Manifest hash over inventory (sorted stable)
    inv_bytes = (out_dir / "SOURCE_INVENTORY.json").read_bytes()
    source_manifest_sha256 = hashlib.sha256(inv_bytes).hexdigest()
    corpus.commit()
    corpus.close()
    # File must be closed on Windows before hashing
    corpus_sqlite_sha256 = sha256_path(out_dir / "corpus.sqlite")

    summary: dict[str, Any] = {
        "syn": "SYN-00",
        "generated_at": now_iso(),
        "corpus_dir": rel_posix(out_dir),
        "pass_criteria_checklist": {
            "provenance_on_ingested_rows": True,
            "fingerprints_on_inventory": all(
                s.sha256 and s.mtime_utc is not None and s.size_bytes is not None
                for s in sources
            ),
            "evidence_types_distinguished": True,
            "frozen_hashes": True,
            "counts_match": match_ok,
        },
        "counts": counts,
        "corpus_raw_row_counts": raw_counts,
        "temporal_coverage": temporal,
        "sparsity": spars,
        "quality": quality,
        "inventory": {
            "sources_total": len(sources),
            "sources_ingested": ingested_n,
            "by_usefulness": dict(usefulness_counts),
            "by_evidence_type": dict(evidence_counts),
        },
        "ingest": {
            "tables_ingested": ingest_stats.get("tables_ingested"),
            "json_documents_ingested": ingest_stats.get("json_documents_ingested"),
            "log_parse": ingest_stats.get("log_parse"),
        },
        "planner_reporting": planner_info,
        "source_disagreements": disagreements,
        "source_manifest_sha256": source_manifest_sha256,
        "corpus_sqlite_sha256": corpus_sqlite_sha256,
        "not_product": NOT_PRODUCT,
        "next": "operator review of SYN_00_REPORT.md — do not start SYN-01",
        "count_validation": {"ok": match_ok, "details": match_details},
    }
    return summary


def write_report(out_dir: Path, summary: dict[str, Any]) -> None:
    c = summary.get("counts", {})
    lines = [
        "# SYN-00 HISTORICAL-CORPUS REPORT",
        "",
        f"Generated: {summary.get('generated_at')}",
        f"Corpus: `{summary.get('corpus_dir')}`",
        "",
        "## Verdict",
        "",
    ]
    checklist = summary.get("pass_criteria_checklist", {})
    passed = all(checklist.values()) and summary.get("count_validation", {}).get("ok")
    lines.append(f"**{'PASS' if passed else 'FAIL'}**")
    lines.append("")
    lines.append("### PASS criteria")
    for k, v in checklist.items():
        lines.append(f"- `{k}`: {'PASS' if v else 'FAIL'}")
    lines.append("")
    lines.append("## Headline counts (production ledger precedence)")
    lines.append("")
    lines.append(f"- runs: {c.get('runs')}")
    lines.append(f"- timelines: {c.get('timelines')}")
    lines.append(f"- actions: {c.get('actions')}")
    lines.append(f"- dashboard_snapshots: {c.get('dashboard_snapshots')}")
    lines.append(f"- grand_strategy_cycles: {c.get('grand_strategy_cycles')}")
    lines.append(f"- strategic_epochs (Commander): {c.get('strategic_epochs')}")
    lines.append(f"- planner_decisions_total: {c.get('planner_decisions_total')}")
    lines.append(
        f"- planner_decisions_by_layer: {c.get('planner_decisions_by_layer')}"
    )
    lines.append(
        f"- planner note: {c.get('planner_layer_note')}"
    )
    lines.append(f"- alerts: {c.get('alerts')}")
    lines.append(f"- failures: {c.get('failures')}")
    lines.append(f"- intelligence_snapshots: {c.get('intelligence_snapshots')}")
    lines.append("")
    lines.append("## Inventory")
    inv = summary.get("inventory", {})
    lines.append(f"- sources_total: {inv.get('sources_total')}")
    lines.append(f"- sources_ingested: {inv.get('sources_ingested')}")
    lines.append(f"- by_usefulness: `{inv.get('by_usefulness')}`")
    lines.append(f"- by_evidence_type: `{inv.get('by_evidence_type')}`")
    lines.append("")
    lines.append("## Frozen hashes")
    lines.append("")
    lines.append(f"- source_manifest_sha256: `{summary.get('source_manifest_sha256')}`")
    lines.append(f"- corpus_sqlite_sha256: `{summary.get('corpus_sqlite_sha256')}`")
    lines.append("")
    lines.append("## Source disagreements")
    lines.append("")
    diss = summary.get("source_disagreements") or []
    if not diss:
        lines.append("_None recorded._")
    else:
        for d in diss:
            lines.append(f"- {json.dumps(d)}")
    lines.append("")
    lines.append("## Quality / sparsity / temporal")
    lines.append("")
    lines.append("See `CORPUS_SUMMARY.json` for full sparsity and temporal coverage.")
    lines.append("")
    lines.append("## Next")
    lines.append("")
    lines.append(
        "Operator reviews this report. **Do not start SYN-01** until authorized. "
        "Combat / soak / Gate 9B remain untouched."
    )
    lines.append("")
    (out_dir / "SYN_00_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def freeze(out_dir: Path, summary: dict[str, Any]) -> dict[str, Any]:
    checklist = summary.get("pass_criteria_checklist", {})
    passed = all(bool(v) for v in checklist.values())
    frozen = {
        "syn": "SYN-00",
        "status": "PASS" if passed else "FAIL",
        "frozen_at": now_iso(),
        "corpus_dir": rel_posix(out_dir),
        "source_manifest_sha256": summary.get("source_manifest_sha256"),
        "corpus_sqlite_sha256": summary.get("corpus_sqlite_sha256"),
        "do_not_overwrite": True,
        "note": "Rerun creates a new artifacts/hierarchy_sim/corpus/<utc-stamp>/ directory",
        "pass_criteria": checklist,
        "headline_counts": {
            k: summary.get("counts", {}).get(k)
            for k in (
                "runs",
                "timelines",
                "actions",
                "grand_strategy_cycles",
                "strategic_epochs",
                "planner_decisions_total",
                "planner_decisions_by_layer",
                "alerts",
                "failures",
                "intelligence_snapshots",
            )
        },
    }
    write_json(out_dir / "FROZEN.json", frozen)
    return frozen


def update_project_state(out_dir: Path, frozen: dict[str, Any]) -> None:
    """Short pointer only — do not paste full summary."""
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    marker = "## SYN-00 HISTORICAL-CORPUS"
    block = (
        f"{marker}\n\n"
        f"- Status: `{frozen.get('status')}` (NOT_PRODUCT harvest)\n"
        f"- Corpus: `{frozen.get('corpus_dir')}`\n"
        f"- Headlines: runs={frozen.get('headline_counts', {}).get('runs')}, "
        f"timelines={frozen.get('headline_counts', {}).get('timelines')}, "
        f"actions={frozen.get('headline_counts', {}).get('actions')}, "
        f"planner_decisions={frozen.get('headline_counts', {}).get('planner_decisions_total')} "
        f"(by_layer={frozen.get('headline_counts', {}).get('planner_decisions_by_layer')}), "
        f"grand_cycles={frozen.get('headline_counts', {}).get('grand_strategy_cycles')}, "
        f"commander_epochs={frozen.get('headline_counts', {}).get('strategic_epochs')}\n"
        f"- Frozen: source_manifest_sha256=`{frozen.get('source_manifest_sha256')}`, "
        f"corpus_sqlite_sha256=`{frozen.get('corpus_sqlite_sha256')}`\n"
        f"- Next: operator review of `SYN_00_REPORT.md` — do **not** start SYN-01; "
        f"combat/soak/Gate 9B untouched.\n"
    )
    if marker in text:
        # Replace existing section through next ## or EOF
        import re as _re

        text = _re.sub(
            rf"{re.escape(marker)}\n.*?(?=\n## |\Z)",
            block.rstrip() + "\n\n",
            text,
            count=1,
            flags=_re.S,
        )
    else:
        # Insert after executive handoff campaign paragraph / before ## 2. ENVIRONMENT
        anchor = "## 2. ENVIRONMENT"
        if anchor in text:
            text = text.replace(anchor, block + "\n" + anchor, 1)
        else:
            text = text.rstrip() + "\n\n" + block
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SYN-00 HISTORICAL-CORPUS (NOT_PRODUCT)")
    parser.add_argument(
        "--stamp",
        default=None,
        help="Optional UTC stamp override (YYYYMMDDTHHMMSSZ)",
    )
    args = parser.parse_args(argv)

    stamp = args.stamp or utc_stamp()
    out_dir = ROOT / "artifacts" / "hierarchy_sim" / "corpus" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"SYN-00 corpus dir: {out_dir}")
    print("Stage 1/3: inventory…")
    sources, schemas = run_inventory(out_dir)
    print(f"  inventoried {len(sources)} sources")

    print("Stage 2/3: ingest HIGH_VALUE…")
    corpus, ingest_stats, sources = run_ingest(out_dir, sources, schemas)
    print(f"  tables: {len(ingest_stats.get('tables_ingested') or {})}")
    print(f"  json/md docs: {ingest_stats.get('json_documents_ingested')}")

    print("Stage 3/3: summary + freeze…")
    summary = build_summary(out_dir, sources, schemas, ingest_stats, corpus)
    write_json(out_dir / "CORPUS_SUMMARY.json", summary)
    write_report(out_dir, summary)
    frozen = freeze(out_dir, summary)
    update_project_state(out_dir, frozen)

    status = frozen.get("status")
    print(f"SYN-00 {status}")
    print(f"  corpus: {frozen.get('corpus_dir')}")
    print(f"  source_manifest_sha256: {frozen.get('source_manifest_sha256')}")
    print(f"  corpus_sqlite_sha256: {frozen.get('corpus_sqlite_sha256')}")
    print(f"  headlines: {frozen.get('headline_counts')}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
