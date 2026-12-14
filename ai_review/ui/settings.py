"""Qt settings dialog plus testable configuration and locale helpers."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from ..core.session import future_outcome


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
LOCALE_ROOT = PACKAGE_ROOT / "locales"
PROMPT_PATH = PACKAGE_ROOT / "prompts" / "grading.txt"

DEFAULT_CONFIG = {
    "enabled": True,
    "language": "auto",
    "reply_language": "zh-CN",
    "expanded": True,
    "shortcut": "Ctrl+Enter",
    "provider": "OpenAI Compatible",
    "base_url": "",
    "api_key": "",
    "model": "",
    "temperature": 0.2,
    "max_tokens": 1024,
    "timeout": 60,
    "prompt": "",
    "strictness": "normal",
    "show_explanation": True,
    "show_missing": True,
    "debug": False,
    "field_mappings": {},
}

_ENUMS = {
    "language": {"auto", "zh-CN", "en-US"},
    "reply_language": {"zh-CN", "en-US"},
    "strictness": {"normal", "strict", "lenient"},
}
_BOOLEANS = {"enabled", "expanded", "show_explanation", "show_missing", "debug"}
_STRINGS = {"shortcut", "provider", "base_url", "api_key", "model", "prompt"}


def normalize_config(value):
    """Return the known settings with safe defaults and bounded numeric values."""
    source = value if isinstance(value, dict) else {}
    result = dict(DEFAULT_CONFIG)
    for key, allowed in _ENUMS.items():
        candidate = source.get(key)
        if isinstance(candidate, str) and candidate in allowed:
            result[key] = candidate
    for key in _BOOLEANS:
        if type(source.get(key)) is bool:
            result[key] = source[key]
    for key in _STRINGS:
        if isinstance(source.get(key), str):
            result[key] = source[key]
    mappings = source.get("field_mappings", {})
    result["field_mappings"] = deepcopy(mappings) if isinstance(mappings, dict) else {}
    ranges = {"temperature": (0.0, 2.0), "max_tokens": (1, 131072), "timeout": (1, 600)}
    for key, (low, high) in ranges.items():
        candidate = source.get(key)
        if type(candidate) in (int, float) and low <= candidate <= high:
            result[key] = candidate
    if type(result["max_tokens"]) is not int:
        result["max_tokens"] = DEFAULT_CONFIG["max_tokens"]
    if type(result["timeout"]) is not int:
        result["timeout"] = DEFAULT_CONFIG["timeout"]
    return result


def standard_notetypes(collection):
    """Read standard note types and field names through Anki's public model API."""
    output = []
    for notetype in collection.models.all():
        if not isinstance(notetype, dict) or notetype.get("type") != 0:
            continue
        fields = notetype.get("flds", [])
        names = [field.get("name") for field in fields if isinstance(field, dict)]
        output.append((notetype.get("name", ""), [name for name in names if isinstance(name, str)]))
    return output


def store_field_mapping(mappings, note_type, answer, context):
    """Replace one edited mapping or explicitly remove it for automatic mode."""
    if not note_type:
        return
    if isinstance(answer, str) and answer.strip():
        answer = answer.strip()
        fields = [
            field.strip() for field in context
            if isinstance(field, str) and field.strip() and field.strip() != answer
        ]
        mappings[note_type] = {"answer": answer, "context": list(dict.fromkeys(fields))}
    else:
        mappings.pop(note_type, None)


def save_mapping_draft(mappings, note_type, answer, context, dirty):
    """Commit a changed editor draft to its original note type, never the new selection."""
    if dirty:
        store_field_mapping(mappings, note_type, answer, context)


def resolve_language(language):
    if language in ("zh-CN", "en-US"):
        return language
    current = ""
    try:
        import anki.lang
        current = getattr(anki.lang, "current_lang", "") or ""
    except ImportError:
        pass
    if not current:
        try:
            from aqt import mw
            current = mw.pm.meta.get("defaultLang", "")
        except (ImportError, AttributeError):
            pass
    normalized = str(current).lower().replace("_", "-")
    return "zh-CN" if normalized.startswith("zh") else "en-US"


