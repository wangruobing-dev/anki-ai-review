"""Test-only companion, loaded exclusively inside a disposable Anki base."""
import json
import os
from pathlib import Path
import traceback

from aqt import gui_hooks, mw
from aqt.qt import QApplication, QComboBox, QDialog, QLabel, QListWidget, QPlainTextEdit, QPushButton, QTabWidget, QTimer, Qt
from PyQt6.QtTest import QTest

base = Path(os.environ["AI_REVIEW_SMOKE_BASE"]).resolve()
report = base / "smoke-result.json"
result = {"companion_loaded": True, "profile_opened": False, "synthetic_card": False, "auto_multifield": False, "mapping_controls": False, "mapping_switch": False, "mapping_saved": False, "mapping_effective": False, "menu": False, "settings_opened": False, "prompt_reset": False, "about_help": False, "connection_test": False, "settings_closed": False, "config_preserved": False, "review_question": False, "panel_input": False, "mock_result": False, "review_answer": False, "card_reset": False, "completed": False, "errors": []}
question_count = 0
SMOKE_MODEL = "AI Review smoke multi-field"
smoke_card_ids = []


def create_synthetic_cards(col):
    """Only call after verifying the disposable base; all values are synthetic."""
    models = col.models
    model = models.new(SMOKE_MODEL)
    for field in ("Category", "Question", "Answer", "Reference", "Example", "Extension"):
        models.add_field(model, models.new_field(field))
    template = models.new_template("Smoke review")
    template["qfmt"] = "<div>{{Category}}</div><div>{{Question}}</div>"
    template["afmt"] = ("{{FrontSide}}<div>{{#Answer}}{{Answer}}{{/Answer}}</div>"
                        "{{#Reference}}<div>{{Reference}}</div>{{/Reference}}"
                        "{{#Example}}<div>{{Example}}</div>{{/Example}}"
                        "{{#Extension}}<div>{{Extension}}</div>{{/Extension}}")
    models.add_template(model, template)
    models.add(model)
    deck = col.decks.id("AI Review smoke")
    ids = []
    for n in (1, 2):
        note = col.new_note(model)
        note["Category"] = "SMOKE-CATEGORY"
        note["Question"] = "SMOKE-QUESTION-" + str(n)
        note["Answer"] = "SMOKE-ANSWER"
        if n == 2:
            note["Reference"] = "SMOKE-CONTEXT"
        col.add_note(note, deck)
        ids.append(note.cards()[0].id)
    return deck, ids


def tab_by_name(tabs, name):
    for index in range(tabs.count()):
        if tabs.tabText(index) == name:
            return index, tabs.widget(index)
    raise RuntimeError("settings tab missing: " + name)


def save():
    tmp = report.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(report)

def fail(exc):
    result["errors"].append("".join(traceback.format_exception_only(type(exc), exc)).strip())
    save()

def close_settings():
    dialog = QApplication.activeModalWidget()
    if isinstance(dialog, QDialog):
        result["settings_opened"] = True
        dialog.reject()
        save()

