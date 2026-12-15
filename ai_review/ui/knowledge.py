"""Independent Qt tab for local knowledge libraries and retrieval testing."""

from __future__ import annotations

from copy import deepcopy
from queue import SimpleQueue
import uuid

from ..core.knowledge import KnowledgeCancelled, KnowledgeError, KnowledgeStore, retrieve_knowledge


_TEXT = {
    "zh-CN": {
        "libraries": "知识库", "new": "新建", "name": "名称", "save": "保存", "delete_library": "删除知识库",
        "enabled": "启用", "scope": "关联范围（不选表示不限）", "decks": "牌组", "note_types": "笔记类型", "tags": "标签",
        "documents": "文档", "add_files": "导入文件", "add_folder": "导入文件夹", "include": "包含规则（分号分隔）",
        "exclude": "排除规则（分号分隔）", "recursive": "包含子文件夹", "delete_document": "删除文档",
        "reindex_document": "更新 / 重建所选文档", "reindex_library": "重建本库索引", "query": "检索测试",
        "search": "检索", "top_k": "结果数量", "candidate_limit": "候选数量", "max_context_tokens": "总内容上限（近似 Token）",
        "chunk_limit": "单条内容上限", "minimum_score": "最低融合分数（0 表示关闭）", "mode": "检索方式",
        "keyword": "仅关键词", "vector": "仅向量", "hybrid": "混合", "sources": "返回引用来源", "status": "状态",
        "review_scope": "复习检索范围", "scope_auto": "按关联范围自动选择（默认）", "scope_manual": "使用已保存的多库范围",
        "chunk_size": "分块大小（近似 Token，默认 512）", "chunk_overlap": "分块重叠（近似 Token，默认 64）",
        "idle": "就绪", "working": "正在处理…", "cancel": "取消", "embedding": "独立 Embedding 服务",
        "embedding_enabled": "索引时生成向量", "base_url": "Embedding API Base URL", "api_key": "独立 API Key",
        "model": "Embedding 模型", "dimensions": "维度（0 表示自动）", "batch_size": "批大小", "timeout": "超时（秒）",
        "test_connection": "测试 Embedding 连接", "embedding_consent": "单独授权：可将文档分块和检索 Query 发送到此 Embedding 服务。",
        "consent_no": "未授权上传文档分块或检索 Query；仍可使用本地关键词检索。",
        "done": "完成", "no_library": "请先新建或选择知识库。", "confirm_delete_library": "删除知识库及其本地索引？此操作无法撤销。",
        "confirm_delete_document": "删除所选文档及其索引？", "bad_query": "请输入检索内容。", "unknown": "操作失败：{code}",
        "pdf_missing": "Anki QtPdf 与可选 pypdf 均不可用；没有绕过权限或尝试 OCR。",
        "error_knowledge_library_selection_required": "存在多个未限定知识库，请在复习检索范围中指定一个。",
        "error_ambiguous_knowledge_scope": "当前卡片关联到多个知识库，请指定单个检索范围。",
        "error_invalid_retrieval_config": "检索设置无效，请检查检索范围和参数。",
        "error_knowledge_database_error": "本地知识库数据库无法读取或已损坏。",
        "error_embedding_upload_not_authorized": "未授权上传 Embedding 文档分块或 Query。",
        "error_permission_denied": "没有读取此文件或文件夹的权限。请检查系统权限。",
        "error_pdf_no_extractable_text": "PDF 没有可提取文本；扫描版 PDF 暂不支持 OCR。",
        "cancelled": "操作已取消。", "no_results": "未找到匹配内容。", "import_complete": "导入完成：成功 {ok}，失败 {failed}。",
        "library_id": "库 ID", "document": "标题", "section": "章节", "page": "页码", "chunk": "片段", "score": "融合分数",
        "text": "内容", "progress": "进度",
    },
    "en-US": {
        "libraries": "Knowledge bases", "new": "New", "name": "Name", "save": "Save", "delete_library": "Delete library",
        "enabled": "Enabled", "scope": "Linked scope (leave empty for unrestricted)", "decks": "Decks", "note_types": "Note types", "tags": "Tags",
        "documents": "Documents", "add_files": "Import files", "add_folder": "Import folder", "include": "Include patterns (semicolon separated)",
        "exclude": "Exclude patterns (semicolon separated)", "recursive": "Include subfolders", "delete_document": "Delete document",
        "reindex_document": "Update / rebuild selected", "reindex_library": "Rebuild library index", "query": "Retrieval test",
        "search": "Search", "top_k": "Result count", "candidate_limit": "Candidate count", "max_context_tokens": "Total content limit (approx. tokens)",
        "chunk_limit": "Per-result limit", "minimum_score": "Minimum fusion score (0 disables)", "mode": "Retrieval mode",
        "keyword": "Keyword only", "vector": "Vector only", "hybrid": "Hybrid", "sources": "Include citations", "status": "Status",
        "review_scope": "Review retrieval scope", "scope_auto": "Select one library by association (default)", "scope_manual": "Use saved multi-library selection",
        "chunk_size": "Chunk size (approx. tokens, default 512)", "chunk_overlap": "Chunk overlap (approx. tokens, default 64)",
        "idle": "Ready", "working": "Working…", "cancel": "Cancel", "embedding": "Independent Embedding service",
        "embedding_enabled": "Generate vectors when indexing", "base_url": "Embedding API Base URL", "api_key": "Separate API Key",
        "model": "Embedding model", "dimensions": "Dimensions (0 = automatic)", "batch_size": "Batch size", "timeout": "Timeout (seconds)",
        "test_connection": "Test Embedding connection", "embedding_consent": "Separate permission: document chunks and retrieval queries may be sent to this Embedding service.",
        "consent_no": "Uploading document chunks or retrieval queries is not authorized. Local keyword search remains available.",
        "done": "Complete", "no_library": "Create or select a knowledge base first.", "confirm_delete_library": "Delete this library and its local index? This cannot be undone.",
        "confirm_delete_document": "Delete the selected document and its index?", "bad_query": "Enter a search query.", "unknown": "Operation failed: {code}",
        "pdf_missing": "Neither Anki QtPdf nor the optional pypdf parser is available. No permission bypass or OCR was attempted.",
        "error_knowledge_library_selection_required": "Multiple unrestricted libraries exist. Choose one review retrieval scope.",
        "error_ambiguous_knowledge_scope": "The current card matches multiple libraries. Choose a single retrieval scope.",
        "error_invalid_retrieval_config": "Retrieval settings are invalid. Check the scope and search parameters.",
        "error_knowledge_database_error": "The local knowledge database cannot be read or is corrupted.",
        "error_embedding_upload_not_authorized": "Embedding uploads for document chunks or queries are not authorized.",
        "error_permission_denied": "This file or folder cannot be read. Check system permissions.",
        "error_pdf_no_extractable_text": "The PDF has no extractable text. OCR for scanned PDFs is not supported.",
        "cancelled": "Operation cancelled.", "no_results": "No matching content found.", "import_complete": "Import complete: {ok} succeeded, {failed} failed.",
        "library_id": "Library ID", "document": "Title", "section": "Section", "page": "Page", "chunk": "Chunk", "score": "Fusion score",
        "text": "Text", "progress": "Progress",
    },
}