def load_locale(language="auto"):
    path = LOCALE_ROOT / (resolve_language(language) + ".json")
    with path.open("r", encoding="utf-8") as source:
        return json.load(source)


def prompt_text():
    try:
        return PROMPT_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def open_settings(mw, addon_module, on_saved=None, review_session=None):
    """Open a native, localized Qt settings dialog for Anki's add-on config."""
    from aqt.qt import (
        QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
        QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, Qt,
        QPushButton, QPlainTextEdit, QSpinBox, QTabWidget, QVBoxLayout,
        QListWidget, QListWidgetItem,
        QWidget,
    )
    from ..providers.base import ProviderError
    from ..providers.openai_compatible import test_connection

    config = normalize_config(mw.addonManager.getConfig(addon_module))
    text = load_locale(config["language"])
    dialog = QDialog(mw)
    dialog.setWindowTitle(text["settings"])
    dialog.resize(680, 560)
    tabs = QTabWidget(dialog)
    controls = {}

    def form_tab(label):
        widget = QWidget(tabs)
        form = QFormLayout(widget)
        tabs.addTab(widget, text[label])
        return form

    general = form_tab("general")
    enabled = QCheckBox(text["enabled"])
    enabled.setChecked(config["enabled"])
    general.addRow(enabled)
    language = QComboBox()
    for key in ("auto", "zh-CN", "en-US"):
        language.addItem(text["language_" + key], key)
    language.setCurrentIndex(max(0, language.findData(config["language"])))
    general.addRow(text["language"], language)
    reply_language = QComboBox()
    for key in ("zh-CN", "en-US"):
        reply_language.addItem(text["language_" + key], key)
    reply_language.setCurrentIndex(max(0, reply_language.findData(config["reply_language"])))
    general.addRow(text["reply_language"], reply_language)
    expanded = QCheckBox(text["expanded"])
    expanded.setChecked(config["expanded"])
    general.addRow(expanded)
    shortcut = QLineEdit(config["shortcut"])
    general.addRow(text["shortcut"], shortcut)

    connection = form_tab("connection")
    provider = QLineEdit(config["provider"])
    base_url = QLineEdit(config["base_url"])
    api_key = QLineEdit(config["api_key"])
    api_key.setEchoMode(QLineEdit.EchoMode.Password)
    reveal = QCheckBox(text["show_key"])
    reveal.toggled.connect(lambda visible: api_key.setEchoMode(
        QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
    ))
    key_row = QWidget()
    key_layout = QVBoxLayout(key_row)
    key_layout.setContentsMargins(0, 0, 0, 0)
    key_layout.addWidget(api_key)
    key_layout.addWidget(reveal)
    model = QLineEdit(config["model"])
    connection.addRow(text["provider"], provider)
    connection.addRow(text["base_url"], base_url)
    connection.addRow(text["api_key"], key_row)
    connection.addRow(text["model"], model)
    test_button = QPushButton(text["test_connection"])
    connection.addRow(test_button)
    connection_status = QLabel("")
    connection.addRow(connection_status)

    grading = form_tab("grading")
    prompt = QPlainTextEdit(config["prompt"] or prompt_text())
    grading.addRow(text["prompt"], prompt)
    restore_prompt = QPushButton(text["restore_prompt"])
    restore_prompt.clicked.connect(lambda: prompt.setPlainText(prompt_text()))
    grading.addRow(restore_prompt)
    strictness = QComboBox()
    for key in ("normal", "strict", "lenient"):
        strictness.addItem(text["strictness_" + key], key)
    strictness.setCurrentIndex(max(0, strictness.findData(config["strictness"])))
    grading.addRow(text["strictness"], strictness)
    show_explanation = QCheckBox(text["show_explanation"])
    show_explanation.setChecked(config["show_explanation"])
    show_missing = QCheckBox(text["show_missing"])
    show_missing.setChecked(config["show_missing"])
    grading.addRow(show_explanation)
    grading.addRow(show_missing)

    mappings_form = form_tab("field_mappings")
    note_types = QComboBox()
    available_notetypes = standard_notetypes(mw.col)
    for note_type, _ in available_notetypes:
        if note_type:
            note_types.addItem(note_type, note_type)
    mappings_form.addRow(text["mapping_notetype"], note_types)
    mapping_hint = QLabel(text["mapping_hint"])
    mapping_hint.setWordWrap(True)
    mappings_form.addRow(mapping_hint)
    mapping_warning = QLabel(text["mapping_invalid_saved"])
    mapping_warning.setWordWrap(True)
    mapping_warning.hide()
    mappings_form.addRow(mapping_warning)
    answer_field = QComboBox()
    mappings_form.addRow(text["mapping_answer"], answer_field)
    context_fields = QListWidget()
    mappings_form.addRow(text["mapping_context"], context_fields)
    clear_mapping = QPushButton(text["mapping_clear"])
    mappings_form.addRow(clear_mapping)
    edited_mappings = deepcopy(config["field_mappings"])
    editing_note_type = None
    mapping_dirty = False

    def populate_mapping():
        nonlocal editing_note_type, mapping_dirty
        note_type = note_types.currentData()
        editing_note_type = note_type
        mapping_dirty = False
        fields = next((fields for name, fields in available_notetypes if name == note_type), [])
        current = edited_mappings.get(note_type, {})
        if not isinstance(current, dict):
            current = {}
        saved_answer = current.get("answer", "")
        saved_context = current.get("context", [])
        mapping_warning.setVisible(bool(
            note_type in edited_mappings
            and (not isinstance(saved_answer, str) or saved_answer not in fields
                 or not isinstance(saved_context, list)
                 or any(not isinstance(field, str) or field not in fields for field in saved_context))
        ))
        context_fields.blockSignals(True)
        answer_field.blockSignals(True)
        answer_field.clear()
        answer_field.addItem(text["mapping_auto"], "")
        for name in fields:
            answer_field.addItem(name, name)
        answer_field.setCurrentIndex(max(0, answer_field.findData(current.get("answer", ""))))
        answer_field.blockSignals(False)
        context_fields.clear()
        selected = set(current.get("context", []))
        for name in fields:
            if name == current.get("answer"):
                continue
            item = QListWidgetItem(name, context_fields)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if name in selected else Qt.CheckState.Unchecked
            )
        context_fields.blockSignals(False)

    def save_current_mapping():
        nonlocal mapping_dirty
        if not mapping_dirty or not editing_note_type:
            return
        answer_name = answer_field.currentData()
        context_names = [
            context_fields.item(index).text()
            for index in range(context_fields.count())
            if context_fields.item(index).checkState() == Qt.CheckState.Checked
        ]
        save_mapping_draft(edited_mappings, editing_note_type, answer_name, context_names, mapping_dirty)
        mapping_dirty = False

    def change_notetype(_index):
        save_current_mapping()
        populate_mapping()

    def mark_mapping_dirty():
        nonlocal mapping_dirty
        mapping_dirty = True
        save_current_mapping()

    def answer_field_changed():
        mark_mapping_dirty()
        populate_mapping()

    note_types.currentIndexChanged.connect(change_notetype)
    answer_field.currentIndexChanged.connect(lambda _: answer_field_changed())
    context_fields.itemChanged.connect(lambda _: mark_mapping_dirty())

    def clear_current_mapping():
        note_type = editing_note_type
        if note_type:
            edited_mappings.pop(note_type, None)
        populate_mapping()

    clear_mapping.clicked.connect(clear_current_mapping)
    populate_mapping()

    advanced = form_tab("advanced")
    timeout = QSpinBox()
    timeout.setRange(1, 600)
    timeout.setValue(config["timeout"])
    temperature = QDoubleSpinBox()
    temperature.setRange(0, 2)
    temperature.setSingleStep(0.1)
    temperature.setValue(config["temperature"])
    max_tokens = QSpinBox()
    max_tokens.setRange(1, 131072)
    max_tokens.setValue(config["max_tokens"])
    debug = QCheckBox(text["debug"])
    debug.setChecked(config["debug"])
    advanced.addRow(text["timeout"], timeout)
    advanced.addRow(text["temperature"], temperature)
    advanced.addRow(text["max_tokens"], max_tokens)
    advanced.addRow(debug)
    logs_button = QPushButton(text["view_clear_logs"])
    advanced.addRow(logs_button)

    about = form_tab("about")
    about.addRow(QLabel("AI Review · v1.0.1"))
    about.addRow(QLabel(text["about_status"]))
    about.addRow(QLabel(text["about_description"]))
    help_text = QLabel(text["about_help"])
    help_text.setWordWrap(True)
    about.addRow(help_text)

    tabs.currentChanged.connect(lambda _: None)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout = QVBoxLayout(dialog)
    layout.addWidget(tabs)
    restore = QPushButton(text["restore_defaults"])
    layout.addWidget(restore)
    layout.addWidget(buttons)

    def draft_config():
        return normalize_config({
            **config,
            "enabled": enabled.isChecked(), "language": language.currentData(),
            "reply_language": reply_language.currentData(), "expanded": expanded.isChecked(),
            "shortcut": shortcut.text(), "provider": provider.text(),
            "base_url": base_url.text(), "api_key": api_key.text(), "model": model.text(),
            "prompt": prompt.toPlainText(), "strictness": strictness.currentData(),
            "show_explanation": show_explanation.isChecked(), "show_missing": show_missing.isChecked(),
            "field_mappings": deepcopy(edited_mappings),
            "timeout": timeout.value(), "temperature": temperature.value(),
            "max_tokens": max_tokens.value(), "debug": debug.isChecked(),
        })

    def test_connection_async():
        test_button.setEnabled(False)
        connection_status.setText(text["testing"])
        request_config = draft_config()

        def task():
            try:
                return test_connection(request_config), None
            except ProviderError as exc:
                return None, exc.code
            except Exception:
                return None, "provider_error"

        def finished(outcome):
            elapsed, error = outcome
            test_button.setEnabled(True)
            connection_status.setText(
                text["connection_ok"].format(milliseconds=round(elapsed))
                if error is None else text["error_" + error] if "error_" + error in text else text["error"]
            )

        mw.taskman.run_in_background(task, lambda future: finished(future_outcome(future)))

    test_button.clicked.connect(test_connection_async)

    def show_clear_logs():
        entries = review_session.logs() if review_session else ()
        body = "\n".join(entries) if entries else text["no_logs"]
        answer = QMessageBox.question(
            dialog, text["view_clear_logs"], body + "\n\n" + text["clear_logs_question"],
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes and review_session:
            review_session.clear_logs()

    logs_button.clicked.connect(show_clear_logs)

    def restore_defaults():
        defaults = dict(DEFAULT_CONFIG)
        enabled.setChecked(defaults["enabled"])
        language.setCurrentIndex(max(0, language.findData(defaults["language"])))
        reply_language.setCurrentIndex(max(0, reply_language.findData(defaults["reply_language"])))
        expanded.setChecked(defaults["expanded"])
        shortcut.setText(defaults["shortcut"])
        provider.setText(defaults["provider"])
        base_url.clear()
        api_key.clear()
        model.clear()
        prompt.setPlainText(prompt_text())
        strictness.setCurrentIndex(max(0, strictness.findData(defaults["strictness"])))
        show_explanation.setChecked(defaults["show_explanation"])
        show_missing.setChecked(defaults["show_missing"])
        timeout.setValue(defaults["timeout"])
        temperature.setValue(defaults["temperature"])
        max_tokens.setValue(defaults["max_tokens"])
        debug.setChecked(defaults["debug"])
        edited_mappings.clear()
        populate_mapping()

    restore.clicked.connect(restore_defaults)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        saved = draft_config()
        mw.addonManager.writeConfig(addon_module, saved)
        if on_saved:
            on_saved(saved)
        return saved
    return None
