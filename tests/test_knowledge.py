import json
import sqlite3
import sys
import types
from zipfile import ZipFile

import pytest

from ai_review.core.knowledge import (
    KnowledgeCancelled, KnowledgeError, KnowledgeStore, _token_count,
    parse_document, retrieve_knowledge,
)


def make_store(tmp_path, *, chunk_size=1000):
    store = KnowledgeStore(tmp_path / "knowledge.sqlite3", chunk_size=chunk_size)
    store.create_library("medical", "医疗知识")
    store.create_library("personal", "个人笔记")
    return store


def test_import_file_reads_utf8_and_returns_source_metadata(tmp_path):
    store = make_store(tmp_path)
    source = tmp_path / "挂号规则.md"
    source.write_text("# 湖南预约\n\n患者需要身份证。", encoding="utf-8")

    document_id = store.import_file("medical", source)
    results = store.search("medical", "患者身份证")

    assert len(results) == 1
    assert results[0].document_id == document_id
    assert results[0].title == "挂号规则"
    assert results[0].source == str(source.resolve())
    assert results[0].text == "患者需要身份证。"
    assert results[0].imported_at > 0


def test_update_replaces_old_chunks_and_preserves_document_id(tmp_path):
    store = make_store(tmp_path, chunk_size=12)
    first_id = store.import_text(
        "medical", source_key="guide.md", title="指南",
        text="过时词条甲乙丙丁戊己庚辛壬癸\n\n过时词条第二段",
    )
    assert store.search("medical", "过时词条")

    replacement_id = store.import_text(
        "medical", source_key="guide.md", title="新版指南", text="新内容只有一段",
    )

    assert replacement_id == first_id
    assert store.search("medical", "过时词条") == []
    results = store.search("medical", "新内容")
    assert len(results) == 1
    assert results[0].title == "新版指南"
    assert results[0].chunk_index == 0


def test_libraries_are_isolated_even_for_identical_source_keys(tmp_path):
    store = make_store(tmp_path)
    store.import_text("medical", source_key="same.txt", text="医院预约挂号流程")
    store.import_text("personal", source_key="same.txt", text="个人预约挂号记录")

    medical = store.search("medical", "医院预约")
    personal = store.search("personal", "个人预约")

    assert medical and all(hit.library_id == "medical" for hit in medical)
    assert all("个人" not in hit.text for hit in medical)
    assert personal and all(hit.library_id == "personal" for hit in personal)
    assert all("医院" not in hit.text for hit in personal)


def test_delete_is_scoped_to_library_and_removes_chunks(tmp_path):
    store = make_store(tmp_path)
    document_id = store.import_text("medical", source_key="x.txt", text="挂号流程")
    store.import_text("personal", source_key="x.txt", text="个人挂号记录")

    assert not store.delete_document("personal", document_id)
    assert store.search("medical", "挂号流程")
    assert store.delete_document("medical", document_id)
    assert store.search("medical", "挂号流程") == []
    assert not store.delete_document("medical", document_id)


def test_delete_source_and_empty_or_unknown_queries(tmp_path):
    store = make_store(tmp_path)
    store.import_text("medical", source_key="rules.txt", text="患者须携带身份证")

    assert store.search("medical", " ") == []
    assert store.search("personal", "身份证") == []
    assert store.delete_source("medical", "rules.txt")
    assert store.search("medical", "身份证") == []
    assert not store.delete_source("medical", "rules.txt")


def test_libraries_can_be_renamed_enabled_and_scoped(tmp_path):
    store = make_store(tmp_path)
    assert store.update_library("medical", name="预约知识", enabled=False,
                                decks=["HIS"], note_types=["Basic"], tags=["exam", "exam"])
    library = next(item for item in store.list_libraries() if item["library_id"] == "medical")
    assert library == {
        "library_id": "medical", "name": "预约知识", "enabled": False,
        "decks": ["HIS"], "note_types": ["Basic"], "tags": ["exam"],
    }
    store.import_text("medical", source_key="a.txt", text="挂号流程")
    assert store.search("medical", "挂号") == []
    assert store.delete_library("medical")
    assert store.list_documents("medical") == []


