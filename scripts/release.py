#!/usr/bin/env python3
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGES = ROOT / ".changes"


def fail(message):
    print(message, file=sys.stderr)
    return 1


def replace_once(path, pattern, replacement, flags=0):
    text = path.read_text()
    new, count = re.subn(pattern, replacement, text, count=1, flags=flags)
    if count != 1:
        raise SystemExit(f"version pattern not found in {path}: {pattern}")
    path.write_text(new)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: scripts/release.py <version> [--push] [--dry-run]")
        return 0
    version = argv[0].lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return fail(f"invalid version: {version}")
    push = "--push" in argv
    dry = "--dry-run" in argv
    source = ROOT / "blood_anything_lib" / "config.py"
    current = re.search(r'__version__ = "([^"]+)"', source.read_text()).group(1)
    if dry:
        print(f"would bump {current} -> {version}")
        return 0
    replace_once(source, r'__version__ = "[^"]+"', f'__version__ = "{version}"')
    replace_once(ROOT / "pyproject.toml", r'^version = "[^"]+"', f'version = "{version}"', flags=re.M)
    replace_once(ROOT / "CITATION.cff", r"^version: .*$", f"version: {version}", flags=re.M)
    replace_once(ROOT / "CITATION.cff", r"^date-released: .*$", f"date-released: {datetime.date.today().isoformat()}", flags=re.M)
    replace_once(ROOT / "README.md", r"badge/version-v[0-9.]+-", f"badge/version-v{version}-")
    replace_once(ROOT / "site" / "index.html", r'"version": "[^"]+"', f'"version": "{version}"')
    replace_once(ROOT / "site" / "index.html", r'<span class="pill">v[0-9.]+</span>', f'<span class="pill">v{version}</span>')
    if (ROOT / "blood-resource.json").exists():
        replace_once(ROOT / "blood-resource.json", r'"version": "[^"]+"', f'"version": "{version}"')
    fragments = sorted(p for p in CHANGES.glob("*.md") if p.name != "README.md")
    if not fragments:
        return fail("no .changes fragments to merge")
    body = "\n\n".join(p.read_text().strip() for p in fragments)
    changelog = ROOT / "CHANGELOG.md"
    text = changelog.read_text()
    date = datetime.date.today().isoformat()
    entry = f"## [{version}] - {date}\n\n{body}\n\n"
    marker = "## [Unreleased]\n"
    if marker in text:
        text = text.replace(marker, f"{marker}\n{entry}", 1)
    else:
        head, _, rest = text.partition("\n## ")
        text = head + "\n\n" + entry + "## " + rest
    link = f"[{version}]: https://github.com/lw-xiong/blood-anything/releases/tag/v{version}"
    text = re.sub(r"^\[Unreleased\]: .*$", f"[Unreleased]: https://github.com/lw-xiong/blood-anything/compare/v{version}...HEAD", text, flags=re.M)
    if f"[{version}]: " not in text:
        text = text.rstrip() + f"\n{link}\n"
    changelog.write_text(text)
    for path in fragments:
        path.unlink()
    subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
    subprocess.run(["git", "commit", "-q", "-m", f"chore: release v{version}"], cwd=ROOT, check=True)
    subprocess.run(["git", "tag", "-a", f"v{version}", "-m", f"Blood Anything v{version}"], cwd=ROOT, check=True)
    print(f"released v{version}")
    if push:
        subprocess.run(["git", "push", "origin", "main"], cwd=ROOT, check=True)
        subprocess.run(["git", "push", "origin", f"v{version}"], cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
