"""Qt settings dialog plus testable configuration and locale helpers."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from ..core.session import future_outcome
from ..core.grading import display_prompt, stored_prompt
from ..core.learning import EXPLANATION_MODES, FEATURES as LEARNING_FEATURES, QUESTION_MODES, RULES, learning_options
from ..core.reasoning import LEVELS, FEATURES, reasoning_parameter


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
LOCALE_ROOT = PACKAGE_ROOT / "locales"
PROMPT_PATH = PACKAGE_ROOT / "prompts" / "grading.txt"

DEFAULT_CONFIG = {
    "enabled": True,
    "language": "auto",
    "reply_language": "zh-CN",
    "expanded": True,
    "enter_flip": False,
    "auto_rate": False,
    "rate_delay": 3,
    "rating_delays": {},
    "voice_enabled": False,
    "voice_submit": True,
    "voice_api_key": "",
    "voice_region": "Beijing",
    "voice_language": "zh",
    "voice_shortcut": "F2",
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
    "reasoning": {"enabled": False, "default": "default", "features": {}, "supported_levels": [], "mapping": {}},
    "knowledge": {"enabled": False},
    "knowledge_embedding": {},
    "knowledge_retrieval": {},
    "learning": {},
    "panel_mode": "floating",
    "panel_layout": {"x": 24, "y": 80, "width": 420, "height": 520, "opacity": 0.95},
}

_ENUMS = {
    "voice_region": {"Beijing", "Singapore"},
    "voice_language": {"zh", "en", "yue", "ja", "ko"},
    "voice_shortcut": {"F2", "F3", "F4", "F6", "F7", "F8"},
    "language": {"auto", "zh-CN", "en-US"},
    "reply_language": {"zh-CN", "en-US"},
    "strictness": {"normal", "strict", "lenient"},
    "panel_mode": {"floating", "bottom"},
}
_BOOLEANS = {"voice_enabled", "voice_submit", "enter_flip", "auto_rate", "enabled", "expanded", "show_explanation", "show_missing", "debug"}
_STRINGS = {"voice_api_key", "shortcut", "provider", "base_url", "api_key", "model", "prompt"}
_PANEL_LAYOUT_RANGES = {
    "x": (0, 10000), "y": (0, 10000),
    "width": (240, 2000), "height": (160, 2000),
    "opacity": (0.2, 1.0),
}


def normalize_panel_layout(value):
    """Bound the floating window geometry; unknown or unsafe values keep defaults."""
    source = value if isinstance(value, dict) else {}
    result = dict(DEFAULT_CONFIG["panel_layout"])
    for key, (low, high) in _PANEL_LAYOUT_RANGES.items():
        candidate = source.get(key)
        if type(candidate) in (int, float) and low <= candidate <= high:
            result[key] = candidate if key == "opacity" else int(candidate)
    return result


def normalize_config(value):
    """Return the known settings with safe defaults and bounded numeric values."""
    source = value if isinstance(value, dict) else {}
    result = deepcopy(DEFAULT_CONFIG)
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
    reasoning = source.get("reasoning")
    if isinstance(reasoning, dict):
        result["reasoning"] = deepcopy(reasoning)
    knowledge = source.get("knowledge")
    if isinstance(knowledge, dict):
        result["knowledge"] = deepcopy(knowledge)
    embedding = source.get("knowledge_embedding")
    if isinstance(embedding, dict):
        result["knowledge_embedding"] = deepcopy(embedding)
    retrieval = source.get("knowledge_retrieval")
    if isinstance(retrieval, dict):
        result["knowledge_retrieval"] = deepcopy(retrieval)
    result["learning"] = learning_options(source)
    result["panel_layout"] = normalize_panel_layout(source.get("panel_layout"))
    delay = source.get("rate_delay")
    if type(delay) is int and 1 <= delay <= 60:
        result["rate_delay"] = delay
    delays = source.get("rating_delays")
    if isinstance(delays, dict):
        result["rating_delays"] = {
            key: seconds for key, seconds in delays.items()
            if key in ("1", "2", "3", "4") and type(seconds) is int and 0 <= seconds <= 60
        }
    ranges = {"temperature": (0.0, 2.0), "max_tokens": (1, 131072), "timeout": (1, 600)}
    for key, (low, high) in ranges.items():
        candidate = source.get(key)
        if type(candidate) in (int, float) and low <= candidate <= high:
            result[key] = candidate
    if type(result["max_tokens"]) is not int:
        result["max_tokens"] = DEFAULT_CONFIG["max_tokens"]
    if type(result["timeout"]) is not int:
        result["timeout"] = DEFAULT_CONFIG["timeout"]
    top_p = source.get("top_p")
    if type(top_p) in (float, int) and 0 < top_p <= 1:
        result["top_p"] = top_p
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


def open_settings(mw, addon_module, on_saved=None, review_session=None, knowledge_db_path=None):
    """Open a native, localized Qt settings dialog for Anki's add-on config."""
    from aqt.qt import (
        QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
        QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, Qt,
        QPushButton, QPlainTextEdit, QSpinBox, QTabWidget, QVBoxLayout,
        QListWidget, QListWidgetItem, QScrollArea,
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
        scroll = QScrollArea(tabs)
        scroll.setWidgetResizable(True)
        widget = QWidget()
        form = QFormLayout(widget)
        scroll.setWidget(widget)
        tabs.addTab(scroll, text[label])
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
    enter_flip = QCheckBox(text["enter_flip"])
    auto_rate = QCheckBox(text["auto_rate"])
    delay_controls = {}
    enter_flip.setChecked(config["enter_flip"])
    auto_rate.setChecked(config["auto_rate"])
    general.addRow(enter_flip)
    general.addRow(auto_rate)
    for key in ("1", "2", "3", "4"):
        control = QSpinBox()
        control.setRange(0, 60)
        control.setSpecialValueText(text["rate_now"])
        control.setValue(config["rating_delays"].get(key, config["rate_delay"]))
        control.setEnabled(auto_rate.isChecked())
        auto_rate.toggled.connect(control.setEnabled)
        delay_controls[key] = control
        general.addRow(text["rating_" + key] + " · " + text["rate_delay"], control)
    panel_mode = QComboBox()
    for key in ("floating", "bottom"):
        panel_mode.addItem(text["panel_mode_" + key], key)
    panel_mode.setCurrentIndex(max(0, panel_mode.findData(config["panel_mode"])))
    general.addRow(text["panel_mode"], panel_mode)
    panel_layout = config["panel_layout"]
    panel_spins = {}
    for key, low, high in (("x", 0, 10000), ("y", 0, 10000), ("width", 240, 2000), ("height", 160, 2000)):
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(panel_layout[key])
        general.addRow(text["panel_" + key], spin)
        panel_spins[key] = spin
    panel_opacity = QDoubleSpinBox()
    panel_opacity.setRange(0.2, 1.0)
    panel_opacity.setSingleStep(0.05)
    panel_opacity.setValue(panel_layout["opacity"])
    general.addRow(text["panel_opacity"], panel_opacity)
    panel_hint = QLabel(text["panel_layout_hint"])
    panel_hint.setWordWrap(True)
    general.addRow(panel_hint)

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

    speech = form_tab("voice_title")
    notice = QLabel(text["voice_notice"])
    notice.setWordWrap(True)
    speech.addRow(notice)
    voice_enabled = QCheckBox(text["voice_enabled"])
    voice_submit = QCheckBox(text["voice_submit"])
    voice_secret = QLineEdit(config["voice_api_key"])
    voice_secret.setEchoMode(QLineEdit.EchoMode.Password)
    voice_enabled.setChecked(config["voice_enabled"])
    voice_submit.setChecked(config["voice_submit"])
    speech.addRow(voice_enabled)
    speech.addRow(text["voice_api_key"], voice_secret)
    voice_choices = {}
    for key in ("voice_region", "voice_language", "voice_shortcut"):
        combo = QComboBox()
        for option in sorted(_ENUMS[key]):
            combo.addItem(text.get("voice_" + option, option), option)
        combo.setCurrentIndex(combo.findData(config[key]))
        voice_choices[key] = combo
        speech.addRow(text[key], combo)
    speech.addRow(voice_submit)

    grading = form_tab("grading")
    prompt = QPlainTextEdit(display_prompt(config["prompt"]))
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

    learning_form = form_tab("learning_title")
    preferences = config["learning"]

    def choice(form, label, values, selected, prefix=""):
        combo = QComboBox()
        for value in values:
            combo.addItem(text.get(prefix + value, value), value)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        form.addRow(text[label], combo)
        return combo

    question_mode = choice(learning_form, "question_mode", QUESTION_MODES, preferences["question_mode"], "mode_")
    explanation_mode = choice(learning_form, "explanation_mode", EXPLANATION_MODES, preferences["explanation_mode"], "mode_")
    follow_maximum = QSpinBox()
    follow_maximum.setRange(1, 10)
    follow_maximum.setValue(preferences["max_follow_ups"])
    learning_form.addRow(text["follow_max"], follow_maximum)
    follow_checks = {}
    for key in ("follow_up_enabled", "follow_up_auto", "allow_hints", "allow_extended"):
        control = QCheckBox(text[key])
        control.setChecked(preferences[key])
        learning_form.addRow(control)
        follow_checks[key] = control
    prompt_editors = {}
    for feature in LEARNING_FEATURES:
        editor = QPlainTextEdit(preferences["prompts"].get(feature, ""))
        editor.setPlaceholderText(RULES[feature])
        editor.setMaximumHeight(74)
        learning_form.addRow(text["reasoning_" + feature], editor)
        reset = QPushButton(text["restore_prompt"])
        reset.clicked.connect(editor.clear)
        learning_form.addRow(reset)
        prompt_editors[feature] = editor

    rag_form = form_tab("rag_settings")
    knowledge = config["knowledge"]
    rag_enabled = QCheckBox(text["rag_enable"])
    rag_enabled.setChecked(knowledge.get("enabled") is True)
    rag_form.addRow(rag_enabled)
    rag_consent = QCheckBox(text["rag_consent"])
    rag_consent.setChecked(knowledge.get("remote_context_consent") is True)
    rag_form.addRow(rag_consent)
    rag_prompt = QLabel(text["rag_privacy"])
    rag_prompt.setWordWrap(True)
    rag_form.addRow(rag_prompt)
    rag_checks = {}
    flags = knowledge.get("features", {})
    flags = flags if isinstance(flags, dict) else {}
    for feature in ("grading", *LEARNING_FEATURES):
        box = QCheckBox(text["reasoning_" + feature])
        box.setChecked(flags.get(feature, feature != "grading") is True)
        rag_checks[feature] = box
        rag_form.addRow(box)
    knowledge_widget = None
    if knowledge_db_path is not None:
        from .knowledge import build_knowledge_tab
        from ..core.index_backup import backup_index

        backup_button = QPushButton(text["knowledge_backup"])
        backup_status = QLabel()
        backup_status.setWordWrap(True)
        rag_form.addRow(backup_button)
        rag_form.addRow(backup_status)

        def save_index_backup():
            target, _ = QFileDialog.getSaveFileName(dialog, text["knowledge_backup"], "ai-review-knowledge.sqlite3", "SQLite (*.sqlite3)")
            if not target:
                return
            backup_button.setEnabled(False)
            backup_status.setText(text["testing"])

            def work():
                backup_index(knowledge_db_path, target)
                return True, None

            def finished(future):
                if not dialog.isVisible():
                    return
                backup_button.setEnabled(True)
                success, _error = future_outcome(future)
                backup_status.setText(text["knowledge_backup_ok" if success else "knowledge_backup_failed"])

            mw.taskman.run_in_background(work, finished)

        backup_button.clicked.connect(save_index_backup)
        knowledge_widget = build_knowledge_tab(mw, language=resolve_language(config["language"]), config=config,
                                               db_path=knowledge_db_path)
        tabs.addTab(knowledge_widget, text["knowledge_title"])

    reasoning_form = form_tab("reasoning_title")
    reasoning = config["reasoning"]
    reasoning_enabled = QCheckBox(text["reasoning_enabled"])
    reasoning_enabled.setChecked(reasoning.get("enabled") is True)
    reasoning_form.addRow(reasoning_enabled)
    ordered_levels = ("default", "none", "minimal", "low", "medium", "high", "xhigh", "max")
    def level_selector(value, inherit=False):
        selector = QComboBox()
        if inherit:
            selector.addItem(text["reasoning_inherit"], "inherit")
        for level in ordered_levels:
            selector.addItem(text["reasoning_default_level"] if level == "default" else level, level)
        selector.setCurrentIndex(max(0, selector.findData(value)))
        return selector
    default_effort = level_selector(reasoning.get("default", "default"))
    reasoning_form.addRow(text["reasoning_default"], default_effort)
    feature_values = reasoning.get("features", {})
    if not isinstance(feature_values, dict):
        feature_values = {}
    effort_controls = {}
    for feature in ("grading", "questioning", "follow_up", "explanation"):
        control = level_selector(feature_values.get(feature, "inherit"), True)
        effort_controls[feature] = control
        reasoning_form.addRow(text["reasoning_" + feature], control)
    supported_levels = QListWidget()
    configured_levels = reasoning.get("supported_levels", [])
    if not isinstance(configured_levels, list):
        configured_levels = []
    for level in ordered_levels[1:]:
        item = QListWidgetItem(level, supported_levels)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if level in configured_levels else Qt.CheckState.Unchecked)
    reasoning_form.addRow(text["reasoning_supported"], supported_levels)
    mapping_value = reasoning.get("mapping", {})
    reasoning_mapping = QLineEdit(json.dumps(mapping_value, ensure_ascii=False) if isinstance(mapping_value, dict) else "{}")
    reasoning_form.addRow(text["reasoning_mapping"], reasoning_mapping)
    test_feature = choice(reasoning_form, "reasoning_test_feature", ("grading", *LEARNING_FEATURES), "grading", "reasoning_")
    fallback = QCheckBox(text["reasoning_allow_fallback"])
    fallback.setChecked(reasoning.get("allow_fallback") is True)
    reasoning_form.addRow(fallback)
    sampling = choice(reasoning_form, "reasoning_sampling", ("auto", "omit_temperature", "omit_top_p", "omit_both"),
                      reasoning.get("sampling", "auto"), "mode_")
    token_parameter = choice(reasoning_form, "reasoning_token_parameter", ("auto", "max_tokens", "max_completion_tokens"),
                             reasoning.get("token_parameter", "auto"), "mode_")
    test_reasoning = QPushButton(text["reasoning_test_feature"])
    reasoning_form.addRow(test_reasoning)
    reasoning_status = QLabel()
    reasoning_status.setWordWrap(True)
    reasoning_form.addRow(reasoning_status)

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
    top_p = QDoubleSpinBox()
    top_p.setRange(0, 1)
    top_p.setSingleStep(0.05)
    top_p.setSpecialValueText(text["mode_auto"])
    top_p.setValue(config.get("top_p", 0))
    max_tokens = QSpinBox()
    max_tokens.setRange(1, 131072)
    max_tokens.setValue(config["max_tokens"])
    debug = QCheckBox(text["debug"])
    debug.setChecked(config["debug"])
    advanced.addRow(text["timeout"], timeout)
    advanced.addRow(text["temperature"], temperature)
    advanced.addRow("top_p", top_p)
    advanced.addRow(text["max_tokens"], max_tokens)
    advanced.addRow(debug)
    logs_button = QPushButton(text["view_clear_logs"])
    advanced.addRow(logs_button)

    about = form_tab("about")
    about.addRow(QLabel("AI Review · v" + json.loads((PACKAGE_ROOT / "manifest.json").read_text(encoding="utf-8"))["human_version"]))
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
        mapping = json.loads(reasoning_mapping.text() or "{}")
        if not isinstance(mapping, dict) or any(k not in LEVELS - {"default"} or not isinstance(v, str) or not v.strip() for k, v in mapping.items()):
            raise ValueError("invalid reasoning mapping")
        reasoning_config = {
            "enabled": reasoning_enabled.isChecked(), "default": default_effort.currentData(),
            "features": {feature: control.currentData() for feature, control in effort_controls.items()},
            "supported_levels": [supported_levels.item(i).text() for i in range(supported_levels.count())
                                 if supported_levels.item(i).checkState() == Qt.CheckState.Checked],
            "mapping": mapping,
            "allow_fallback": fallback.isChecked(),
            "sampling": sampling.currentData(),
            "token_parameter": token_parameter.currentData(),
        }
        if reasoning_config["enabled"]:
            for feature in FEATURES:
                reasoning_parameter({"reasoning": reasoning_config}, feature)
        return normalize_config({
            **config,
            **(knowledge_widget.config_updates() if knowledge_widget is not None else {}),
            "enabled": enabled.isChecked(), "language": language.currentData(),
            "reply_language": reply_language.currentData(), "expanded": expanded.isChecked(),
            "enter_flip": enter_flip.isChecked(), "auto_rate": auto_rate.isChecked(),
            "rating_delays": {key: box.value() for key, box in delay_controls.items()},
            "voice_enabled": voice_enabled.isChecked(), "voice_submit": voice_submit.isChecked(),
            "voice_api_key": voice_secret.text().strip(),
            **{key: combo.currentData() for key, combo in voice_choices.items()},
            "shortcut": shortcut.text(), "provider": provider.text(),
            "panel_mode": panel_mode.currentData(),
            "panel_layout": {**{key: spin.value() for key, spin in panel_spins.items()},
                             "opacity": panel_opacity.value()},
            "base_url": base_url.text(), "api_key": api_key.text(), "model": model.text(),
            "prompt": stored_prompt(prompt.toPlainText()), "strictness": strictness.currentData(),
            "show_explanation": show_explanation.isChecked(), "show_missing": show_missing.isChecked(),
            "field_mappings": deepcopy(edited_mappings),
            "timeout": timeout.value(), "temperature": temperature.value(), "top_p": top_p.value() or None,
            "max_tokens": max_tokens.value(), "debug": debug.isChecked(),
            "reasoning": reasoning_config,
            "knowledge": {**knowledge, "enabled": rag_enabled.isChecked(),
                          "remote_context_consent": rag_consent.isChecked(),
                          "features": {key: box.isChecked() for key, box in rag_checks.items()}},
            "learning": {"question_mode": question_mode.currentData(), "explanation_mode": explanation_mode.currentData(),
                         "max_follow_ups": follow_maximum.value(), **{k: v.isChecked() for k, v in follow_checks.items()},
                         "prompts": {k: v.toPlainText() for k, v in prompt_editors.items()}},
        })

    def test_connection_async(feature="grading"):
        current_status = connection_status if feature is None else reasoning_status
        selected = feature or "grading"
        try:
            request_config = draft_config()
        except (ValueError, ProviderError):
            current_status.setText(text["reasoning_invalid"])
            return
        test_button.setEnabled(False)
        test_reasoning.setEnabled(False)
        current_status.setText(text["testing"])

        def task():
            try:
                return test_connection(request_config, selected, report_fallback=True), None
            except ProviderError as exc:
                return None, exc.code
            except Exception:
                return None, "provider_error"

        def finished(outcome):
            elapsed, error = outcome
            test_button.setEnabled(True)
            test_reasoning.setEnabled(True)
            current_status.setText(
                text["connection_ok"].format(milliseconds=round(elapsed))
                if error is None else text["error_" + error] if "error_" + error in text else text["error"]
            )
            if not error and getattr(elapsed, "reasoning_fallback", False):
                current_status.setText(current_status.text() + "\n" + text["reasoning_fallback_notice"])

        mw.taskman.run_in_background(task, lambda future: finished(future_outcome(future)))

    test_button.clicked.connect(lambda: test_connection_async(None))
    test_reasoning.clicked.connect(lambda: test_connection_async(test_feature.currentData()))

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
        enter_flip.setChecked(defaults["enter_flip"])
        auto_rate.setChecked(defaults["auto_rate"])
        for box in delay_controls.values():
            box.setValue(defaults["rate_delay"])
        voice_enabled.setChecked(False)
        voice_submit.setChecked(True)
        voice_secret.clear()
        for key, combo in voice_choices.items():
            combo.setCurrentIndex(combo.findData(defaults[key]))
        shortcut.setText(defaults["shortcut"])
        panel_mode.setCurrentIndex(max(0, panel_mode.findData(defaults["panel_mode"])))
        for key, spin in panel_spins.items():
            spin.setValue(defaults["panel_layout"][key])
        panel_opacity.setValue(defaults["panel_layout"]["opacity"])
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
        top_p.setValue(0)
        max_tokens.setValue(defaults["max_tokens"])
        debug.setChecked(defaults["debug"])
        reasoning_enabled.setChecked(False)
        default_effort.setCurrentIndex(default_effort.findData("default"))
        for control in effort_controls.values():
            control.setCurrentIndex(control.findData("inherit"))
        for i in range(supported_levels.count()):
            supported_levels.item(i).setCheckState(Qt.CheckState.Unchecked)
        reasoning_mapping.setText("{}")
        fallback.setChecked(False)
        sampling.setCurrentIndex(sampling.findData("auto"))
        token_parameter.setCurrentIndex(token_parameter.findData("auto"))
        question_mode.setCurrentIndex(question_mode.findData("auto"))
        explanation_mode.setCurrentIndex(explanation_mode.findData("brief"))
        follow_maximum.setValue(2)
        for key, control in follow_checks.items():
            control.setChecked(key == "follow_up_enabled")
        for editor in prompt_editors.values():
            editor.clear()
        rag_enabled.setChecked(False)
        rag_consent.setChecked(False)
        for feature, box in rag_checks.items():
            box.setChecked(feature != "grading")
        edited_mappings.clear()
        populate_mapping()

    restore.clicked.connect(restore_defaults)
    while dialog.exec() == QDialog.DialogCode.Accepted:
        try:
            saved = draft_config()
        except (ValueError, ProviderError):
            QMessageBox.warning(dialog, text["reasoning_title"], text["reasoning_invalid"])
            continue
        mw.addonManager.writeConfig(addon_module, saved)
        if on_saved:
            on_saved(saved)
        return saved
    return None