def test_old_sqlite_schema_is_migrated_without_losing_existing_chunks(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.executescript("""
          CREATE TABLE libraries(library_id TEXT PRIMARY KEY, name TEXT NOT NULL);
          CREATE TABLE documents(document_id INTEGER PRIMARY KEY, library_id TEXT NOT NULL,
            source_key TEXT NOT NULL, title TEXT NOT NULL, source TEXT NOT NULL, imported_at INTEGER NOT NULL,
            UNIQUE(library_id, source_key));
          CREATE TABLE chunks(document_id INTEGER NOT NULL, chunk_index INTEGER NOT NULL,
            text TEXT NOT NULL, PRIMARY KEY(document_id, chunk_index));
          INSERT INTO libraries VALUES ('legacy', 'Old library');
          INSERT INTO documents VALUES (1, 'legacy', 'old.txt', 'Old', 'old.txt', 123);
          INSERT INTO chunks VALUES (1, 0, '既有片段');
        """)
    store = KnowledgeStore(db)
    assert store.search("legacy", "既有片段")[0].text == "既有片段"
    assert store.list_documents("legacy")[0]["status"] == "ready"
    with sqlite3.connect(db) as connection:
        assert {row[1] for row in connection.execute("PRAGMA table_info(documents)")} >= {
            "content_hash", "status", "relative_path", "indexed_at",
        }


def test_markdown_headings_are_preserved_as_sections_and_overlap_is_applied(tmp_path):
    store = KnowledgeStore(tmp_path / "knowledge.sqlite3", chunk_size=8, chunk_overlap=2)
    store.create_library("x")
    doc = tmp_path / "chapters.md"
    doc.write_text("# First\n\n" + "甲乙丙丁戊己庚辛壬癸甲乙丙丁戊己庚辛\n\n## Second\n\n乙丙丁戊己庚辛壬癸", encoding="utf-8")

    store.import_file("x", doc)
    rows = store.search("x", "甲乙丙丁")
    assert rows
    assert rows[0].section == "First"
    chunks = store.search("x", "乙丙丁戊")
    assert any(result.section == "First > Second" for result in chunks)
    first_chunks = store.search("x", "First", limit=100)
    assert len(first_chunks) > 1


def test_docx_xml_extraction_keeps_heading_and_table_content(tmp_path):
    path = tmp_path / "guide.docx"
    xml = '''<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
      <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>预约规则</w:t></w:r></w:p>
      <w:p><w:r><w:t>携带身份证。</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc>
      <w:tc><w:p><w:r><w:t>要求</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    </w:body></w:document>'''.encode("utf-8")
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)

    parsed = parse_document(path)
    assert parsed.title == "guide"
    assert any(unit.section == "预约规则" and "携带身份证" in unit.text for unit in parsed.units)
    assert any("项目 | 要求" in unit.text for unit in parsed.units)


def test_docx_rejects_entity_declarations(tmp_path):
    path = tmp_path / "unsafe.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", b"<!DOCTYPE x [<!ENTITY y 'expand'>]><x/>")
    with pytest.raises(KnowledgeError, match="unsafe_docx_xml"):
        parse_document(path)


def test_changed_document_with_parse_failure_does_not_keep_old_index(tmp_path, monkeypatch):
    import ai_review.core.knowledge as module
    store = make_store(tmp_path)
    path = tmp_path / "replace.txt"
    path.write_text("旧内容可检索", encoding="utf-8")
    store.import_file("medical", path)
    assert store.search("medical", "旧内容")
    path.write_text("新内容待解析", encoding="utf-8")
    monkeypatch.setattr(module, "parse_document", lambda _: (_ for _ in ()).throw(KnowledgeError("parser_error")))

    with pytest.raises(KnowledgeError, match="parser_error"):
        store.import_file("medical", path)
    assert store.search("medical", "旧内容") == []
    assert store.list_documents("medical")[0]["status"] == "error"


