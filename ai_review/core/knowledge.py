"""Local document ingestion, SQLite indexing, and isolated RAG retrieval."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from fnmatch import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
from pathlib import PureWindowsPath
import re
import sqlite3
import threading
import time
from typing import Callable, Iterable
from zipfile import BadZipFile, ZipFile
import xml.etree.ElementTree as ET


SUPPORTED_SUFFIXES = {".md", ".txt", ".docx", ".pdf"}
DEFAULT_CHUNK_SIZE = 512  # Approximate tokens; see _token_count().
DEFAULT_CHUNK_OVERLAP = 64
MAX_TEXT_BYTES = 100 * 1024 * 1024
MAX_DOCX_XML_BYTES = 64 * 1024 * 1024
_CJK = re.compile(r"[\u3400-\u9fff]")
_TOKEN = re.compile(r"[\u3400-\u9fff]|[A-Za-z0-9_]+(?:['’-][A-Za-z0-9_]+)*|[^\s]")
_PARAGRAPHS = re.compile(r"\n\s*\n+")
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_WORD_RE = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+", re.IGNORECASE)
_DOCX_NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
}


class KnowledgeError(Exception):
    """A safe, user-displayable knowledge operation failure."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(code)


class KnowledgeCancelled(KnowledgeError):
    def __init__(self) -> None:
        super().__init__("cancelled")


@dataclass(frozen=True, slots=True)
class TextUnit:
    text: str
    section: str = ""
    page: int | None = None


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    title: str
    units: tuple[TextUnit, ...]
    encoding: str = ""


@dataclass(frozen=True, slots=True)
class SearchResult:
    """One result for local UI use; ``source`` must not be sent to an AI."""

    library_id: str
    document_id: int
    chunk_index: int
    text: str
    title: str
    source: str
    imported_at: int
    score: float
    section: str = ""
    page: int | None = None
    relative_path: str = ""


def _cancelled(cancel_event) -> bool:
    if cancel_event is None:
        return False
    if callable(cancel_event):
        return bool(cancel_event())
    return bool(cancel_event.is_set())


def _progress(callback, phase: str, completed: int, total: int, **extra) -> None:
    if callback:
        callback({"phase": phase, "completed": completed, "total": total, **extra})


def _safe_relative_path(value: str, fallback: str) -> str:
    raw = str(value or fallback).replace("\\", "/")
    windows = PureWindowsPath(raw)
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if windows.is_absolute() or raw.startswith("/") or any(part == ".." for part in parts):
        return Path(fallback).name
    return "/".join(parts) or Path(fallback).name


