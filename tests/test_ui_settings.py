import json
import shutil
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

from ai_review.ui.settings import (
    DEFAULT_CONFIG, load_locale, normalize_config, resolve_language,
    standard_notetypes, store_field_mapping, save_mapping_draft,
)


def test_normalize_config_supplies_all_review_settings_without_discarding_user_values():
    config = normalize_config({"api_key": "local-only", "model": "custom-model"})

    assert config["api_key"] == "local-only"
    assert config["model"] == "custom-model"
    assert config["enabled"] is DEFAULT_CONFIG["enabled"]
    assert config["language"] in ("auto", "zh-CN", "en-US")
    assert config["reply_language"] in ("zh-CN", "en-US")
    assert config["strictness"] in ("normal", "strict", "lenient")


def test_invalid_or_unknown_options_fall_back_to_safe_defaults():
    config = normalize_config({"language": "xx", "strictness": "loose", "timeout": "forever"})

    assert config["language"] == DEFAULT_CONFIG["language"]
    assert config["strictness"] == DEFAULT_CONFIG["strictness"]
    assert config["timeout"] == DEFAULT_CONFIG["timeout"]


def test_reasoning_config_survives_normalization_without_sharing_mutable_state():
    original = {"enabled": True, "default": "low", "features": {"grading": "high"},
                "supported_levels": ["low", "high"], "mapping": {"high": "provider-high"}}
    normalized = normalize_config({"reasoning": original})
    assert normalized["reasoning"] == original
    normalized["reasoning"]["supported_levels"].append("max")
    assert original["supported_levels"] == ["low", "high"]
    assert normalize_config({})["reasoning"]["enabled"] is False


def test_locale_files_cover_same_ui_keys_in_english_and_chinese():
    zh = load_locale("zh-CN")
    en = load_locale("en-US")

    assert zh.keys() == en.keys()
    assert {"title", "submit", "clear", "retry", "settings", "error"} <= zh.keys()
    assert {"reasoning_title", "reasoning_enabled", "reasoning_supported", "reasoning_mapping",
            "reasoning_grading", "reasoning_questioning", "reasoning_follow_up", "reasoning_explanation",
            "reasoning_inherit", "reasoning_default", "reasoning_default_level", "reasoning_invalid"} <= zh.keys()


def test_locale_text_is_loaded_from_valid_utf8_json():
    zh = load_locale("zh-CN")

    assert "评估" in json.dumps(zh, ensure_ascii=False)


def test_reviewer_script_initializes_when_its_script_tag_runs_before_body():
    node = shutil.which("node")
    if node is None:
        raise AssertionError("Node.js is required for the reviewer script smoke test")
    script = Path(__file__).resolve().parents[1] / "ai_review" / "web" / "reviewer.js"
    js = r"""
const fs = require('fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const nodes = new Map();
function node() {
  return { hidden:false, checked:false, value:'', dataset:{}, childElementCount:0,
    replaceChildren(){}, append(){}, setAttribute(){}, addEventListener(){}, focus(){} };
}
const panel = node();
panel.contains = () => false;
panel.querySelector = () => node();
let ready;
let loaded = false;
global.window = {};
global.document = {
  readyState: 'loading',
  getElementById: () => loaded ? panel : null,
  addEventListener(name, callback) { if (name === 'DOMContentLoaded') ready = callback; },
  createElement: node
};
global.pycmd = () => {};
eval(source);
if (window.AIReview) throw new Error('initialized before panel exists');
loaded = true;
ready();
if (!window.AIReview || typeof window.AIReview.receive !== 'function') {
  throw new Error('reviewer bridge was not initialized after DOMContentLoaded');
}
window.AIReview.receive({status:'ready', card_id:1, session_id:'session', enabled:true});
"""
    result = subprocess.run([node, "-e", js, str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_auto_language_follows_anki_profile_language_not_windows_locale(monkeypatch):
    import anki.lang
    monkeypatch.setattr(anki.lang, "current_lang", "zh_CN")

    assert resolve_language("auto") == "zh-CN"


def test_localized_settings_include_prompt_restore_and_about_help():
    for language in ("zh-CN", "en-US"):
        text = load_locale(language)
        assert text["restore_prompt"]
        assert text["about_status"]
        assert text["about_help"]


def test_field_mapping_default_preservation_and_clear_action():
    assert normalize_config({})["field_mappings"] == {}
    stale = {"Basic": {"answer": "Removed Field", "context": ["Old Context"]}}
    assert normalize_config({"field_mappings": stale})["field_mappings"] == stale
    store_field_mapping(stale, "Basic", "Back", ["Note", "Back", "Note", ""])
    assert stale == {"Basic": {"answer": "Back", "context": ["Note"]}}
    store_field_mapping(stale, "Basic", "", [])
    assert stale == {}


def test_switching_note_type_saves_dirty_draft_against_previous_type_only():
    mappings = {
        "Old Type": {"answer": "Old Answer", "context": []},
        "New Type": {"answer": "New Answer", "context": ["New Context"]},
    }
    # Qt emits currentIndexChanged after the selector changes, while the editor
    # still contains the previous type's fields until it is repopulated.
    save_mapping_draft(mappings, "Old Type", "Updated Answer", ["Extra"], True)

    assert mappings == {
        "Old Type": {"answer": "Updated Answer", "context": ["Extra"]},
        "New Type": {"answer": "New Answer", "context": ["New Context"]},
    }


def test_note_type_enumeration_uses_public_models_and_excludes_cloze():
    collection = SimpleNamespace(models=SimpleNamespace(all=lambda: [
        {"name": "Basic", "type": 0, "flds": [{"name": "Front"}, {"name": "Back"}]},
        {"name": "Cloze", "type": 1, "flds": [{"name": "Text"}, {"name": "Extra"}]},
    ]))

    assert standard_notetypes(collection) == [("Basic", ["Front", "Back"])]


def test_locales_translate_context_and_provider_failures():
    required = {
        "error_insufficient_balance", "error_output_truncated", "error_empty_response",
        "error_card_context_error", "error_media_required", "error_empty_cloze_answer", "error_ambiguous_answer",
        "error_invalid_mapping", "error_unsupported_card", "mapping_auto", "mapping_clear",
    }
    zh, en = load_locale("zh-CN"), load_locale("en-US")
    assert zh.keys() == en.keys()
    assert required <= zh.keys()
    assert all(zh[key] and en[key] for key in required)