def test_pdf_prefers_qtpdf_and_records_one_based_page_numbers(tmp_path, monkeypatch):
    class Status:
        Loading = types.SimpleNamespace(value=1)
        Ready = types.SimpleNamespace(value=2)
    class FakeDocument:
        created_with = None
        def __init__(self, parent):
            FakeDocument.created_with = parent
        def load(self, path):
            return 0
        def status(self):
            return Status.Ready
        def pageCount(self):
            return 2
        def getAllText(self, index):
            return types.SimpleNamespace(text=lambda: f"PDF 页{index + 1}")
        def close(self):
            self.closed = True
    FakeDocument.Status = Status
    status = types.SimpleNamespace(Loading=types.SimpleNamespace(value=1), Ready=types.SimpleNamespace(value=2))
    fake_pdf = types.SimpleNamespace(QPdfDocument=types.SimpleNamespace(Status=status))
    fake_pdf.QPdfDocument = FakeDocument
    fake_core = types.ModuleType("PyQt6.QtCore")
    fake_core.QEventLoop = object
    fake_core.QTimer = object
    monkeypatch.setitem(sys.modules, "PyQt6", types.ModuleType("PyQt6"))
    monkeypatch.setitem(sys.modules, "PyQt6.QtPdf", fake_pdf)
    monkeypatch.setitem(sys.modules, "PyQt6.QtCore", fake_core)
    path = tmp_path / "text.pdf"
    path.write_bytes(b"synthetic PDF for adapter test")

    parsed = parse_document(path)
    assert [unit.page for unit in parsed.units] == [1, 2]
    assert parsed.units[1].text == "PDF 页2"
    assert FakeDocument.created_with is None


def test_pdf_without_any_parser_has_an_explicit_diagnostic(tmp_path, monkeypatch):
    path = tmp_path / "text.pdf"
    path.write_bytes(b"not parsed as plain text")
    for module_name in ("PyQt6", "PyQt6.QtPdf", "PyQt6.QtCore", "pypdf"):
        monkeypatch.setitem(sys.modules, module_name, None)
    with pytest.raises(KnowledgeError, match="pdf_parser_unavailable"):
        parse_document(path)


def test_folder_import_rules_and_progress_are_local_and_cancellable(tmp_path):
    store = make_store(tmp_path)
    root = tmp_path / "chosen"
    (root / "notes").mkdir(parents=True)
    (root / "notes" / "keep.md").write_text("预约流程", encoding="utf-8")
    (root / "notes" / "skip.md").write_text("不应导入", encoding="utf-8")
    (root / "notes" / "ignore.bin").write_bytes(b"x")
    events = []

    results = store.import_paths("medical", [root], include_patterns=["notes/*.md"],
                                 exclude_patterns=["*skip*"], progress_callback=events.append)
    assert len(results) == 1 and isinstance(results[0][1], int)
    assert store.list_documents("medical")[0]["relative_path"] == "notes/keep.md"
    assert any(event["phase"] == "complete" for event in events)
    with pytest.raises(KnowledgeCancelled):
        store.import_paths("medical", [root], cancel_event=lambda: True)