def test_connection_then_close(attempt=0):
    dialog = QApplication.activeModalWidget()
    if not isinstance(dialog, QDialog):
        if attempt < 40:
            return QTimer.singleShot(100, lambda: test_connection_then_close(attempt + 1))
        return fail(RuntimeError("settings dialog did not open for connection test"))
    result["settings_opened"] = True
    if not result.get("settings_initialized"):
        result["settings_initialized"] = True
        tabs = dialog.findChild(QTabWidget)
        if tabs is None:
            return fail(RuntimeError("settings tabs missing"))
        from ai_review.ui.settings import load_locale
        labels = load_locale("en-US")
        tabs.setCurrentIndex(tab_by_name(tabs, labels["grading"])[0])
        prompt = dialog.findChild(QPlainTextEdit)
        reset_prompt = next((item for item in dialog.findChildren(QPushButton) if item.text() == "Restore default grading prompt"), None)
        if prompt is None or reset_prompt is None:
            return fail(RuntimeError("grading prompt restore control missing"))
        prompt.setPlainText("SMOKE-CUSTOM-PROMPT")
        reset_prompt.click()
        expected_prompt = (base / "addons21" / "ai_review" / "prompts" / "grading.txt").read_text(encoding="utf-8").strip()
        result["prompt_reset"] = prompt.toPlainText().strip() == expected_prompt
        tabs.setCurrentIndex(tab_by_name(tabs, labels["about"])[0])
        about = [item.text() for item in dialog.findChildren(QLabel)]
        result["about_help"] = any("github.com/wangruobing-dev/anki-ai-review" in value and "AGPL-3.0-or-later" in value for value in about) and any("getting started" in value.lower() for value in about)
        if not result["prompt_reset"] or not result["about_help"]:
            return fail(RuntimeError("prompt restore or About help check failed"))
        tabs.setCurrentIndex(tab_by_name(tabs, labels["connection"])[0])
        button = next((item for item in dialog.findChildren(QPushButton) if "Test connection" in item.text()), None)
        if button is None:
            return fail(RuntimeError("connection test button missing"))
        button.click()
    labels = [item.text() for item in dialog.findChildren(QLabel)]
    if any(text.startswith("Connected (") for text in labels):
        result["connection_test"] = True
        try:
            from ai_review.ui.settings import load_locale
            tabs = dialog.findChild(QTabWidget)
            index, page = tab_by_name(tabs, load_locale("en-US")["field_mappings"])
            tabs.setCurrentIndex(index)
            combos = page.findChildren(QComboBox)
            options = page.findChild(QListWidget)
            if len(combos) != 2 or options is None:
                raise RuntimeError("field mapping controls missing")
            model_combo, answer_combo = combos
            model_index = model_combo.findData(SMOKE_MODEL)
            if model_index < 0:
                raise RuntimeError("synthetic note type missing from field mapping")
            model_combo.setCurrentIndex(model_index)
            answer_index = answer_combo.findData("Answer")
            if answer_index < 0:
                raise RuntimeError("synthetic answer field missing")
            answer_combo.setCurrentIndex(answer_index)
            reference = next((options.item(i) for i in range(options.count()) if options.item(i).text() == "Reference"), None)
            if reference is None:
                raise RuntimeError("synthetic context field missing")
            reference.setCheckState(Qt.CheckState.Checked)
            result["mapping_controls"] = True
            other_index = next((i for i in range(model_combo.count()) if i != model_index), -1)
            if other_index < 0:
                raise RuntimeError("a second standard note type is required for mapping switch test")
            model_combo.setCurrentIndex(other_index)
            other_auto = answer_combo.currentData() == ""
            model_combo.setCurrentIndex(model_index)
            reference = next((options.item(i) for i in range(options.count()) if options.item(i).text() == "Reference"), None)
            result["mapping_switch"] = (other_auto and answer_combo.currentData() == "Answer" and
                                        reference is not None and reference.checkState() == Qt.CheckState.Checked)
            if not result["mapping_switch"]:
                raise RuntimeError("mapping changed while switching note types")
            dialog.accept()
        except Exception as exc:
            return fail(exc)
        result["settings_closed"] = QApplication.activeModalWidget() is None
        save()
    elif attempt < 40:
        QTimer.singleShot(100, lambda: test_connection_then_close(attempt + 1))
    else:
        fail(RuntimeError("connection test did not complete successfully"))

