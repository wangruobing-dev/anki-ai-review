"""Exercise installed Anki's add-on installer without starting Anki or a GUI.

All installation paths are created inside a temporary directory. The only
substitution is deletion: Anki normally sends the old add-on to the OS trash;
for isolation this test removes only its own temporary add-on folder.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "dist" / "ai-review-1.1.0.ankiaddon"

def main():
    if sys.platform != "win32": raise SystemExit("This test requires the locally installed Windows Anki 26.8.1")
    runtime = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Anki"
    packages = runtime / "app_packages"
    if not (packages / "aqt" / "addons.pyc").is_file(): raise SystemExit("Installed Anki add-on manager not found")
    dll_handles = [os.add_dll_directory(str(p)) for p in (runtime, runtime / "lib", packages / "pywin32_system32", packages / "win32")]
    sys.path[:0] = [str(packages), str(packages / "win32"), str(packages / "win32" / "lib"), str(packages / "pywin32_system32")]
    from anki.buildinfo import version
    from aqt.addons import AddonManager, InstallOk
    if version not in ("26.8.1", "26.08.1"): raise RuntimeError("Unexpected Anki runtime version: " + version)
    with tempfile.TemporaryDirectory(prefix="ai-review-installer-") as temp:
        base = Path(temp).resolve()
        addons = base / "addons21"
        addons.mkdir()
        manager = AddonManager.__new__(AddonManager)
        manager.mw = SimpleNamespace(pm=SimpleNamespace(addonFolder=lambda: str(addons)))
        def isolated_delete(module):
            target = Path(manager.addonsFolder(module)).resolve()
            if module != "ai_review" or target != addons / "ai_review":
                raise RuntimeError("refusing to delete outside disposable add-on directory")
            shutil.rmtree(target)
        manager.deleteAddon = isolated_delete
        installed = manager.install(str(PACKAGE))
        if not isinstance(installed, InstallOk): raise RuntimeError("install failed: " + repr(installed))
        addon = addons / "ai_review"
        assert (addon / "__init__.py").is_file()
        before = manager.getConfig("ai_review")
        before["model"] = "synthetic-upgrade-marker"
        manager.writeConfig("ai_review", before)
        user_files = addon / "user_files"
        user_files.mkdir()
        (user_files / "sentinel.txt").write_text("synthetic", encoding="utf-8")
        index = user_files / "knowledge.sqlite3"
        with sqlite3.connect(index) as database:
            database.execute("CREATE TABLE verification (entry TEXT)")
            database.execute("INSERT INTO verification VALUES ('synthetic upgrade record')")
        database.close()
        updated = manager.install(str(PACKAGE))
        if not isinstance(updated, InstallOk): raise RuntimeError("upgrade failed: " + repr(updated))
        assert manager.getConfig("ai_review")["model"] == "synthetic-upgrade-marker"
        assert (addon / "user_files" / "sentinel.txt").read_text(encoding="utf-8") == "synthetic"
        with sqlite3.connect(index) as database:
            assert database.execute("SELECT entry FROM verification").fetchone() == ("synthetic upgrade record",)
        database.close()
        meta = manager.addonMeta("ai_review")
        assert meta.get("min_point_version") == 260801
        assert meta.get("human_version") == "1.1.0"
        assert updated.compatible
        manager.deleteAddon("ai_review")
        assert not addon.exists()
        print(json.dumps({"anki_version": version, "install": True, "upgrade_config_preserved": True, "upgrade_user_files_preserved": True, "upgrade_knowledge_index_preserved": True, "uninstall_isolated_delete": True, "recognized_min_point_version": meta.get("min_point_version"), "recognized_human_version": meta.get("human_version"), "trash_integration_tested": False}, ensure_ascii=False, indent=2))
    _ = dll_handles

if __name__ == "__main__": main()
