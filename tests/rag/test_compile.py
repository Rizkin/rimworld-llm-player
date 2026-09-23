"""RAG compile artifact and filter tests (Agent A)."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.knowledge.rag.compiler import (
    compile_rag_documents,
    compute_manifest_content_hash,
    load_secondary_records,
)
from rimplayer.knowledge.rag.models import RagCompileManifest, VectorIndexStatus

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "mini_rag_kb"


def test_compile_writes_artifacts_and_retains_dlc_docs(tmp_path: Path) -> None:
    out = tmp_path / "rag"
    manifest = compile_rag_documents(FIXTURE_ROOT, out)
    assert isinstance(manifest, RagCompileManifest)
    assert (out / "manifest.json").is_file()
    assert (out / "documents.jsonl").is_file()
    assert (out / "metadata.json").is_file()
    assert (out / "lexical").is_dir()
    assert (out / "vector").is_dir()
    assert (out / "lexical" / "stats.json").is_file()

    lines = [
        json.loads(line)
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = {row["document_id"] for row in lines}
    assert "CARD-RAG-FOOD" in ids
    assert "CARD-RAG-ROYAL" in ids
    assert "CARD-RAG-BIO" in ids
    royal = next(row for row in lines if row["document_id"] == "CARD-RAG-ROYAL")
    assert royal["dlc_required"] == ["Royalty"]
    bio = next(row for row in lines if row["document_id"] == "CARD-RAG-BIO")
    assert bio["dlc_required"] == ["Biotech"]

    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["document_count"] == len(lines)
    assert "CARD-RAG-ROYAL" in meta["documents"]


def test_compile_excludes_version_modded_uncertain_and_bad_sources(tmp_path: Path) -> None:
    out = tmp_path / "rag"
    manifest = compile_rag_documents(FIXTURE_ROOT, out)
    excluded = {exc.document_id: exc.reason for exc in manifest.exclusions}
    assert excluded.get("CARD-RAG-16") == "wrong_version"
    assert excluded.get("CARD-RAG-MODDED") == "modded"
    assert excluded.get("CARD-RAG-UNCERTAIN") == "uncertain_version"
    assert excluded.get("CARD-RAG-BADSRC") == "invalid_source_refs"
    ids = {
        json.loads(line)["document_id"]
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    assert "CARD-RAG-16" not in ids
    assert "CARD-RAG-MODDED" not in ids
    assert "CARD-RAG-UNCERTAIN" not in ids
    assert "CARD-RAG-BADSRC" not in ids


def test_compile_dedups_and_keeps_conditionally_distinct(tmp_path: Path) -> None:
    out = tmp_path / "rag"
    manifest = compile_rag_documents(FIXTURE_ROOT, out)
    ids = {
        json.loads(line)["document_id"]
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    assert "CARD-RAG-STRAT-A" in ids
    assert "CARD-RAG-STRAT-B" in ids
    assert "CARD-RAG-FOOD-DUP" not in ids
    assert "CARD-RAG-STRAT-A-NEAR" not in ids
    reasons = {exc.reason for exc in manifest.exclusions}
    assert "duplicate_text" in reasons
    assert "near_duplicate" in reasons


def test_secondary_records_enrich_but_do_not_emit_extra_docs(tmp_path: Path) -> None:
    secondary = load_secondary_records(FIXTURE_ROOT)
    assert "MECH-RAG-FOOD-0001" in secondary
    out = tmp_path / "rag"
    compile_rag_documents(FIXTURE_ROOT, out)
    ids = {
        json.loads(line)["document_id"]
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    assert "MECH-RAG-FOOD-0001" not in ids
    enrich = next(
        json.loads(line)
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["document_id"] == "CARD-RAG-ENRICH"
    )
    assert "temperate_forest" in enrich["biomes"]
    assert "early" in enrich["colony_phases"]


def test_manifest_fingerprints_stable_excluding_generated_at(tmp_path: Path) -> None:
    out1 = tmp_path / "rag1"
    out2 = tmp_path / "rag2"
    m1 = compile_rag_documents(FIXTURE_ROOT, out1)
    m2 = compile_rag_documents(FIXTURE_ROOT, out2)
    assert m1.source_corpus_fingerprint == m2.source_corpus_fingerprint
    assert m1.document_set_fingerprint == m2.document_set_fingerprint
    assert m1.content_hash == m2.content_hash
    assert m1.content_hash
    assert m1.vector_status is VectorIndexStatus.DISABLED_BY_CONFIG

    raw1 = json.loads((out1 / "manifest.json").read_text(encoding="utf-8"))
    raw2 = json.loads((out2 / "manifest.json").read_text(encoding="utf-8"))
    # generated_at may differ; content_hash must ignore it.
    body = {k: v for k, v in raw1.items() if k not in {"generated_at", "content_hash"}}
    docs = [
        json.loads(line)
        for line in (out1 / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    meta = json.loads((out1 / "metadata.json").read_text(encoding="utf-8"))
    recomputed = compute_manifest_content_hash(documents=docs, metadata=meta, manifest_body=body)
    assert recomputed == raw1["content_hash"] == raw2["content_hash"]


def test_compiled_document_text_has_no_urls(tmp_path: Path) -> None:
    out = tmp_path / "rag"
    compile_rag_documents(FIXTURE_ROOT, out)
    food = next(
        json.loads(line)
        for line in (out / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["document_id"] == "CARD-RAG-FOOD"
    )
    assert "TITLE:" in food["text"]
    assert "TYPE:" in food["text"]
    assert "SUMMARY:" in food["text"]
    assert "http" not in food["text"].lower()
    assert "example.invalid" not in food["text"]