def test_indexing_requires_separate_embedding_upload_consent(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    import ai_review.providers.embeddings as provider
    called = []
    monkeypatch.setattr(provider, "embed_texts", lambda *args: called.append(args) or [[1.0, 0.0]])
    config = {"enabled": True, "allow_upload": True, "base_url": "http://127.0.0.1:1/v1", "model": "embed-small", "dimensions": 2}
    with pytest.raises(KnowledgeError, match="embedding_upload_not_authorized"):
        store.import_text("medical", source_key="secure.txt", text="private chunk",
                          embedding_config=config, consent_to_upload=False)
    with pytest.raises(KnowledgeError, match="embedding_upload_not_authorized"):
        store.import_text("medical", source_key="secure2.txt", text="private chunk",
                          embedding_config={**config, "allow_upload": False}, consent_to_upload=True)
    assert called == []
    store.import_text("medical", source_key="secure.txt", text="private chunk",
                      embedding_config=config, consent_to_upload=True)
    assert len(called) == 1


def test_embedding_cache_avoids_duplicate_chunk_upload_and_is_model_isolated(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    import ai_review.providers.embeddings as provider
    calls = []
    monkeypatch.setattr(provider, "embed_texts", lambda config, texts: calls.append((config["model"], list(texts))) or [[1.0, 0.0] for _ in texts])
    base = {"enabled": True, "allow_upload": True, "base_url": "http://localhost/v1", "model": "model-a", "dimensions": 2}
    store.import_text("medical", source_key="one.txt", text="same reusable paragraph", embedding_config=base, consent_to_upload=True)
    store.import_text("personal", source_key="two.txt", text="same reusable paragraph", embedding_config=base, consent_to_upload=True)
    other_model = {**base, "model": "model-b"}
    store.import_text("personal", source_key="three.txt", text="same reusable paragraph", embedding_config=other_model, consent_to_upload=True)
    assert [model for model, _ in calls] == ["model-a", "model-b"]


def test_retrieve_knowledge_redacts_absolute_paths_bounds_text_and_falls_back(tmp_path, monkeypatch):
    store = KnowledgeStore(tmp_path / "retrieval.sqlite3", chunk_size=200, chunk_overlap=8)
    store.create_library("books", "Books")
    secret_path = str(tmp_path / "secret" / "book.md")
    store.import_text("books", source_key=secret_path, title="Book", source=secret_path,
                      text="这是一个检索测试内容，包含中文知识点。" * 20)
    import ai_review.providers.embeddings as provider
    from ai_review.providers.base import ProviderError
    monkeypatch.setattr(provider, "embed_texts", lambda *_: (_ for _ in ()).throw(ProviderError("timeout")))
    config = {
        "knowledge": {"enabled": True}, "knowledge_db_path": str(tmp_path / "retrieval.sqlite3"),
        "knowledge_embedding": {"enabled": True, "allow_upload": True,
                                "base_url": "http://localhost/v1", "model": "embed"},
        "knowledge_retrieval": {"library_ids": ["books"], "mode": "hybrid", "top_k": 5,
                                "candidate_limit": 20, "max_context_tokens": 20,
                                "per_chunk_tokens": 16, "include_sources": True},
    }
    hits = retrieve_knowledge(config, None, "中文知识点")
    assert hits and hits[0]["retrieval_mode"] == "keyword"
    assert hits[0]["fallback_error"] == "timeout"
    assert secret_path not in json.dumps(hits, ensure_ascii=False)
    assert all(_token_count(hit["text"]) <= 16 for hit in hits)
    assert "title" in hits[0] and "source" in hits[0]


def test_retrieval_errors_are_distinct_from_no_matches(tmp_path):
    with pytest.raises(KnowledgeError, match="knowledge_db_path_missing"):
        retrieve_knowledge({"knowledge": {"enabled": True}}, None, "query")
    bad_db = tmp_path / "broken.sqlite3"
    bad_db.write_text("not a sqlite database", encoding="utf-8")
    with pytest.raises(KnowledgeError, match="knowledge_database_error"):
        retrieve_knowledge({"knowledge": {"enabled": True}, "knowledge_db_path": str(bad_db)}, None, "query")
    with pytest.raises(KnowledgeError, match="invalid_retrieval_config"):
        retrieve_knowledge({"knowledge": {"enabled": True}, "knowledge_db_path": str(tmp_path / "x.sqlite3"),
                            "knowledge_retrieval": {"top_k": 0}}, None, "query")


def test_query_embedding_requires_explicit_separate_permission(tmp_path, monkeypatch):
    db = tmp_path / "keyword.sqlite3"
    store = KnowledgeStore(db)
    store.create_library("book")
    store.import_text("book", source_key="book.txt", text="中文词条仅本地索引")
    import ai_review.providers.embeddings as provider
    called = []
    monkeypatch.setattr(provider, "embed_texts", lambda *_: called.append(True))
    config = {
        "knowledge": {"enabled": True, "remote_context_consent": True},
        "knowledge_db_path": str(db),
        "knowledge_embedding": {"enabled": True, "allow_upload": False, "base_url": "https://example.invalid/v1", "model": "e"},
        "knowledge_retrieval": {"library_ids": ["book"], "mode": "vector"},
    }
    hits = retrieve_knowledge(config, None, "中文词条")
    assert hits and hits[0]["retrieval_mode"] == "keyword"
    assert hits[0]["fallback_error"] == "embedding_upload_not_authorized"
    assert called == []


def test_explicit_absolute_relative_path_is_redacted_before_prompt_results(tmp_path):
    store = KnowledgeStore(tmp_path / "path.sqlite3")
    store.create_library("book")
    source_file = tmp_path / "manual.txt"
    source_file.write_text("safe contents", encoding="utf-8")
    store.import_file("book", source_file, relative_path=str(tmp_path / "private" / "manual.txt"))
    hit = store.search("book", "safe")[0]
    assert hit.relative_path == "manual.txt"


def test_default_retrieval_never_mixes_multiple_unscoped_libraries(tmp_path):
    db = tmp_path / "isolation.sqlite3"
    store = KnowledgeStore(db)
    store.create_library("medical")
    store.create_library("personal")
    store.import_text("medical", source_key="a.txt", title="Medical", text="相同关键词 医院流程")
    store.import_text("personal", source_key="b.txt", title="Personal", text="相同关键词 个人记录")
    config = {"knowledge": {"enabled": True}, "knowledge_db_path": str(db)}

    with pytest.raises(KnowledgeError, match="knowledge_library_selection_required"):
        retrieve_knowledge(config, None, "相同关键词")
    config["knowledge_retrieval"] = {"library_ids": ["medical"]}
    hits = retrieve_knowledge(config, None, "相同关键词")
    assert hits and all(hit["title"] == "Medical" for hit in hits)
    assert all("个人记录" not in hit["text"] for hit in hits)


def test_default_retrieval_uses_the_single_matching_scope(tmp_path):
    db = tmp_path / "scope.sqlite3"
    store = KnowledgeStore(db)
    store.create_library("deck-a")
    store.create_library("deck-b")
    store.update_library("deck-a", decks=["Deck A"])
    store.update_library("deck-b", decks=["Deck B"])
    store.import_text("deck-a", source_key="a.txt", text="共同知识点 甲")
    store.import_text("deck-b", source_key="b.txt", text="共同知识点 乙")
    config = {"knowledge": {"enabled": True}, "knowledge_db_path": str(db)}

    hits = retrieve_knowledge(config, {"deck": "Deck A"}, "共同知识点")
    assert hits and all(hit["text"].endswith("甲") for hit in hits)


def test_chunk_size_overlap_defaults_and_config_updates_contract():
    from ai_review.ui.knowledge import make_config_updates

    updates = make_config_updates(
        {"enabled": False, "allow_upload": False},
        {"library_ids": None, "chunk_size": 512, "chunk_overlap": 64},
    )
    assert set(updates) == {"knowledge_embedding", "knowledge_retrieval"}
    assert updates["knowledge_embedding"]["allow_upload"] is False
    assert updates["knowledge_retrieval"]["chunk_size"] == 512
    assert updates["knowledge_retrieval"]["chunk_overlap"] == 64


def test_small_chunk_size_keeps_legacy_constructor_usage(tmp_path):
    store = KnowledgeStore(tmp_path / "small.sqlite3", chunk_size=12)
    store.create_library("x")
    store.import_text("x", source_key="x.txt", text="甲乙丙丁戊己庚辛壬癸甲乙丙丁")
    assert len(store.search("x", "甲乙丙丁", limit=10)) > 1


def test_chunking_overlaps_by_configured_approximate_token_count():
    from ai_review.core.knowledge import TextUnit, chunk_units

    chunks = chunk_units([TextUnit("a b c d e f g h")], chunk_size=4, overlap=2)
    assert len(chunks) == 3
    assert _token_count(chunks[0].text) == 4
    assert set(chunks[0].text.split()[-2:]) == set(chunks[1].text.split()[:2])
