# Changelog fragments

Each pull request adds **one file here** instead of editing `CHANGELOG.md`. The release script folds them in at release time.

## Why

Editing the top of `CHANGELOG.md` makes every PR contend for the same lines. A unique fragment file per PR cannot conflict, merges cleanly through the GitHub web button, and keeps `CHANGELOG.md` written by exactly one thing: the release script.

## How to write one

Name it `<pr-number>-<slug>.md`, for example `.changes/12-auto-draft-translator.md`. Higher PR numbers render first.

Write the entry exactly as it should appear under `## [Unreleased]`: a `###` heading plus bullets covering what changed, why, and how it was verified. No front matter, no wrapping heading, no version number.

Start the `###` heading with a conventional type — `fix:`, `feat:`, `perf:`, `refactor:`, `docs:` or `chore:` — instead of a generic `improvement:`. Match the commit type for the change (`fix:` for bug fixes, `feat:` for new capabilities, `perf:` for speed-ups, `refactor:` for internal restructuring, `chore:` for tooling or maintenance, `docs:` for docs-only notes).

## At release time

```sh
python3 scripts/release.py 0.3.0 --push
```

The script bumps versions in `blood_anything.py`, `pyproject.toml`, `CITATION.cff`, the README badge and the site, folds every `.changes/*.md` fragment under a new `## [vX.Y.Z] - <date>` heading in `CHANGELOG.md`, clears the fragments, commits, tags `vX.Y.Z`, and pushes when `--push` is passed.

## Rules enforced by CI

- A PR that touches code or other non-doc files must add one `.changes/<name>.md` fragment.
- A PR must not edit `CHANGELOG.md`.
- Docs-only changes and `chore:` / `[ImgBot]` PRs need no fragment.
