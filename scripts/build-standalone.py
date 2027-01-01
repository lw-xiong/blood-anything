#!/usr/bin/env python3
"""Build a single-file executable zipapp for blood-anything."""
import argparse
import shutil
import stat
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "dist" / "blood-anything.pyz"))
    args = parser.parse_args()
    target = Path(args.out).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        shutil.copy2(ROOT / "blood_anything.py", stage / "__main__.py")
        shutil.copytree(ROOT / "blood_anything_lib", stage / "blood_anything_lib")
        zipapp.create_archive(stage, target, interpreter="/usr/bin/env python3", compressed=True)
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(target)


if __name__ == "__main__":
    main()
