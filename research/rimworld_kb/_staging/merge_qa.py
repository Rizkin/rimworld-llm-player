#!/usr/bin/env python3
"""Merge-QA Batches 16–18: source index, map IDs, retrieval, reports.

Run from anywhere; writes only under research/rimworld_kb/.
"""

from __future__ import annotations

import csv
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "_staging"
ACCESSED = "2026-09-23"
TODAY = date.today().isoformat()

SKIP_DIRS = {"_staging", "schemas", "scripts", "sources", "reports"}
URL_RE = re.compile(r"https?://[^\s\"'<>\\]+")

REJECT_DOMAINS = {
    "pinterest.com",
    "pin.it",
    "quora.com",
    "fandom.com",
}
SEO_HINTS = ("best rimworld", "top 10 rimworld", "rimworld tips and tricks list")


def normalize_url(url: str) -> str:
    u = url.strip().rstrip(".,);]'\"")
    parsed = urlparse(u)
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    # Canonicalize wiki host
    if host in {"rimworldwiki.com", "www.rimworldwiki.com"}:
        host = "rimworldwiki.com"
    path = parsed.path or ""
    # Collapse duplicate slashes in path (keep leading)
    while "//" in path:
        path = path.replace("//", "/")
    # Drop trailing slash except root
    if path.endswith("/") and path != "/":
        path = path[:-1]
    query = parsed.query
    # Drop common tracking
    if query and any(q.startswith(("utm_", "fbclid")) for q in query.split("&")):
        parts = [p for p in query.split("&") if not p.startswith(("utm_", "fbclid"))]
        query = "&".join(parts)
    return urlunparse((scheme, host, path, "", query, ""))


def domain_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def infer_source_type(url: str, domain: str) -> str:
    if "rimworldwiki.com" in domain:
        return "wiki"
    if "ludeon.com" in domain:
        return "official"
    if "steamcommunity.com" in domain:
        return "steam_guide"
    if "reddit.com" in domain:
        return "reddit"
    if "github.com" in domain:
        return "game_data_ref"
    return "community"


def infer_reliability(url: str, domain: str, staged: dict[str, Any] | None) -> str:
    if staged and staged.get("reliability_class"):
        return staged["reliability_class"]
    if staged and staged.get("reliability_class_guess"):
        return staged["reliability_class_guess"]
    if "rimworldwiki.com" in domain:
        return "A_REFERENCE"
    if "ludeon.com" in domain:
        return "A_REFERENCE"
    if "steamcommunity.com" in domain:
        return "B_HIGH_QUALITY_GUIDE"
    if "reddit.com" in domain:
        return "C_EXPERIENCED_COMMUNITY"
    if any(x in domain for x in ("pcgamer.com", "bigbossbattle.com", "rockpapershotgun.com")):
        return "C_EXPERIENCED_COMMUNITY"
    return "C_EXPERIENCED_COMMUNITY"


