import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("smoke_anki", ROOT / "scripts" / "smoke_anki.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

def test_preparation_requires_plugin(tmp_path, monkeypatch):
    (tmp_path / "ai_review").mkdir()
    monkeypatch.setattr(smoke, "ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="not ready"):
        smoke.prepare(tmp_path / "isolated")

def test_preparation_scrubs_credentials_and_excludes_user_files(tmp_path, monkeypatch):
    addon = tmp_path / "ai_review"
    addon.mkdir()
    (addon / "__init__.py").write_text("", encoding="utf-8")
    (addon / "manifest.json").write_text("{}", encoding="utf-8")
    (addon / "config.json").write_text(json.dumps({"api_key": "fake-secret", "base_url": "https://example.invalid"}), encoding="utf-8")
    (addon / "user_files").mkdir()
    (addon / "user_files" / "private.txt").write_text("private", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "smoke_companion.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(smoke, "ROOT", tmp_path)
    base = tmp_path / "isolated"
    smoke.prepare(base)
    copied = base / "addons21" / "ai_review"
    config = json.loads((copied / "config.json").read_text(encoding="utf-8"))
    assert config["api_key"] == "" and config["base_url"].startswith("http://127.0.0.1")
    assert not (copied / "user_files").exists()
    assert json.loads((addon / "config.json").read_text(encoding="utf-8"))["api_key"] == "fake-secret"
