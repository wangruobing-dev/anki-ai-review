"""Fresh install via local Anki installer; refuses any existing target.

Usage: python -B scripts/install_fresh.py ADDONS21 [--package PATH]
The add-ons folder must already exist. This script never updates an existing
AI Review installation and never reads or modifies other add-on configuration.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
from types import SimpleNamespace
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGE = ROOT / "dist" / "ai-review-1.1.0.ankiaddon"


def checked_archive(package):
    blob = package.read_bytes()
    with ZipFile(io.BytesIO(blob)) as archive:
        if archive.testzip() is not None:
            raise ValueError("Corrupt package")
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive path")
        for entry in entries:
            name = entry.filename
            path = PurePosixPath(name)
            if (not name or "\\" in name or name.startswith("/") or
                    any(part in (".", "..") for part in path.parts) or
                    (path.parts and (":" in path.parts[0] or path.parts[0] in ("user_files", "meta.json"))) or
                    stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError("Unsafe or personal archive path")
        files = {entry.filename: archive.read(entry) for entry in entries if not entry.is_dir()}
    if not {"__init__.py", "manifest.json", "config.json"} <= files.keys():
        raise ValueError("Package missing required files")
    manifest = json.loads(files["manifest.json"])
    defaults = json.loads(files["config.json"])
    if (manifest.get("package") != "ai_review" or manifest.get("human_version") != "1.1.0"
            or manifest.get("min_point_version") != 260801):
        raise ValueError("Unexpected package identity or version")
    if not isinstance(defaults, dict) or defaults.get("api_key") != "":
        raise ValueError("Default API key must be empty")
    return blob, files


def load_local_installer():
    if sys.platform != "win32":
        raise RuntimeError("Windows Anki 26.8.1 is required")
    runtime = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Anki"
    packages = runtime / "app_packages"
    if not (packages / "aqt" / "addons.pyc").is_file():
        raise RuntimeError("Local Anki installer not found")
    handles = [os.add_dll_directory(str(p)) for p in
               (runtime, runtime / "lib", packages / "pywin32_system32", packages / "win32")]
    sys.path[:0] = [str(packages), str(packages / "win32"),
                    str(packages / "win32" / "lib"), str(packages / "pywin32_system32")]
    from anki.buildinfo import version
    from aqt.addons import AddonManager, InstallOk
    if version not in ("26.8.1", "26.08.1"):
        raise RuntimeError("Unexpected local Anki version")
    return AddonManager, InstallOk, handles


def install(addons_dir, package=DEFAULT_PACKAGE):
    if not addons_dir.is_dir():
        raise ValueError("The explicit add-ons directory must already exist")
    addons_dir = addons_dir.resolve(strict=True)
    target = addons_dir / "ai_review"
    if os.path.lexists(target):
        raise FileExistsError("ai_review already exists; refusing to overwrite")
    blob, files = checked_archive(package)
    AddonManager, InstallOk, handles = load_local_installer()
    with tempfile.TemporaryDirectory(prefix=".ai-review-stage-", dir=addons_dir) as temp:
        stage = Path(temp)
        manager = AddonManager.__new__(AddonManager)
        manager.mw = SimpleNamespace(pm=SimpleNamespace(addonFolder=lambda: str(stage)))
        def refuse_delete(module):
            raise RuntimeError("Unexpected existing staged add-on; refusing deletion")
        manager.deleteAddon = refuse_delete
        result = manager.install(io.BytesIO(blob))
        if not isinstance(result, InstallOk) or not result.compatible:
            raise RuntimeError("Anki rejected the staged add-on")
        staged = stage / "ai_review"
        meta = json.loads((staged / "meta.json").read_text(encoding="utf-8"))
        if (meta.get("human_version") != "1.1.0" or meta.get("min_point_version") != 260801
                or "config" in meta):
            raise RuntimeError("Unexpected staged installation metadata")
        actual = {p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()}
        if actual != set(files) | {"meta.json"}:
            raise RuntimeError("Unexpected staged files")
        for name, content in files.items():
            if (staged / name).read_bytes() != content:
                raise RuntimeError("Staged file differs from package: " + name)
        if os.path.lexists(target):
            raise FileExistsError("ai_review appeared during staging; refusing to overwrite")
        # On Windows rename fails if the destination exists, including a race
        # between the check and rename; source and target share a filesystem.
        os.rename(staged, target)
        _ = handles
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("addons21", type=Path, help="explicit existing Anki add-ons directory")
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    args = parser.parse_args()
    try:
        print("Installed:", install(args.addons21, args.package))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, "Installation stopped: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
