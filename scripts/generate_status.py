#!/usr/bin/env python3
"""Generate docs/STATUS.md from the capability matrix and corpus inventory."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import blood_anything as ba


def main():
    payload = ba.capability_matrix()
    corpus = []
    for path in sorted((ROOT / "corpus").iterdir()):
        if not path.is_dir():
            continue
        files = [p.name for p in path.iterdir() if p.is_file()]
        corpus.append((path.name, files, (path / "blood/port.blood").exists()))
    lines = ["# Status", "", f"Measured corpus inventory from `corpus/` (tool {ba.__version__}):", "", "| Corpus project | Sources | Port present |", "| --- | --- | --- |"]
    for name, files, port in corpus:
        lines.append(f"| {name} | {', '.join(files) or '-'} | {'yes' if port else 'no'} |")
    lines += ["", "## Capability matrix", "", "| Language | Recording | Draft | Structured types | Async |", "| --- | --- | --- | --- | --- |"]
    for row in payload["rows"]:
        structured = row["structured_types"] if isinstance(row["structured_types"], str) else ("yes" if row["structured_types"] else "no")
        lines.append(f"| {row['language']} | {'yes' if row['recording'] else 'no'} | {'yes' if row['draft'] else 'no'} | {structured} | {row['async'] if isinstance(row['async'], str) else ('yes' if row['async'] else 'no')} |")
    lines += ["", "Run the full suite for current test counts and gate evidence: `python -m unittest discover -s tests -v`.", "Regenerate this file with `python3 scripts/generate_status.py`.", ""]
    (ROOT / "docs/STATUS.md").write_text("\n".join(lines))
    print(ROOT / "docs/STATUS.md")


if __name__ == "__main__":
    main()
