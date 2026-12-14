import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_addon", ROOT / "scripts" / "build.py")
build_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_module)

@pytest.fixture
def source(tmp_path, monkeypatch):
    source = tmp_path / "ai_review"
    source.mkdir()
    (source / "__init__.py").write_text("", encoding="utf-8")
    (source / "manifest.json").write_text(json.dumps({"package": "ai_review", "name": "AI Review"}), encoding="utf-8")
    (source / "config.json").write_text(json.dumps({"api_key": "", "max_tokens": 1024}), encoding="utf-8")
    monkeypatch.setattr(build_module, "SOURCE", source)
    return source

def test_package_allowlist_excludes_user_data(source, tmp_path):
    (source / "user_files").mkdir()
    (source / "user_files" / "private.txt").write_text("fake sensitive data", encoding="utf-8")
    (source / "meta.json").write_text("fake", encoding="utf-8")
    (source / "web").mkdir()
    (source / "web" / "reviewer.js").write_text("", encoding="utf-8")
    (source / "web" / "private.log").write_text("fake", encoding="utf-8")
    dest = build_module.build(tmp_path / "output.ankiaddon")
    with ZipFile(dest) as archive:
        assert set(archive.namelist()) == {"__init__.py", "manifest.json", "config.json", "web/reviewer.js", "LICENSE"}
        assert archive.read("LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert archive.testzip() is None

def test_reject_nonempty_api_key(source, tmp_path):
    (source / "config.json").write_text(json.dumps({"api_key": "synthetic-key"}), encoding="utf-8")
    with pytest.raises(ValueError, match="Secret"):
        build_module.build(tmp_path / "output.ankiaddon")
    assert not (tmp_path / "output.ankiaddon").exists()

def test_reject_invalid_manifest(source, tmp_path):
    (source / "manifest.json").write_text('{"package":"../escape","name":"x"}', encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        build_module.build(tmp_path / "output.ankiaddon")


def test_build_requires_license(source, tmp_path, monkeypatch):
    monkeypatch.setattr(build_module, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="license"):
        build_module.build(tmp_path / "output.ankiaddon")