def _read_text(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    if len(raw) > MAX_TEXT_BYTES:
        raise KnowledgeError("document_too_large")
    encodings = ("utf-8-sig", "utf-16", "gb18030", "big5", "cp1252")
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if "\x00" in text:
            continue
        return text, encoding
    raise KnowledgeError("unsupported_text_encoding")


def _markdown_units(text: str) -> tuple[TextUnit, ...]:
    units: list[TextUnit] = []
    section = ""
    paragraph: list[str] = []

    def flush() -> None:
        value = "\n".join(paragraph).strip()
        if value:
            units.append(TextUnit(value, section))
        paragraph.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = _MD_HEADING.match(line)
        if match:
            flush()
            heading = match.group(2).strip()
            section = f"{section} > {heading}" if section else heading
        elif line.strip():
            paragraph.append(line)
        else:
            flush()
    flush()
    return tuple(units)


def _plain_units(text: str, *, page: int | None = None, section: str = "") -> tuple[TextUnit, ...]:
    return tuple(
        TextUnit(part.strip(), section, page)
        for part in _PARAGRAPHS.split(text.replace("\r\n", "\n").replace("\r", "\n"))
        if part.strip()
    )


def _docx_text(path: Path) -> ParsedDocument:
    try:
        with ZipFile(path) as archive:
            infos = archive.infolist()
            total = sum(info.file_size for info in infos)
            if total > MAX_DOCX_XML_BYTES or any(info.file_size > MAX_DOCX_XML_BYTES for info in infos):
                raise KnowledgeError("docx_too_large")
            document_info = next((item for item in infos if item.filename == "word/document.xml"), None)
            if document_info is None or sum(item.filename == "word/document.xml" for item in infos) != 1:
                raise KnowledgeError("invalid_docx")
            if document_info.compress_size and document_info.file_size / document_info.compress_size > 1000:
                raise KnowledgeError("unsafe_docx_archive")
            xml = archive.read(document_info)
    except (BadZipFile, OSError, KeyError) as exc:
        if isinstance(exc, PermissionError):
            raise KnowledgeError("permission_denied") from None
        raise KnowledgeError("invalid_docx") from None

    try:
        if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
            raise KnowledgeError("unsafe_docx_xml")
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise KnowledgeError("invalid_docx") from None

    units: list[TextUnit] = []
    headings: list[tuple[int, str]] = []
    page = 1
    body = root.find(".//w:body", _DOCX_NS)
    if body is None:
        raise KnowledgeError("invalid_docx")
    for block in body:
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            style = block.find("./w:pPr/w:pStyle", _DOCX_NS)
            style_value = style.attrib.get(f"{{{_DOCX_NS['w']}}}val", "") if style is not None else ""
            text = "".join(node.text or "" for node in block.findall(".//w:t", _DOCX_NS)).strip()
            if not text:
                if block.findall(".//w:br[@w:type='page']", _DOCX_NS) or block.findall(".//w:lastRenderedPageBreak", _DOCX_NS):
                    page += 1
                continue
            match = re.match(r"(?i)^heading\s*(\d+)$", style_value)
            if match:
                level = int(match.group(1))
                headings = [(depth, name) for depth, name in headings if depth < level]
                headings.append((level, text))
            for part in _PARAGRAPHS.split(text):
                if part.strip():
                    units.append(TextUnit(part.strip(), " > ".join(name for _, name in headings), page))
            if block.findall(".//w:br[@w:type='page']", _DOCX_NS) or block.findall(".//w:lastRenderedPageBreak", _DOCX_NS):
                page += 1
        elif tag == "tbl":
            rows: list[str] = []
            for row in block.findall("./w:tr", _DOCX_NS):
                cells = [" ".join(t.text or "" for t in cell.findall(".//w:t", _DOCX_NS)).strip()
                         for cell in row.findall("./w:tc", _DOCX_NS)]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                units.append(TextUnit("\n".join(rows), " > ".join(name for _, name in headings), page))
    return ParsedDocument(path.stem, tuple(units), "docx-xml")


def _qt_pdf_units(path: Path) -> tuple[TextUnit, ...]:
    """Read a PDF with Anki's bundled QtPdf from the current background worker."""
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtPdf import QPdfDocument

    document = QPdfDocument(None)
    try:
        load_error = document.load(str(path))
        status_value = getattr(document.status(), "value", document.status())
        if status_value == QPdfDocument.Status.Loading.value:
            loop = QEventLoop()

            def ready(_status=None):
                value = getattr(document.status(), "value", document.status())
                if value != QPdfDocument.Status.Loading.value:
                    loop.quit()

            document.statusChanged.connect(ready)
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            timer.start(60_000)
            loop.exec()
            timer.stop()
            try:
                document.statusChanged.disconnect(ready)
            except (TypeError, RuntimeError):
                pass
            status_value = getattr(document.status(), "value", document.status())
            if status_value == QPdfDocument.Status.Loading.value:
                raise KnowledgeError("pdf_load_timeout")
        if status_value != QPdfDocument.Status.Ready.value:
            error_value = getattr(load_error, "value", load_error)
            if error_value in {5, 6}:
                raise KnowledgeError("encrypted_pdf")
            raise KnowledgeError("invalid_pdf")
        if document.pageCount() > 5000:
            raise KnowledgeError("pdf_too_many_pages")
        units = []
        total_chars = 0
        for page_index in range(document.pageCount()):
            selection = document.getAllText(page_index)
            text = str(selection.text()).replace("\u2029", "\n")
            total_chars += len(text)
            if total_chars > MAX_TEXT_BYTES:
                raise KnowledgeError("document_too_large")
            units.extend(_plain_units(text, page=page_index + 1, section=f"Page {page_index + 1}"))
        if not units:
            raise KnowledgeError("pdf_no_extractable_text")
        return tuple(units)
    finally:
        document.close()


def parse_document(path: str | Path) -> ParsedDocument:
    """Extract text and lightweight section/page metadata from a supported file."""
    file_path = Path(path)
    suffix = file_path.suffix.casefold()
    if suffix not in SUPPORTED_SUFFIXES:
        raise KnowledgeError("unsupported_file_type")
    try:
        if suffix in {".md", ".txt"}:
            text, encoding = _read_text(file_path)
            units = _markdown_units(text) if suffix == ".md" else _plain_units(text)
            return ParsedDocument(file_path.stem, units, encoding)
        if suffix == ".docx":
            return _docx_text(file_path)
        try:
            try:
                units = _qt_pdf_units(file_path)
                return ParsedDocument(file_path.stem, units, "qt-pdf")
            except ImportError:
                from pypdf import PdfReader
        except ImportError:
            raise KnowledgeError("pdf_parser_unavailable", "Anki QtPdf is unavailable; install the optional pypdf package to import text PDFs.") from None
        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            raise KnowledgeError("encrypted_pdf")
        if len(reader.pages) > 5000:
            raise KnowledgeError("pdf_too_many_pages")
        units = []
        total_chars = 0
        for page_number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            total_chars += len(text)
            if total_chars > MAX_TEXT_BYTES:
                raise KnowledgeError("document_too_large")
            units.extend(_plain_units(text, page=page_number, section=f"Page {page_number}"))
        if not units:
            raise KnowledgeError("pdf_no_extractable_text")
        return ParsedDocument(file_path.stem, tuple(units), "pdf-text")
    except PermissionError:
        raise KnowledgeError("permission_denied") from None
    except OSError:
        raise KnowledgeError("file_read_error") from None


def _token_count(text: str) -> int:
    # Approximation: each CJK character, punctuation mark, or Latin word is one token.
    return len(_TOKEN.findall(text))


def _split_long_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    tokens = list(_TOKEN.finditer(text))
    if len(tokens) <= chunk_size:
        return [text.strip()] if text.strip() else []
    output = []
    start = 0
    while start < len(tokens):
        end = min(start + chunk_size, len(tokens))
        left = tokens[start].start()
        right = tokens[end].start() if end < len(tokens) else len(text)
        value = text[left:right].strip()
        if value:
            output.append(value)
        if end == len(tokens):
            break
        start = max(start + 1, end - overlap)
    return output


def chunk_units(units: Iterable[TextUnit], *, chunk_size: int = DEFAULT_CHUNK_SIZE,
                overlap: int | None = None) -> list[TextUnit]:
    """Group nearby paragraphs without crossing section or page boundaries."""
    overlap = min(DEFAULT_CHUNK_OVERLAP, max(0, chunk_size // 8)) if overlap is None else overlap
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("invalid chunk size or overlap")
    groups: dict[tuple[str, int | None], list[str]] = {}
    for unit in units:
        text = unit.text.strip()
        if not text:
            continue
        key = (unit.section, unit.page)
        groups.setdefault(key, []).append(text)
    output: list[TextUnit] = []
    for (section, page), paragraphs in groups.items():
        joined = "\n\n".join(paragraphs)
        for part in _split_long_text(joined, chunk_size, overlap):
            output.append(TextUnit(part, section, page))
    return output


def _model_key(config: dict) -> str:
    from ..providers.embeddings import embedding_model_key
    return embedding_model_key(config)


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return -1.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_a = math.sqrt(sum(a * a for a in left))
    norm_b = math.sqrt(sum(b * b for b in right))
    if not norm_a or not norm_b:
        return -1.0
    return dot / (norm_a * norm_b)


class KnowledgeStore:
    """SQLite-backed multi-library store with migration from the first schema."""

    def __init__(self, db_path: str | Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE,
                 chunk_overlap: int | None = None) -> None:
        chunk_overlap = min(DEFAULT_CHUNK_OVERLAP, max(0, chunk_size // 8)) if chunk_overlap is None else chunk_overlap
        if chunk_size < 1 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("invalid chunk size or overlap")
        self.db_path = str(db_path)
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=20)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        """Commit or roll back a transaction, then always release the DB handle."""
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS libraries (
                    library_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    decks_json TEXT NOT NULL DEFAULT '[]',
                    note_types_json TEXT NOT NULL DEFAULT '[]',
                    tags_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS documents (
                    document_id INTEGER PRIMARY KEY,
                    library_id TEXT NOT NULL REFERENCES libraries(library_id) ON DELETE CASCADE,
                    source_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source TEXT NOT NULL,
                    imported_at INTEGER NOT NULL,
                    UNIQUE(library_id, source_key)
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    document_id INTEGER NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    PRIMARY KEY(document_id, chunk_index)
                );
            """)
            self._add_columns(connection, "libraries", {
                "enabled": "INTEGER NOT NULL DEFAULT 1",
                "decks_json": "TEXT NOT NULL DEFAULT '[]'",
                "note_types_json": "TEXT NOT NULL DEFAULT '[]'",
                "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            })
            self._add_columns(connection, "documents", {
                "content_hash": "TEXT NOT NULL DEFAULT ''",
                "relative_path": "TEXT NOT NULL DEFAULT ''",
                "extension": "TEXT NOT NULL DEFAULT ''",
                "status": "TEXT NOT NULL DEFAULT 'ready'",
                "last_error": "TEXT NOT NULL DEFAULT ''",
                "indexed_at": "INTEGER NOT NULL DEFAULT 0",
            })
            self._add_columns(connection, "chunks", {
                "section": "TEXT NOT NULL DEFAULT ''",
                "page": "INTEGER",
                "content_hash": "TEXT NOT NULL DEFAULT ''",
            })
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS embeddings (
                    document_id INTEGER NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    model_key TEXT NOT NULL,
                    dimensions INTEGER NOT NULL,
                    vector_json TEXT NOT NULL,
                    PRIMARY KEY(document_id, chunk_index, model_key),
                    FOREIGN KEY(document_id, chunk_index)
                      REFERENCES chunks(document_id, chunk_index) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS embedding_cache (
                    model_key TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    dimensions INTEGER NOT NULL,
                    vector_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(model_key, content_hash)
                );
                CREATE INDEX IF NOT EXISTS documents_library_idx ON documents(library_id, status);
                CREATE INDEX IF NOT EXISTS chunks_hash_idx ON chunks(content_hash);
                CREATE INDEX IF NOT EXISTS embeddings_model_idx ON embeddings(model_key, dimensions);
            """)

    @staticmethod
    def _add_columns(connection: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
        present = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
        for name, declaration in columns.items():
            if name not in present:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

    def create_library(self, library_id: str, name: str | None = None) -> None:
        library_id = self._required(library_id, "library_id")
        display_name = (name or library_id).strip()
        if not display_name:
            raise ValueError("name must not be empty")
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO libraries(library_id, name) VALUES (?, ?) "
                "ON CONFLICT(library_id) DO UPDATE SET name = excluded.name",
                (library_id, display_name),
            )

    def update_library(self, library_id: str, *, name: str | None = None,
                       enabled: bool | None = None, decks: Iterable[str] | None = None,
                       note_types: Iterable[str] | None = None,
                       tags: Iterable[str] | None = None) -> bool:
        updates: dict[str, object] = {}
        if name is not None:
            if not name.strip():
                raise ValueError("name must not be empty")
            updates["name"] = name.strip()
        if enabled is not None:
            updates["enabled"] = int(bool(enabled))
        for key, value in (("decks_json", decks), ("note_types_json", note_types), ("tags_json", tags)):
            if value is not None:
                updates[key] = json.dumps(list(dict.fromkeys(
                    item.strip() for item in value if isinstance(item, str) and item.strip()
                )), ensure_ascii=False)
        if not updates:
            return False
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._connection() as connection:
            cursor = connection.execute(
                f"UPDATE libraries SET {assignments} WHERE library_id = ?",
                (*updates.values(), library_id),
            )
            return cursor.rowcount > 0

    def list_libraries(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM libraries ORDER BY name COLLATE NOCASE").fetchall()
        output = []
        for row in rows:
            value = dict(row)
            for field in ("decks", "note_types", "tags"):
                try:
                    value[field] = json.loads(value.pop(field + "_json"))
                except (TypeError, ValueError):
                    value[field] = []
            value["enabled"] = bool(value["enabled"])
            output.append(value)
        return output

    def delete_library(self, library_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM libraries WHERE library_id = ?", (library_id,))
            return cursor.rowcount > 0

    def list_documents(self, library_id: str) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT document_id, library_id, title, source, relative_path, extension, "
                "content_hash, imported_at, indexed_at, status, last_error "
                "FROM documents WHERE library_id = ? ORDER BY title COLLATE NOCASE",
                (library_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def import_file(self, library_id: str, path: str | Path, *, embedding_config: dict | None = None,
                    relative_path: str | None = None,
                    consent_to_upload: bool = False, progress_callback: Callable | None = None,
                    cancel_event=None, force: bool = False) -> int:
        file_path = Path(path)
        if file_path.suffix.casefold() not in SUPPORTED_SUFFIXES:
            raise KnowledgeError("unsupported_file_type")
        try:
            if file_path.stat().st_size > MAX_TEXT_BYTES:
                raise KnowledgeError("document_too_large")
        except PermissionError:
            raise KnowledgeError("permission_denied") from None
        except OSError:
            raise KnowledgeError("file_read_error") from None
        try:
            raw_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        except PermissionError:
            raise KnowledgeError("permission_denied") from None
        except OSError:
            raise KnowledgeError("file_read_error") from None
        source = str(file_path.resolve())
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT document_id, content_hash FROM documents WHERE library_id = ? AND source_key = ?",
                (library_id, source),
            ).fetchone()
            changed_existing = bool(existing and (existing["content_hash"] != raw_hash or force))
            if changed_existing:
                connection.execute(
                    "UPDATE documents SET status = 'indexing', last_error = '' WHERE document_id = ?",
                    (existing["document_id"],),
                )
        try:
            parsed = parse_document(file_path)
        except KnowledgeError as exc:
            if changed_existing:
                self._set_document_error(int(existing["document_id"]), exc.code)
            raise
        except PermissionError:
            if changed_existing:
                self._set_document_error(int(existing["document_id"]), "permission_denied")
            raise KnowledgeError("permission_denied") from None
        except Exception:
            if changed_existing:
                self._set_document_error(int(existing["document_id"]), "document_parse_error")
            raise KnowledgeError("document_parse_error") from None
        root_hint = file_path.parent.name
        relative = _safe_relative_path(
            relative_path or (f"{root_hint}/{file_path.name}" if root_hint else file_path.name),
            file_path.name,
        )
        if file_path.suffix.casefold() == ".md":
            # Keep readable heading structure and attach each heading to following text.
            units = parsed.units
        else:
            units = parsed.units
        try:
            return self._index_document(
                library_id, source_key=source, title=parsed.title, source=source,
                relative_path=relative, extension=file_path.suffix.casefold(), content_hash=raw_hash,
                units=units, embedding_config=embedding_config, consent_to_upload=consent_to_upload,
                progress_callback=progress_callback, cancel_event=cancel_event, force=force,
            )
        except KnowledgeError as exc:
            if changed_existing:
                self._set_document_error(int(existing["document_id"]), exc.code)
            raise

    def _set_document_error(self, document_id: int, code: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE documents SET status = 'error', last_error = ? WHERE document_id = ?",
                (code, document_id),
            )

    def import_text(self, library_id: str, *, source_key: str, text: str,
                    title: str | None = None, source: str | None = None,
                    embedding_config: dict | None = None, consent_to_upload: bool = False,
                    progress_callback: Callable | None = None, cancel_event=None,
                    force: bool = False) -> int:
        if not isinstance(text, str):
            raise TypeError("text must be str")
        suffix = Path(source_key).suffix.casefold()
        parsed = _markdown_units(text) if suffix == ".md" else _plain_units(text)
        return self._index_document(
            library_id, source_key=self._required(source_key, "source_key"),
            title=(title or Path(source_key).stem or source_key), source=source or source_key,
            relative_path=Path(source_key).name, extension=suffix,
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(), units=parsed,
            embedding_config=embedding_config, consent_to_upload=consent_to_upload,
            progress_callback=progress_callback, cancel_event=cancel_event, force=force,
        )

    def import_paths(self, library_id: str, paths: Iterable[str | Path], *, recursive: bool = True,
                     include_patterns: Iterable[str] = ("*.md", "*.txt", "*.docx", "*.pdf"),
                     exclude_patterns: Iterable[str] = (), embedding_config: dict | None = None,
                     consent_to_upload: bool = False, progress_callback: Callable | None = None,
                     cancel_event=None) -> list[tuple[str, int | str]]:
        """Import explicit files or user-selected folders with include/exclude globs."""
        includes = tuple(include_patterns)
        excludes = tuple(exclude_patterns)
        candidates: list[tuple[Path, str]] = []
        for item in paths:
            path = Path(item)
            if path.is_dir():
                def walk_error(exc):
                    if isinstance(exc, PermissionError):
                        raise KnowledgeError("permission_denied") from None
                    raise KnowledgeError("folder_read_error") from None
                try:
                    for current, child_dirs, files in os.walk(path, onerror=walk_error, followlinks=False):
                        if _cancelled(cancel_event):
                            raise KnowledgeCancelled()
                        if not recursive:
                            child_dirs.clear()
                        for filename in files:
                            candidate = Path(current) / filename
                            if candidate.suffix.casefold() not in SUPPORTED_SUFFIXES:
                                continue
                            rel = candidate.relative_to(path).as_posix()
                            if includes and not any(fnmatch(rel, pattern) or fnmatch(candidate.name, pattern) for pattern in includes):
                                continue
                            if any(fnmatch(rel, pattern) or fnmatch(candidate.name, pattern) for pattern in excludes):
                                continue
                            candidates.append((candidate, rel))
                except PermissionError:
                    raise KnowledgeError("permission_denied") from None
            elif path.is_file():
                if path.suffix.casefold() in SUPPORTED_SUFFIXES and not any(fnmatch(path.name, pattern) for pattern in excludes):
                    if not includes or any(fnmatch(path.name, pattern) for pattern in includes):
                        candidates.append((path, path.name))
        unique = list({str(path.resolve()): (path, relative) for path, relative in reversed(candidates)}.values())
        results: list[tuple[str, int | str]] = []
        for index, (path, relative_path) in enumerate(unique, 1):
            if _cancelled(cancel_event):
                raise KnowledgeCancelled()
            _progress(progress_callback, "import", index - 1, len(unique), name=path.name)
            try:
                document_id = self.import_file(
                    library_id, path, embedding_config=embedding_config,
                    relative_path=relative_path,
                    consent_to_upload=consent_to_upload, cancel_event=cancel_event,
                    progress_callback=lambda state: _progress(
                        progress_callback, state.get("phase", "index"), index - 1,
                        len(unique), name=path.name, detail=state,
                    ),
                )
                results.append((str(path), document_id))
            except KnowledgeError as exc:
                if exc.code == "cancelled":
                    raise
                results.append((str(path), exc.code))
        _progress(progress_callback, "complete", len(unique), len(unique))
        return results

    def _index_document(self, library_id: str, *, source_key: str, title: str, source: str,
                        relative_path: str, extension: str, content_hash: str,
                        units: Iterable[TextUnit], embedding_config: dict | None,
                        consent_to_upload: bool, progress_callback, cancel_event, force: bool) -> int:
        chunks = chunk_units(units, chunk_size=self.chunk_size, overlap=self.chunk_overlap)
        if not chunks:
            raise KnowledgeError("document_empty")
        if _cancelled(cancel_event):
            raise KnowledgeCancelled()

        model_key = ""
        should_embed = bool(embedding_config and embedding_config.get("enabled"))
        provider_config = None
        if should_embed:
            if not consent_to_upload or embedding_config.get("allow_upload") is not True:
                raise KnowledgeError("embedding_upload_not_authorized")
            model_key = _model_key(embedding_config)
            provider_config = dict(embedding_config)
            provider_config["allow_upload"] = True

        with self._connection() as connection:
            if connection.execute("SELECT 1 FROM libraries WHERE library_id = ?", (library_id,)).fetchone() is None:
                raise KeyError(f"unknown library: {library_id}")
            row = connection.execute(
                "SELECT document_id, content_hash, status FROM documents WHERE library_id = ? AND source_key = ?",
                (library_id, source_key),
            ).fetchone()
            if row is None:
                cursor = connection.execute(
                    "INSERT INTO documents(library_id, source_key, title, source, relative_path, extension, "
                    "content_hash, imported_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'indexing')",
                    (library_id, source_key, title, source, relative_path, extension, content_hash, int(time.time())),
                )
                document_id = int(cursor.lastrowid)
            else:
                document_id = int(row["document_id"])
                has_vectors = bool(connection.execute(
                    "SELECT 1 FROM embeddings WHERE document_id = ? AND model_key = ? LIMIT 1",
                    (document_id, model_key),
                ).fetchone()) if model_key else True
                if not force and row["content_hash"] == content_hash and row["status"] == "ready" and has_vectors:
                    return document_id
                connection.execute(
                    "UPDATE documents SET status = 'indexing', last_error = '' WHERE document_id = ?",
                    (document_id,),
                )

        try:
            vectors: list[list[float]] = []
            if should_embed:
                from ..providers.embeddings import embed_texts
                batch_size = int(embedding_config.get("batch_size", 16))
                if batch_size < 1 or batch_size > 256:
                    raise KnowledgeError("invalid_embedding_config")
                hashes = [hashlib.sha256(chunk.text.encode("utf-8")).hexdigest() for chunk in chunks]
                with self._connection() as connection:
                    cached_rows = connection.execute(
                        "SELECT content_hash, dimensions, vector_json FROM embedding_cache "
                        "WHERE model_key = ? AND content_hash IN (" + ",".join("?" for _ in set(hashes)) + ")",
                        (model_key, *set(hashes)),
                    ).fetchall() if hashes else []
                cache = {row["content_hash"]: json.loads(row["vector_json"]) for row in cached_rows}
                pending_hashes = list(dict.fromkeys(item for item in hashes if item not in cache))
                pending_vectors: dict[str, list[float]] = {}
                for start in range(0, len(pending_hashes), batch_size):
                    if _cancelled(cancel_event):
                        raise KnowledgeCancelled()
                    batch_hashes = pending_hashes[start:start + batch_size]
                    texts_by_hash = {}
                    for chunk, digest in zip(chunks, hashes):
                        texts_by_hash.setdefault(digest, chunk.text)
                    batch_vectors = embed_texts(provider_config, [texts_by_hash[digest] for digest in batch_hashes])
                    pending_vectors.update(zip(batch_hashes, batch_vectors))
                    _progress(progress_callback, "embedding", min(start + len(batch_hashes), len(pending_hashes)), len(pending_hashes))
                cache.update(pending_vectors)
                vectors = [cache[digest] for digest in hashes]
                if len(vectors) != len(chunks) or any(not isinstance(vector, list) for vector in vectors):
                    raise KnowledgeError("invalid_embedding_response")
                with self._connection() as connection:
                    connection.executemany(
                        "INSERT INTO embedding_cache(model_key, content_hash, dimensions, vector_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(model_key, content_hash) DO UPDATE SET "
                        "dimensions=excluded.dimensions, vector_json=excluded.vector_json, updated_at=excluded.updated_at",
                        ((model_key, digest, len(vector), json.dumps(vector, separators=(",", ":")), int(time.time()))
                         for digest, vector in pending_vectors.items()),
                    )

            if _cancelled(cancel_event):
                raise KnowledgeCancelled()
            now = int(time.time())
            with self._connection() as connection:
                connection.execute(
                    "UPDATE documents SET title = ?, source = ?, relative_path = ?, extension = ?, content_hash = ?, "
                    "imported_at = ?, indexed_at = ?, status = 'ready', last_error = '' WHERE document_id = ?",
                    (title.strip() or Path(source_key).stem, source, relative_path, extension,
                     content_hash, now, now, document_id),
                )
                connection.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
                for index, chunk in enumerate(chunks):
                    chunk_hash = hashlib.sha256(chunk.text.encode("utf-8")).hexdigest()
                    connection.execute(
                        "INSERT INTO chunks(document_id, chunk_index, text, section, page, content_hash) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (document_id, index, chunk.text, chunk.section, chunk.page, chunk_hash),
                    )
                    if vectors:
                        vector = vectors[index]
                        dimensions = len(vector)
                        connection.execute(
                            "INSERT INTO embeddings(document_id, chunk_index, model_key, dimensions, vector_json) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (document_id, index, model_key, dimensions, json.dumps(vector, separators=(",", ":"))),
                        )
            _progress(progress_callback, "indexed", len(chunks), len(chunks), document_id=document_id)
            return document_id
        except Exception as exc:
            code = getattr(exc, "code", "index_error")
            if isinstance(exc, KnowledgeError):
                code = exc.code
            elif isinstance(exc, PermissionError):
                code = "permission_denied"
            with self._connection() as connection:
                connection.execute(
                    "UPDATE documents SET status = ?, last_error = ? WHERE document_id = ?",
                    ("cancelled" if code == "cancelled" else "error", code, document_id),
                )
            if isinstance(exc, (KnowledgeError, KeyboardInterrupt, SystemExit)):
                raise
            raise KnowledgeError(code) from None

    def reindex_document(self, library_id: str, document_id: int, *, embedding_config: dict | None = None,
                         consent_to_upload: bool = False, progress_callback=None, cancel_event=None) -> int:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT source FROM documents WHERE library_id = ? AND document_id = ?",
                (library_id, document_id),
            ).fetchone()
        if row is None:
            raise KeyError("unknown document")
        try:
            return self.import_file(
                library_id, row["source"], embedding_config=embedding_config,
                consent_to_upload=consent_to_upload, progress_callback=progress_callback,
                cancel_event=cancel_event, force=True,
            )
        except KnowledgeError as exc:
            self._set_document_error(document_id, exc.code)
            raise

    def reindex_library(self, library_id: str, *, embedding_config: dict | None = None,
                        consent_to_upload: bool = False, progress_callback=None, cancel_event=None) -> list[tuple[int, str]]:
        docs = self.list_documents(library_id)
        results = []
        for index, doc in enumerate(docs, 1):
            if _cancelled(cancel_event):
                raise KnowledgeCancelled()
            try:
                self.reindex_document(
                    library_id, doc["document_id"], embedding_config=embedding_config,
                    consent_to_upload=consent_to_upload, progress_callback=lambda state: _progress(
                        progress_callback, state.get("phase", "reindex"), index - 1, len(docs), detail=state,
                    ), cancel_event=cancel_event,
                )
                results.append((doc["document_id"], "ready"))
            except KnowledgeError as exc:
                results.append((doc["document_id"], exc.code))
        _progress(progress_callback, "complete", len(docs), len(docs))
        return results

    def delete_document(self, library_id: str, document_id: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM documents WHERE library_id = ? AND document_id = ?",
                (library_id, document_id),
            )
            return cursor.rowcount > 0

    def delete_source(self, library_id: str, source_key: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM documents WHERE library_id = ? AND source_key = ?",
                (library_id, source_key),
            )
            return cursor.rowcount > 0

    def search(self, library_id: str, query: str, *, limit: int = 10,
               query_vector: list[float] | None = None, embedding_model: str | None = None,
               candidate_limit: int | None = None, mode: str = "hybrid") -> list[SearchResult]:
        """Hybrid keyword/vector retrieval restricted to exactly one library."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if not isinstance(query, str):
            raise TypeError("query must be str")
        if mode not in {"keyword", "vector", "hybrid"}:
            raise KnowledgeError("invalid_retrieval_config")
        candidate_limit = candidate_limit or max(limit * 4, 20)
        terms = self._terms(query)
        with self._connection() as connection:
            library = connection.execute(
                "SELECT enabled FROM libraries WHERE library_id = ?", (library_id,)
            ).fetchone()
            if library is None or not library["enabled"]:
                return []
            rows = connection.execute(
                "SELECT d.document_id, d.title, d.source, d.relative_path, d.imported_at, c.chunk_index, "
                "c.text, c.section, c.page, e.vector_json, e.dimensions "
                "FROM documents d JOIN chunks c USING(document_id) "
                "LEFT JOIN embeddings e ON e.document_id=c.document_id AND e.chunk_index=c.chunk_index "
                "AND e.model_key=? WHERE d.library_id=? AND d.status='ready'",
                (embedding_model or "", library_id),
            ).fetchall()

        keyword_rank: list[tuple[sqlite3.Row, float]] = []
        vector_rank: list[tuple[sqlite3.Row, float]] = []
        for row in rows:
            content = row["text"].casefold()
            metadata = f"{row['title']} {row['section']} {row['relative_path']}".casefold()
            score = sum(content.count(term) * 2 + metadata.count(term) for term in terms)
            if query.casefold().strip() and query.casefold().strip() in content:
                score += 3
            if score and mode in {"keyword", "hybrid"}:
                keyword_rank.append((row, float(score)))
            if mode in {"vector", "hybrid"} and query_vector and row["vector_json"] and row["dimensions"] == len(query_vector):
                try:
                    vector = json.loads(row["vector_json"])
                    similarity = _cosine(query_vector, vector)
                except (ValueError, TypeError):
                    similarity = -1
                if similarity > 0:
                    vector_rank.append((row, similarity))

        keyword_rank.sort(key=lambda item: (-item[1], item[0]["document_id"], item[0]["chunk_index"]))
        vector_rank.sort(key=lambda item: (-item[1], item[0]["document_id"], item[0]["chunk_index"]))
        keyword_rank = keyword_rank[:candidate_limit]
        vector_rank = vector_rank[:candidate_limit]
        merged: dict[tuple[int, int], tuple[sqlite3.Row, float]] = {}
        rrf_k = 60
        for ranked in (keyword_rank, vector_rank):
            for rank, (row, _score) in enumerate(ranked, 1):
                key = (int(row["document_id"]), int(row["chunk_index"]))
                old = merged.get(key)
                merged[key] = (row, (old[1] if old else 0.0) + 1.0 / (rrf_k + rank))
        ranked_results = sorted(merged.values(), key=lambda item: (-item[1], item[0]["document_id"], item[0]["chunk_index"]))
        return [SearchResult(
            library_id=library_id,
            document_id=int(row["document_id"]),
            chunk_index=int(row["chunk_index"]),
            text=row["text"], title=row["title"], source=row["source"],
            relative_path=row["relative_path"], imported_at=int(row["imported_at"]),
            score=score, section=row["section"], page=row["page"],
        ) for row, score in ranked_results[:limit]]

    def search_libraries(self, library_ids: Iterable[str], query: str, *, limit: int = 5,
                         embedding_config: dict | None = None, query_vector: list[float] | None = None,
                         context=None, candidate_limit: int | None = None,
                         mode: str = "hybrid", minimum_score: float = 0.0) -> list[SearchResult]:
        selected = set(library_ids)
        candidates = []
        libraries = {item["library_id"]: item for item in self.list_libraries()}
        for library_id in selected:
            library = libraries.get(library_id)
            if not library or not library["enabled"] or not self._matches_scope(library, context):
                continue
            model_key = _model_key(embedding_config) if query_vector and embedding_config else None
            candidates.extend(self.search(
                library_id, query, limit=max(limit * 3, 15), query_vector=query_vector,
                embedding_model=model_key, candidate_limit=candidate_limit, mode=mode,
            ))
        candidates.sort(key=lambda hit: (-hit.score, hit.library_id, hit.document_id, hit.chunk_index))
        return [hit for hit in candidates if hit.score >= minimum_score][:limit]

    @staticmethod
    def _matches_scope(library: dict, context) -> bool:
        if not context:
            return not any(library.get(key) for key in ("decks", "note_types", "tags"))
        def values(*names):
            found = []
            for name in names:
                value = context.get(name) if isinstance(context, dict) else getattr(context, name, None)
                if isinstance(value, str) and value:
                    found.append(value)
                elif isinstance(value, Iterable):
                    found.extend(item for item in value if isinstance(item, str))
            return set(found)
        categories = (
            ("decks", values("deck", "deck_name", "decks")),
            ("note_types", values("note_type", "note_type_name", "note_types")),
            ("tags", values("tags", "tag")),
        )
        for key, current in categories:
            allowed = set(library.get(key, []))
            if allowed and not allowed.intersection(current):
                return False
        return True

    @staticmethod
    def _terms(query: str) -> list[str]:
        terms: list[str] = []
        for token in _WORD_RE.findall(query):
            token = token.casefold()
            if token and all("\u3400" <= char <= "\u9fff" for char in token) and len(token) > 1:
                terms.extend(token[index:index + 2] for index in range(len(token) - 1))
            else:
                terms.append(token)
        return list(dict.fromkeys(terms))

    @staticmethod
    def _required(value: str, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must not be empty")
        return value.strip()


def retrieve_knowledge(config: dict, context, query: str) -> list[dict]:
    """Return bounded, redacted citations; raise for invalid settings or local DB faults."""
    if not isinstance(config, dict):
        raise KnowledgeError("invalid_retrieval_config")
    knowledge = config.get("knowledge") if isinstance(config.get("knowledge"), dict) else {}
    if not knowledge.get("enabled", False):
        return []
    if not isinstance(query, str) or not query.strip():
        return []
    db_path = config.get("knowledge_db_path")
    if not isinstance(db_path, (str, os.PathLike)) or not str(db_path).strip():
        raise KnowledgeError("knowledge_db_path_missing")
    retrieval = config.get("knowledge_retrieval")
    if not isinstance(retrieval, dict):
        retrieval = {}
    try:
        top_k = retrieval.get("top_k", 5)
        candidate_limit = retrieval.get("candidate_limit", 30)
        max_context_tokens = retrieval.get("max_context_tokens", 2400)
        per_chunk_tokens = retrieval.get("per_chunk_tokens", 600)
        minimum_score = retrieval.get("minimum_score", 0.0)
        mode = retrieval.get("mode", "hybrid")
        include_sources = retrieval.get("include_sources", True)
        if (type(top_k) is not int or not 1 <= top_k <= 50
                or type(candidate_limit) is not int or not top_k <= candidate_limit <= 1000
                or type(max_context_tokens) is not int or not 1 <= max_context_tokens <= 20000
                or type(per_chunk_tokens) is not int or not 16 <= per_chunk_tokens <= 4096
                or type(minimum_score) not in (int, float) or not math.isfinite(minimum_score) or not 0 <= minimum_score <= 1
                or mode not in {"keyword", "vector", "hybrid"} or type(include_sources) is not bool):
            raise KnowledgeError("invalid_retrieval_config")
        store = KnowledgeStore(db_path)
        ids = retrieval.get("library_ids")
        libraries = store.list_libraries()
        if ids is None:
            enabled_libraries = [item for item in libraries if item["enabled"]]
            scoped = [
                item for item in enabled_libraries
                if any(item.get(key) for key in ("decks", "note_types", "tags"))
                and store._matches_scope(item, context)
            ]
            if len(scoped) == 1:
                ids = [scoped[0]["library_id"]]
            elif len(scoped) > 1:
                raise KnowledgeError("ambiguous_knowledge_scope")
            else:
                unscoped = [item for item in enabled_libraries
                            if not any(item.get(key) for key in ("decks", "note_types", "tags"))]
                if len(unscoped) == 1:
                    ids = [unscoped[0]["library_id"]]
                elif len(unscoped) > 1:
                    raise KnowledgeError("knowledge_library_selection_required")
                else:
                    ids = []
        if not isinstance(ids, list) or not all(isinstance(value, str) and value for value in ids):
            raise KnowledgeError("invalid_retrieval_config")
        known = {item["library_id"] for item in libraries}
        if set(ids) - known:
            raise KnowledgeError("unknown_knowledge_library")
        embedding_config = config.get("knowledge_embedding")
        if not isinstance(embedding_config, dict):
            embedding_config = {}
        query_vector = None
        fallback_error = ""
        remote_consent = embedding_config.get("allow_upload") is True
        if mode in {"vector", "hybrid"} and embedding_config.get("enabled") and remote_consent:
            try:
                from ..providers.embeddings import embed_texts
                query_config = dict(embedding_config, allow_upload=True)
                query_vector = embed_texts(query_config, [query])[0]
            except Exception as exc:
                code = getattr(exc, "code", "embedding_error")
                if code in {"invalid_embedding_config", "embedding_upload_not_authorized"}:
                    raise KnowledgeError(code) from None
                query_vector = None
                fallback_error = code if isinstance(code, str) else "embedding_error"
        elif mode == "vector":
            fallback_error = (
                "embedding_upload_not_authorized" if embedding_config.get("enabled")
                and embedding_config.get("allow_upload") is not True else "embedding_not_configured"
            )
        actual_mode = mode if query_vector is not None else "keyword"
        hits = store.search_libraries(
            ids, query, limit=top_k, embedding_config=embedding_config,
            query_vector=query_vector, context=context,
            candidate_limit=candidate_limit, mode=actual_mode, minimum_score=float(minimum_score),
        )
        results = []
        remaining = max_context_tokens
        for hit in hits:
            if remaining <= 0:
                break
            budget = min(per_chunk_tokens, remaining)
            tokens = list(_TOKEN.finditer(hit.text))
            bounded = hit.text[:tokens[budget - 1].end()] if len(tokens) > budget else hit.text
            result = {
                "text": bounded,
                "chunk_index": hit.chunk_index,
                "score": hit.score,
                "retrieval_mode": actual_mode,
            }
            if include_sources:
                result.update({
                    "title": hit.title,
                    "source": hit.relative_path or hit.title,
                    "section": hit.section,
                    "page": hit.page,
                })
            if fallback_error:
                result["fallback_error"] = fallback_error
            results.append(result)
            remaining -= min(len(tokens), budget)
        return results
    except KnowledgeError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise KnowledgeError("knowledge_database_error") from exc
    except (ValueError, TypeError, OverflowError):
        raise KnowledgeError("invalid_retrieval_config") from None
