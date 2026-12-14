"""Create a local Python 3.13 virtual environment and install test tools."""
from pathlib import Path
import subprocess
import shutil
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
if sys.version_info[:2] != (3, 13):
    raise SystemExit("Run this script using Python 3.13")
path = ROOT / ".venv"
if not path.exists():
    venv.create(path, with_pip=True)
python = path / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
# Prefer uv when available; unlike pip it also supports unseeded uv venvs.
uv = shutil.which("uv")
if uv:
    subprocess.run([uv, "pip", "install", "--python", str(python), "pytest>=8,<10", "anki==26.8.1"], check=True)
else:
    if subprocess.run([str(python), "-m", "pip", "--version"], capture_output=True).returncode:
        subprocess.run([str(python), "-m", "ensurepip", "--upgrade"], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "pytest>=8,<10", "anki==26.8.1"], check=True)
print("Ready:", python)