def _language(language: str) -> str:
    return "zh-CN" if str(language).lower().replace("_", "-").startswith("zh") else "en-US"


def _safe_name(value) -> str:
    return getattr(value, "name", str(value))


def _anki_choices(mw):
    """Read scope values using Anki's public collection managers when present."""
    decks, note_types, tags = [], [], []
    try:
        decks = [_safe_name(item) for item in mw.col.decks.all_names_and_ids()]
    except (AttributeError, TypeError):
        pass
    try:
        note_types = [item["name"] for item in mw.col.models.all() if isinstance(item, dict)]
    except (AttributeError, TypeError, KeyError):
        pass
    try:
        tags = list(mw.col.tags.all())
    except (AttributeError, TypeError):
        pass
    return decks, note_types, tags


def make_config_updates(embedding, retrieval):
    """Return only knowledge-owned config sections, leaving main AI consent and toggles alone."""
    return {
        "knowledge_embedding": dict(embedding),
        "knowledge_retrieval": dict(retrieval),
    }


def build_knowledge_tab(mw, *, language, config, db_path):
    """Build a standalone knowledge UI; config_updates() returns only its config sections."""
    from aqt.qt import (
        QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
        QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
        QVBoxLayout, QWidget, Qt, QScrollArea, QTimer,
    )
    from ..providers.embeddings import test_connection

    locale = _TEXT[_language(language)]
    root = QWidget()
    outer_layout = QVBoxLayout(root)
    scroll_area = QScrollArea(root)
    scroll_area.setWidgetResizable(True)
    body = QWidget()
    layout = QVBoxLayout(body)
    scroll_area.setWidget(body)
    outer_layout.addWidget(scroll_area)
    store = KnowledgeStore(db_path)
    root.knowledge_store = store
    active_job = {"cancel": None}
    original = deepcopy(config) if isinstance(config, dict) else {}
    embedding_defaults = {
        "enabled": False, "base_url": "", "api_key": "", "model": "", "dimensions": 0,
        "batch_size": 16, "timeout": 30, "allow_upload": False,
    }
    embedding_config = dict(embedding_defaults)
    if isinstance(original.get("knowledge_embedding"), dict):
        embedding_config.update(original["knowledge_embedding"])
    retrieval_defaults = {
        "library_ids": None, "mode": "hybrid", "top_k": 5, "candidate_limit": 30,
        "max_context_tokens": 2400, "per_chunk_tokens": 600, "minimum_score": 0.0,
        "include_sources": True, "chunk_size": 512, "chunk_overlap": 64,
    }
    retrieval_config = dict(retrieval_defaults)
    if isinstance(original.get("knowledge_retrieval"), dict):
        retrieval_config.update(original["knowledge_retrieval"])
    saved_scope_ids = retrieval_config["library_ids"]

    def config_updates():
        return make_config_updates(
            {
                "enabled": embedding_enabled.isChecked(), "base_url": base_url.text().strip(),
                "api_key": api_key.text(), "model": model.text().strip(), "dimensions": dimensions.value(),
                "batch_size": batch_size.value(), "timeout": timeout.value(),
                "allow_upload": allow_embedding_upload.isChecked(),
            },
            {
                "library_ids": selected_retrieval_ids(), "mode": mode.currentData(), "top_k": top_k.value(),
                "candidate_limit": candidate_limit.value(), "max_context_tokens": max_context.value(),
                "per_chunk_tokens": per_chunk.value(), "minimum_score": min_score.value(),
                "include_sources": include_sources.isChecked(), "chunk_size": chunk_size.value(),
                "chunk_overlap": chunk_overlap.value(),
            }
        )

    root.config_updates = config_updates

    library_group = QGroupBox(locale["libraries"])
    library_layout = QVBoxLayout(library_group)
    library_row = QHBoxLayout()
    libraries = QComboBox()
    library_name = QLineEdit()
    library_enabled = QCheckBox(locale["enabled"])
    new_library = QPushButton(locale["new"])
    save_library = QPushButton(locale["save"])
    delete_library = QPushButton(locale["delete_library"])
    library_row.addWidget(libraries, 2)
    library_row.addWidget(library_name, 2)
    library_row.addWidget(library_enabled)
    library_row.addWidget(new_library)
    library_row.addWidget(save_library)
    library_row.addWidget(delete_library)
    library_layout.addLayout(library_row)
    scope_group = QGroupBox(locale["scope"])
    scope_layout = QHBoxLayout(scope_group)
    deck_list, note_type_list, tag_list = QListWidget(), QListWidget(), QListWidget()
    scope_choices = _anki_choices(mw)
    scope_widgets = {"decks": deck_list, "note_types": note_type_list, "tags": tag_list}
    for title, key, widget in ((locale["decks"], "decks", deck_list),
                               (locale["note_types"], "note_types", note_type_list),
                               (locale["tags"], "tags", tag_list)):
        group = QGroupBox(title)
        inner = QVBoxLayout(group)
        widget.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        inner.addWidget(widget)
        scope_layout.addWidget(group)
        for value in scope_choices[("decks", "note_types", "tags").index(key)]:
            item = QListWidgetItem(value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            widget.addItem(item)
    library_layout.addWidget(scope_group)
    layout.addWidget(library_group)

    document_group = QGroupBox(locale["documents"])
    document_layout = QVBoxLayout(document_group)
    rules_row = QHBoxLayout()
    include = QLineEdit("*.md;*.txt;*.docx;*.pdf")
    exclude = QLineEdit()
    recursive = QCheckBox(locale["recursive"])
    recursive.setChecked(True)
    rules_row.addWidget(QLabel(locale["include"]))
    rules_row.addWidget(include)
    rules_row.addWidget(QLabel(locale["exclude"]))
    rules_row.addWidget(exclude)
    rules_row.addWidget(recursive)
    document_layout.addLayout(rules_row)
    document_actions = QHBoxLayout()
    import_files = QPushButton(locale["add_files"])
    import_folder = QPushButton(locale["add_folder"])
    remove_document = QPushButton(locale["delete_document"])
    update_document = QPushButton(locale["reindex_document"])
    rebuild_library = QPushButton(locale["reindex_library"])
    for button in (import_files, import_folder, remove_document, update_document, rebuild_library):
        document_actions.addWidget(button)
    document_layout.addLayout(document_actions)
    documents = QTableWidget(0, 6)
    documents.setHorizontalHeaderLabels([
        locale["document"], locale["status"], locale["section"], locale["page"], locale["chunk"], locale["text"],
    ])
    documents.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    documents.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    document_layout.addWidget(documents)
    layout.addWidget(document_group)

    embedding_group = QGroupBox(locale["embedding"])
    embedding_form = QFormLayout(embedding_group)
    embedding_enabled = QCheckBox(locale["embedding_enabled"])
    embedding_enabled.setChecked(bool(embedding_config["enabled"]))
    base_url, api_key, model = (QLineEdit(str(embedding_config.get(key, ""))) for key in ("base_url", "api_key", "model"))
    api_key.setEchoMode(QLineEdit.EchoMode.Password)
    dimensions, batch_size, timeout = QSpinBox(), QSpinBox(), QSpinBox()
    dimensions.setRange(0, 65536)
    dimensions.setValue(int(embedding_config.get("dimensions", 0)))
    batch_size.setRange(1, 256)
    batch_size.setValue(int(embedding_config.get("batch_size", 16)))
    timeout.setRange(1, 600)
    timeout.setValue(int(embedding_config.get("timeout", 30)))
    allow_embedding_upload = QCheckBox(locale["embedding_consent"])
    allow_embedding_upload.setChecked(embedding_config.get("allow_upload") is True)
    consent_label = QLabel("")
    consent_label.setWordWrap(True)
    def update_consent_status():
        consent_label.setText(locale["consent_no"] if not allow_embedding_upload.isChecked() else "")
    allow_embedding_upload.toggled.connect(update_consent_status)
    update_consent_status()
    test_embedding = QPushButton(locale["test_connection"])
    embedding_status = QLabel("")
    embedding_form.addRow(embedding_enabled)
    embedding_form.addRow(locale["base_url"], base_url)
    embedding_form.addRow(locale["api_key"], api_key)
    embedding_form.addRow(locale["model"], model)
    embedding_form.addRow(locale["dimensions"], dimensions)
    embedding_form.addRow(locale["batch_size"], batch_size)
    embedding_form.addRow(locale["timeout"], timeout)
    embedding_form.addRow(allow_embedding_upload)
    embedding_form.addRow(consent_label)
    embedding_form.addRow(test_embedding, embedding_status)
    layout.addWidget(embedding_group)

    retrieval_group = QGroupBox(locale["query"])
    retrieval_form = QFormLayout(retrieval_group)
    query, mode = QLineEdit(), QComboBox()
    review_scope = QComboBox()
    for key in ("keyword", "vector", "hybrid"):
        mode.addItem(locale[key], key)
    mode.setCurrentIndex(max(0, mode.findData(retrieval_config["mode"])))
    top_k, candidate_limit, max_context, per_chunk = QSpinBox(), QSpinBox(), QSpinBox(), QSpinBox()
    for spin, value, low, high in ((top_k, retrieval_config["top_k"], 1, 50),
                                   (candidate_limit, retrieval_config["candidate_limit"], 1, 1000),
                                   (max_context, retrieval_config["max_context_tokens"], 1, 20000),
                                   (per_chunk, retrieval_config["per_chunk_tokens"], 16, 4096)):
        spin.setRange(low, high)
        spin.setValue(int(value))
    min_score = QDoubleSpinBox()
    min_score.setRange(0, 1)
    min_score.setDecimals(4)
    min_score.setSingleStep(0.001)
    min_score.setValue(float(retrieval_config["minimum_score"]))
    include_sources = QCheckBox(locale["sources"])
    include_sources.setChecked(bool(retrieval_config["include_sources"]))
    run_search = QPushButton(locale["search"])
    retrieval_status = QLabel("")
    retrieval_form.addRow(locale["query"], query)
    retrieval_form.addRow(locale["mode"], mode)
    retrieval_form.addRow(locale["review_scope"], review_scope)
    retrieval_form.addRow(locale["top_k"], top_k)
    retrieval_form.addRow(locale["candidate_limit"], candidate_limit)
    retrieval_form.addRow(locale["max_context_tokens"], max_context)
    retrieval_form.addRow(locale["chunk_limit"], per_chunk)
    chunk_size, chunk_overlap = QSpinBox(), QSpinBox()
    chunk_size.setRange(64, 8192)
    chunk_size.setValue(int(retrieval_config["chunk_size"]))
    chunk_overlap.setRange(0, min(1024, chunk_size.value() - 1))
    chunk_overlap.setValue(min(int(retrieval_config["chunk_overlap"]), chunk_overlap.maximum()))
    chunk_size.valueChanged.connect(lambda value: chunk_overlap.setMaximum(min(1024, value - 1)))
    retrieval_form.addRow(locale["chunk_size"], chunk_size)
    retrieval_form.addRow(locale["chunk_overlap"], chunk_overlap)
    retrieval_form.addRow(locale["minimum_score"], min_score)
    retrieval_form.addRow(include_sources)
    retrieval_form.addRow(run_search, retrieval_status)
    layout.addWidget(retrieval_group)

    progress_row = QHBoxLayout()
    progress = QProgressBar()
    progress.setRange(0, 100)
    progress.setValue(0)
    cancel_button = QPushButton(locale["cancel"])
    cancel_button.setEnabled(False)
    status = QLabel(locale["idle"])
    progress_row.addWidget(progress, 1)
    progress_row.addWidget(cancel_button)
    progress_row.addWidget(QLabel(locale["status"]))
    progress_row.addWidget(status, 1)
    layout.addLayout(progress_row)

    result_box = QTableWidget(0, 5)
    result_box.setHorizontalHeaderLabels([locale["document"], locale["section"], locale["page"], locale["score"], locale["text"]])
    result_box.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    layout.addWidget(result_box)

    def selected_retrieval_ids():
        selection = review_scope.currentData()
        if selection == "auto":
            return None
        if isinstance(selection, str) and selection.startswith("one:"):
            return [selection[4:]]
        if selection == "saved":
            return list(saved_scope_ids) if isinstance(saved_scope_ids, list) else []
        return None

    def refresh_review_scope():
        previous = review_scope.currentData()
        review_scope.blockSignals(True)
        review_scope.clear()
        review_scope.addItem(locale["scope_auto"], "auto")
        available = store.list_libraries()
        available_ids = {item["library_id"] for item in available}
        for item in available:
            review_scope.addItem(item["name"], "one:" + item["library_id"])
        if isinstance(saved_scope_ids, list) and (len(saved_scope_ids) != 1 or set(saved_scope_ids) - available_ids):
            review_scope.addItem(locale["scope_manual"], "saved")
        target = previous if isinstance(previous, str) else "auto"
        if target == "auto" and isinstance(saved_scope_ids, list):
            if len(saved_scope_ids) == 1:
                target = "one:" + saved_scope_ids[0] if saved_scope_ids[0] in available_ids else "saved"
            else:
                target = "saved"
        index = review_scope.findData(target)
        review_scope.setCurrentIndex(index if index >= 0 else 0)
        review_scope.blockSignals(False)

    def chosen(widget):
        return [widget.item(index).text() for index in range(widget.count())
                if widget.item(index).checkState() == Qt.CheckState.Checked]

    def set_checked(widget, values):
        selected = set(values)
        for index in range(widget.count()):
            item = widget.item(index)
            item.setCheckState(Qt.CheckState.Checked if item.text() in selected else Qt.CheckState.Unchecked)

    def refresh_documents():
        documents.setRowCount(0)
        library_id = libraries.currentData()
        if not library_id:
            return
        for document in store.list_documents(library_id):
            row = documents.rowCount()
            documents.insertRow(row)
            values = (document["title"], document["status"], "", "", "", document["last_error"] or document["relative_path"])
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, document["document_id"])
                documents.setItem(row, column, cell)

    def refresh_libraries(select_id=None):
        previous = select_id or libraries.currentData()
        libraries.blockSignals(True)
        libraries.clear()
        for library in store.list_libraries():
            libraries.addItem(library["name"], library["library_id"])
        libraries.setCurrentIndex(max(0, libraries.findData(previous)) if previous else 0)
        libraries.blockSignals(False)
        refresh_review_scope()
        selected_library()

    def selected_library():
        library_id = libraries.currentData()
        library = next((item for item in store.list_libraries() if item["library_id"] == library_id), None)
        library_name.setText(library["name"] if library else "")
        library_enabled.setChecked(bool(library["enabled"]) if library else True)
        for key, widget in scope_widgets.items():
            set_checked(widget, library.get(key, []) if library else [])
        refresh_documents()

    def selected_document_id():
        row = documents.currentRow()
        item = documents.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def selected_scope():
        return {key: chosen(widget) for key, widget in scope_widgets.items()}

    def save_current_library():
        library_id = libraries.currentData()
        if library_id:
            store.update_library(library_id, name=library_name.text(), enabled=library_enabled.isChecked(), **selected_scope())
            refresh_libraries(library_id)

    def create_library():
        name = f"Knowledge {len(store.list_libraries()) + 1}"
        library_id = uuid.uuid4().hex
        store.create_library(library_id, name)
        refresh_libraries(library_id)

    def delete_current_library():
        library_id = libraries.currentData()
        if not library_id:
            return
        answer = QMessageBox.question(root, locale["delete_library"], locale["confirm_delete_library"],
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            store.delete_library(library_id)
            refresh_libraries()

    def show_error(error):
        code = getattr(error, "code", "knowledge_error")
        if code == "pdf_parser_unavailable":
            status.setText(locale["pdf_missing"])
        elif code == "cancelled":
            status.setText(locale["cancelled"])
        else:
            status.setText(locale.get("error_" + code, locale["unknown"].format(code=code)))

    def run_background(task, on_success):
        if active_job["cancel"] is not None:
            return
        from threading import Event
        cancel_event = Event()
        progress_queue = SimpleQueue()
        active_job["cancel"] = cancel_event
        progress.setValue(0)
        status.setText(locale["working"])
        cancel_button.setEnabled(True)

        progress_timer = QTimer(root)
        progress_timer.setInterval(100)

        def pump_progress():
            while not progress_queue.empty():
                progress_update(progress_queue.get())

        progress_timer.timeout.connect(pump_progress)
        progress_timer.start()

        def work():
            return task(cancel_event, progress_queue.put)

        def complete(future):
            progress_timer.stop()
            pump_progress()
            active_job["cancel"] = None
            cancel_button.setEnabled(False)
            try:
                outcome = future.result()
            except Exception as exc:
                show_error(exc)
                return
            on_success(outcome)
            status.setText(locale["done"])
            progress.setValue(100)

        mw.taskman.run_in_background(work, complete)

    def progress_update(state):
        total = max(1, state.get("total", 1))
        progress.setValue(min(99, int(100 * state.get("completed", 0) / total)))
        status.setText(f"{state.get('phase', locale['working'])}: {state.get('completed', 0)}/{state.get('total', 0)}")

    def import_selected(paths):
        library_id = libraries.currentData()
        if not library_id:
            status.setText(locale["no_library"])
            return
        updates = config_updates()
        consent = updates["knowledge_embedding"]["allow_upload"] is True
        embed_config = updates["knowledge_embedding"] if embedding_enabled.isChecked() and consent else None
        operation_store = KnowledgeStore(
            db_path, chunk_size=updates["knowledge_retrieval"]["chunk_size"],
            chunk_overlap=updates["knowledge_retrieval"]["chunk_overlap"],
        )
        include_patterns = [item.strip() for item in include.text().split(";") if item.strip()]
        exclude_patterns = [item.strip() for item in exclude.text().split(";") if item.strip()]
        scan_subfolders = recursive.isChecked()
        run_background(lambda cancel, report: operation_store.import_paths(
            library_id, paths, recursive=scan_subfolders, include_patterns=include_patterns,
            exclude_patterns=exclude_patterns, embedding_config=embed_config, consent_to_upload=consent,
            progress_callback=report, cancel_event=cancel,
        ), lambda outcome: (refresh_documents(), status.setText(locale["import_complete"].format(
            ok=sum(isinstance(value, int) for _, value in outcome),
            failed=sum(not isinstance(value, int) for _, value in outcome),
        ))))

    def import_files_clicked():
        paths, _ = QFileDialog.getOpenFileNames(root, locale["add_files"], "",
                                                "Documents (*.md *.txt *.docx *.pdf)")
        if paths:
            import_selected(paths)

    def import_folder_clicked():
        folder = QFileDialog.getExistingDirectory(root, locale["add_folder"])
        if folder:
            import_selected([folder])

    def delete_selected_document():
        document_id = selected_document_id()
        library_id = libraries.currentData()
        if document_id is None or not library_id:
            return
        answer = QMessageBox.question(root, locale["delete_document"], locale["confirm_delete_document"],
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            store.delete_document(library_id, document_id)
            refresh_documents()

    def reindex_selected():
        library_id, document_id = libraries.currentData(), selected_document_id()
        if not library_id or document_id is None:
            return
        updates = config_updates()
        consent = updates["knowledge_embedding"]["allow_upload"] is True
        embed_config = updates["knowledge_embedding"] if embedding_enabled.isChecked() and consent else None
        operation_store = KnowledgeStore(
            db_path, chunk_size=updates["knowledge_retrieval"]["chunk_size"],
            chunk_overlap=updates["knowledge_retrieval"]["chunk_overlap"],
        )
        run_background(lambda cancel, report: operation_store.reindex_document(
            library_id, document_id, embedding_config=embed_config, consent_to_upload=consent,
            progress_callback=report, cancel_event=cancel,
        ), lambda _: refresh_documents())

    def reindex_all():
        library_id = libraries.currentData()
        if not library_id:
            return
        updates = config_updates()
        consent = updates["knowledge_embedding"]["allow_upload"] is True
        embed_config = updates["knowledge_embedding"] if embedding_enabled.isChecked() and consent else None
        operation_store = KnowledgeStore(
            db_path, chunk_size=updates["knowledge_retrieval"]["chunk_size"],
            chunk_overlap=updates["knowledge_retrieval"]["chunk_overlap"],
        )
        run_background(lambda cancel, report: operation_store.reindex_library(
            library_id, embedding_config=embed_config, consent_to_upload=consent,
            progress_callback=report, cancel_event=cancel,
        ), lambda _: refresh_documents())

    def search_clicked():
        text = query.text().strip()
        if not text:
            retrieval_status.setText(locale["bad_query"])
            return
        if not store.list_libraries():
            retrieval_status.setText(locale["no_library"])
            return
        updates = config_updates()
        call_config = {
            "knowledge": {"enabled": True},
            "knowledge_db_path": db_path,
            "knowledge_embedding": updates["knowledge_embedding"],
            "knowledge_retrieval": updates["knowledge_retrieval"],
        }
        result_box.setRowCount(0)
        run_background(lambda cancel, _report: retrieve_knowledge(call_config, None, text), show_results)

    def show_results(hits):
        result_box.setRowCount(0)
        for hit in hits:
            row = result_box.rowCount()
            result_box.insertRow(row)
            values = (hit.get("title", ""), hit.get("section", ""), hit.get("page") or "",
                      f"{hit.get('score', 0):.4f}", hit.get("text", ""))
            for column, value in enumerate(values):
                result_box.setItem(row, column, QTableWidgetItem(str(value)))
        retrieval_status.setText(locale["no_results"] if not hits else f"{len(hits)}")

    def test_embedding_clicked():
        consent = allow_embedding_upload.isChecked()
        if not consent:
            embedding_status.setText(locale["consent_no"])
            return
        request_config = config_updates()["knowledge_embedding"]
        request_config["allow_upload"] = True
        test_embedding.setEnabled(False)
        embedding_status.setText(locale["working"])

        def task():
            return test_connection(request_config)

        def complete(future):
            test_embedding.setEnabled(True)
            try:
                elapsed = future.result()
            except Exception as exc:
                code = getattr(exc, "code", "embedding_error")
                embedding_status.setText(locale["unknown"].format(code=code))
            else:
                embedding_status.setText(f"{locale['done']}: {round(elapsed)} ms")

        mw.taskman.run_in_background(task, complete)

    def cancel_active():
        if active_job["cancel"] is not None:
            active_job["cancel"].set()

    new_library.clicked.connect(create_library)
    save_library.clicked.connect(save_current_library)
    delete_library.clicked.connect(delete_current_library)
    libraries.currentIndexChanged.connect(lambda _: selected_library())
    import_files.clicked.connect(import_files_clicked)
    import_folder.clicked.connect(import_folder_clicked)
    remove_document.clicked.connect(delete_selected_document)
    update_document.clicked.connect(reindex_selected)
    rebuild_library.clicked.connect(reindex_all)
    run_search.clicked.connect(search_clicked)
    test_embedding.clicked.connect(test_embedding_clicked)
    cancel_button.clicked.connect(cancel_active)
    refresh_libraries()
    return root