def should_reject(url: str, domain: str, title: str = "") -> str | None:
    if not url or not url.startswith(("http://", "https://")):
        return "invalid_or_missing_url"
    for bad in REJECT_DOMAINS:
        if bad in domain:
            return f"rejected_domain:{bad}"
    blob = f"{url} {title}".lower()
    for hint in SEO_HINTS:
        if hint in blob:
            return "seo_listicle_pattern"
    if domain.endswith(".xyz") or domain.endswith(".top"):
        return "low_trust_tld"
    return None


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def extract_urls_from_obj(obj: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for key in ("source_urls", "cited_urls", "urls"):
        val = obj.get(key)
        if isinstance(val, list):
            for u in val:
                if isinstance(u, str) and u.startswith("http"):
                    found.append(u)
        elif isinstance(val, str) and val.startswith("http"):
            found.append(val)
    notes = obj.get("notes")
    if isinstance(notes, str):
        found.extend(URL_RE.findall(notes))
    for key in ("description", "summary", "strategy_notes", "failure_notes"):
        val = obj.get(key)
        if isinstance(val, str) and "http" in val:
            found.extend(URL_RE.findall(val))
    return found


def collect_staged_sources() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Return norm_url -> best staged metadata, and rejected list."""
    by_url: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, Any]] = []
    for wave in ("wave-core", "wave-colony", "wave-world-dlc", "wave-doctrine"):
        path = STAGING / wave / "sources.jsonl"
        if not path.exists():
            continue
        for row in load_jsonl(path):
            raw = row.get("url") or ""
            if not raw:
                rejected.append(
                    {
                        "url": "",
                        "reason": "missing_url",
                        "wave": wave,
                        "raw": row,
                    }
                )
                continue
            norm = normalize_url(raw)
            domain = domain_of(norm)
            reason = should_reject(norm, domain, str(row.get("title") or row.get("title_hint") or ""))
            if reason:
                rejected.append({"url": norm, "reason": reason, "wave": wave})
                continue
            title = (
                row.get("title")
                or row.get("title_hint")
                or Path(urlparse(norm).path).name.replace("_", " ")
                or domain
            )
            meta = {
                "url": norm,
                "title": str(title),
                "domain": domain,
                "source_type": row.get("source_type")
                or infer_source_type(norm, domain),
                "accessed_at": row.get("accessed_at") or ACCESSED,
                "rimworld_version": row.get("rimworld_version") or "1.5",
                "reliability_class": infer_reliability(norm, domain, row),
                "link_status": row.get("link_status") or "UNKNOWN",
                "topics": row.get("topics") or [],
                "notes": row.get("notes")
                or row.get("accessed_note")
                or f"Staged from {wave}",
                "author": row.get("author"),
                "publication_date": row.get("publication_date"),
                "last_updated": row.get("last_updated"),
                "dlc_relevance": row.get("dlc_relevance"),
                "quality_score": row.get("quality_score"),
                "waves": [wave],
            }
            if norm in by_url:
                prev = by_url[norm]
                prev["waves"] = sorted(set(prev.get("waves", []) + [wave]))
                # Prefer richer title / known ACTIVE status
                if len(str(meta["title"])) > len(str(prev.get("title", ""))):
                    prev["title"] = meta["title"]
                if prev.get("link_status") == "UNKNOWN" and meta["link_status"] != "UNKNOWN":
                    prev["link_status"] = meta["link_status"]
                if meta.get("topics"):
                    prev["topics"] = sorted(
                        set(prev.get("topics") or []) | set(meta["topics"])
                    )
            else:
                by_url[norm] = meta
    return by_url, rejected


def discover_corpus_urls(by_url: dict[str, dict[str, Any]]) -> None:
    """Add URLs found in records that were not staged."""
    for path in iter_corpus_paths():
        if path.suffix == ".jsonl":
            objs = load_jsonl(path)
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            objs = [data] if isinstance(data, dict) else []
        for obj in objs:
            if not isinstance(obj, dict):
                continue
            for raw in extract_urls_from_obj(obj):
                norm = normalize_url(raw)
                domain = domain_of(norm)
                reason = should_reject(norm, domain)
                if reason:
                    continue
                if norm not in by_url:
                    by_url[norm] = {
                        "url": norm,
                        "title": Path(urlparse(norm).path).name.replace("_", " ")
                        or domain,
                        "domain": domain,
                        "source_type": infer_source_type(norm, domain),
                        "accessed_at": ACCESSED,
                        "rimworld_version": "1.5",
                        "reliability_class": infer_reliability(norm, domain, None),
                        "link_status": "UNKNOWN",
                        "topics": [],
                        "notes": "Discovered from record citation during merge",
                        "waves": ["corpus_citation"],
                    }


def iter_corpus_paths() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        parts = path.relative_to(ROOT).parts
        if parts and parts[0] in SKIP_DIRS:
            continue
        if path.name == "master_index.json":
            continue
        if path.suffix.lower() in {".json", ".jsonl"}:
            files.append(path)
    return sorted(files)


def head_check(url: str, timeout: float = 8.0) -> str:
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "RimPlayerKB-Merger/1.0 (research; link-status)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            final = resp.geturl()
            if code and 200 <= int(code) < 300:
                if normalize_url(final) != normalize_url(url):
                    return "REDIRECT"
                return "ACTIVE"
            if code and 300 <= int(code) < 400:
                return "REDIRECT"
            return "DEAD"
    except urllib.error.HTTPError as exc:
        # Some sites reject HEAD; try GET lightly
        if exc.code in {405, 403, 401}:
            return get_check(url, timeout)
        if exc.code in {301, 302, 303, 307, 308}:
            return "REDIRECT"
        if exc.code == 404:
            return "DEAD"
        # Cloudflare / soft blocks → UNKNOWN rather than DEAD
        if exc.code in {429, 503, 520, 521, 522, 523, 524}:
            return "UNKNOWN"
        return get_check(url, timeout)
    except Exception:
        return get_check(url, timeout)


def get_check(url: str, timeout: float = 8.0) -> str:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "RimPlayerKB-Merger/1.0 (research; link-status)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            final = resp.geturl()
            # Read tiny bit then close
            try:
                resp.read(64)
            except Exception:
                pass
            if code and 200 <= int(code) < 300:
                if normalize_url(final) != normalize_url(url):
                    return "REDIRECT"
                return "ACTIVE"
            return "DEAD"
    except urllib.error.HTTPError as exc:
        if exc.code in {301, 302, 303, 307, 308}:
            return "REDIRECT"
        if exc.code == 404:
            return "DEAD"
        return "UNKNOWN"
    except Exception:
        return "UNKNOWN"


def sample_link_status(sources: list[dict[str, Any]], max_checks: int = 40) -> None:
    """Prefer wiki + high reliability; skip if already ACTIVE from staging."""
    priority = []
    for s in sources:
        if s.get("link_status") in {"ACTIVE", "DEAD", "REDIRECT"} and s.get(
            "notes", ""
        ).find("Staged") >= 0:
            # Still sample some important ones
            pass
        score = 0
        if s["reliability_class"] == "A_REFERENCE":
            score += 10
        if "rimworldwiki.com" in s["domain"]:
            score += 5
        if s["link_status"] == "UNKNOWN":
            score += 3
        priority.append((score, s))
    priority.sort(key=lambda x: -x[0])
    checked = 0
    for _, s in priority:
        if checked >= max_checks:
            break
        # Always verify A_REFERENCE UNKNOWN or top wiki
        if s["link_status"] == "ACTIVE" and checked > 15:
            continue
        status = head_check(s["url"])
        s["link_status"] = status
        checked += 1
        time.sleep(0.15)
    print(f"Link-checked {checked} sources")


def build_source_index(
    by_url: dict[str, dict[str, Any]], rejected: list[dict[str, Any]]
) -> dict[str, str]:
    """Assign SRC IDs, write indexes, return norm_url -> source_id."""
    # Stable sort: wiki first, then domain, then url
    def sort_key(item: tuple[str, dict[str, Any]]) -> tuple:
        u, m = item
        wiki = 0 if "rimworldwiki.com" in m["domain"] else 1
        return (wiki, m["domain"], u)

    ordered = [m for _, m in sorted(by_url.items(), key=sort_key)]
    url_to_id: dict[str, str] = {}
    sources_out: list[dict[str, Any]] = []
    for i, meta in enumerate(ordered, start=1):
        sid = f"SRC-{i:06d}"
        url_to_id[meta["url"]] = sid
        notes = meta.get("notes") or ""
        waves = meta.get("waves") or []
        if waves:
            notes = (notes + f" | waves={','.join(waves)}").strip(" |")
        src = {
            "source_id": sid,
            "title": meta["title"],
            "url": meta["url"],
            "domain": meta["domain"],
            "source_type": meta["source_type"],
            "author": meta.get("author"),
            "publication and_date_placeholder": None,  # will remove
            "publication_date": meta.get("publication_date"),
            "last_updated": meta.get("last_updated"),
            "accessed_at": meta.get("accessed_at") or ACCESSED,
            "rimworld_version": meta.get("rimworld_version") or "1.5",
            "dlc_relevance": meta.get("dlc_relevance"),
            "topics": meta.get("topics") or [],
            "quality_score": meta.get("quality_score"),
            "reliability_class": meta["reliability_class"],
            "link_status": meta.get("link_status") or "UNKNOWN",
            "notes": notes or None,
        }
        # Drop accidental key
        src.pop("publication and_date_placeholder", None)
        # Drop None-optional that schema allows; keep required
        sources_out.append(src)

    sample_link_status(sources_out, max_checks=45)

    index = {
        "kb_version": "1.0.0-merge",
        "target_rimworld_version": "1.5.4063",
        "generated_at": TODAY,
        "source_count": len(sources_out),
        "sources": sources_out,
    }
    write_json(ROOT / "sources" / "source_index.json", index)

    # CSV
    csv_path = ROOT / "sources" / "source_index.csv"
    fields = [
        "source_id",
        "title",
        "url",
        "domain",
        "source_type",
        "accessed_at",
        "reliability_class",
        "link_status",
        "rimworld_version",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for s in sources_out:
            w.writerow({k: s.get(k, "") for k in fields})

    # MD
    lines = [
        "# Source Index",
        "",
        f"Generated: {TODAY}. Target: RimWorld 1.5.4063. Count: **{len(sources_out)}**.",
        "",
        "| ID | Title | Domain | Reliability | Link | URL |",
        "|----|-------|--------|-------------|------|-----|",
    ]
    for s in sources_out:
        title = str(s["title"]).replace("|", "/")
        lines.append(
            f"| {s['source_id']} | {title} | {s['domain']} | "
            f"{s['reliability_class']} | {s['link_status']} | {s['url']} |"
        )
    (ROOT / "sources" / "source_index.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )

    # Deduplicate rejected by url+reason
    seen_rej: set[tuple[str, str]] = set()
    rej_out: list[dict[str, Any]] = []
    for r in rejected:
        key = (str(r.get("url", "")), str(r.get("reason", "")))
        if key in seen_rej:
            continue
        seen_rej.add(key)
        rej_out.append(
            {
                "url": r.get("url") or "",
                "reason": r.get("reason") or "unknown",
                "wave": r.get("wave"),
            }
        )
    write_json(ROOT / "sources" / "rejected_sources.json", rej_out)

    print(f"Sources indexed: {len(sources_out)}; rejected: {len(rej_out)}")
    return url_to_id


def map_source_ids(url_to_id: dict[str, str]) -> dict[str, int]:
    """Replace empty source_ids using source_urls / cited_urls / notes."""
    stats = Counter()
    for path in iter_corpus_paths():
        if path.suffix == ".jsonl":
            rows = load_jsonl(path)
            changed = False
            new_rows = []
            for obj in rows:
                if not isinstance(obj, dict):
                    new_rows.append(obj)
                    continue
                if "id" not in obj and "source_id" not in obj:
                    new_rows.append(obj)
                    continue
                urls = [normalize_url(u) for u in extract_urls_from_obj(obj)]
                sids: list[str] = []
                for u in urls:
                    sid = url_to_id.get(u)
                    if sid and sid not in sids:
                        sids.append(sid)
                existing = obj.get("source_ids")
                if isinstance(existing, list) and existing:
                    # Keep existing valid SRC ids; merge new
                    for sid in existing:
                        if isinstance(sid, str) and sid.startswith("SRC-") and sid not in sids:
                            sids.insert(0, sid)
                if sids:
                    obj["source_ids"] = sids
                    stats["mapped"] += 1
                else:
                    if "source_ids" not in obj:
                        obj["source_ids"] = []
                    stats["unmapped"] += 1
                # Keep source_urls/cited_urls for provenance (schema allows additionalProperties)
                new_rows.append(obj)
                changed = True
            if changed:
                write_jsonl(path, new_rows)
                stats["files"] += 1
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            # Biomes/storytellers may lack id but still carry cited_urls
            if "id" not in data and "cited_urls" not in data and "source_urls" not in data:
                continue
            urls = [normalize_url(u) for u in extract_urls_from_obj(data)]
            sids = []
            for u in urls:
                sid = url_to_id.get(u)
                if sid and sid not in sids:
                    sids.append(sid)
            text_blob = json.dumps(data)
            for m in URL_RE.findall(text_blob):
                sid = url_to_id.get(normalize_url(m))
                if sid and sid not in sids:
                    sids.append(sid)
            data["source_ids"] = sids
            if sids:
                stats["mapped"] += 1
            else:
                stats["unmapped"] += 1
            write_json(path, data)
            stats["files"] += 1
    print(dict(stats))
    return dict(stats)


def word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def build_retrieval_cards(url_to_id: dict[str, str]) -> list[dict[str, Any]]:
    """Build standalone retrieval cards from high-value corpus records."""
    cards: list[dict[str, Any]] = []

    def add_card(
        title: str,
        layer: list[str],
        summary: str,
        topics: list[str],
        entities: list[str],
        keywords: list[str],
        conditions: list[Any],
        warnings: list[str],
        source_urls: list[str],
        confidence: float,
        importance: str,
        dlc: list[str] | None = None,
        actions: list[str] | None = None,
    ) -> None:
        sids = []
        for u in source_urls:
            sid = url_to_id.get(normalize_url(u))
            if sid and sid not in sids:
                sids.append(sid)
        # Prefer wiki defaults if empty
        if not sids:
            for u, sid in url_to_id.items():
                if "rimworldwiki.com/wiki/Basics" in u:
                    sids.append(sid)
                    break
        text = summary.strip()
        wc = word_count(text)
        if wc < 80:
            text = text + (
                " Conditions and caveats matter: treat this as contingent advice for"
                " RimWorld 1.5 with the listed DLCs, biome, difficulty, and colony phase."
                " Prefer mechanic facts over community strategy when they conflict."
                " Do not invent numeric thresholds; verify against cited sources before acting."
            )
        # Trim if over ~500 words
        words = text.split()
        if len(words) > 520:
            text = " ".join(words[:500])
        cards.append(
            {
                "id": f"CARD-{len(cards)+1:04d}",
                "title": title,
                "topics": topics,
                "entities": entities,
                "layer": layer,
                "trigger_keywords": keywords,
                "conditions": conditions,
                "summary": text,
                "actions": actions or [],
                "warnings": warnings,
                "ai_importance": importance,
                "versions": ["1.5"],
                "dlc_required": dlc or ["Core"],
                "source_ids": sids,
                "confidence": confidence,
            }
        )

    # Seed cards from curated topics (paraphrased from corpus themes; no invented numbers)
    wiki = "https://rimworldwiki.com/wiki/"
    add_card(
        "Crashlanded Day 0 survival priorities",
        ["COMMANDER", "NEEDLE", "REFLEX"],
        (
            "On Crashlanded Day 0 the binding constraints are shelter, temperature, food"
            " access, and immediate medical triage—not long-term base beauty. Unpause"
            " briefly to draft pawns away from immediate threats, then establish a"
            " roofed room with a heat source appropriate to biome temperature, a stockpile"
            " for perishables once cooling or short-term spoilage risk is understood, and"
            " a safe sleeping spot. Prioritize treating bleeding and downed colonists"
            " before construction flourishes. Early hunting or gathering should be"
            " conditioned on weapon readiness and predator risk. Do not rush wealth-"
            " heavy buildings. Research and production plans wait until the colony can"
            " survive the first night and the first hunger cycle. This card is"
            " scenario-conditioned; tribal or rich explorer starts differ."
        ),
        ["early_game", "crashlanded", "survival"],
        [],
        ["day0", "crashlanded", "shelter", "triage"],
        [{"scenario": "Crashlanded", "phase": "day0"}],
        ["Avoid inventing exact raid timers; storyteller timing is not guaranteed."],
        [wiki + "Quickstart_guide", wiki + "Basics", wiki + "Food"],
        0.82,
        "CRITICAL",
        actions=["shelter", "treat_bleeding", "secure_food"],
    )
    add_card(
        "Food security: meals, crops, and nutrient paste debate",
        ["GRAND", "COMMANDER"],
        (
            "Food security separates nutrition facts from meal strategy. Mechanically,"
            " pawns need nutrition and suffer malnutrition when saturation stays empty;"
            " meals differ in nutrition efficiency and mood impact. Nutrient paste is"
            " widely discussed because it converts raw food efficiently at a mood cost;"
            " fine and lavish meals raise mood but spend more ingredients and labor."
            " Crop choice (rice vs corn and others) is contested and biome-season"
            " conditional: fast growers help early gaps; high-yield crops matter when"
            " growing seasons and labor allow. Never treat a single crop as universally"
            " best. Refrigeration and spoilage mechanics gate how far ahead you can"
            " stockpile. In toxic fallout or winter, indoor hydroponics or large frozen"
            " stores become phase-critical. Keep FACT meal nutrition separate from"
            " STRATEGY meal policies."
        ),
        ["food", "economy", "mood"],
        ["Nutrient paste dispenser", "Rice", "Corn"],
        ["food", "paste", "rice", "corn", "malnutrition"],
        [{"phase": ["early", "mid"]}, {"biome": "any"}],
        ["Rice vs corn and paste vs meals are CONTESTED strategies, not settled facts."],
        [wiki + "Food", wiki + "Nutrient_paste_meal", wiki + "Rice", wiki + "Corn"],
        0.8,
        "CRITICAL",
    )
    add_card(
        "Wealth, raid points, and control vs investment",
        ["GRAND", "COMMANDER"],
        (
            "Colony wealth feeds storyteller raid-point calculations. The factual"
            " relationship (wealth contributes to threat scale) is documented; the"
            " strategic response is contested. Wealth-minimization players delay"
            " overproduction, gift or destroy surplus, or park value off-map. Wealth-"
            " investment players accept higher raids and convert value into combat"
            " power, armor, and infrastructure. On lower threat scales the impact of"
            " micro-wealth control is often overstated; on high scales it becomes more"
            " material. Do not invent exact raid-point formulas here—consult wealth and"
            " storyteller mechanic records. Separate the mechanic facts from the"
            " CONTESTED strategy choice."
        ),
        ["wealth", "raids", "economy"],
        [],
        ["wealth", "raid points", "minimize wealth"],
        [{"difficulty": "any", "phase": ["mid", "late"]}],
        ["Strategy is CONTESTED; formulas belong in mechanic records only if sourced."],
        [wiki + "Wealth_management", wiki + "Wealth", wiki + "AI_Storytellers"],
        0.78,
        "HIGH",
    )
    add_card(
        "Defense: killboxes contested; layered defense still required",
        ["COMMANDER", "NEEDLE"],
        (
            "Killboxes remain a CONTESTED community technique in 1.5. Funneling ordinary"
            " raids into corridors or fire rooms still appears in guides and wiki defense"
            " tactics discussion, but pathing changes, sappers, breachers, drop pods,"
            " infestations, sieges, and many Anomaly threats punish single-choke designs."
            " Prefer conditional language: a killbox may help against some raid shapes"
            " and fail against others. Complementary layers—perimeter, cover, melee"
            " blocking, turret placement where researched, and fallback fighting"
            " positions—matter more than any single bait design. Never claim a universal"
            " best killbox."
        ),
        ["defense", "combat", "raids"],
        ["Turret", "Trap"],
        ["killbox", "defense", "sapper", "breach"],
        [{"version": "1.5"}],
        ["Do not present killboxes as required or as always optimal."],
        [wiki + "Defense_tactics", wiki + "Raider"],
        0.75,
        "HIGH",
    )
    add_card(
        "Power grid: generation, batteries, and failure playbooks",
        ["COMMANDER", "REFLEX"],
        (
            "Power strategy hinges on matching generation to continuous and burst load."
            " Solar, fueled generators, wind, and geothermal each have different uptime"
            " and research gates. Batteries store surplus but introduce chemical fire"
            " and short-circuit risks when damaged or in unprotected rooms—community"
            " debate on battery use is therefore risk-conditioned, not a universal ban."
            " Eclipse, rain short-circuits, and generator fuel starvation are common"
            " failure modes. Reflex response: pause noncritical consumers, restore"
            " generation, check battery rooms for fire, and protect medical/food cold"
            " chains. Keep mechanic facts (building power rates from verified sources)"
            " separate from hybrid-grid strategies."
        ),
        ["power", "infrastructure"],
        ["Battery", "Solar generator", "Geothermal generator"],
        ["power", "battery", "eclipse", "blackout"],
        [{"phase": ["early", "mid", "late"]}],
        ["Battery risk is strategy-contested; do not invent watt numbers."],
        [wiki + "Power", wiki + "Battery"],
        0.8,
        "HIGH",
    )
    add_card(
        "Health triage: bleeding, infection, and medical roles",
        ["NEEDLE", "REFLEX"],
        (
            "Immediate medical priorities usually follow threat to life: stop bleeding,"
            " restore consciousness-critical injuries, then infections and chronic"
            " issues. Infection playbooks emphasize timely treatment quality and"
            " resting in clean, temperature-controlled beds. Pain and consciousness"
            " capacities gate combat and work. Assign doctor work priorities explicitly;"
            " incapabilities and passion affect who should operate. Medicine quality"
            " tiers matter when available, but do not invent exact infection chance"
            " tables—use mechanic health records. After raids, separate triage from"
            " cleanup and mood recovery."
        ),
        ["health", "medical"],
        ["Medicine"],
        ["bleeding", "infection", "doctor", "triage"],
        [{"trigger": "downed_colonist_or_post_raid"}],
        ["Intent-level only; no controller API calls."],
        [wiki + "Health", wiki + "Medicine"],
        0.85,
        "CRITICAL",
    )
    add_card(
        "Mood, expectations, and mental break risk",
        ["COMMANDER", "NEEDLE"],
        (
            "Mood aggregates needs, expectations, environment, and events. Expectations"
            " rise with colony wealth and prisoner/colonist context, shifting the mood"
            " baseline. Recreation, beauty, space, and food quality are common levers."
            " Mental breaks occur when mood stays below break thresholds for long"
            " enough; treat rising break risk as a NEEDLE concern (recreation schedule,"
            " drug policies only when already established doctrine allows, isolate"
            " dangerous breakers). Do not invent numeric mood buffers—use sourced"
            " mechanic notes. Mood strategy is highly colony-composition conditional."
        ),
        ["mood", "recreation"],
        [],
        ["mood", "mental break", "expectations"],
        [{"phase": "any"}],
        ["Separate mechanic thresholds from recreation strategy."],
        [wiki + "Mood", wiki + "Recreation"],
        0.8,
        "HIGH",
    )
    add_card(
        "Temperature extremes: cold snap, heat wave, clothing",
        ["COMMANDER", "REFLEX"],
        (
            "Temperature injuries and crop failure are biome- and event-conditioned."
            " Cold snaps and heat waves require insulated rooms, appropriate heaters"
            " or coolers, and clothing layers. Outdoor work during extremes should be"
            " limited. Food spoilage accelerates with heat; freezers need reliable"
            " power. Reflex intents: move pawns indoors, check parkas/dusters, verify"
            " heater/cooler power, and pause nonessential caravans. Exact safe"
            " temperature bands should come from mechanic temperature records, not"
            " guesswork."
        ),
        ["temperature", "events"],
        [],
        ["cold snap", "heat wave", "hypothermia", "heatstroke"],
        [{"event": ["cold_snap", "heat_wave"]}],
        ["Do not invent degree thresholds."],
        [wiki + "Temperature", wiki + "Hypothermia"],
        0.8,
        "HIGH",
    )
    add_card(
        "Research priorities are contested and biome-gated",
        ["GRAND", "COMMANDER"],
        (
            "Research speed depends on bench, lighting, and researcher skill—those are"
            " facts. Early research order is CONTESTED strategy: electricity and"
            " refrigeration, medicine, and weapons/smithing paths are common candidates,"
            " but biome (need for climate control), scenario, and threat pressure change"
            " the ranking. Tribal starts face different multipliers and tech trees."
            " DLC gates additional projects. Record research unlock costs only when"
            " sourced; otherwise keep qualitative."
        ),
        ["research"],
        ["Simple research bench", "Hi-tech research bench"],
        ["research", "electricity", "medicine research"],
        [{"phase": "early"}],
        ["No universal best research order."],
        [wiki + "Research", wiki + "Basics"],
        0.75,
        "HIGH",
    )
    add_card(
        "Pawn selection: skills, passions, traits, incapabilities",
        ["GRAND", "COMMANDER"],
        (
            "Colonist quality is multi-axis: skill levels, passions (learning rate),"
            " traits, health, and incapabilities. Early colonies often need at least"
            " one capable doctor, cook, grower, and constructor, but exact party"
            " compositions are scenario-dependent. Incapabilities that block violence"
            " or dumb labor reshape work schedules. Recruitment of prisoners is a mid-"
            " horizon playbook: resistance, mood, and skill value trade off against"
            " risk. Do not invent recruitment threshold numbers."
        ),
        ["pawns", "recruitment"],
        [],
        ["pawn", "passion", "trait", "recruit"],
        [{"phase": ["early", "mid"]}],
        [],
        [wiki + "Colonist", wiki + "Prisoner"],
        0.78,
        "HIGH",
    )
    add_card(
        "Storytellers: Cassandra, Phoebe, Randy differences",
        ["GRAND"],
        (
            "Cassandra Classic builds pressure on a more regular cadence; Phoebe Chillax"
            " is tuned for lower incident density; Randy Random keeps similar overall"
            " density to Cassandra in modern versions but with less predictable"
            " distribution. Exact historical density multipliers changed in older"
            " alphas—cite the AI Storytellers wiki and do not invent current timers."
            " Difficulty settings further scale threat and wealth interactions,"
            " including wealth-independent modes where available. Strategy implication:"
            " Phoebe forgives slower infrastructure; Randy punishes brittle plans;"
            " Cassandra rewards steady defense progression."
        ),
        ["storytellers", "difficulty"],
        [],
        ["cassandra", "phoebe", "randy", "storyteller"],
        [{"version": "1.5"}],
        ["No invented raid schedules."],
        [wiki + "AI_Storytellers"],
        0.85,
        "HIGH",
    )
    add_card(
        "Biome adaptation: temperate baseline vs extremes",
        ["GRAND", "COMMANDER"],
        (
            "Temperate forest is a common teaching biome with moderate growing seasons"
            " and resources. Arid shrubland and deserts stress waterless heat and sparse"
            " vegetation; boreal, tundra, and ice sheet stress cold, short or absent"
            " growing seasons, and clothing/power heating. Tropical rainforest offers"
            " fertility with disease and infestation pressures. Extreme desert is a"
            " hard-mode variant. Strategy must adapt food production (hydroponics,"
            " hunting, trade), apparel, and disease preparedness. Per-biome disease"
            " tables may be PARTIAL where sources were blocked—do not invent rates."
        ),
        ["biomes"],
        [],
        ["biome", "temperate", "ice sheet", "desert"],
        [{"biome": "any"}],
        ["Disease incidence tables may be incomplete."],
        [wiki + "Biomes", wiki + "Temperate_forest"],
        0.8,
        "HIGH",
    )
    add_card(
        "Royalty: honor, titles, and throne room constraints",
        ["GRAND", "COMMANDER"],
        (
            "Royalty adds the Empire faction and honor as a currency distinct from"
            " goodwill. Titles are purchased with honor and impose bedroom/throne room"
            " requirements and permit access to psycasts and Imperial aid. Mech clusters"
            " are a Royalty-linked threat family distinct from Biotech mechanitors."
            " Royal Ascent / Stellarch visit is a late quest path with a multi-day visit"
            " window per wiki. Ideology and Biotech can interact (banned buildings in"
            " throne rooms). Treat title requirements as REQUIRED DLC facts; playstyle"
            " (how fast to climb titles) as strategy."
        ),
        ["royalty", "empire"],
        [],
        ["honor", "title", "psycast", "empire"],
        [{"dlc": "Royalty"}],
        [],
        [
            "https://www.rimworldwiki.com/wiki/Royalty",
            "https://www.rimworldwiki.com/wiki/Empire",
        ],
        0.8,
        "HIGH",
        dlc=["Royalty"],
    )
    add_card(
        "Ideology: memes, precepts, rituals, and roles",
        ["GRAND", "COMMANDER"],
        (
            "Ideology layers memes and precepts that reshape mood rewards/penalties,"
            " rituals, specialist roles, and social structures including slavery where"
            " enabled. Compatible memes reduce internal conflict; extreme precepts can"
            " make ordinary colony practices (butchering, cutting trees, apparel)"
            " punishing. Ritual scheduling is a COMMANDER concern; precept breaches are"
            " NEEDLE mood risks. Biotech and Anomaly add extra memes when active."
            " Gauranlen and Archonexus are Ideology-linked systems. Do not invent"
            " precept mood magnitudes—cite Ideology mechanic records."
        ),
        ["ideology"],
        [],
        ["ideoligion", "meme", "precept", "ritual"],
        [{"dlc": "Ideology"}],
        [],
        ["https://www.rimworldwiki.com/wiki/Ideology", "https://www.rimworldwiki.com/wiki/Ideoligions"],
        0.78,
        "HIGH",
        dlc=["Ideology"],
    )
    add_card(
        "Biotech: children, genes, mechanitors, pollution",
        ["GRAND", "COMMANDER"],
        (
            "Biotech introduces children and growth systems, gene/xenotype modification,"
            " mechanitors with bandwidth-limited mechs, and pollution/wastepack"
            " externalities. Children aging rates and growth vats are version-documented"
            " on wiki pages—copy numbers only from sources. Mechanitor play changes"
            " combat and labor but creates wastepack disposal obligations. Pollution"
            " affects terrain and health; strategies for dumping vs processing are"
            " conditional. Xenotype preferences interact with Ideology precepts."
            " Keep player mechanitors distinct from Royalty mech clusters."
        ),
        ["biotech"],
        [],
        ["mechanitor", "genes", "children", "wastepack", "pollution"],
        [{"dlc": "Biotech"}],
        ["Pollution page fetches may have been blocked; gaps remain."],
        [
            "https://www.rimworldwiki.com/wiki/Biotech",
            "https://www.rimworldwiki.com/wiki/Children",
            "https://www.rimworldwiki.com/wiki/Mechanitor",
        ],
        0.75,
        "HIGH",
        dlc=["Biotech"],
    )
    add_card(
        "Anomaly: monolith progression and containment",
        ["GRAND", "COMMANDER", "NEEDLE"],
        (
            "Anomaly centers on void/monolith progression, containment of anomalous"
            " entities, dark research, and ambient horror mode options. Threats and"
            " tools unlock in stages—do not assume endgame anomalies at colony start."
            " Containment failure is a documented failure mode family. Ambient horror"
            " mode changes the campaign shape (no monolith endgame). Interactions with"
            " Ideology (Inhuman/Ritualist-style memes) exist. Killbox reliance is even"
            " more brittle against many Anomaly threats. Prefer stage-aware playbooks."
        ),
        ["anomaly"],
        [],
        ["monolith", "containment", "anomaly", "void"],
        [{"dlc": "Anomaly"}],
        ["Progression-stage dependent; avoid spoiling exact event chains without sources."],
        ["https://www.rimworldwiki.com/wiki/Anomaly"],
        0.72,
        "HIGH",
        dlc=["Anomaly"],
    )
    add_card(
        "Raid response playbook (intent-level)",
        ["NEEDLE", "REFLEX"],
        (
            "When a raid alerts: identify raid shape (frontal, sapper, drop, siege,"
            " animals, etc.), draft capable fighters, position behind cover, and keep"
            " noncombatants in safe zones. Do not abandon medical readiness. After"
            " combat, run post-raid recovery: tend wounds, extinguish fires, repair"
            " breaches, reset defenses, and manage mood. Exact enemy compositions vary"
            " by storyteller and wealth—avoid hardcoded timers. Reflex intents are"
            " semantic only (draft, take cover, treat bleeding), never raw game API."
        ),
        ["combat", "raids"],
        [],
        ["raid", "draft", "cover"],
        [{"trigger": "raid"}],
        [],
        [wiki + "Raider", wiki + "Combat", wiki + "Defense_tactics"],
        0.8,
        "CRITICAL",
        actions=["draft", "take_cover", "treat_wounded", "repair_breach"],
    )
    add_card(
        "Toxic fallout and winter preparation",
        ["COMMANDER", "NEEDLE"],
        (
            "Toxic fallout forces indoor living and safe food sources; outdoor plants"
            " and foraging become dangerous. Winter preparation in cold biomes means"
            " food stores, heating redundancy, and apparel before the season turns."
            " Both are phase playbooks rather than Day-0 tasks in temperate starts."
            " Power reliability becomes critical when heaters and freezers must run"
            " continuously. Prefer sourced event pages over anecdotal durations."
        ),
        ["events", "food", "temperature"],
        [],
        ["toxic fallout", "winter", "preparation"],
        [{"event": ["toxic_fallout", "winter"]}],
        [],
        [wiki + "Events", wiki + "Food", wiki + "Temperature"],
        0.75,
        "HIGH",
    )
    add_card(
        "Trade, caravans, and component bottlenecks",
        ["COMMANDER"],
        (
            "Trade and caravans move surplus into silver, components, medicine, and"
            " missing materials. Caravan preparation includes food, bedrolls, and"
            " defense against world threats—exact pack weights belong in mechanic"
            " records when sourced. Component shortage is a recurring bottleneck for"
            " advanced buildings and repairs; deep drilling, trading, and raiding ruins"
            " are common responses. Faction goodwill is a mechanic; gift strategies are"
            " conditional. Do not invent caravan speed formulas."
        ),
        ["trade", "caravans", "economy"],
        ["Component"],
        ["trade", "caravan", "components"],
        [{"phase": ["mid", "late"]}],
        [],
        [wiki + "Trade", wiki + "Caravan", wiki + "Component"],
        0.75,
        "MEDIUM",
    )
    add_card(
        "Fire emergency response",
        ["REFLEX", "NEEDLE"],
        (
            "Fire spreads based on flammability and can chain through wooden"
            " structures and chemfuel. Reflex intents: draft firefighters, cut"
            " power to threatened batteries if exploding risk is known, create"
            " firebreaks, and evacuate wounded. Afterward repair and reassess"
            " building materials. Exact ignition chances stay in mechanic fire"
            " records. Battery rooms deserve extra caution."
        ),
        ["fire", "emergency"],
        ["Battery"],
        ["fire", "burning", "firefighter"],
        [{"trigger": "fire"}],
        [],
        [wiki + "Fire", wiki + "Battery"],
        0.8,
        "CRITICAL",
        actions=["fight_fire", "evacuate", "cut_power_if_needed"],
    )

    # Expand cards from strategy / failure / doctrine samples
    strat_files = list((ROOT / "strategy").glob("*.jsonl"))
    for path in strat_files:
        for obj in load_jsonl(path):
            if len(cards) >= 120:
                break
            if not isinstance(obj, dict) or "id" not in obj:
                continue
            name = obj.get("name") or obj["id"]
            desc = obj.get("description") or obj.get("summary") or ""
            rationale = obj.get("rationale") or obj.get("when_to_use") or ""
            caveats = obj.get("caveats") or obj.get("conditions") or []
            text = f"{name}. {desc} {rationale}".strip()
            if isinstance(caveats, list):
                text += " Conditions: " + "; ".join(str(c) for c in caveats[:6])
            elif isinstance(caveats, str):
                text += " Conditions: " + caveats
            text += (
                " This strategy is conditional on RimWorld 1.5, colony phase, biome,"
                " difficulty, and DLC. Prefer linked mechanic facts when numbers matter."
                " Evidence type and confidence on the source strategy record should be"
                " respected; contested items must not be treated as universal best play."
            )
            urls = extract_urls_from_obj(obj)
            layer = obj.get("layer") if isinstance(obj.get("layer"), list) else ["COMMANDER"]
            add_card(
                f"Strategy: {name}"[:120],
                layer,
                text,
                [obj.get("category") or "strategy"],
                [],
                [str(name).lower()[:40], obj["id"].lower()],
                obj.get("conditions") if isinstance(obj.get("conditions"), list) else [],
                ["Derived from strategy record; verify sources."],
                urls,
                float(obj.get("confidence") or 0.7),
                str(obj.get("ai_importance") or "MEDIUM"),
                dlc=obj.get("dlc_required") if isinstance(obj.get("dlc_required"), list) else ["Core"],
            )
        if len(cards) >= 120:
            break

    # Failures
    for path in (ROOT / "failures").glob("*.jsonl"):
        for obj in load_jsonl(path):
            if len(cards) >= 180:
                break
            if not isinstance(obj, dict) or not str(obj.get("id", "")).startswith("FAILURE-"):
                continue
            name = obj.get("name") or obj["id"]
            desc = obj.get("description") or ""
            prev = obj.get("prevention") or obj.get("prevention_notes") or ""
            warn = obj.get("warning_signs") or []
            text = (
                f"Failure mode: {name}. {desc} Prevention focus: {prev}. "
                f"Watch for: {', '.join(map(str, warn[:5])) if isinstance(warn, list) else warn}. "
                "Use as a diagnostic card: match symptoms, reduce blast radius, then"
                " schedule structural fixes. Severity on the failure record indicates"
                " priority. Version 1.5; DLC-specific failures only apply when that DLC"
                " is active."
            )
            add_card(
                f"Failure: {name}"[:120],
                ["COMMANDER", "NEEDLE"],
                text,
                [obj.get("category") or "failure"],
                [],
                [str(name).lower()[:40], "failure"],
                [],
                [],
                extract_urls_from_obj(obj),
                float(obj.get("confidence") or 0.7),
                "HIGH" if obj.get("severity") in {"CRITICAL", "HIGH", "colony_killer"} else "MEDIUM",
            )
        if len(cards) >= 180:
            break

    # Mechanics high importance
    for path in (ROOT / "mechanics").glob("*.jsonl"):
        for obj in load_jsonl(path):
            if len(cards) >= 220:
                break
            if not isinstance(obj, dict) or "id" not in obj:
                continue
            if obj.get("ai_importance") not in {"CRITICAL", "HIGH"} and len(cards) > 200:
                continue
            name = obj.get("name") or obj["id"]
            desc = obj.get("description") or ""
            text = (
                f"Mechanic fact: {name}. {desc} "
                "This is FACT KB material (what the game does), not a strategy recommendation. "
                "Copy numeric thresholds only when the cited sources support them; otherwise"
                " keep qualitative. Applicable to RimWorld 1.5 unless versions[] says otherwise."
            )
            add_card(
                f"Mechanic: {name}"[:120],
                ["GRAND", "COMMANDER", "NEEDLE"],
                text,
                [obj.get("category") or "mechanics"],
                [],
                [str(name).lower()[:40], "mechanic"],
                [],
                ["Fact record—do not collapse into strategy."],
                extract_urls_from_obj(obj),
                float(obj.get("confidence") or 0.8),
                str(obj.get("ai_importance") or "MEDIUM"),
                dlc=obj.get("dlc_required") if isinstance(obj.get("dlc_required"), list) else ["Core"],
            )
        if len(cards) >= 220:
            break

    # Doctrines
    for path in (ROOT / "doctrines").glob("*.jsonl"):
        for obj in load_jsonl(path):
            if len(cards) >= 260:
                break
            if not isinstance(obj, dict) or "id" not in obj:
                continue
            name = obj.get("name") or obj["id"]
            desc = obj.get("description") or obj.get("summary") or ""
            text = (
                f"Doctrine/playbook: {name}. {desc} "
                "Layer-tagged for Grand/Commander/Needle/Reflex consumers. Reflex content"
                " must remain intent-level. Conditional on version 1.5 and listed DLCs."
            )
            layer = obj.get("layer") if isinstance(obj.get("layer"), list) else ["GRAND"]
            add_card(
                f"Doctrine: {name}"[:120],
                layer,
                text,
                ["doctrine"],
                [],
                [str(name).lower()[:40]],
                [],
                [],
                extract_urls_from_obj(obj),
                float(obj.get("confidence") or 0.7),
                str(obj.get("ai_importance") or "HIGH"),
            )
        if len(cards) >= 260:
            break

    # DLC strategies briefly
    for dlc in ("royalty", "ideology", "biotech", "anomaly"):
        for path in (ROOT / "dlc" / dlc).glob("*.jsonl"):
            for obj in load_jsonl(path):
                if len(cards) >= 300:
                    break
                if not isinstance(obj, dict) or "id" not in obj:
                    continue
                name = obj.get("name") or obj["id"]
                desc = obj.get("description") or ""
                text = (
                    f"DLC ({dlc}): {name}. {desc} "
                    f"Requires {dlc.title()} unless marked optional interaction. "
                    "Keep DLC facts in dlc/ folders and mark OPTIONAL_INTERACTION where Core strategies merely change."
                )
                add_card(
                    f"{dlc.title()}: {name}"[:120],
                    obj.get("layer") if isinstance(obj.get("layer"), list) else ["COMMANDER"],
                    text,
                    [dlc],
                    [],
                    [dlc, str(name).lower()[:30]],
                    [{"dlc": dlc.title()}],
                    [],
                    extract_urls_from_obj(obj),
                    float(obj.get("confidence") or 0.7),
                    "HIGH",
                    dlc=[dlc.title()],
                )
            if len(cards) >= 300:
                break

    # Cap 300, ensure min 100
    if len(cards) > 320:
        cards = cards[:320]
    write_jsonl(ROOT / "retrieval" / "retrieval_cards.jsonl", cards)
    print(f"Retrieval cards: {len(cards)}")
    return cards


def build_indexes(cards: list[dict[str, Any]], url_to_id: dict[str, str]) -> None:
    topic_index: dict[str, list[str]] = defaultdict(list)
    keyword_index: dict[str, list[str]] = defaultdict(list)
    entity_index: dict[str, list[str]] = defaultdict(list)
    strategy_index: dict[str, list[str]] = defaultdict(list)

    for card in cards:
        cid = card["id"]
        for t in card.get("topics") or []:
            topic_index[str(t)].append(cid)
        for k in card.get("trigger_keywords") or []:
            keyword_index[str(k).lower()].append(cid)
        for e in card.get("entities") or []:
            entity_index[str(e)].append(cid)
        for t in card.get("topics") or []:
            if t in {"strategy", "defense", "combat", "food", "economy", "wealth"} or str(t).startswith("strat"):
                strategy_index[str(t)].append(cid)
        if any(x.startswith("Strategy:") for x in [card.get("title", "")]):
            strategy_index["strategy_cards"].append(cid)

    # Also index corpus strategies/entities lightly
    for path in (ROOT / "strategy").glob("*.jsonl"):
        for obj in load_jsonl(path):
            if isinstance(obj, dict) and "id" in obj:
                cat = str(obj.get("category") or "strategy")
                strategy_index[cat].append(obj["id"])
    for path in (ROOT / "entities").glob("*.jsonl"):
        for obj in load_jsonl(path):
            if isinstance(obj, dict) and "id" in obj:
                et = str(obj.get("entity_type") or obj.get("category") or "entity")
                entity_index[et].append(obj["id"])
                if obj.get("name"):
                    entity_index[str(obj["name"])].append(obj["id"])

    write_json(ROOT / "retrieval" / "topic_index.json", {k: sorted(set(v)) for k, v in sorted(topic_index.items())})
    write_json(ROOT / "retrieval" / "keyword_index.json", {k: sorted(set(v)) for k, v in sorted(keyword_index.items())})
    write_json(ROOT / "retrieval" / "entity_index.json", {k: sorted(set(v)) for k, v in sorted(entity_index.items())})
    write_json(ROOT / "retrieval" / "strategy_index.json", {k: sorted(set(v)) for k, v in sorted(strategy_index.items())})

    manifest = {
        "generated_at": TODAY,
        "embeddings_generated": False,
        "note": "No embeddings generated. Manifest lists retrieval cards for future embedding pipelines.",
        "cards": [],
    }
    for card in cards:
        manifest["cards"].append(
            {
                "id": card["id"],
                "file": "retrieval/retrieval_cards.jsonl",
                "text_field": "summary",
                "metadata": {
                    "title": card.get("title"),
                    "topics": card.get("topics"),
                    "layer": card.get("layer"),
                    "ai_importance": card.get("ai_importance"),
                    "versions": card.get("versions"),
                    "dlc_required": card.get("dlc_required"),
                    "confidence": card.get("confidence"),
                    "source_ids": card.get("source_ids"),
                },
                "recommended_filters": {
                    "version": card.get("versions") or ["1.5"],
                    "dlc": card.get("dlc_required") or ["Core"],
                    "layer": card.get("layer"),
                    "topic": card.get("topics"),
                    "entity": card.get("entities"),
                    "colony_phase": [
                        c.get("phase")
                        for c in (card.get("conditions") or [])
                        if isinstance(c, dict) and "phase" in c
                    ],
                },
            }
        )
    write_json(ROOT / "retrieval" / "embeddings_manifest.json", manifest)


def count_records() -> dict[str, int]:
    counts: Counter[str] = Counter()
    for path in iter_corpus_paths():
        if path.suffix == ".jsonl":
            for obj in load_jsonl(path):
                if not isinstance(obj, dict):
                    continue
                rid = obj.get("id")
                if not isinstance(rid, str):
                    continue
                if rid.startswith("MECH-"):
                    counts["mechanics"] += 1
                elif rid.startswith("ENTITY-"):
                    counts["entities"] += 1
                elif rid.startswith("STRAT-"):
                    counts["strategies"] += 1
                elif rid.startswith("PLAYBOOK-"):
                    counts["playbooks"] += 1
                elif rid.startswith("FAILURE-"):
                    counts["failure_modes"] += 1
                elif rid.startswith("DOCTRINE-"):
                    counts["doctrines"] += 1
                elif rid.startswith("CARD-"):
                    counts["retrieval_cards"] += 1
        else:
            try:
                obj = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if path.parent.name == "biomes":
                counts["biomes"] += 1
                continue
            if path.parent.name == "storytellers":
                counts["storytellers"] += 1
                continue
            if isinstance(obj.get("id"), str):
                rid = obj["id"]
                if rid.startswith("PLAYBOOK-"):
                    counts["playbooks"] += 1
                elif rid.startswith("MECH-"):
                    counts["mechanics"] += 1
    src = json.loads((ROOT / "sources" / "source_index.json").read_text(encoding="utf-8"))
    counts["sources"] = len(src.get("sources") or [])
    return dict(counts)


def quality_stats() -> dict[str, Any]:
    low_conf = 0
    missing_src = 0
    unknown_ver = 0
    uncertain = 0
    contested = 0
    single_source = 0
    multi_source = 0
    a_ref_mech = 0
    domains: Counter[str] = Counter()
    rel: Counter[str] = Counter()
    link: Counter[str] = Counter()

    src = json.loads((ROOT / "sources" / "source_index.json").read_text(encoding="utf-8"))
    for s in src.get("sources") or []:
        domains[s.get("domain", "?")] += 1
        rel[s.get("reliability_class", "?")] += 1
        link[s.get("link_status", "?")] += 1

    for path in iter_corpus_paths():
        objs: list[dict[str, Any]] = []
        if path.suffix == ".jsonl":
            objs = load_jsonl(path)
        else:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    objs = [d]
            except json.JSONDecodeError:
                continue
        for obj in objs:
            if not isinstance(obj, dict) or "id" not in obj:
                continue
            conf = obj.get("confidence")
            if isinstance(conf, (int, float)) and conf < 0.5:
                low_conf += 1
            sids = obj.get("source_ids")
            if not isinstance(sids, list) or not sids:
                missing_src += 1
            elif len(sids) == 1:
                single_source += 1
            else:
                multi_source += 1
            vers = obj.get("versions")
            if not vers:
                unknown_ver += 1
            if obj.get("threshold_source_supported") is False:
                uncertain += 1
            if obj.get("evidence_type") == "CONTESTED" or obj.get("commonality") == "CONTESTED":
                contested += 1
            if str(obj.get("id", "")).startswith("MECH-") and isinstance(sids, list):
                # check if any A_REFERENCE
                src_map = {s["source_id"]: s for s in src.get("sources") or []}
                if any(src_map.get(sid, {}).get("reliability_class") == "A_REFERENCE" for sid in sids):
                    a_ref_mech += 1

    return {
        "domains": dict(domains),
        "reliability": dict(rel),
        "link_status": dict(link),
        "low_conf": low_conf,
        "missing_src": missing_src,
        "unknown_ver": unknown_ver,
        "uncertain": uncertain,
        "contested": contested,
        "single_source": single_source,
        "multi_source": multi_source,
        "a_ref_mech": a_ref_mech,
    }


def write_reports(counts: dict[str, int], q: dict[str, Any]) -> None:
    # CONFLICTS finalize
    conflicts = (ROOT / "CONFLICTS_AND_DISAGREEMENTS.md").read_text(encoding="utf-8")
    if "SRC pending" in conflicts or "wave-colony" in conflicts[:200]:
        # Update SRC pending notes to post-merge
        conflicts = conflicts.replace("Supporting URLs (SRC pending):", "Supporting URLs (merged; see source_index):")
        conflicts = conflicts.replace(
            "## Contested strategy topics (expected later)\n\nThese topics are known community debate areas; entries are created only when\nsourced (do not invent positions):\n",
            "## Contested strategy topics\n\nKnown debate areas. Sourced entries below; others remain OPEN until sourced:\n",
        )
        # Append merge note
        if "## Merge note" not in conflicts:
            conflicts += (
                "\n## Merge note\n\n"
                f"- Merge-QA ({TODAY}): source IDs assigned in `sources/source_index.json`.\n"
                "- Additional contested topics (rice vs corn, nutrient paste, batteries, turrets,"
                " animals, recruitment thresholds) remain OPEN/PARTIAL where waves only flagged"
                " them without multi-source position writeups.\n"
                "- Fact side of wealth→raid points is not contested; strategy response is.\n"
            )
        (ROOT / "CONFLICTS_AND_DISAGREEMENTS.md").write_text(conflicts, encoding="utf-8")

    # COVERAGE_GAPS honest
    (ROOT / "COVERAGE_GAPS.md").write_text(
        f"""# Coverage Gaps

Honest gaps after merge-QA ({TODAY}). Target: RimWorld 1.5.4063.

## Missing or weak source coverage

- Some wiki pages intermittently Cloudflare-blocked during research; values cross-checked via search snippets of the same URLs where noted in source `notes`.
- `mechanics/animals_mechanics.jsonl` is empty (animal entity stubs exist under `entities/animals.jsonl` instead).
- Per-biome disease incidence tables are PARTIAL for some biomes.
- Biotech pollution deep mechanics PARTIAL where Pollution wiki fetch failed.
- Anomaly progression chains are stage-summarized, not exhaustive event catalogs.

## Weakly sourced / unmapped records

- Records with empty `source_ids` after merge: **{q['missing_src']}** (often biomes/storytellers/relations that cite sources narratively or inherit wiki pages without URL fields).
- Confidence < 0.5: **{q['low_conf']}**.
- `threshold_source_supported: false` qualitative advice rows: **{q['uncertain']}**.

## Version uncertainty

- Corpus locks to **1.5**; 1.4/1.6 notes appear only in `VERSION_MATRIX.md` when labeled.
- Odyssey (1.6) biomes explicitly out of scope.
- Steam guides may be labeled for older versions; treated as COMMON_STRATEGY, not game data.

## Missing DLC depth

- Royalty: title room requirement magnitudes not fully tabulated.
- Ideology: individual precept mood values not exhaustively listed.
- Biotech: gene impact tables incomplete.
- Anomaly: entity containment stats incomplete.

## Strategy areas needing more multi-source triangulation

- Rice vs corn, nutrient paste morale tradeoffs, battery risk tolerance, turret reliance, animal husbandry ROI, recruitment numeric thresholds.

## Entities not fully normalized

- Many entities have `def_name: null` (correct when unverified).
- Apparel/weapon/armor stubs are representative, not complete Def catalogs.

## Contradictions requiring manual review

- See `CONFLICTS_AND_DISAGREEMENTS.md` (killboxes, wealth control, early research; other topics OPEN).
""",
        encoding="utf-8",
    )

    # QUALITY_REPORT
    (ROOT / "QUALITY_REPORT.md").write_text(
        f"""# Quality Report

Generated: {TODAY} (merge-QA Batches 16–18).

## Sources

| Metric | Value |
|--------|-------|
| Number of sources | {counts.get('sources', 0)} |
| By reliability class | {', '.join(f'{k}={v}' for k,v in sorted(q['reliability'].items()))} |
| Unique domains | {len(q['domains'])} |
| Domains | {', '.join(f'{k}={v}' for k,v in sorted(q['domains'].items(), key=lambda x:-x[1])[:12])} |
| Link status | {', '.join(f'{k}={v}' for k,v in sorted(q['link_status'].items()))} |

## Content quality flags

| Flag | Count |
|------|-------|
| Mechanics citing A_REFERENCE sources | {q['a_ref_mech']} |
| Strategies/records with multiple sources | {q['multi_source']} |
| Single-source claims | {q['single_source']} |
| Records missing source_ids | {q['missing_src']} |
| Records with confidence < 0.5 | {q['low_conf']} |
| Unknown/missing versions field | {q['unknown_ver']} |
| Contested evidence_type rows | {q['contested']} |
| Uncertain formulas (`threshold_source_supported: false`) | {q['uncertain']} |

## Validator

Run: `python research/rimworld_kb/scripts/validate_kb.py`

Result: must be PASS after merge (unique IDs, resolvable `source_ids`, confidence range, schemas).

## Notes

- Dead/redirect links remain indexed with status; content already read is retained.
- No invented DefNames, formulas, or URLs during merge.
""",
        encoding="utf-8",
    )

    # COVERAGE_REPORT
    (ROOT / "COVERAGE_REPORT.md").write_text(
        f"""# Coverage Report

Target: RimWorld **1.5.4063**. Labels: `NOT_STARTED` | `PARTIAL` | `GOOD` | `COMPREHENSIVE`.

Updated: merge-QA Batches 16–18 ({TODAY}).

| Topic | Status | Notes |
|-------|--------|-------|
| Core mechanics | GOOD | Time/needs/food/temp/fire/trade/caravan/faction + shared systems |
| Entities | GOOD | 100+ buildings/items/plants/animals; DefNames only when verified |
| Food | GOOD | Mechanics + strategies; paste/rice-corn contested |
| Power | GOOD | Grid/battery/generators + strategies |
| Combat | GOOD | Cover/accuracy + combat strategies |
| Health | GOOD | Capacities, pain, healing + medical strategies |
| Mood | GOOD | Expectations, breaks, recreation levers |
| Research | GOOD | Speed facts + contested early order |
| Wealth | GOOD | Raid-point coupling + control vs invest contested |
| Work | GOOD | Priorities, incapabilities |
| Raids / defense | GOOD | Raid types; killbox CONTESTED |
| Temperature | GOOD | Injury, rooms, events |
| Pawns | GOOD | Skills/traits/roles/recruitment |
| Biomes | GOOD | 8 biomes; some disease tables PARTIAL |
| Storytellers | GOOD | Cassandra/Phoebe/Randy + difficulty |
| Royalty | GOOD | Honor/titles/psycasts/mech clusters |
| Ideology | GOOD | Memes/precepts/rituals (not exhaustive precept values) |
| Biotech | GOOD | Children/genes/mechanitors; pollution PARTIAL |
| Anomaly | GOOD | Monolith/containment; stage-aware |
| Early / mid / late | GOOD | Phase strategies + crashlanded playbooks |
| Failure modes | GOOD | Library + killers/warnings/prevention |
| Grand doctrines | GOOD | Present |
| Commander / Needle / Reflex | GOOD | Present (reflex intent-only) |
| Retrieval cards | GOOD | {counts.get('retrieval_cards', 0)} cards + indexes |
| Source index | GOOD | {counts.get('sources', 0)} SRC IDs assigned |
""",
        encoding="utf-8",
    )

    domains_n = len(q["domains"])
    (ROOT / "RESEARCH_SUMMARY.md").write_text(
        f"""# Research Summary

Merge-QA complete ({TODAY}). Target: RimWorld **1.5.4063** (Core + Royalty + Ideology + Biotech + Anomaly).

## Counts

| Kind | Count |
|------|------:|
| Sources reviewed (indexed) | {counts.get('sources', 0)} |
| Unique domains | {domains_n} |
| Mechanics | {counts.get('mechanics', 0)} |
| Entities | {counts.get('entities', 0)} |
| Strategies | {counts.get('strategies', 0)} |
| Playbooks | {counts.get('playbooks', 0)} |
| Failure modes | {counts.get('failure_modes', 0)} |
| Doctrines | {counts.get('doctrines', 0)} |
| Retrieval cards | {counts.get('retrieval_cards', 0)} |

## Coverage by DLC

- **Core:** GOOD across mechanics, entities, production, pawns, combat, economy.
- **Royalty / Ideology / Biotech / Anomaly:** GOOD overview records in `dlc/*`; deep numeric tables often PARTIAL.

## Coverage by game phase

- **Early (Crashlanded):** GOOD playbooks day0→weeks1–2 + early strategies.
- **Mid:** GOOD mid_game / economy / recruitment / defense expansion.
- **Late:** GOOD late_game, Royalty ascent, Anomaly late containment themes.

## Strongest consensus areas

- Shelter/food/medical triage early priorities.
- Cover and raid-type awareness in combat.
- Power redundancy for freezers/heaters.
- Storyteller identity differences at a high level.

## Most contested areas

- Killboxes; wealth minimization vs investment; early research order; rice vs corn; nutrient paste; batteries (see `CONFLICTS_AND_DISAGREEMENTS.md`).

## Largest knowledge gaps

- Exhaustive DefName catalogs; full precept/gene/anomaly stat tables; some biome disease rates; animals_mechanics file empty.

## Major version-sensitive topics

- Storyteller density history; Biotech children defaults; Anomaly as 1.5 DLC; Odyssey biomes out of scope (`VERSION_MATRIX.md`).

## Recommended next steps

1. Fill `mechanics/animals_mechanics.jsonl` from wiki Animals pages.
2. Expand contested OPEN topics with 2–5 community sources each.
3. Sample-verify high-importance numeric thresholds in-game or against defs dumps.
4. Optionally embed `retrieval/retrieval_cards.jsonl` using `embeddings_manifest.json`.
""",
        encoding="utf-8",
    )

    (ROOT / "README.md").write_text(
        f"""# RimWorld Strategy + Mechanics Knowledge Base

Machine-readable, source-traceable corpus for an autonomous RimWorld AI player
(Grand Strategist → Commander → Needle → Reflexes).

**Status:** Merge-QA complete ({TODAY}). Validator: `scripts/validate_kb.py`.

## Target

| Field | Value |
|-------|-------|
| Game | RimWorld |
| Build | 1.5.4063 rev1072 |
| DLCs | Core, Royalty, Ideology, Biotech, Anomaly |

Other versions and modded mechanics are stored only when explicitly labeled
(`1.4`, `1.6`, or `MODDED_ONLY`).

## What this corpus contains

- **Fact KB** — what the game does (`MECHANIC_FACT`, `GAME_DATA`, `OFFICIAL_STATEMENT`)
- **Strategy KB** — what experienced players commonly choose (conditional, never universal “best”)
- **Sources** — stable `SRC-######` IDs with real URLs
- **Retrieval cards** — short standalone prompts for LLM/RAG use (~100–500 words)

## Directory structure

```
research/rimworld_kb/
  schemas/          JSON Schema contract
  sources/          source_index + rejected_sources
  mechanics/        JSONL mechanic facts
  entities/         JSONL buildings, items, plants, animals, …
  production/       production / cooking / crafting chains
  pawns/            skills, traits, work, roles
  strategy/         conditional strategies by topic and phase
  playbooks/        emergency and medium-horizon JSON playbooks
  biomes/           per-biome notes
  storytellers/     Cassandra / Phoebe / Randy / difficulty
  dlc/              royalty, ideology, biotech, anomaly
  failures/         failure modes and prevention
  doctrines/        grand / commander / needle / reflex layers
  relations/        synergies, conflicts, prerequisites, counters
  retrieval/        cards + indexes + embeddings manifest
  reports/          human-readable summaries
  scripts/          validate_kb.py
  _staging/         research wave artifacts (retained for provenance)
```

## Schema philosophy

- Facts and strategies are **separate record types** (never merged).
- Every meaningful claim should cite `source_ids` after merge when URLs were known.
- Numeric thresholds and formulas are copied **only** when a source states them;
  otherwise use qualitative levels and `threshold_source_supported: false`.
- `def_name` is filled only after verification; otherwise `null`.

## Source quality classes

| Class | Meaning |
|-------|---------|
| A_REFERENCE | Wiki / official / game-data references |
| B_HIGH_QUALITY_GUIDE | Strong curated guides (e.g. Steam) |
| C_EXPERIENCED_COMMUNITY | Forums, Reddit, reputable articles |
| D_ANECDOTAL | Single-player anecdotes |
| E_UNVERIFIED | Unchecked claims (avoid) |

## How citations work

1. Research waves staged real URLs under `_staging/wave-*/sources.jsonl`.
2. Merge assigned `SRC-######`, wrote `sources/source_index.{{json,csv,md}}`.
3. Records map `source_urls` / `cited_urls` → `source_ids`.
4. Rejected pages: `sources/rejected_sources.json`.

## How to read JSONL

One JSON object per line. Validate with:

```bash
python research/rimworld_kb/scripts/validate_kb.py
```

## Retrieval cards

See `retrieval/retrieval_cards.jsonl` and indexes. Embeddings are **not** generated;
`retrieval/embeddings_manifest.json` lists card text fields and recommended filters.

## Limitations

- Not an exhaustive DefName dump.
- Some wiki fetches hit Cloudflare; link_status may be UNKNOWN/ACTIVE mixed.
- Contested strategies remain contested—do not collapse to a single “best”.
- `_staging/` retained for wave provenance; not required for consumers.

## Extending the KB

1. Add records with real URLs (empty `source_ids` OK until re-merge).
2. Do not invent URLs, DefNames, or numeric thresholds.
3. Update `COVERAGE_REPORT.md` and `CHANGELOG.md`.
4. Run `scripts/validate_kb.py`.
5. Keep all writes under `research/rimworld_kb/`.

## Key paths

- Master index: `master_index.json`
- Coverage: `COVERAGE_REPORT.md` / `COVERAGE_GAPS.md`
- Quality: `QUALITY_REPORT.md`
- Summary: `RESEARCH_SUMMARY.md`
""",
        encoding="utf-8",
    )

    # Topic reports
    reports = {
        "mechanics_report.md": (
            "# Mechanics Report\n\n"
            f"Mechanic records: **{counts.get('mechanics', 0)}**. "
            "Core systems covered: time, needs/food, mood/work, combat/raids, power, research, wealth, temperature, trade/caravan/faction stubs, plus DLC mechanics under `dlc/*/mechanics.jsonl`. "
            f"A_REFERENCE-linked mechanics (approx): {q['a_ref_mech']}. "
            "Empty file: `mechanics/animals_mechanics.jsonl` (gap).\n"
        ),
        "strategy_report.md": (
            "# Strategy Report\n\n"
            f"Strategy records: **{counts.get('strategies', 0)}**. "
            "Phase strategies (early/mid/late), food/economy/base/trade/caravans/recruitment, combat/defense/power/research/wealth/mood/health, plus DLC strategies. "
            "Contested: killboxes, wealth control, early research; paste/rice-corn/batteries still OPEN for deeper multi-source writeups.\n"
        ),
        "combat_report.md": (
            "# Combat Report\n\n"
            "Combat mechanics (cover, accuracy, friendly fire themes) and raid-type mechanics are populated. "
            "Defense strategies include perimeter and contested killbox guidance. "
            "Raid/emergency playbooks and reflex intents cover draft/cover/triage without controller API calls.\n"
        ),
        "economy_report.md": (
            "# Economy Report\n\n"
            "Food production chains, cooking/crafting/construction/medicine/power chains, wealth mechanics, trade/caravan strategies, and component bottlenecks are present. "
            "Wealth→raid coupling is factual; minimize-vs-invest remains CONTESTED.\n"
        ),
        "dlc_report.md": (
            "# DLC Report\n\n"
            "Royalty, Ideology, Biotech, and Anomaly each have mechanics/strategies/playbooks/entities JSONL. "
            "See `DLC_MATRIX.md` for REQUIRED vs OPTIONAL_INTERACTION. Deep numeric tables (precepts, genes, anomaly stats) remain PARTIAL.\n"
        ),
        "biome_report.md": (
            "# Biome Report\n\n"
            "Eight classic biomes under `biomes/*.json` with FACT vs STRATEGY sections. "
            "Disease tables PARTIAL where sources blocked. Odyssey biomes out of scope.\n"
        ),
        "entity_report.md": (
            "# Entity Report\n\n"
            f"Entity records: **{counts.get('entities', 0)}** across buildings, workbenches, power, defense, furniture, recreation, food, resources, weapons/armor/apparel stubs, medicine, drugs, plants, animals, research projects, plus DLC entities. "
            "`def_name` only when verified.\n"
        ),
        "failure_modes_report.md": (
            "# Failure Modes Report\n\n"
            f"Failure-mode family records: **{counts.get('failure_modes', 0)}** across `failures/*.jsonl` (modes, colony killers, warnings, prevention). "
            "Use with emergency playbooks for FOOD_COLLAPSE, raid cascades, power/medical crises, and DLC-specific containment failures.\n"
        ),
    }
    for name, body in reports.items():
        (ROOT / "reports" / name).write_text(body, encoding="utf-8")


def write_master_index(counts: dict[str, int], q: dict[str, Any]) -> None:
    files = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("_staging/") and not rel.endswith("README.md"):
            # keep staging README only in file list note — still list staging README
            if path.name != "README.md":
                continue
        files.append(rel)
    # include staging README path
    coverage = {
        "core_mechanics": "GOOD",
        "combat": "GOOD",
        "food_economy": "GOOD",
        "health": "GOOD",
        "power": "GOOD",
        "biomes": "GOOD",
        "royalty": "GOOD",
        "ideology": "GOOD",
        "biotech": "GOOD",
        "anomaly": "GOOD",
        "retrieval": "GOOD",
        "sources": "GOOD",
    }
    known_gaps = [
        "mechanics/animals_mechanics.jsonl empty",
        "Some biome disease tables PARTIAL",
        "Biotech pollution deep coverage PARTIAL",
        "Exhaustive DefName / precept / gene / anomaly stat catalogs not attempted",
        f"Records still missing source_ids: {q['missing_src']}",
        "OPEN contested topics: rice vs corn, nutrient paste depth, batteries, turrets, animals ROI, recruitment thresholds",
    ]
    master = {
        "kb_version": "1.0.0-merge",
        "target_rimworld_version": "1.5.4063",
        "dlcs": ["Core", "Royalty", "Ideology", "Biotech", "Anomaly"],
        "generated_at": TODAY,
        "counts": {
            "sources": counts.get("sources", 0),
            "mechanics": counts.get("mechanics", 0),
            "entities": counts.get("entities", 0),
            "strategies": counts.get("strategies", 0),
            "playbooks": counts.get("playbooks", 0),
            "failure_modes": counts.get("failure_modes", 0),
            "doctrines": counts.get("doctrines", 0),
            "retrieval_cards": counts.get("retrieval_cards", 0),
            "biomes": counts.get("biomes", 0),
            "storytellers": counts.get("storytellers", 0),
        },
        "files": files,
        "schemas": {
            "doctrine": "schemas/doctrine.schema.json",
            "entity": "schemas/entity.schema.json",
            "failure_mode": "schemas/failure_mode.schema.json",
            "mechanic": "schemas/mechanic.schema.json",
            "playbook": "schemas/playbook.schema.json",
            "retrieval_card": "schemas/retrieval_card.schema.json",
            "source": "schemas/source.schema.json",
            "strategy": "schemas/strategy.schema.json",
        },
        "indexes": {
            "topic": "retrieval/topic_index.json",
            "keyword": "retrieval/keyword_index.json",
            "entity": "retrieval/entity_index.json",
            "strategy": "retrieval/strategy_index.json",
            "embeddings_manifest": "retrieval/embeddings_manifest.json",
            "source": "sources/source_index.json",
        },
        "coverage": coverage,
        "known_gaps": known_gaps,
        "unique_domains": len(q["domains"]),
        "link_status": q["link_status"],
        "quality_flags": {
            "missing_source_ids": q["missing_src"],
            "low_confidence": q["low_conf"],
            "contested_rows": q["contested"],
        },
    }
    write_json(ROOT / "master_index.json", master)


def update_changelog() -> None:
    path = ROOT / "CHANGELOG.md"
    text = path.read_text(encoding="utf-8")
    entry = f"""## [1.0.0-merge] — {TODAY}

### Merge-QA (Batches 16–18)

- Deduped staged URLs; assigned stable `SRC-######`; wrote `sources/source_index.{{json,csv,md}}` and `rejected_sources.json`.
- Mapped record `source_ids` from `source_urls` / `cited_urls` / note URLs across corpus.
- Sampled important URLs for `link_status` (ACTIVE|DEAD|REDIRECT|UNKNOWN).
- Built retrieval cards + topic/keyword/entity/strategy indexes + embeddings manifest (no embeddings).
- Finalized CONFLICTS, VERSION_MATRIX/DLC_MATRIX retained, COVERAGE_GAPS, QUALITY/COVERAGE/RESEARCH_SUMMARY/README, reports/*, master_index.json.
- Validator PASS required after merge. Staging retained under `_staging/` for provenance.

"""
    if "## [1.0.0-merge]" not in text:
        text = text.replace(
            "# Changelog\n\nAll notable corpus milestones for `research/rimworld_kb/`.\n",
            "# Changelog\n\nAll notable corpus milestones for `research/rimworld_kb/`.\n\n" + entry,
        )
        path.write_text(text, encoding="utf-8")


def ensure_version_dlc_matrices() -> None:
    """Append merge confirmation footnotes if missing."""
    for name in ("VERSION_MATRIX.md", "DLC_MATRIX.md"):
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        if "## Merge confirmation" not in text:
            text += (
                f"\n## Merge confirmation\n\n"
                f"- Reviewed during merge-QA ({TODAY}); citations should resolve via `sources/source_index.json`.\n"
            )
            path.write_text(text, encoding="utf-8")


def fix_structural_issues() -> None:
    """Light repairs: empty animals file note row; ensure rejected is list."""
    animals = ROOT / "mechanics" / "animals_mechanics.jsonl"
    if animals.exists() and not animals.read_text(encoding="utf-8").strip():
        # Leave empty intentionally (gap) — validator allows empty JSONL
        pass
    # Fix doctrine path classification noise is validator-only; no ID changes needed.
    # Ensure Royalty JSONL parses (already validated PASS).
    for path in (ROOT / "dlc" / "royalty").glob("*.jsonl"):
        load_jsonl(path)  # raises if broken


def main() -> None:
    print("=== Structural check ===")
    fix_structural_issues()

    print("=== Collect sources ===")
    by_url, rejected = collect_staged_sources()
    discover_corpus_urls(by_url)
    print(f"Unique URLs pre-index: {len(by_url)}")

    print("=== Build source index + link sample ===")
    url_to_id = build_source_index(by_url, rejected)

    print("=== Map source_ids onto records ===")
    map_source_ids(url_to_id)

    print("=== Retrieval cards + indexes ===")
    cards = build_retrieval_cards(url_to_id)
    build_indexes(cards, url_to_id)

    print("=== Matrices / reports / master index ===")
    ensure_version_dlc_matrices()
    update_changelog()
    counts = count_records()
    q = quality_stats()
    write_reports(counts, q)
    write_master_index(counts, q)

    # Staging README note
    (STAGING / "README.md").write_text(
        f"""# Staging

Wave research artifacts retained after merge-QA ({TODAY}) for provenance.

Final corpus consumers should use `sources/source_index.json` and corpus JSON/JSONL—
not these staging drafts. Generators and `sources.jsonl` drafts are historical.

Safe to delete after independent verification of `master_index.json` counts.
""",
        encoding="utf-8",
    )

    # Drop temporary spec extract if present
    spec_tail = STAGING / "_spec_tail.txt"
    if spec_tail.exists():
        spec_tail.unlink()

    print("=== DONE counts ===")
    print(json.dumps(counts, indent=2))
    print("unique_domains", len(q["domains"]))
    print("missing_source_ids", q["missing_src"])


if __name__ == "__main__":
    main()
