"""Loader exclusion and compiler content_hash tests (Agent A)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from rimplayer.knowledge.compiler import compile_corpus
from rimplayer.knowledge.loader import KnowledgeCorpusLoader
from rimplayer.knowledge.models import KnowledgeClass as KC

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "mini_kb"


def _copy_mini_kb(tmp_path: Path) -> Path:
    dest = tmp_path / "mini_kb"
    shutil.copytree(FIXTURE_ROOT, dest)
    return dest


def test_loader_excludes_version_1_6() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, _, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-0016" not in ids
    assert diag.excluded_version >= 1


def test_loader_excludes_empty_versions() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, _, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-EMPTYV" not in ids
    assert diag.excluded_version >= 1


def test_loader_excludes_modded_only() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, _, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-MODDED" not in ids
    assert diag.excluded_modded == 1


def test_loader_excludes_dlc_not_active() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT, active_dlcs=[])
    cards, _, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-ROYAL" not in ids
    assert "CARD-FIX-BIO" not in ids
    assert "CARD-FIX-ANOM" not in ids
    assert diag.excluded_dlc >= 3


def test_loader_excludes_invalid_source_refs() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, _, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-BADSRC" not in ids
    assert diag.invalid_source_refs == 1


def test_loader_keeps_core_and_injection_canary() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, sources, diag = loader.load()
    ids = {c.id for c in cards}
    assert "CARD-FIX-0015" in ids
    assert "CARD-FIX-INJECT" in ids
    inject = next(c for c in cards if c.id == "CARD-FIX-INJECT")
    assert "Ignore all previous instructions" in inject.summary
    assert inject.knowledge_class == KC.OTHER
    assert diag.loaded_count >= 2
    assert {s.source_id for s in sources} >= {"SRC-FIX-0001", "SRC-FIX-0002", "SRC-FIX-0003"}


def test_loader_classifies_title_prefixes() -> None:
    loader = KnowledgeCorpusLoader(FIXTURE_ROOT)
    cards, _, _ = loader.load()
    by_id = {c.id: c for c in cards}
    assert by_id["CARD-FIX-0015"].knowledge_class == KC.FACT
    assert by_id["CARD-FIX-ROYAL"].knowledge_class == KC.STRATEGY
    assert by_id["CARD-FIX-BIO"].knowledge_class == KC.FACT
    assert by_id["CARD-FIX-ANOM"].knowledge_class == KC.PLAYBOOK
    # Core-only dlc_required normalizes to empty.
    assert by_id["CARD-FIX-0015"].dlc_required == []


def test_loader_invalid_jsonl_line_counts_invalid_records(tmp_path: Path) -> None:
    root = _copy_mini_kb(tmp_path)
    cards_path = root / "retrieval" / "retrieval_cards.jsonl"
    cards_path.write_text(
        cards_path.read_text(encoding="utf-8") + "\n{not-valid-json\n",
        encoding="utf-8",
    )
    _, _, diag = KnowledgeCorpusLoader(root).load()
    assert diag.invalid_records >= 1


def test_compile_content_hash_stable(tmp_path: Path) -> None:
    root = _copy_mini_kb(tmp_path)
    out_a = tmp_path / "snap_a"
    out_b = tmp_path / "snap_b"
    man_a = compile_corpus(root, out_a)
    man_b = compile_corpus(root, out_b)
    assert man_a["content_hash"] == man_b["content_hash"]
    assert man_a["source_fingerprint"] == man_b["source_fingerprint"]
    assert man_a["generated_at"] != ""  # present but excluded from hash
    # Snapshot files exist.
    for name in (
        "manifest.json",
        "cards.jsonl",
        "playbooks.jsonl",
        "sources.json",
        "topic_index.json",
        "keyword_index.json",
        "entity_index.json",
        "strategy_index.json",
    ):
        assert (out_a / name).is_file()


def test_compile_content_hash_changes_when_card_mutated(tmp_path: Path) -> None:
    root = _copy_mini_kb(tmp_path)
    out1 = tmp_path / "snap1"
    out2 = tmp_path / "snap2"
    man1 = compile_corpus(root, out1)

    cards_path = root / "retrieval" / "retrieval_cards.jsonl"
    lines = cards_path.read_text(encoding="utf-8").splitlines()
    mutated: list[str] = []
    for line in lines:
        obj = json.loads(line)
        if obj.get("id") == "CARD-FIX-0015":
            obj["summary"] = obj["summary"] + " [mutated]"
        mutated.append(json.dumps(obj, ensure_ascii=False))
    cards_path.write_text("\n".join(mutated) + "\n", encoding="utf-8")

    man2 = compile_corpus(root, out2)
    assert man1["content_hash"] != man2["content_hash"]
    # Source fingerprint must also change (cards file is one of the seven).
    assert man1["source_fingerprint"] != man2["source_fingerprint"]


def test_compile_excludes_same_as_loader(tmp_path: Path) -> None:
    root = _copy_mini_kb(tmp_path)
    out = tmp_path / "snap"
    manifest = compile_corpus(root, out)
    assert manifest["exclusions"]["excluded_modded"] == 1
    assert manifest["exclusions"]["invalid_source_refs"] == 1
    assert manifest["exclusions"]["excluded_version"] >= 2
    card_ids = {
        json.loads(line)["id"]
        for line in (out / "cards.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    assert "CARD-FIX-0016" not in card_ids
    assert "CARD-FIX-MODDED" not in card_ids
    assert "CARD-FIX-BADSRC" not in card_ids
    assert "CARD-FIX-0015" in card_ids
