"""Install into an explicitly chosen isolated test add-ons directory."""
import argparse
from pathlib import Path
import zipfile
from build import build

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("test_addons_dir", type=Path, help="isolated test profile add-ons directory")
    args = parser.parse_args()
    target = args.test_addons_dir.resolve() / "ai_review"
    if target.exists():
        parser.error("target already exists; refusing to overwrite")
    package = build(Path(__file__).resolve().parents[1] / "dist" / "ai-review-1.0.1.ankiaddon")
    target.mkdir(parents=True)
    with zipfile.ZipFile(package) as archive: archive.extractall(target)
    print(target)

if __name__ == "__main__": main()