def start_review():
    try:
        from ai_review.adapters.card_context import extract_card_context
        deck, ids = create_synthetic_cards(mw.col)
        smoke_card_ids.extend(ids)
        automatic = extract_card_context(mw.col.get_card(ids[0]))
        result["auto_multifield"] = automatic.supported and automatic.targets == ("SMOKE-ANSWER",)
        if not result["auto_multifield"]:
            raise RuntimeError("automatic multi-field extraction failed: " + automatic.reason)
        settings = mw.addonManager.getConfig("ai_review")
        settings.update({"enabled": True, "expanded": True, "base_url": "http://127.0.0.1:" + os.environ["AI_REVIEW_MOCK_PORT"] + "/v1", "model": "smoke", "api_key": "", "language": "en-US"})
        mw.addonManager.writeConfig("ai_review", settings)
        import ai_review
        ai_review._controller.settings_saved(settings)
        actions = [a for a in mw.form.menuTools.actions() if "AI Review" in a.text()]
        result["menu"] = bool(actions)
        if not actions:
            raise RuntimeError("AI Review menu missing")
        QTimer.singleShot(100, test_connection_then_close)
        actions[0].trigger()
        if not result["settings_opened"] or not result["settings_closed"]:
            raise RuntimeError("connection test did not close settings dialog")
        saved = mw.addonManager.getConfig("ai_review")
        result["config_preserved"] = saved.get("model") == "smoke"
        mapping = saved.get("field_mappings", {}).get(SMOKE_MODEL)
        result["mapping_saved"] = mapping == {"answer": "Answer", "context": ["Reference"]}
        if not result["mapping_saved"]:
            raise RuntimeError("field mapping was not saved as selected")
        mapped = extract_card_context(mw.col.get_card(ids[1]), saved["field_mappings"])
        result["mapping_effective"] = (mapped.supported and mapped.targets == ("SMOKE-ANSWER",)
                                       and "SMOKE-CONTEXT" in mapped.context)
        if not result["mapping_effective"]:
            raise RuntimeError("saved field mapping did not affect extraction: " + mapped.reason)
        result["synthetic_card"] = True
        mw.col.decks.select(deck)
        save()
        QTimer.singleShot(500, lambda: mw.moveToState("review"))
    except Exception as exc:
        fail(exc)

def poll_panel(attempt=0):
    if attempt > 40:
        return fail(RuntimeError("panel or submitted mock result did not appear"))
    js = """(() => { const p=document.querySelector('#ai-review-panel'); if (!p) return 'missing';
      const t=p.querySelector('[data-ai-answer]'); const r=p.querySelector('[data-ai-result]');
      if (!t) return 'missing';
      if (r && !r.hidden && r.innerText.includes('SMOKE-MOCK-RESULT')) return 'result';
      if (!t.dataset.smokeSet) {t.dataset.smokeSet='1'; t.value='SMOKE-ANSWER'; t.focus(); return 'ready';}
      return JSON.stringify({status:p.querySelector('[data-ai-status]')?.textContent, answer:t.value, hidden:p.hidden, js_loaded:!!window.AIReview}); })()"""
    def checked(value):
        if value == "ready":
            web = mw.reviewer.web
            widget = QApplication.focusWidget() or web
            QTest.keyClick(widget, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
            result["panel_input"] = True
        if isinstance(value, str) and value.startswith("{"):
            result["panel_diagnostic"] = json.loads(value)
        if value == "result":
            result["mock_result"] = True
            save()
            mw.reviewer._showAnswer()
        else:
            save()
            QTimer.singleShot(250, lambda: poll_panel(attempt + 1))
    mw.reviewer.web.evalWithCallback(js, checked)

def on_question(card):
    global question_count
    question_count += 1
    result["review_question"] = True
    save()
    if question_count == 1:
        QTimer.singleShot(800, poll_panel)
    else:
        def checked(value):
            result["card_reset"] = value is True
            result["completed"] = True
            save()
        QTimer.singleShot(500, lambda: mw.reviewer.web.evalWithCallback("(() => {const t=document.querySelector('[data-ai-answer]'); return !!t && !t.value;})()", checked))

def on_answer(card):
    result["review_answer"] = True
    save()
    QTimer.singleShot(500, lambda: mw.reviewer._answerCard(3))

def on_open():
    try:
        if Path(mw.pm.base).resolve() != base: raise RuntimeError("refusing non-isolated profile")
        result["profile_opened"] = True
        save()
        QTimer.singleShot(1200, start_review)
    except Exception as exc:
        fail(exc)

gui_hooks.profile_did_open.append(on_open)
gui_hooks.reviewer_did_show_question.append(on_question)
gui_hooks.reviewer_did_show_answer.append(on_answer)
save()
