"""Build a distributable from an explicit allowlist; never package user files."""
from pathlib import Path
import json
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "ai_review"
ALLOWED_DIRS = {"adapters", "core", "providers", "ui", "web", "prompts", "locales"}
ALLOWED_SUFFIXES = {".py", ".js", ".css", ".txt", ".json", ".md"}
ROOT_FILES = {"__init__.py", "manifest.json", "config.json", "config.md"}

def build(destination):
    files = []
    for path in SOURCE.rglob("*"):
        rel = path.relative_to(SOURCE)
        if not path.is_file() or path.is_symlink() or any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if len(rel.parts) == 1 and rel.name in ROOT_FILES or len(rel.parts) > 1 and rel.parts[0] in ALLOWED_DIRS and path.suffix in ALLOWED_SUFFIXES:
            files.append((path, rel))
    names = {str(rel).replace("\\", "/") for _, rel in files}
    if not {"__init__.py", "manifest.json", "config.json"} <= names:
        raise ValueError("Required add-on files missing")
    manifest = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("name"), str) or not manifest["name"] or manifest.get("package") != "ai_review":
        raise ValueError("Invalid or unexpected manifest identity")
    config = json.loads((SOURCE / "config.json").read_text(encoding="utf-8"))
    def check(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if any(word in key.lower() for word in ("key", "secret", "token", "password")) and key.lower() not in ("max_tokens",) and item not in ("", None, False):
                    raise ValueError("Secret-like default config field is not empty")
                check(item)
        elif isinstance(value, list):
            for item in value: check(item)
    check(config)
    license_file = ROOT / "LICENSE"
    if not license_file.is_file() or license_file.is_symlink():
        raise ValueError("Required license file missing")
    files.append((license_file, Path("LICENSE")))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, rel in sorted(files): archive.write(path, rel.as_posix())
    return destination

if __name__ == "__main__":
    print(build(ROOT / "dist" / "ai-review-1.1.0.ankiaddon"))
